// API facade - default export for `import api from "@/services/api"`
// named export `api` for `import { api } from "@/services/api"` (RoleSwitcher.tsx)
// named export `getCurrentUser` for `import { getCurrentUser } from "@/services/api"` (useAuth.ts)

import type {
  CurrentUser,
  Doctor,
  DoctorListItem,
  Patient,
  Appointment,
  AppointmentStatus,
  SlotInfo,
  DayAvailability,
  AvailabilityInput,
  BookingInput,
  NewPatientRegistrationInput,
  NewDoctorInput,
  NewDoctorRegistrationInput,
  DoctorApplicationInput,
} from "@/types";

const BASE_URL = "";

interface LoginResponse {
  accessToken: string;
  tokenType: string;
  user: {
    id: string;
    email: string;
    role: string;
  };
  csrfToken: string;
}

interface RegisterResponse {
  accessToken: string;
  tokenType: string;
  user: {
    id: string;
    email: string;
    role: string;
  };
  csrfToken: string;
}

interface LogoutResponse {
  message: string;
}

interface CurrentUserResponse {
  user: CurrentUser;
}

interface DoctorResponse {
  doctor: Doctor;
}

interface AvailabilityResponse {
  availability: AvailabilityInput[];
  slotMinutes: number;
}

interface AppointmentsResponse {
  appointments: Appointment[];
}

interface PatientResponse {
  patient: Patient;
}

interface SlotsResponse {
  slots: SlotInfo[];
}

interface AdminStatsResponse {
  totalUsers: number;
  activeDoctors: number;
  totalPatients: number;
  activeSessions: number;
}

interface AdminDoctorCreateResponse {
  result: Doctor;
  status: string;
}

interface DoctorListItemBackend {
  id: string;
  name: string;
  email: string;
  phone: string;
  specialization: string;
  experienceYears: number;
  location: string;
  languages: string[];
  bio: string;
  rating: number;
  reviewCount: number;
  active: boolean;
  slotMinutes: number;
  availability: Array<{ day: number; start: string; end: string }>;
  unavailableDates: string[];
  tone: "blue" | "teal" | "violet" | "amber" | "rose";
}

interface DoctorListResponse {
  doctors: DoctorListItemBackend[];
}

/** ISO weekday (Mon=1..Sun=7) -> JS Date.getDay() (Sun=0..Sat=6) */
function isoWeekDayToJs(isoDay: number): number {
  return isoDay === 7 ? 0 : isoDay;
}

function computeNextAvailable(
  availability: DoctorListItemBackend["availability"],
  unavailableDates: DoctorListItemBackend["unavailableDates"],
  slotMinutes: number,
): import("@/types").NextSlot | null {
  const today = new Date();
  const weekLimit = new Date(today);
  weekLimit.setDate(weekLimit.getDate() + 7);

  for (let offset = 0; offset < 7; offset++) {
    const candidate = new Date(today);
    candidate.setDate(candidate.getDate() + offset);

    const candDateStr = [
      candidate.getFullYear(),
      String(candidate.getMonth() + 1).padStart(2, "0"),
      String(candidate.getDate()).padStart(2, "0"),
    ].join("-");

    if (unavailableDates.includes(candDateStr)) continue;

    const jsDay = candidate.getDay();

    for (const slot of availability) {
      if (isoWeekDayToJs(slot.day) !== jsDay) continue;

      const [sh, sm] = slot.start.split(":").map(Number);
      const [eh, em] = slot.end.split(":").map(Number);

      const startMin = sh * 60 + sm;
      const endMin = eh * 60 + em;

      for (let m = startMin; m + slotMinutes <= endMin; m += slotMinutes) {
        const slotDate = new Date(candidate);
        slotDate.setHours(Math.floor(m / 60), m % 60, 0, 0);

        if (slotDate <= today) continue;
        if (slotDate > weekLimit) break;

        const hh = String(Math.floor(m / 60)).padStart(2, "0");
        const mm = String(m % 60).padStart(2, "0");

        return { date: candDateStr, time: `${hh}:${mm}` };
      }
    }
  }

  return null;
}

