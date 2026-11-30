import type { Appointment } from "@/types";
import { startDateTime } from "./date";

export const CANCEL_WINDOW_HOURS = 2;

export const isActive = (a: Appointment) => a.status === "Scheduled" || a.status === "Rescheduled";

export const isFuture = (a: Appointment) => startDateTime(a.date, a.time).getTime() > Date.now();

export type PatientBucket = "upcoming" | "previous" | "cancelled";

export function patientBucketOf(a: Appointment): PatientBucket {
  if (a.status === "Cancelled") return "cancelled";
  if (a.status === "Completed") return "previous";
  return isFuture(a) ? "upcoming" : "previous";
}

export function canPatientCancel(a: Appointment): boolean {
  return isActive(a) && startDateTime(a.date, a.time).getTime() - Date.now() > CANCEL_WINDOW_HOURS * 3_600_000;
}

export const byStartAsc = (a: Appointment, b: Appointment) =>
  startDateTime(a.date, a.time).getTime() - startDateTime(b.date, b.time).getTime();

export const byStartDesc = (a: Appointment, b: Appointment) => byStartAsc(b, a);

export function initialsOf(name: string | null | undefined): string {
  if (!name) return "";
  return name
    .split(" ")
    .filter((p) => p && !p.endsWith("."))
    .slice(0, 2)
    .map((p) => p[0])
    .join("")
    .toUpperCase();
}