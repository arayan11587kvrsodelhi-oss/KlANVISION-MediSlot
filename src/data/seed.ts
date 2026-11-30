import type {
  AdminProfile,
  Appointment,
  AppointmentStatus,
  AvatarTone,
  DayAvailability,
  DemoState,
  Doctor,
  Patient,
  Role,
  Specialization,
  StatusEvent,
} from "@/types";
import { addDays, minutesToTime, parseISODate, timeToMinutes, todayISO } from "@/lib/date";

/** Bump this when the seed shape changes; stale localStorage data is then reseeded. */
export const STORAGE_VERSION = 1;

export const INVITE_CODE = "MEDISLOT-INVITE-2026";
export const EMAIL_DOMAIN = "medislot-demo.example";
export const TONES: AvatarTone[] = ["blue", "teal", "violet", "amber", "rose"];

export function emailFor(name: string): string {
  const local = name
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/^dr\.?\s+/, "")
    .replace(/[^a-z]+/g, ".")
    .replace(/^\.+|\.+$/g, "");
  return `${local}@${EMAIL_DOMAIN}`;
}

export const DEMO_ACCOUNTS: { role: Role; label: string; name: string; email: string }[] = [
  { role: "patient", label: "Patient", name: "Amara Okafor", email: emailFor("Amara Okafor") },
  { role: "doctor", label: "Doctor", name: "Dr. Elena Marsh", email: emailFor("Elena Marsh") },
  { role: "admin", label: "Administrator", name: "Jordan Lee", email: emailFor("Jordan Lee") },
];

/** Default persona used by the role switcher. Demonstration only. */
export const DEMO_PERSONAS: Record<Role, string> = { patient: "p1", doctor: "d1", admin: "a1" };

export function schedule(days: number[], start: string, end: string): DayAvailability[] {
  return [0, 1, 2, 3, 4, 5, 6].map((day) => ({ day, enabled: days.includes(day), start, end }));
}

export const defaultAvailability = () => schedule([1, 2, 3, 4, 5], "09:00", "17:00");

interface DoctorSeed {
  id: string;
  name: string;
  specialization: Specialization;
  years: number;
  location: string;
  languages: string[];
  bio: string;
  rating: number;
  reviews: number;
  slot: number;
  tone: AvatarTone;
  phone: string;
  availability: DayAvailability[];
  unavailableOffsets?: number[];
}

const DOCTOR_SEEDS: DoctorSeed[] = [
  { id: "d1", name: "Elena Marsh", specialization: "Cardiology", years: 14, location: "Riverside Health Centre, Suite 4B", languages: ["English", "Spanish"], bio: "Cardiology consultations focused on preventive heart health and long-term blood pressure management.", rating: 4.9, reviews: 128, slot: 30, tone: "blue", phone: "+1 555 010 2101", availability: schedule([1, 2, 3, 4, 5], "09:00", "17:00"), unavailableOffsets: [4] },
  { id: "d2", name: "Samuel Reyes", specialization: "Dermatology", years: 9, location: "Northgate Clinic, Floor 2", languages: ["English", "Spanish"], bio: "Medical and cosmetic dermatology, including skin screening and everyday skin concerns.", rating: 4.8, reviews: 96, slot: 30, tone: "teal", phone: "+1 555 010 2102", availability: schedule([2, 3, 4, 5, 6], "10:00", "18:00") },
  { id: "d3", name: "Priya Nair", specialization: "Pediatrics", years: 11, location: "Lakeside Family Practice", languages: ["English", "Hindi"], bio: "Child wellness visits, growth reviews and developmental check-ups for children and teenagers.", rating: 4.9, reviews: 142, slot: 30, tone: "rose", phone: "+1 555 010 2103", availability: schedule([1, 2, 3, 4, 5], "08:30", "16:30") },
  { id: "d4", name: "Thomas Lindqvist", specialization: "Orthopedics", years: 17, location: "Harbor Orthopedic Unit, Level 1", languages: ["English", "Swedish"], bio: "Joint and sports injury assessment with a conservative-first approach to recovery.", rating: 4.7, reviews: 88, slot: 45, tone: "violet", phone: "+1 555 010 2104", availability: schedule([1, 2, 3, 4], "08:00", "14:00") },
  { id: "d5", name: "Hannah Kim", specialization: "General Practice", years: 6, location: "Parkview Medical Practice", languages: ["English", "Korean"], bio: "Adult family medicine with an emphasis on continuity of care and clear follow-up plans.", rating: 4.8, reviews: 210, slot: 20, tone: "teal", phone: "+1 555 010 2105", availability: schedule([1, 2, 3, 4, 5], "09:00", "17:00") },
  { id: "d6", name: "Miguel Alvarez", specialization: "Neurology", years: 13, location: "Central Neuro Clinic", languages: ["English", "Spanish"], bio: "Neurology consultations covering headaches, sleep-related concerns and neurological follow-up.", rating: 4.6, reviews: 64, slot: 45, tone: "blue", phone: "+1 555 010 2106", availability: schedule([1, 2, 3, 4], "10:00", "16:00"), unavailableOffsets: [2, 3] },
  { id: "d7", name: "Grace Adeyemi", specialization: "Gynecology", years: 10, location: "Women's Wellness Centre", languages: ["English", "Yoruba"], bio: "Women's health consultations, preventive screenings and reproductive health guidance.", rating: 4.9, reviews: 117, slot: 30, tone: "rose", phone: "+1 555 010 2107", availability: schedule([1, 2, 4, 5], "09:00", "16:00") },
  { id: "d8", name: "Daniel Brooks", specialization: "Ophthalmology", years: 8, location: "Eastbridge Eye Care", languages: ["English"], bio: "General eye examinations, vision assessment and referrals for eye health concerns.", rating: 4.5, reviews: 51, slot: 30, tone: "amber", phone: "+1 555 010 2108", availability: schedule([2, 3, 5, 6], "09:00", "15:00") },
  { id: "d9", name: "Yuki Tanaka", specialization: "Dermatology", years: 5, location: "Northgate Clinic, Floor 3", languages: ["English", "Japanese"], bio: "Dermatology consultations for eczema, routine skin checks and gentle long-term skin care.", rating: 4.7, reviews: 39, slot: 30, tone: "violet", phone: "+1 555 010 2109", availability: schedule([1, 3, 5], "12:00", "19:00") },
  { id: "d10", name: "Olivia Bennett", specialization: "Psychiatry", years: 15, location: "Willow Mind Clinic", languages: ["English", "French"], bio: "Adult psychiatric assessment and supportive care planning in a calm, confidential setting.", rating: 4.8, reviews: 73, slot: 50, tone: "teal", phone: "+1 555 010 2110", availability: schedule([1, 2, 3, 4], "10:00", "16:00"), unavailableOffsets: [6] },
  { id: "d11", name: "Ravi Shah", specialization: "ENT", years: 12, location: "Cedar Ridge ENT Clinic", languages: ["English", "Gujarati"], bio: "Ear, nose and throat assessments, hearing checks and care for sinus concerns.", rating: 4.6, reviews: 58, slot: 20, tone: "blue", phone: "+1 555 010 2111", availability: schedule([1, 2, 3, 4, 5], "08:00", "14:00") },
  { id: "d12", name: "Sofia Rossi", specialization: "Endocrinology", years: 7, location: "Riverside Health Centre, Suite 1A", languages: ["English", "Italian"], bio: "Thyroid and metabolic health consultations with practical, step-by-step monitoring plans.", rating: 4.7, reviews: 44, slot: 30, tone: "amber", phone: "+1 555 010 2112", availability: schedule([2, 3, 4, 5], "09:00", "17:00") },
];