function transformDoctorList(
  doctors: DoctorListResponse["doctors"],
): import("@/types").DoctorListItem[] {
  return doctors.map((d) => ({
    doctor: {
      id: d.id,
      name: d.name,
      email: d.email,
      phone: d.phone ?? "",
      specialization: d.specialization as import("@/types").Specialization,
      experienceYears: d.experienceYears ?? 0,
      location: d.location ?? "",
      languages: Array.isArray(d.languages) ? d.languages : [],
      bio: d.bio ?? "",
      rating: typeof d.rating === "number" ? d.rating : 0,
      reviewCount: typeof d.reviewCount === "number" ? d.reviewCount : 0,
      active: d.active ?? false,
      slotMinutes: d.slotMinutes ?? 30,
      availability: Array.isArray(d.availability) ? d.availability : [],
      unavailableDates: Array.isArray(d.unavailableDates)
        ? d.unavailableDates
        : [],
      tone: d.tone ?? ("blue" as import("@/types").AvatarTone),
    },
    nextAvailable: computeNextAvailable(
      d.availability ?? [],
      d.unavailableDates ?? [],
      d.slotMinutes ?? 30,
    ),
  }));
}

interface AdminDoctorUpdateResponse {
  id: string;
  updatedFields: string[];
}

interface AdminDoctorToggleResponse {
  id: string;
  isActive: boolean;
}

interface AdminPatientsResponse {
  patients: Patient[];
}

interface AdminAppointmentsResponse {
  appointments: Appointment[];
}

interface AppointmentDetailResponse {
  appointment: Appointment;
}

interface CancelAppointmentResponse {
  status: AppointmentStatus;
}

interface SaveDoctorResponse {
  message: string;
  status: string;
}

interface UpdateProfileResponse {
  fullName: string;
  phone: string;
  dateOfBirth: string;
}

interface DoctorApplicationResponse {
  application_reference: string;
  status: string;
  message: string;
  notificationQueued: boolean;
}

interface PatientProfileResponse {
  id: string;
  email: string;
  role: string;
}

interface PatientAppointmentsResponse {
  appointments: Appointment[];
}

// Admin doctor-application types.
// These properties match the backend's snake_case response fields.

export interface DoctorApplicationDocument {
  id: string;
  document_type: string;
  mime_type: string;
  size_bytes: number;
}

export interface DoctorApplication {
  id: string;
  full_name: string;
  email: string;
  phone: string;
  specialization: string;
  medical_degree: string;
  medical_registration_number: string;
  state_medical_council: string;
  experience_years: number;
  current_clinic: string;
  clinic_address: string;
  languages_spoken: string[];
  bio: string;
  status: string;
  credentials_verified: boolean;
  created_at: string | null;
  admin_notes: string;
  admin_rejection_reason: string;
  admin_reviewed_at: string | null;
  documents: DoctorApplicationDocument[];
}

export interface DoctorApplicationListResponse {
  applications: DoctorApplication[];
  total: number;
  limit: number;
  offset: number;
}

function getCsrfToken(): string {
  if (typeof document === "undefined") return "";

  const match = document.cookie.match(/csrf_token=([^;]+)/);
  return match ? match[1] : "";
}

/** HTTP error carrying the status code, so callers can tell 401 apart from 5xx. */
export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function fetchApi<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const url = `${BASE_URL}${path}`;

  const isMutation =
    options.method &&
    ["POST", "PUT", "PATCH", "DELETE"].includes(options.method);

  // Don't set Content-Type for FormData - it sets its own boundary.
  const isFormData =
    typeof FormData !== "undefined" && options.body instanceof FormData;

  const headers: HeadersInit = isFormData
    ? { ...options.headers }
    : { "Content-Type": "application/json", ...options.headers };

  if (isMutation) {
    const csrfToken = getCsrfToken();

    if (csrfToken) {
      (headers as Record<string, string>)["X-CSRF-Token"] = csrfToken;
    }
  }

  // Send Origin explicitly for middleware/controller layers that inspect it.
  if (typeof window !== "undefined") {
    (headers as Record<string, string>).Origin = window.location.origin;
  }

  const response = await fetch(url, {
    ...options,
    headers,
    credentials: "include",
  });

  if (!response.ok) {
    let errorMessage = `HTTP ${response.status}`;

    try {
      const errorData = await response.json();
      errorMessage =
        errorData.detail || errorData.message || errorMessage;
    } catch {
      // Keep the default HTTP error.
    }

    throw new ApiError(errorMessage, response.status);
  }

  return response.json();
}

/**
 * Fetches a private admin document.
 * Uses the authenticated session and returns a Blob rather than exposing
 * a public storage URL.
 */
