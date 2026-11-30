import { useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CircleCheck } from "lucide-react";
import { api } from "@/services/api";
import { useAuth } from "@/hooks/useAuth";
import { useAsync } from "@/hooks/useAsync";
import { useToast } from "@/context/ToastContext";
import type { Appointment, DoctorListItem, SlotInfo } from "@/types";
import { formatDateLong, formatTime, todayISO } from "@/lib/date";
import { Button, buttonClasses } from "@/components/ui/Button";
import { DatePicker } from "@/components/ui/DatePicker";
import { Select } from "@/components/ui/Select";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { SlotGrid } from "@/components/booking/SlotGrid";

const REASONS = ["General consultation", "Follow-up visit", "Routine check-up", "Symptom review", "New patient consultation"];

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-white p-5 shadow-sm sm:p-6">
      <div className="mb-5 flex items-center gap-3">
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary-soft text-sm font-semibold text-primary">
          {n}
        </span>
        <h2 className="text-base font-semibold text-ink">{title}</h2>
      </div>
      {children}
    </section>
  );
}

function SummaryRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-3 text-sm">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right font-medium text-ink">{value}</dd>
    </div>
  );
}

export function BookAppointmentPage() {
  const [params] = useSearchParams();
  const { user } = useAuth();
  const toast = useToast();
  const directory = useAsync<DoctorListItem[]>(() => api.getDoctorDirectory(), []);

  const [doctorId, setDoctorId] = useState(params.get("doctor") ?? "");
  const [date, setDate] = useState(params.get("date") ?? todayISO());
  const [time, setTime] = useState(params.get("time") ?? "");
  const [reason, setReason] = useState(REASONS[0]);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [booked, setBooked] = useState<Appointment | null>(null);

  const slots = useAsync<SlotInfo[]>(
    () => (doctorId ? api.getDaySlots(doctorId, date) : Promise.resolve([])),
    [doctorId, date],
  );

  const doctor = directory.data?.find((i) => i.doctor.id === doctorId)?.doctor;
  const selectedSlot = slots.data?.find((s) => s.time === time);
  const ready = !!doctor && !!selectedSlot?.available;

  async function confirm() {
    setError("");
    if (!user) {
      setError("Sign in as a patient to book an appointment.");
      return;
    }
    if (!doctor) {
      setError("Choose a doctor to continue.");
      return;
    }
    if (!ready) {
      setError("Select an available time slot to continue.");
      return;
    }
    setSubmitting(true);
    try {
      const appointment = await api.bookAppointment({ doctorId: doctor.id, patientId: user.id, date, time, reason });
      setBooked(appointment);
      toast("Appointment booked.", "success");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Booking failed. Please try again.");
      setTime("");
      slots.reload();
    } finally {
      setSubmitting(false);
    }
  }

  if (booked) {
    const bookedDoctor = directory.data?.find((i) => i.doctor.id === booked.doctorId)?.doctor;
    return (
      <div className="mx-auto max-w-2xl">
        <div className="rounded-2xl border border-line bg-white p-6 shadow-sm sm:p-8">
          <div className="flex flex-col items-center text-center">
            <span className="flex h-14 w-14 items-center justify-center rounded-full bg-teal-soft text-teal">
              <CircleCheck className="h-8 w-8" aria-hidden="true" />
            </span>
            <h1 className="mt-5 text-2xl font-bold tracking-tight text-ink">Appointment confirmed</h1>
            <p className="mt-2 max-w-md text-muted">
              A sample appointment has been created in this browser. No real clinic has been notified. You can review or cancel this demo booking in My Appointments.
            </p>
          </div>
          <dl className="mt-8 divide-y divide-line rounded-xl border border-line px-4">
            <SummaryRow label="Reference" value={<span className="break-all">{booked.id}</span>} />
            <SummaryRow label="Doctor" value={bookedDoctor?.name ?? "Doctor"} />
            <SummaryRow label="Specialization" value={bookedDoctor?.specialization ?? "—"} />
            <SummaryRow label="Date" value={formatDateLong(booked.date)} />
            <SummaryRow label="Time" value={formatTime(booked.time)} />
            <SummaryRow label="Location" value={bookedDoctor?.location ?? "—"} />
            <SummaryRow label="Reason" value={booked.reason} />
            <SummaryRow label="Status" value={<StatusBadge status={booked.status} />} />
          </dl>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <Link to="/patient/appointments" className={buttonClasses("primary", "lg", true)}>
              View my appointments
            </Link>
            <Button
              variant="outline"
              size="lg"
              fullWidth
              onClick={() => {
                setBooked(null);
                setTime("");
              }}
            >
              Book another
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Book an appointment</h1>
        <p className="mt-1 text-muted">Choose a doctor, a date and an open time. Booked slots are unavailable to everyone.</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Step n={1} title="Choose a doctor">
            <Select
              label="Doctor"
              value={doctorId}
              disabled={directory.loading && !directory.data}
              onChange={(e) => {
                setDoctorId(e.target.value);
                setTime("");
              }}
            >
              <option value="">{directory.loading ? "Loading doctors…" : "Choose a doctor"}</option>
              {(directory.data ?? []).map(({ doctor: d }) => (
                <option key={d.id} value={d.id}>
                  {d.name} · {d.specialization}
                </option>
              ))}
            </Select>
            {doctor && (
              <p className="mt-3 text-sm text-muted">
                {doctor.specialization} · {doctor.location} · {doctor.slotMinutes}-minute visits
              </p>
            )}
          </Step>

          <Step n={2} title="Pick a date">
            <DatePicker
              label="Appointment date"
              value={date}
              onChange={(iso) => {
                setDate(iso);
                setTime("");
              }}
            />
          </Step>

          <Step n={3} title="Select a time">
            <SlotGrid
              slots={doctorId ? slots.data : undefined}
              loading={slots.loading}
              selected={time}
              onSelect={setTime}
              emptyTitle={doctorId ? undefined : "Choose a doctor first"}
              emptyDescription={doctorId ? undefined : "Available times appear here once you select a doctor."}
            />
          </Step>

          <Step n={4} title="Reason for visit">
            <Select label="Reason" value={reason} onChange={(e) => setReason(e.target.value)}>
              {REASONS.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </Select>
          </Step>
        </div>

        <aside className="lg:col-span-1">
          <div className="rounded-2xl border border-line bg-white p-6 shadow-sm lg:sticky lg:top-24">
            <h2 className="text-lg font-semibold text-ink">Booking summary</h2>
            <dl className="mt-3 divide-y divide-line">
              <SummaryRow label="Doctor" value={doctor?.name ?? "Not selected"} />
              <SummaryRow label="Date" value={formatDateLong(date)} />
              <SummaryRow label="Time" value={time ? formatTime(time) : "Not selected"} />
              <SummaryRow label="Duration" value={doctor ? `${doctor.slotMinutes} minutes` : "—"} />
              <SummaryRow label="Reason" value={reason} />
            </dl>

            {error && (
              <p role="alert" className="mt-5 rounded-xl bg-red-50 px-4 py-3 text-sm font-medium text-red-700">
                {error}
              </p>
            )}

            <Button className="mt-6" fullWidth size="lg" onClick={confirm} loading={submitting} disabled={!ready}>
              Confirm booking
            </Button>
            <p className="mt-3 text-center text-xs leading-relaxed text-muted">
              Cancel or reschedule up to 2 hours before your appointment.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
