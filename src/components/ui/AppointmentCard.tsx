import { useState, type ReactNode } from "react";
import { ChevronDown, Clock } from "lucide-react";
import type { Appointment, Doctor, Patient } from "@/types";
import { formatDateTime, formatTime, formatTimestamp, parseISODate, WEEKDAY_LONG } from "@/lib/date";
import { cn } from "@/utils/cn";
import { StatusBadge } from "./StatusBadge";

interface AppointmentCardProps {
  appointment: Appointment;
  doctor?: Doctor;
  patient?: Patient;
  perspective: "patient" | "doctor" | "admin";
  actions?: ReactNode;
}

export function AppointmentCard({ appointment: a, doctor, patient, perspective, actions }: AppointmentCardProps) {
  const [historyOpen, setHistoryOpen] = useState(false);
  const d = parseISODate(a.date);
  const title = perspective === "patient" ? doctor?.name ?? "Doctor" : patient?.name ?? "Patient";
  const subtitle =
    perspective === "patient"
      ? `${doctor?.specialization ?? ""} · ${doctor?.location ?? ""}`
      : perspective === "admin"
        ? `${doctor?.name ?? "Doctor"} · ${a.reason}`
        : a.reason;

  return (
    <article className="rounded-2xl border border-line bg-white p-4 shadow-sm sm:p-5">
      <div className="flex gap-4">
        <div
          aria-hidden="true"
          className="flex h-16 w-16 shrink-0 flex-col items-center justify-center rounded-xl bg-primary-soft text-primary"
        >
          <span className="text-xs font-medium">{d.toLocaleDateString("en-US", { month: "short" })}</span>
          <span className="text-xl font-bold leading-none">{d.getDate()}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-semibold text-ink">{title}</h3>
            <StatusBadge status={a.status} />
          </div>
          <p className="mt-0.5 truncate text-sm text-muted">{subtitle}</p>
          <p className="mt-1.5 flex items-center gap-1.5 text-sm font-medium text-ink">
            <Clock className="h-4 w-4 text-muted" aria-hidden="true" />
            <span>
              {WEEKDAY_LONG[d.getDay()]}, {formatTime(a.time)}
            </span>
          </p>
        </div>
      </div>

      {a.status === "Rescheduled" && a.previousSlot && (
        <p className="mt-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Rescheduled from {formatDateTime(a.previousSlot.date, a.previousSlot.time)}
        </p>
      )}

      {actions && <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-4">{actions}</div>}

      <button
        type="button"
        aria-expanded={historyOpen}
        onClick={() => setHistoryOpen((o) => !o)}
        className="mt-3 flex items-center gap-1 rounded-md text-sm font-medium text-primary hover:text-primary-hover"
      >
        {historyOpen ? "Hide status history" : "View status history"}
        <ChevronDown className={cn("h-4 w-4 transition-transform", historyOpen && "rotate-180")} aria-hidden="true" />
      </button>

      {historyOpen && (
        <ol className="mt-3 space-y-3 border-l-2 border-line pl-4">
          {[...a.history].reverse().map((event, i) => (
            <li key={`${event.at}-${i}`} className="relative">
              <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full bg-white ring-2 ring-slate-300" aria-hidden="true" />
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={event.status} />
                <span className="text-xs text-muted">{formatTimestamp(event.at)}</span>
              </div>
              <p className="mt-1 text-sm text-slate-600">{event.note}</p>
            </li>
          ))}
        </ol>
      )}
    </article>
  );
}