async function fetchAdminDocument(
  applicationId: string,
  documentId: string,
): Promise<Blob> {
  const path =
    `/api/v1/admin/doctor-applications/${encodeURIComponent(applicationId)}` +
    `/documents/${encodeURIComponent(documentId)}`;

  const headers: HeadersInit = {};

  if (typeof window !== "undefined") {
    (headers as Record<string, string>).Origin = window.location.origin;
  }

  const response = await fetch(`${BASE_URL}${path}`, {
    method: "GET",
    headers,
    credentials: "include",
  });

  if (!response.ok) {
    let errorMessage = `HTTP ${response.status}`;

    try {
      const errorData = await response.json();
      errorMessage =
        errorData.detail || errorData.message || errorMessage;
    } catch {
      // Keep the default HTTP error.
    }

    throw new ApiError(errorMessage, response.status);
  }

  return response.blob();
}

async function fetchUnwrapped<T, U>(
  path: string,
  unwrapKey: keyof T,
  options: RequestInit = {},
): Promise<U> {
  const response = await fetchApi<T>(path, options);
  return response[unwrapKey] as U;
}

const apiModule = {
  // Authentication
  login: async (
    email: string,
    password: string,
  ): Promise<LoginResponse> => {
    return fetchApi<LoginResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  registerPatient: async (
    input: NewPatientRegistrationInput,
  ): Promise<RegisterResponse> => {
    return fetchApi<RegisterResponse>("/api/v1/auth/register/patient", {
      method: "POST",
      body: JSON.stringify({
        email: input.email,
        password: input.password,
        full_name: input.name,
        phone: input.phone,
        date_of_birth: input.dateOfBirth,
        age: input.age,
        gender: input.gender,
      }),
    });
  },

  logout: async (): Promise<LogoutResponse> => {
    return fetchApi<LogoutResponse>("/api/v1/auth/logout", {
      method: "POST",
    });
  },

  getCurrentUser: async (): Promise<CurrentUser> => {
    const response = await fetchApi<CurrentUserResponse>("/api/v1/auth/me");
    return response.user;
  },

  // Doctor listing (public)
  getDoctors: async (
    searchQuery = "",
    specialization = "",
  ): Promise<Doctor[]> => {
    const params = new URLSearchParams();

    if (searchQuery) params.append("search_query", searchQuery);
    if (specialization) params.append("specialization", specialization);

    const response = await fetchApi<DoctorListResponse>(
      `/api/v1/doctors?${params.toString()}`,
    );

    return transformDoctorList(response.doctors).map(({ doctor }) => doctor);
  },

  // Doctor directory (patient-facing)
  getDoctorDirectory: async (
    searchQuery = "",
    specialization = "",
  ): Promise<DoctorListItem[]> => {
    const params = new URLSearchParams();

    if (searchQuery) params.append("search_query", searchQuery);
    if (specialization) params.append("specialization", specialization);

    const response = await fetchApi<DoctorListResponse>(
      `/api/v1/doctors?${params.toString()}`,
    );

    return transformDoctorList(response.doctors);
  },

  getDoctor: async (id: string): Promise<Doctor> => {
    return fetchUnwrapped<DoctorResponse, Doctor>(
      `/api/v1/doctors/${encodeURIComponent(id)}`,
      "doctor",
    );
  },

  // Doctor availability
  getMyAvailability: async (): Promise<AvailabilityResponse> => {
    return fetchApi<AvailabilityResponse>(
      "/api/v1/doctors/me/availability",
    );
  },

  updateMyAvailability: async (
    availability: AvailabilityInput[],
    slotMinutes: number,
  ): Promise<AvailabilityResponse> => {
    return fetchApi<AvailabilityResponse>(
      "/api/v1/doctors/me/availability",
      {
        method: "PUT",
        body: JSON.stringify({
          availability,
          slot_minutes: slotMinutes,
        }),
      },
    );
  },

  // My appointments and profile (doctor)
  getMyAppointments: async (): Promise<Appointment[]> => {
    return fetchUnwrapped<AppointmentsResponse, Appointment[]>(
      "/api/v1/doctors/me/appointments",
      "appointments",
    );
  },

  getMyProfile: async (): Promise<PatientProfileResponse> => {
    return fetchApi<PatientProfileResponse>("/api/v1/patients/me");
  },

  updateMyProfile: async (
    fullName: string,
    phone: string | null,
    dateOfBirth: string | null,
  ): Promise<UpdateProfileResponse> => {
    return fetchApi<UpdateProfileResponse>("/api/v1/patients/me", {
      method: "PATCH",
      body: JSON.stringify({
        full_name: fullName,
        phone,
        date_of_birth: dateOfBirth,
      }),
    });
  },

  // Patient saved doctors
  saveDoctor: async (doctorId: string): Promise<SaveDoctorResponse> => {
    return fetchApi<SaveDoctorResponse>(
      `/api/v1/patients/me/saved-doctors/${encodeURIComponent(doctorId)}`,
      { method: "POST" },
    );
  },

  unsaveDoctor: async (doctorId: string): Promise<SaveDoctorResponse> => {
    return fetchApi<SaveDoctorResponse>(
      `/api/v1/patients/me/saved-doctors/${encodeURIComponent(doctorId)}`,
      { method: "DELETE" },
    );
  },

  // Patient appointments
  getPatientAppointments: async (): Promise<Appointment[]> => {
    return fetchUnwrapped<PatientAppointmentsResponse, Appointment[]>(
      "/api/v1/patients/me/appointments",
      "appointments",
    );
  },

  // Appointments
  bookAppointment: async (input: BookingInput): Promise<Appointment> => {
    return fetchUnwrapped<AppointmentDetailResponse, Appointment>(
      "/api/v1/appointments",
      "appointment",
      {
        method: "POST",
        body: JSON.stringify({
          doctor_id: input.doctorId,
          date: input.date,
          time: input.time,
          reason: input.reason,
          slot_minutes: 30,
        }),
      },
    );
  },

  cancelAppointment: async (
    id: string,
    _by: "patient" | "doctor" | "admin",
    note?: string,
  ): Promise<CancelAppointmentResponse> => {
    return fetchApi<CancelAppointmentResponse>(
      `/api/v1/appointments/${encodeURIComponent(id)}/cancel`,
      {
        method: "PATCH",
        body: JSON.stringify({ note }),
      },
    );
  },

  rescheduleAppointment: async (
    id: string,
    date: string,
    time: string,
  ): Promise<CancelAppointmentResponse> => {
    return fetchApi<CancelAppointmentResponse>(
      `/api/v1/appointments/${encodeURIComponent(id)}/reschedule`,
      {
        method: "PATCH",
        body: JSON.stringify({ date, time }),
      },
    );
  },

  completeAppointment: async (id: string): Promise<CancelAppointmentResponse> => {
    return fetchApi<CancelAppointmentResponse>(
      `/api/v1/doctors/${encodeURIComponent(id)}/complete`,
      { method: "PATCH" },
    );
  },

  // Slots
  getAvailableSlots: async (
    doctorId: string,
    targetDate: string,
  ): Promise<SlotInfo[]> => {
    return fetchUnwrapped<SlotsResponse, SlotInfo[]>(
      `/api/v1/appointments/doctors/${encodeURIComponent(doctorId)}/slots?target_date=${encodeURIComponent(targetDate)}`,
      "slots",
    );
  },

  // Admin dashboard
  getAdminStats: async (): Promise<AdminStatsResponse> => {
    return fetchApi<AdminStatsResponse>("/api/v1/admin/stats");
  },

  // Admin doctors
  adminListDoctors: async (
    searchQuery = "",
    specialization = "",
  ): Promise<Doctor[]> => {
    const params = new URLSearchParams();

    if (searchQuery) params.append("search_query", searchQuery);
    if (specialization) params.append("specialization", specialization);

    const response = await fetchApi<DoctorListResponse>(
      `/api/v1/admin/doctors?${params.toString()}`,
    );

    return transformDoctorList(response.doctors).map(({ doctor }) => doctor);
  },

  adminCreateDoctor: async (input: NewDoctorInput): Promise<Doctor> => {
    const response = await fetchApi<AdminDoctorCreateResponse>(
      "/api/v1/admin/doctors",
      {
        method: "POST",
        body: JSON.stringify({
          email: input.email,
          password: input.password,
          full_name: input.name,
          phone: input.phone,
          specialization: input.specialization,
          experience_years: input.experienceYears,
          location: input.location,
          tone: "blue",
          slot_minutes: 30,
        }),
      },
    );

    return response.result;
  },

  adminUpdateDoctor: async (
    id: string,
    updates: Partial<NewDoctorInput>,
  ): Promise<AdminDoctorUpdateResponse> => {
    return fetchApi<AdminDoctorUpdateResponse>(
      `/api/v1/admin/doctors/${encodeURIComponent(id)}`,
      {
        method: "PATCH",
        body: JSON.stringify(updates),
      },
    );
  },

  adminToggleDoctor: async (
    id: string,
    activate: boolean,
  ): Promise<AdminDoctorToggleResponse> => {
    return fetchApi<AdminDoctorToggleResponse>(
      `/api/v1/admin/doctors/${encodeURIComponent(id)}/toggle`,
      {
        method: "PATCH",
        body: JSON.stringify({ activate }),
      },
    );
  },

  adminListPatients: async (): Promise<Patient[]> => {
    return fetchUnwrapped<AdminPatientsResponse, Patient[]>(
      "/api/v1/admin/patients",
      "patients",
    );
  },

  adminListAppointments: async (filter?: {
    status?: string;
    doctorId?: string;
    patientId?: string;
    startDate?: string;
    endDate?: string;
  }): Promise<Appointment[]> => {
    const params = new URLSearchParams();

    if (filter?.status) params.append("status", filter.status);
    if (filter?.doctorId) params.append("doctor_id", filter.doctorId);
    if (filter?.patientId) params.append("patient_id", filter.patientId);
    if (filter?.startDate) params.append("start_date", filter.startDate);
    if (filter?.endDate) params.append("end_date", filter.endDate);

    return fetchUnwrapped<AdminAppointmentsResponse, Appointment[]>(
      `/api/v1/admin/appointments?${params.toString()}`,
      "appointments",
    );
  },

  // Admin doctor applications
  adminListDoctorApplications: async (filter?: {
    status?: string;
    specialization?: string;
    limit?: number;
    offset?: number;
  }): Promise<DoctorApplicationListResponse> => {
    const params = new URLSearchParams();

    if (filter?.status && filter.status !== "all") {
      params.append("status", filter.status);
    }

    if (filter?.specialization) {
      params.append("specialization", filter.specialization);
    }

    params.append("limit", String(filter?.limit ?? 50));
    params.append("offset", String(filter?.offset ?? 0));

    return fetchApi<DoctorApplicationListResponse>(
      `/api/v1/admin/doctor-applications?${params.toString()}`,
    );
  },

  adminGetDoctorApplication: async (
    applicationId: string,
  ): Promise<DoctorApplication> => {
    return fetchApi<DoctorApplication>(
      `/api/v1/admin/doctor-applications/${encodeURIComponent(applicationId)}`,
    );
  },

  adminGetDoctorApplicationDocument: async (
    applicationId: string,
    documentId: string,
  ): Promise<Blob> => {
    return fetchAdminDocument(applicationId, documentId);
  },

  // Review actions return service-defined dictionaries.
  // Their exact response fields should be typed after inspecting auth_service.py.
  adminMarkUnderReview: async (
    applicationId: string,
  ): Promise<Record<string, unknown>> => {
    return fetchApi<Record<string, unknown>>(
      `/api/v1/admin/doctor-applications/${encodeURIComponent(applicationId)}/review`,
      { method: "PATCH" },
    );
  },

  adminRequestInformation: async (
    applicationId: string,
    message: string,
  ): Promise<Record<string, unknown>> => {
    return fetchApi<Record<string, unknown>>(
      `/api/v1/admin/doctor-applications/${encodeURIComponent(applicationId)}/request-information`,
      {
        method: "POST",
        body: JSON.stringify({ message }),
      },
    );
  },

  adminVerifyCredentials: async (
    applicationId: string,
    verified: boolean,
  ): Promise<Record<string, unknown>> => {
    return fetchApi<Record<string, unknown>>(
      `/api/v1/admin/doctor-applications/${encodeURIComponent(applicationId)}/credentials-verification`,
      {
        method: "POST",
        body: JSON.stringify({ verified }),
      },
    );
  },

  adminApproveDoctorApplication: async (
    applicationId: string,
  ): Promise<Record<string, unknown>> => {
    return fetchApi<Record<string, unknown>>(
      `/api/v1/admin/doctor-applications/${encodeURIComponent(applicationId)}/approve`,
      { method: "POST" },
    );
  },

  adminRejectDoctorApplication: async (
    applicationId: string,
    reason: string,
  ): Promise<Record<string, unknown>> => {
    return fetchApi<Record<string, unknown>>(
      `/api/v1/admin/doctor-applications/${encodeURIComponent(applicationId)}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
      },
    );
  },

  // Directory and slots (patient-facing)
  getDaySlots: async (
    doctorId: string,
    date: string,
  ): Promise<SlotInfo[]> => {
    return fetchUnwrapped<SlotsResponse, SlotInfo[]>(
      `/api/v1/appointments/doctors/${encodeURIComponent(doctorId)}/slots?target_date=${encodeURIComponent(date)}`,
      "slots",
    );
  },

  getAppointments: async (filter?: {
    doctorId?: string;
    patientId?: string;
  }): Promise<Appointment[]> => {
    const params = new URLSearchParams();

    if (filter?.doctorId) params.append("doctorId", filter.doctorId);
    if (filter?.patientId) params.append("patientId", filter.patientId);

    return fetchUnwrapped<AppointmentsResponse, Appointment[]>(
      `/api/v1/appointments?${params.toString()}`,
      "appointments",
    );
  },

  getPatients: async (): Promise<Patient[]> => {
    return fetchUnwrapped<AdminPatientsResponse, Patient[]>(
      "/api/v1/admin/patients",
      "patients",
    );
  },

  getPatient: async (id: string): Promise<Patient> => {
    return fetchUnwrapped<PatientResponse, Patient>(
      `/api/v1/admin/patients/${encodeURIComponent(id)}`,
      "patient",
    );
  },

  toggleSavedDoctor: async (
    patientId: string,
    doctorId: string,
  ): Promise<{ saved: boolean }> => {
    return fetchApi<{ saved: boolean }>(
      `/api/v1/patients/${encodeURIComponent(patientId)}/saved-doctors/${encodeURIComponent(doctorId)}`,
      { method: "POST" },
    );
  },

  registerDoctor: async (
    input: NewDoctorRegistrationInput,
  ): Promise<RegisterResponse> => {
    return fetchApi<RegisterResponse>("/api/v1/auth/register/doctor", {
      method: "POST",
      body: JSON.stringify({
        invite_code: input.inviteCode,
        email: input.email,
        password: input.password,
        full_name: input.name,
        phone: input.phone,
        specialization: input.specialization,
        experience_years: input.experienceYears ?? 0,
        location: input.location ?? "",
      }),
    });
  },

  submitDoctorApplication: async (
    input: DoctorApplicationInput,
    files: {
      resume: File;
      qualification: File;
      registrationEvidence: File;
    },
  ): Promise<DoctorApplicationResponse> => {
    const formData = new FormData();

    formData.append("email", input.email);
    formData.append("full_name", input.fullName);
    formData.append("phone", input.phone);
    formData.append("specialization", input.specialization);
    formData.append("medical_degree", input.medicalDegree);
    formData.append(
      "medical_registration_number",
      input.medicalRegistrationNumber,
    );
    formData.append("state_medical_council", input.stateMedicalCouncil);
    formData.append("experience_years", String(input.experienceYears));
    formData.append("current_clinic", input.currentClinic);
    formData.append("clinic_address", input.clinicAddress);
    formData.append(
      "languages_spoken",
      JSON.stringify(input.languagesSpoken),
    );
    formData.append("bio", input.bio);
    formData.append("resume", files.resume);
    formData.append("qualification", files.qualification);
    formData.append(
      "registration_evidence",
      files.registrationEvidence,
    );

    return fetchApi<DoctorApplicationResponse>(
      "/api/v1/doctor-applications",
      {
        method: "POST",
        body: formData,
      },
    );
  },

  requestPasswordReset: async (
    email: string,
  ): Promise<{ message: string }> => {
    return fetchApi<{ message: string }>("/api/v1/auth/password/reset", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
  },

  saveDoctorAvailability: async (
    doctorId: string,
    input: {
      availability: DayAvailability[];
      slotMinutes: number;
      unavailableDates: string[];
    },
  ): Promise<AvailabilityResponse> => {
    return fetchApi<AvailabilityResponse>(
      `/api/v1/doctors/${encodeURIComponent(doctorId)}/availability`,
      {
        method: "PUT",
        body: JSON.stringify(input),
      },
    );
  },

  addDoctor: async (input: NewDoctorInput): Promise<Doctor> => {
    return apiModule.adminCreateDoctor(input);
  },

  toggleDoctorActive: async (
    id: string,
    activate = true,
  ): Promise<AdminDoctorToggleResponse> => {
    return apiModule.adminToggleDoctor(id, activate);
  },
} as const;

// Default export: `import api from "@/services/api"`
export default apiModule;

// Named export: `import { api } from "@/services/api"` (RoleSwitcher.tsx)
export const api = apiModule;

// Named export: `import { getCurrentUser } from "@/services/api"` (useAuth.ts)
export const getCurrentUser = apiModule.getCurrentUser;