function buildDoctors(today: string): Doctor[] {
  return DOCTOR_SEEDS.map((s) => ({
    id: s.id,
    name: s.name,
    email: emailFor(s.name),
    phone: s.phone,
    specialization: s.specialization,
    experienceYears: s.years,
    location: s.location,
    languages: s.languages,
    bio: s.bio,
    rating: s.rating,
    reviewCount: s.reviews,
    active: true,
    slotMinutes: s.slot,
    availability: s.availability,
    unavailableDates: (s.unavailableOffsets ?? []).map((o) => addDays(today, o)),
    tone: s.tone,
  }));
}

const PATIENT_SEEDS: [string, string, string, string, number, string[]][] = [
  ["p1", "Amara Okafor", "1990-04-12", "+1 555 010 0101", -210, ["d1", "d5"]],
  ["p2", "Lucas Moreau", "1984-09-03", "+1 555 010 0102", -180, ["d3"]],
  ["p3", "Chloe Nakamura", "1996-01-22", "+1 555 010 0103", -150, ["d7"]],
  ["p4", "Ethan Walker", "1978-06-30", "+1 555 010 0104", -120, []],
  ["p5", "Fatima Al-Sayed", "1989-11-14", "+1 555 010 0105", -95, ["d10"]],
  ["p6", "Noah Schmidt", "2001-03-08", "+1 555 010 0106", -60, []],
  ["p7", "Isabella Costa", "1972-12-19", "+1 555 010 0107", -40, ["d6"]],
  ["p8", "Owen Murphy", "1995-07-05", "+1 555 010 0108", -30, []],
  ["p9", "Mei Lin", "1988-02-27", "+1 555 010 0109", -20, ["d9"]],
  ["p10", "Hassan Yousef", "1967-05-16", "+1 555 010 0110", -10, []],
  ["p11", "Rosa Delgado", "1993-10-09", "+1 555 010 0111", -5, ["d2"]],
  ["p12", "Tom Fielding", "2004-08-21", "+1 555 010 0112", -2, []],
];

function buildPatients(today: string): Patient[] {
  return PATIENT_SEEDS.map(([id, name, dob, phone, reg, saved]) => ({
    id,
    name,
    email: emailFor(name),
    phone,
    dateOfBirth: dob,
    registeredOn: addDays(today, reg),
    savedDoctorIds: saved,
  }));
}

