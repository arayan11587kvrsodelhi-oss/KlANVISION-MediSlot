export type Role = "patient" | "doctor" | "admin";

export type AppointmentStatus = "Scheduled" | "Completed" | "Cancelled" | "Rescheduled";

export const SPECIALIZATIONS = [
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
] as const;

export type Specialization = (typeof SPECIALIZATIONS)[number];

export type AvatarTone = "blue" | "teal" | "violet" | "amber" | "rose";

/** day uses JavaScript convention: 0 = Sunday ... 6 = Saturday */
export interface DayAvailability {
  day: number;
  enabled?: boolean;
  start: string;
  end: string;
}

export interface Doctor {
  id: string;
  name: string;
  email: string;
  phone: string;
  specialization: Specialization;
  experienceYears: number;
  location: string;
  languages: string[];
  bio: string;
  rating: number;
  reviewCount: number;
  active: boolean;
  slotMinutes: number;
  availability: DayAvailability[];
  unavailableDates: string[];
  tone: AvatarTone;
}

export interface Patient {
  id: string;
  name: string;
  email: string;
  phone: string;
  dateOfBirth: string;
  registeredOn: string;
  savedDoctorIds: string[];
}

export interface AdminProfile {
  id: string;
  name: string;
  email: string;
}

export interface StatusEvent {
  status: AppointmentStatus;
  at: string;
  note: string;
}

export interface Appointment {
  id: string;
  doctorId: string;
  patientId: string;
  date: string;
  time: string;
  status: AppointmentStatus;
  reason: string;
  createdAt: string;
  history: StatusEvent[];
  previousSlot?: { date: string; time: string };
}

export interface Session {
  role: Role;
  userId: string;
}

export interface DemoState {
  version: number;
  doctors: Doctor[];
  patients: Patient[];
  admins: AdminProfile[];
  appointments: Appointment[];
  session: Session | null;
}

export interface SlotInfo {
  time: string;
  available: boolean;
  reason?: "booked" | "past";
}

export interface NextSlot {
  date: string;
  time: string;
}

export interface DoctorListItem {
  doctor: Doctor;
  nextAvailable: NextSlot | null;
}

export interface CurrentUser {
  id: string;
  name: string;
  email: string;
  role: Role;
}

export interface BookingInput {
  doctorId: string;
  patientId: string;
  date: string;
  time: string;
  reason: string;
}

export interface AvailabilityInput {
  availability: DayAvailability[];
  slotMinutes: number;
  unavailableDates: string[];
}

export interface NewDoctorInput {
  password: string;
  name: string;
  email: string;
  phone: string;
  specialization: Specialization;
  experienceYears: number;
  location: string;
}

export interface NewPatientInput {
  name: string;
  email: string;
  phone: string;
  dateOfBirth: string;
}

export interface NewPatientRegistrationInput extends NewPatientInput {
  password: string;
  age?: number;
  gender?: "Male" | "Female" | "Other";
  confirmPassword?: string;
}

export interface NewDoctorRegistrationInput {
  inviteCode: string;
  name: string;
  email: string;
  password: string;
  phone: string;
  specialization: Specialization;
  experienceYears: number;
  location: string;
}

export interface DoctorApplicationInput {
  email: string;
  fullName: string;
  phone: string;
  specialization: Specialization;
  medicalDegree: string;
  medicalRegistrationNumber: string;
  stateMedicalCouncil: string;
  experienceYears: number;
  currentClinic: string;
  clinicAddress: string;
  languagesSpoken: string[];
  bio: string;
}

export type ToastTone = "success" | "error" | "info";

export interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
}
