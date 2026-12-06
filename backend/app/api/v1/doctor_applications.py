"""Public application and doctor activation routes."""

import json
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import ValidationError
from starlette.datastructures import FormData, UploadFile

from app.schemas.doctor_application import (
    DoctorApplicationActivation,
    DoctorApplicationSubmission,
    DoctorApplicationUpdate,
)
from app.services.auth_service import (
    activate_doctor_account,
    create_doctor_application_full,
    get_doctor_application_status,
    update_doctor_application,
)
from app.services.doctor_application_files import (
    MAX_DOCUMENT_SIZE,
    remove_stored_document,
    store_pdf_upload,
)

router = APIRouter(prefix="/doctor-applications", tags=["DoctorApplications"])
_MAX_REQUEST_SIZE = 3 * MAX_DOCUMENT_SIZE + 128 * 1024
_DOCUMENT_FIELDS = {
    "resume": "resume",
    "qualification": "qualification",
    "registration_evidence": "registration",
}


def _limited_request(request: Request) -> Request:
    """Bound streamed multipart bodies, including requests without Content-Length."""
    receive = request.receive
    received_bytes = 0

    async def receive_with_limit():
        nonlocal received_bytes
        message = await receive()
        if message["type"] == "http.request":
            received_bytes += len(message.get("body", b""))
            if received_bytes > _MAX_REQUEST_SIZE:
                raise HTTPException(
                    status_code=413,
                    detail="Application upload is too large",
                )
        return message

    return Request(request.scope, receive_with_limit)


def _parse_languages_field(raw_languages: str) -> list[str]:
    """Decode JSON or comma-separated languages from multipart form input."""
    try:
        languages = json.loads(raw_languages)
    except json.JSONDecodeError:
        languages = [item.strip() for item in raw_languages.split(",") if item.strip()]
    if not isinstance(languages, list):
        raise HTTPException(status_code=422, detail="Languages must be a list")
    return languages


def _extract_required_uploads(form: FormData) -> dict[str, UploadFile]:
    """Extract and verify presence of all required application PDF uploads."""
    uploads: dict[str, UploadFile] = {}
    for field in _DOCUMENT_FIELDS:
        upload = form.get(field)
        if not isinstance(upload, UploadFile):
            raise HTTPException(
                status_code=422,
                detail="Resume, qualification, and registration PDFs are required",
            )
        uploads[field] = upload
    return uploads


@router.post("", summary="Submit a doctor application", status_code=201)
async def submit_application(request: Request) -> dict:
    """Validate documents, persist the application, and email its private reference."""
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            request_size = int(content_length)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid Content-Length") from None
        if request_size > _MAX_REQUEST_SIZE:
            raise HTTPException(status_code=413, detail="Application upload is too large")

    try:
        async with _limited_request(request).form(
            max_files=3,
            max_fields=20,
            max_part_size=32 * 1024,
        ) as form:
            raw_fields: dict[str, Any] = {
                key: value for key, value in form.multi_items() if isinstance(value, str)
            }
            raw_fields["languages_spoken"] = _parse_languages_field(
                raw_fields.get("languages_spoken", "[]")
            )
            payload = DoctorApplicationSubmission.model_validate(raw_fields)

            uploads = _extract_required_uploads(form)

            stored_documents = []
            saved = False
            try:
                for field, document_type in _DOCUMENT_FIELDS.items():
                    stored_documents.append(await store_pdf_upload(uploads[field], document_type))

                result = await create_doctor_application_full(
                    email=str(payload.email).lower(),
                    full_name=payload.full_name,
                    phone=payload.phone,
                    specialization=payload.specialization,
                    medical_degree=payload.medical_degree,
                    medical_registration_number=payload.medical_registration_number,
                    state_medical_council=payload.state_medical_council,
                    experience_years=payload.experience_years,
                    current_clinic=payload.current_clinic,
                    clinic_address=payload.clinic_address,
                    languages_spoken=payload.languages_spoken,
                    bio=payload.bio,
                    documents=stored_documents,
                )
                # The application row is committed at this point. Keep the
                # private PDFs even when the status email could not be sent,
                # otherwise a committed application would point at missing
                # evidence. Only roll the files back on transaction failure.
                saved = True
                return result
            finally:
                if not saved:
                    for document in stored_documents:
                        remove_stored_document(document.storage_filename)
    except ValidationError:
        raise HTTPException(status_code=422, detail="Application data is invalid") from None
    except ValueError as exc:
        message = str(exc)
        conflict_markers = ("already registered", "already exists", "already in use")
        if any(marker in message for marker in conflict_markers):
            raise HTTPException(
                status_code=409,
                detail="An application using these details already exists",
            ) from None
        raise HTTPException(status_code=422, detail=message) from None


@router.get("/{application_id}/status", summary="Get application status")
async def application_status(
    application_id: str,
    access_token: str = Header(..., alias="X-Application-Access-Token"),
) -> dict:
    """Return only the status controlled by the token emailed to the applicant."""
    result = await get_doctor_application_status(application_id, access_token)
    if result is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return result


@router.patch("/{application_id}", summary="Submit requested application corrections")
async def update_application(
    application_id: str,
    payload: DoctorApplicationUpdate,
    access_token: str = Header(..., alias="X-Application-Access-Token"),
) -> dict:
    """Allow the applicant to update a record only after information was requested."""
    try:
        updates = payload.model_dump(exclude_unset=True, exclude_none=True)
        return await update_doctor_application(
            application_id,
            access_token,
            updates,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/activate", summary="Activate an approved doctor account")
async def activate_account(payload: DoctorApplicationActivation) -> dict:
    """Consume a one-time invitation and establish the doctor's own password."""
    try:
        return await activate_doctor_account(
            activation_token=payload.activation_token,
            password=payload.password,
        )
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Activation token is invalid, expired, or already used",
        ) from None
