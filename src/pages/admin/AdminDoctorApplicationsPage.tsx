
import { useCallback, useEffect, useMemo, useState } from "react";
import api, {
  type DoctorApplication,
  type DoctorApplicationDocument,
} from "@/services/api";

const PAGE_SIZE = 20;

const SPECIALIZATIONS = [
  "Cardiology",
  "Dermatology",
  "Pediatrics",
  "Orthopedics",
  "General Practice",
  "Neurology",
  "Gynecology",
  "Ophthalmology",
  "Psychiatry",
  "ENT",
  "Endocrinology",
];

const STATUSES = [
  "pending",
  "under_review",
  "more_information_required",
  "approved",
  "rejected",
];

function formatDate(value: string | null): string {
  if (!value) return "—";

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";

  return date.toLocaleString();
}

function formatStatus(status: string): string {
  return status
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function statusClasses(status: string): string {
  switch (status) {
    case "approved":
      return "bg-green-100 text-green-800";
    case "rejected":
      return "bg-red-100 text-red-800";
    case "under_review":
      return "bg-blue-100 text-blue-800";
    case "more_information_required":
      return "bg-amber-100 text-amber-800";
    default:
      return "bg-gray-100 text-gray-700";
  }
}

function hasRequiredCredentialDocuments(
  documents: DoctorApplicationDocument[],
): boolean {
  const types = documents.map((document) =>
    document.document_type.toLowerCase(),
  );

  const hasQualification = types.some((type) =>
    type.includes("qualification"),
  );

  const hasRegistration = types.some(
    (type) => type.includes("registration"),
  );

  return hasQualification && hasRegistration;
}

function documentLabel(documentType: string): string {
  return documentType
    .replace(/[_-]/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

export function AdminDoctorApplicationsPage() {
  const [applications, setApplications] = useState<DoctorApplication[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);

  const [statusFilter, setStatusFilter] = useState("all");
  const [specializationFilter, setSpecializationFilter] = useState("");
  const [search, setSearch] = useState("");

  const [selectedApplication, setSelectedApplication] =
    useState<DoctorApplication | null>(null);

  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [actionLoading, setActionLoading] = useState(false);

  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [actionError, setActionError] = useState("");

  const [informationMessage, setInformationMessage] = useState("");
  const [rejectionReason, setRejectionReason] = useState("");

  const [previewDocumentId, setPreviewDocumentId] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState("");

  const loadApplications = useCallback(async () => {
    setLoading(true);
    setError("");

    try {
      const response = await api.adminListDoctorApplications({
        status: statusFilter,
        specialization: specializationFilter,
        limit: PAGE_SIZE,
        offset,
      });

      setApplications(response.applications);
      setTotal(response.total);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to load doctor applications.",
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, specializationFilter, offset]);

  useEffect(() => {
    void loadApplications();
  }, [loadApplications]);

  // Revoke private document preview URLs when they are replaced or the
  // component is unmounted.
  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const openApplication = async (applicationId: string) => {
    setSelectedApplication(null);
    setDetailError("");
    setDetailLoading(true);
    setActionMessage("");
    setActionError("");
    setPreviewError("");
    setPreviewDocumentId("");
    setPreviewUrl("");

    try {
      const application =
        await api.adminGetDoctorApplication(applicationId);

      setSelectedApplication(application);
    } catch (err) {
      setDetailError(
        err instanceof Error
          ? err.message
          : "Unable to load application details.",
      );
    } finally {
      setDetailLoading(false);
    }
  };

  const refreshSelectedApplication = async () => {
    if (!selectedApplication) return;

    const refreshed = await api.adminGetDoctorApplication(
      selectedApplication.id,
    );

    setSelectedApplication(refreshed);
  };

  const runAction = async (
    action: () => Promise<unknown>,
    successMessage: string,
  ) => {
    if (!selectedApplication) return;

    setActionLoading(true);
    setActionError("");
    setActionMessage("");

    try {
      await action();

      setActionMessage(successMessage);

      await Promise.all([
        loadApplications(),
        refreshSelectedApplication(),
      ]);

      setInformationMessage("");
      setRejectionReason("");
    } catch (err) {
      setActionError(
        err instanceof Error
          ? err.message
          : "The requested action could not be completed.",
      );
    } finally {
      setActionLoading(false);
    }
  };

  const handleRequestInformation = async () => {
    const message = informationMessage.trim();

    if (message.length < 5 || message.length > 2000) {
      setActionError("The message must contain between 5 and 2000 characters.");
      return;
    }

    await runAction(
      () =>
        api.adminRequestInformation(
          selectedApplication!.id,
          message,
        ),
      "Information request submitted.",
    );
  };

  const handleReject = async () => {
    const reason = rejectionReason.trim();

    if (reason.length < 5 || reason.length > 2000) {
      setActionError("The rejection reason must contain between 5 and 2000 characters.");
      return;
    }

    if (!window.confirm("Are you sure you want to reject this application?")) {
      return;
    }

    await runAction(
      () =>
        api.adminRejectDoctorApplication(
          selectedApplication!.id,
          reason,
        ),
      "Application rejected.",
    );
  };

  const handleApprove = async () => {
    if (!selectedApplication) return;

    if (
      !window.confirm(
        "Approve this application? This creates an inactive doctor account. It does not immediately enable login or bookings.",
      )
    ) {
      return;
    }

    await runAction(
      () =>
        api.adminApproveDoctorApplication(selectedApplication!.id),
      "Application approved. The doctor account is currently inactive.",
    );
  };

  const handleDocumentPreview = async (
    document: DoctorApplicationDocument,
  ) => {
    if (!selectedApplication) return;

    setPreviewLoading(true);
    setPreviewError("");
    setPreviewDocumentId(document.id);
    setPreviewUrl("");

    try {
      const blob = await api.adminGetDoctorApplicationDocument(
        selectedApplication.id,
        document.id,
      );

      const url = URL.createObjectURL(blob);
      setPreviewUrl(url);
    } catch (err) {
      setPreviewError(
        err instanceof Error
          ? err.message
          : "Unable to load this private document.",
      );
    } finally {
      setPreviewLoading(false);
    }
  };

  const filteredApplications = useMemo(() => {
    const query = search.trim().toLowerCase();

    if (!query) return applications;

    return applications.filter((application) =>
      [
        application.full_name,
        application.email,
        application.phone,
        application.medical_registration_number,
      ]
        .join(" ")
        .toLowerCase()
        .includes(query),
    );
  }, [applications, search]);

  const canMarkUnderReview =
    selectedApplication?.status === "pending" ||
    selectedApplication?.status === "more_information_required";

  const canRequestInformation =
    selectedApplication?.status === "under_review";

  const canReject =
    ["pending", "under_review", "more_information_required"].includes(
      selectedApplication?.status ?? "",
    );

  const canVerifyCredentials =
    ["pending", "under_review", "more_information_required"].includes(
      selectedApplication?.status ?? "",
    ) &&
    !selectedApplication?.credentials_verified &&
    hasRequiredCredentialDocuments(selectedApplication?.documents ?? []);

  const canApprove =
    selectedApplication?.status === "under_review" &&
    selectedApplication.credentials_verified;

  const firstResult = total === 0 ? 0 : offset + 1;
  const lastResult = Math.min(offset + PAGE_SIZE, total);
  const hasPreviousPage = offset > 0;
  const hasNextPage = offset + PAGE_SIZE < total;

  return (
    <section className="space-y-6">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-gray-900">
            Doctor Applications
          </h1>
          <p className="mt-1 text-sm text-gray-500">
            Review registrations, verify credentials, and manage application decisions.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadApplications()}
          disabled={loading}
          className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700"
        >
          {error}
        </div>
      )}

      <div className="grid gap-3 rounded-xl border border-gray-200 bg-white p-4 md:grid-cols-3">
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-gray-700">
            Search current page
          </span>
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Name, email, phone or registration number"
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
          />
        </label>

        <label className="block">
          <span className="mb-1 block text-sm font-medium text-gray-700">
            Application status
          </span>
          <select
            value={statusFilter}
            onChange={(event) => {
              setStatusFilter(event.target.value);
              setOffset(0);
            }}
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm"
          >
            <option value="all">All statuses</option>
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {formatStatus(status)}
              </option>
            ))}
          </select>
        </label>

        <label className="block">
          <span className="mb-1 block text-sm font-medium text-gray-700">
            Specialization
          </span>
          <select
            value={specializationFilter}
            onChange={(event) => {
              setSpecializationFilter(event.target.value);
              setOffset(0);
            }}
            className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm"
          >
            <option value="">All specializations</option>
            {SPECIALIZATIONS.map((specialization) => (
              <option key={specialization} value={specialization}>
                {specialization}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white">
        <div className="flex flex-col gap-2 border-b border-gray-200 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <h2 className="font-semibold text-gray-900">
            Registration applications
          </h2>
          <span className="text-sm text-gray-500">
            {total} total application{total === 1 ? "" : "s"}
          </span>
        </div>

        {loading ? (
          <div className="p-8 text-center text-sm text-gray-500">
            Loading applications...
          </div>
        ) : filteredApplications.length === 0 ? (
          <div className="p-8 text-center">
            <p className="font-medium text-gray-800">
              {applications.length === 0
                ? "No applications found"
                : "No applications match your search"}
            </p>
            <p className="mt-1 text-sm text-gray-500">
              Try changing the filters or refresh the list.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[850px] text-left text-sm">
              <thead className="bg-gray-50 text-xs uppercase tracking-wide text-gray-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Applicant</th>
                  <th className="px-4 py-3 font-medium">Specialization</th>
                  <th className="px-4 py-3 font-medium">Experience</th>
                  <th className="px-4 py-3 font-medium">Submitted</th>
                  <th className="px-4 py-3 font-medium">Credentials</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {filteredApplications.map((application) => (
                  <tr key={application.id} className="hover:bg-gray-50">
                    <td className="px-4 py-3">
                      <p className="font-medium text-gray-900">
                        {application.full_name}
                      </p>
                      <p className="text-xs text-gray-500">
                        {application.email}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-gray-700">
                      {application.specialization}
                    </td>
                    <td className="px-4 py-3 text-gray-700">
                      {application.experience_years} years
                    </td>
                    <td className="px-4 py-3 text-gray-600">
                      {formatDate(application.created_at)}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={
                          application.credentials_verified
                            ? "font-medium text-green-700"
                            : "text-amber-700"
                        }
                      >
                        {application.credentials_verified
                          ? "Verified"
                          : "Not verified"}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ${statusClasses(application.status)}`}
                      >
                        {formatStatus(application.status)}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => void openApplication(application.id)}
                        className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-100"
                      >
                        Review
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex flex-col gap-3 border-t border-gray-200 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-gray-500">
            Showing {firstResult}–{lastResult} of {total}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={!hasPreviousPage || loading}
              onClick={() => setOffset((current) => Math.max(0, current - PAGE_SIZE))}
              className="rounded-lg border border-gray-300 px-3 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={!hasNextPage || loading}
              onClick={() => setOffset((current) => current + PAGE_SIZE)}
              className="rounded-lg border border-gray-300 px-3 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {(detailLoading || detailError || selectedApplication) && (
        <section className="space-y-5 rounded-xl border border-gray-200 bg-white p-5">
          {detailLoading && (
            <p className="text-sm text-gray-500">
              Loading application details...
            </p>
          )}

          {detailError && (
            <p role="alert" className="text-sm text-red-700">
              {detailError}
            </p>
          )}

          {selectedApplication && (
            <>
              <div className="flex flex-col gap-3 border-b border-gray-200 pb-4 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">
                    Application details
                  </p>
                  <h2 className="mt-1 text-xl font-semibold text-gray-900">
                    {selectedApplication.full_name}
                  </h2>
                  <p className="mt-1 text-sm text-gray-500">
                    {selectedApplication.email} · {selectedApplication.phone}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`inline-flex rounded-full px-3 py-1 text-xs font-medium ${statusClasses(selectedApplication.status)}`}
                  >
                    {formatStatus(selectedApplication.status)}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedApplication(null);
                      setPreviewUrl("");
                      setPreviewDocumentId("");
                    }}
                    className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm hover:bg-gray-50"
                  >
                    Close
                  </button>
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <Detail label="Specialization" value={selectedApplication.specialization} />
                <Detail label="Medical degree" value={selectedApplication.medical_degree} />
                <Detail label="Experience" value={`${selectedApplication.experience_years} years`} />
                <Detail label="Registration number" value={selectedApplication.medical_registration_number} />
                <Detail label="State medical council" value={selectedApplication.state_medical_council} />
                <Detail label="Current clinic" value={selectedApplication.current_clinic} />
                <Detail label="Clinic address" value={selectedApplication.clinic_address} />
                <Detail label="Submitted" value={formatDate(selectedApplication.created_at)} />
                <Detail label="Last reviewed" value={formatDate(selectedApplication.admin_reviewed_at)} />
              </div>

              <div>
                <h3 className="text-sm font-semibold text-gray-800">
                  Languages spoken
                </h3>
                <p className="mt-1 text-sm text-gray-600">
                  {selectedApplication.languages_spoken?.length
                    ? selectedApplication.languages_spoken.join(", ")
                    : "Not provided"}
                </p>
              </div>

              <div>
                <h3 className="text-sm font-semibold text-gray-800">
                  Professional biography
                </h3>
                <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-gray-600">
                  {selectedApplication.bio || "No biography provided."}
                </p>
              </div>

              {selectedApplication.admin_notes && (
                <div className="rounded-lg bg-gray-50 p-3">
                  <h3 className="text-sm font-semibold text-gray-800">
                    Admin notes
                  </h3>
                  <p className="mt-1 whitespace-pre-wrap text-sm text-gray-600">
                    {selectedApplication.admin_notes}
                  </p>
                </div>
              )}

              {selectedApplication.admin_rejection_reason && (
                <div className="rounded-lg bg-red-50 p-3">
                  <h3 className="text-sm font-semibold text-red-800">
                    Rejection reason
                  </h3>
                  <p className="mt-1 whitespace-pre-wrap text-sm text-red-700">
                    {selectedApplication.admin_rejection_reason}
                  </p>
                </div>
              )}

              <div className="space-y-3">
                <div>
                  <h3 className="font-semibold text-gray-900">
                    Submitted documents
                  </h3>
                  <p className="mt-1 text-sm text-gray-500">
                    Documents are retrieved through the authenticated admin endpoint.
                  </p>
                </div>

                {selectedApplication.documents.length === 0 ? (
                  <p className="text-sm text-gray-500">
                    No documents are attached to this application.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {selectedApplication.documents.map((document) => (
                      <div
                        key={document.id}
                        className="flex flex-col gap-2 rounded-lg border border-gray-200 p-3 sm:flex-row sm:items-center sm:justify-between"
                      >
                        <div>
                          <p className="text-sm font-medium text-gray-800">
                            {documentLabel(document.document_type)}
                          </p>
                          <p className="text-xs text-gray-500">
                            {document.mime_type} ·{" "}
                            {Math.max(1, Math.round(document.size_bytes / 1024))} KB
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={previewLoading}
                          onClick={() => void handleDocumentPreview(document)}
                          className="rounded-lg border border-gray-300 px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
                        >
                          {previewLoading && previewDocumentId === document.id
                            ? "Loading..."
                            : "Preview document"}
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                {previewError && (
                  <p role="alert" className="text-sm text-red-700">
                    {previewError}
                  </p>
                )}

                {previewUrl && (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-3">
                      <h4 className="text-sm font-semibold text-gray-800">
                        Private document preview
                      </h4>
                      <a
                        href={previewUrl}
                        download="doctor-application-document"
                        className="text-sm font-medium text-blue-700 hover:underline"
                      >
                        Download
                      </a>
                    </div>
                    <iframe
                      src={previewUrl}
                      title="Doctor application document preview"
                      className="h-[550px] w-full rounded-lg border border-gray-300"
                    />
                  </div>
                )}
              </div>

              <div className="space-y-4 border-t border-gray-200 pt-5">
                <div>
                  <h3 className="font-semibold text-gray-900">
                    Review actions
                  </h3>
                  <p className="mt-1 text-sm text-gray-500">
                    Actions are restricted by the application's current backend status.
                  </p>
                </div>

                {actionMessage && (
                  <p
                    role="status"
                    className="rounded-lg bg-green-50 p-3 text-sm text-green-800"
                  >
                    {actionMessage}
                  </p>
                )}

                {actionError && (
                  <p
                    role="alert"
                    className="rounded-lg bg-red-50 p-3 text-sm text-red-700"
                  >
                    {actionError}
                  </p>
                )}

                {canMarkUnderReview && (
                  <button
                    type="button"
                    disabled={actionLoading}
                    onClick={() =>
                      void runAction(
                        () =>
                          api.adminMarkUnderReview(selectedApplication.id),
                        "Application moved to under review.",
                      )
                    }
                    className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    Mark under review
                  </button>
                )}

                <div className="rounded-lg border border-gray-200 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="font-medium text-gray-900">
                      Credential verification
                    </h4>
                    <span
                      className={
                        selectedApplication.credentials_verified
                          ? "text-sm font-medium text-green-700"
                          : "text-sm text-amber-700"
                      }
                    >
                      {selectedApplication.credentials_verified
                        ? "Credentials verified"
                        : "Not verified"}
                    </span>
                  </div>

                  {!hasRequiredCredentialDocuments(
                    selectedApplication.documents,
                  ) && (
                    <p className="mt-2 text-sm text-amber-700">
                      Both qualification and registration documents are required before verification.
                    </p>
                  )}

                  {canVerifyCredentials && (
                    <button
                      type="button"
                      disabled={actionLoading}
                      onClick={() =>
                        void runAction(
                          () =>
                            api.adminVerifyCredentials(
                              selectedApplication.id,
                              true,
                            ),
                          "Credentials marked as verified.",
                        )
                      }
                      className="mt-3 rounded-lg border border-green-300 px-4 py-2 text-sm font-medium text-green-800 hover:bg-green-50 disabled:opacity-50"
                    >
                      Verify credentials
                    </button>
                  )}
                </div>

                {canRequestInformation && (
                  <div className="space-y-2 rounded-lg border border-gray-200 p-4">
                    <label
                      htmlFor="request-information"
                      className="block text-sm font-medium text-gray-800"
                    >
                      Request additional information
                    </label>
                    <textarea
                      id="request-information"
                      rows={3}
                      maxLength={2000}
                      value={informationMessage}
                      onChange={(event) =>
                        setInformationMessage(event.target.value)
                      }
                      placeholder="Explain what additional information is required..."
                      className="w-full rounded-lg border border-gray-300 p-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs text-gray-500">
                        {informationMessage.length}/2000 characters
                      </span>
                      <button
                        type="button"
                        disabled={actionLoading || informationMessage.trim().length < 5}
                        onClick={() => void handleRequestInformation()}
                        className="rounded-lg border border-amber-300 px-4 py-2 text-sm font-medium text-amber-800 hover:bg-amber-50 disabled:opacity-50"
                      >
                        Request information
                      </button>
                    </div>
                  </div>
                )}

                {canApprove && (
                  <div className="rounded-lg border border-green-200 bg-green-50 p-4">
                    <p className="text-sm text-green-900">
                      This application is under review and its credentials are verified.
                      Approval creates an inactive doctor account. Activation is a separate step.
                    </p>
                    <button
                      type="button"
                      disabled={actionLoading}
                      onClick={() => void handleApprove()}
                      className="mt-3 rounded-lg bg-green-700 px-4 py-2 text-sm font-medium text-white hover:bg-green-800 disabled:opacity-50"
                    >
                      Approve application
                    </button>
                  </div>
                )}

                {canReject && (
                  <div className="space-y-2 rounded-lg border border-red-200 p-4">
                    <label
                      htmlFor="rejection-reason"
                      className="block text-sm font-medium text-gray-800"
                    >
                      Rejection reason
                    </label>
                    <textarea
                      id="rejection-reason"
                      rows={3}
                      maxLength={2000}
                      value={rejectionReason}
                      onChange={(event) =>
                        setRejectionReason(event.target.value)
                      }
                      placeholder="Enter the reason for rejecting this application..."
                      className="w-full rounded-lg border border-gray-300 p-3 text-sm outline-none focus:border-red-500 focus:ring-2 focus:ring-red-100"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs text-gray-500">
                        {rejectionReason.length}/2000 characters
                      </span>
                      <button
                        type="button"
                        disabled={actionLoading || rejectionReason.trim().length < 5}
                        onClick={() => void handleReject()}
                        className="rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
                      >
                        Reject application
                      </button>
                    </div>
                  </div>
                )}

                {actionLoading && (
                  <p className="text-sm text-gray-500">
                    Processing action...
                  </p>
                )}
              </div>
            </>
          )}
        </section>
      )}
    </section>
  );
}

function Detail({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div>
      <p className="text-xs font-medium uppercase tracking-wide text-gray-500">
        {label}
      </p>
      <p className="mt-1 break-words text-sm text-gray-900">
        {value || "—"}
      </p>
    </div>
  );
}