const REASONS = ["General consultation", "Follow-up visit", "Routine check-up", "Symptom review", "New patient consultation"];
const TIMES = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "13:00", "13:30", "14:00", "14:30", "15:00", "15:30", "16:00", "16:30"];
const OFFSETS = [-21, -14, -9, -6, -4, -2, -1, 0, 0, 0, 1, 2, 3, 5, 7, 8, 10, 13, 17, 21];

const isoAt = (date: string, time: string) => new Date(`${date}T${time}:00`).toISOString();

interface AppointmentInit {
  id: string;
  doctor: Doctor;
  patient: Patient;
  date: string;
  time: string;
  status: AppointmentStatus;
  reason: string;
  previous?: { date: string; time: string };
}

function makeAppointment(i: AppointmentInit): Appointment {
  const createdAt = isoAt(addDays(i.date, -4), "09:00");
  const history: StatusEvent[] = [{ status: "Scheduled", at: createdAt, note: "Booked online" }];
  if (i.status === "Rescheduled") history.push({ status: "Rescheduled", at: isoAt(addDays(i.date, -1), "18:00"), note: "Moved to a new time" });
  if (i.status === "Completed") history.push({ status: "Completed", at: isoAt(i.date, i.time), note: "Visit completed" });
  if (i.status === "Cancelled") history.push({ status: "Cancelled", at: isoAt(addDays(i.date, -1), "18:00"), note: "Cancelled by patient" });
  return {
    id: i.id,
    doctorId: i.doctor.id,
    patientId: i.patient.id,
    date: i.date,
    time: i.time,
    status: i.status,
    reason: i.reason,
    createdAt,
    history,
    previousSlot: i.previous,
  };
}

function buildAppointments(doctors: Doctor[], patients: Patient[], today: string): Appointment[] {
  const out: Appointment[] = [];
  const taken = new Set<string>();
  const key = (doctorId: string, date: string, time: string) => `${doctorId}|${date}|${time}`;
  const byId = (id: string) => doctors.find((d) => d.id === id)!;
  const amara = patients[0];

  const manual: { doc: string; off: number; time: string; status: AppointmentStatus; reason: string; prevOff?: number; prevTime?: string }[] = [
    { doc: "d1", off: -14, time: "10:00", status: "Completed", reason: "Routine heart check-up" },
    { doc: "d5", off: -30, time: "09:00", status: "Completed", reason: "Annual wellness review" },
    { doc: "d2", off: -7, time: "14:00", status: "Cancelled", reason: "Skin concern" },
    { doc: "d5", off: 3, time: "11:00", status: "Scheduled", reason: "Follow-up: blood pressure review" },
    { doc: "d1", off: 9, time: "15:30", status: "Rescheduled", reason: "Heart rhythm follow-up", prevOff: 6, prevTime: "10:30" },
  ];
  for (const m of manual) {
    const date = addDays(today, m.off);
    out.push(
      makeAppointment({
        id: `apt-demo-${out.length + 1}`,
        doctor: byId(m.doc),
        patient: amara,
        date,
        time: m.time,
        status: m.status,
        reason: m.reason,
        previous: m.prevOff !== undefined ? { date: addDays(today, m.prevOff), time: m.prevTime! } : undefined,
      }),
    );
    if (m.status !== "Cancelled") taken.add(key(m.doc, date, m.time));
  }

  const others = patients.slice(1);
  let seq = 1;
  doctors.forEach((doc, di) => {
    OFFSETS.forEach((off, oi) => {
      const date = addDays(today, off);
      const dayCfg = doc.availability.find((a) => a.day === parseISODate(date).getDay());
      if (!dayCfg?.enabled || doc.unavailableDates.includes(date)) return;
      const time = TIMES[(di * 3 + oi * 5) % TIMES.length];
      const t = timeToMinutes(time);
      if (t < timeToMinutes(dayCfg.start) || t + doc.slotMinutes > timeToMinutes(dayCfg.end)) return;
      if (taken.has(key(doc.id, date, time))) return;

      let status: AppointmentStatus = "Scheduled";
      if (off < 0) status = oi % 5 === 0 ? "Cancelled" : "Completed";
      else if (off > 0 && oi % 6 === 2) status = "Rescheduled";
      if (status !== "Cancelled") taken.add(key(doc.id, date, time));

      out.push(
        makeAppointment({
          id: `apt-${seq++}`,
          doctor: doc,
          patient: others[(di * 7 + oi * 3) % others.length],
          date,
          time,
          status,
          reason: REASONS[(di + oi) % REASONS.length],
          previous: status === "Rescheduled" ? { date: addDays(date, -2), time: minutesToTime(Math.max(t - 60, 540)) } : undefined,
        }),
      );
    });
  });
  return out;
}

export function createSeedState(): DemoState {
  const today = todayISO();
  const doctors = buildDoctors(today);
  const patients = buildPatients(today);
  const admins: AdminProfile[] = [{ id: "a1", name: "Jordan Lee", email: emailFor("Jordan Lee") }];
  return {
    version: STORAGE_VERSION,
    doctors,
    patients,
    admins,
    appointments: buildAppointments(doctors, patients, today),
    session: null,
  };
}
