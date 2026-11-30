import { useState } from "react";
import { Link } from "react-router-dom";
import { CalendarClock, CalendarDays, CircleCheck, Clock, RotateCw, UserRound, XCircle } from "lucide-react";
import { api } from "@/services/api";
import { useAuth } from "@/hooks/useAuth";
import { useAsync } from "@/hooks/useAsync";
import { useToast } from "@/context/ToastContext";
import { byStartAsc, byStartDesc, isActive } from "@/lib/appointments";
import { addDays, ageFrom, formatDateTime, formatShortDate, formatTime, greeting, todayISO, WEEKDAY_SHORT } from "@/lib/date";
import type { Appointment, Doctor, Patient } from "@/types";
import { Avatar } from "@/components/ui/Avatar";
import { AppointmentCard } from "@/components/ui/AppointmentCard";
import { Button, buttonClasses } from "@/components/ui/Button";
import { DashboardStat } from "@/components/ui/DashboardStat";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Tabs, type TabItem } from "@/components/ui/Tabs";
import { CancelAppointmentDialog } from "@/components/booking/CancelAppointmentDialog";
import { RescheduleModal } from "@/components/booking/RescheduleModal";

type DoctorTab = "today" | "upcoming" | "previous";

interface DoctorData {
  doctor: Doctor | null;
  appointments: Appointment[];
  patients: Patient[];
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <dt className="text-muted">{label}</dt>
      <dd className="text-right font-medium text-ink">{value}</dd>
    </div>
  );
}

function PatientDetails({ appointment, patient, completedVisits }: { appointment: Appointment; patient: Patient; completedVisits: number }) {
  return (
    <div className="space-y-6">
      <div className="flex items-center gap-4">
        <Avatar name={patient.name} tone="blue" size="lg" />
        <div>
          <p className="text-lg font-semibold text-ink">{patient.name}</p>
          <p className="text-sm text-muted">
            {ageFrom(patient.dateOfBirth)} years old · Born {formatShortDate(patient.dateOfBirth)}
          </p>
        </div>
      </div>
      <dl className="space-y-3 text-sm">
        <Row label="Email" value={patient.email} />
        <Row label="Phone" value={patient.phone} />
        <Row label="Patient since" value={formatShortDate(patient.registeredOn)} />
        <Row label="Completed visits with you" value={String(completedVisits)} />
      </dl>
      <section className="rounded-xl bg-slate-50 p-4">
        <h3 className="text-sm font-semibold text-ink">Selected appointment</h3>
        <p className="mt-2 text-sm font-medium text-ink">{formatDateTime(appointment.date, appointment.time)}</p>
        <p className="mt-1 text-sm text-muted">Reason: {appointment.reason}</p>
        <div className="mt-3">
          <StatusBadge status={appointment.status} />
        </div>
      </section>
      <section>
        <h3 className="text-sm font-semibold text-ink">Status history</h3>
        <ol className="mt-3 space-y-3 border-l-2 border-line pl-4">
          {[...appointment.history].reverse().map((event, i) => (
            <li key={`${event.at}-${i}`} className="text-sm">
              <StatusBadge status={event.status} />
              <p className="mt-1 text-muted">{event.note}</p>
            </li>
          ))}
        </ol>
      </section>
      <p className="text-xs leading-relaxed text-muted">
        Patient details are shown only to manage this appointment. Sample data for demonstration.
      </p>
    </div>
  );
}

export function DoctorDashboardPage() {
  const { user } = useAuth();
  const doctorId = user?.id ?? "";
  const toast = useToast();
  const data = useAsync<DoctorData>(
    async () => {
      const [doctor, appointments, patients] = await Promise.all([
        api.getDoctor(doctorId),
        api.getAppointments({ doctorId }),
        api.getPatients(),
      ]);
      return { doctor, appointments, patients };
    },
    [doctorId],
  );

  const [tab, setTab] = useState<DoctorTab>("today");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<Appointment | null>(null);
  const [rescheduleTarget, setRescheduleTarget] = useState<Appointment | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  if (data.loading && !data.data) return <LoadingState lines={4} label="Loading your schedule" />;

  const doctor = data.data?.doctor;
  const appts = data.data?.appointments ?? [];
  const patients = data.data?.patients ?? [];
  const today = todayISO();
  const weekEnd = addDays(today, 7);
  const patientOf = (id: string) => patients.find((p) => p.id === id);

  const todays = appts.filter((a) => a.date === today).sort(byStartAsc);
  const upcoming = appts.filter((a) => a.date > today && isActive(a)).sort(byStartAsc);
  const previous = appts.filter((a) => a.date < today).sort(byStartDesc);
  const completedToday = todays.filter((a) => a.status === "Completed").length;
  const remainingToday = todays.filter(isActive).length;
  const next7 = appts.filter((a) => isActive(a) && a.date >= today && a.date <= weekEnd).length;

  const lists: Record<DoctorTab, Appointment[]> = { today: todays, upcoming, previous };
  const visible = lists[tab];
  const focus = appts.find((a) => a.id === selectedId) ?? todays[0] ?? upcoming[0] ?? null;
  const focusPatient = focus ? patientOf(focus.patientId) : undefined;
  const focusVisits = focus ? appts.filter((a) => a.patientId === focus.patientId && a.doctorId === doctorId && a.status === "Completed").length : 0;

  const tabs: TabItem<DoctorTab>[] = [
    { id: "today", label: "Today", count: todays.length },
    { id: "upcoming", label: "Upcoming", count: upcoming.length },
    { id: "previous", label: "Previous", count: previous.length },
  ];

  const emptyCopy: Record<DoctorTab, { title: string; description: string }> = {
    today: { title: "No appointments today", description: "Enjoy a lighter day, or review your working hours in Availability." },
    upcoming: { title: "No upcoming appointments", description: "New bookings will appear here as patients reserve open slots." },
    previous: { title: "No previous appointments", description: "Past visits and their status history appear here." },
  };

  async function markComplete(a: Appointment) {
    setBusyId(a.id);
    try {
      await api.completeAppointment(a.id);
      toast("Visit marked as completed.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not update the appointment.", "error");
    } finally {
      setBusyId(null);
    }
  }

  function viewPatient(a: Appointment) {
    setSelectedId(a.id);
    if (window.matchMedia("(max-width: 1279px)").matches) setPanelOpen(true);
  }

  const workingDays = doctor?.availability.filter((d) => d.enabled) ?? [];
  const hoursSummary = workingDays.length
    ? `${workingDays.map((d) => WEEKDAY_SHORT[d.day]).join(", ")} · ${formatTime(workingDays[0].start)} – ${formatTime(workingDays[0].end)}`
    : "No working days set";

  return (
    <div className="space-y-8">
      <header>
        <p className="text-sm font-medium text-primary">{greeting()}</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
          Dr. {doctor?.name.split(" ").slice(-1)[0] ?? ""}
        </h1>
        <p className="mt-1 text-muted">
          {remainingToday > 0
            ? `You have ${remainingToday} ${remainingToday === 1 ? "appointment" : "appointments"} left today.`
            : "No active appointments left today."}
        </p>
      </header>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <DashboardStat label="Today's appointments" value={todays.length} icon={CalendarDays} tone="blue" />
        <DashboardStat label="Completed today" value={completedToday} icon={CircleCheck} tone="green" />
        <DashboardStat label="Remaining today" value={remainingToday} icon={Clock} tone="teal" />
        <DashboardStat label="Next 7 days" value={next7} hint="Active bookings" icon={CalendarClock} tone="amber" />
      </div>

      <div className="grid gap-8 xl:grid-cols-3">
        <section className="space-y-5 xl:col-span-2" aria-label="Appointments">
          <Tabs label="Appointment groups" tabs={tabs} value={tab} onChange={setTab} />
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="space-y-4">
            {visible.length === 0 ? (
              <EmptyState icon={CalendarDays} title={emptyCopy[tab].title} description={emptyCopy[tab].description} />
            ) : (
              visible.map((a) => {
                const p = patientOf(a.patientId);
                const active = isActive(a);
                return (
                  <AppointmentCard
                    key={a.id}
                    appointment={a}
                    patient={p}
                    perspective="doctor"
                    actions={
                      <>
                        <Button size="sm" variant="ghost" icon={<UserRound className="h-4 w-4" aria-hidden="true" />} onClick={() => viewPatient(a)}>
                          View patient
                        </Button>
                        {active && (
                          <>
                            <Button
                              size="sm"
                              variant="teal"
                              icon={<CircleCheck className="h-4 w-4" aria-hidden="true" />}
                              loading={busyId === a.id}
                              onClick={() => markComplete(a)}
                            >
                              Mark completed
                            </Button>
                            <Button size="sm" variant="outline" icon={<RotateCw className="h-4 w-4" aria-hidden="true" />} onClick={() => setRescheduleTarget(a)}>
                              Reschedule
                            </Button>
                            <Button size="sm" variant="outline" className="text-red-700" icon={<XCircle className="h-4 w-4 text-red-600" aria-hidden="true" />} onClick={() => setCancelTarget(a)}>
                              Cancel
                            </Button>
                          </>
                        )}
                      </>
                    }
                  />
                );
              })
            )}
          </div>
        </section>

        <aside className="space-y-6">
          <section aria-labelledby="panel-heading" className="hidden rounded-2xl border border-line bg-white p-6 shadow-sm xl:sticky xl:top-24 xl:block">
            <h2 id="panel-heading" className="mb-5 text-lg font-semibold text-ink">
              Patient details
            </h2>
            {focus && focusPatient ? (
              <PatientDetails appointment={focus} patient={focusPatient} completedVisits={focusVisits} />
            ) : (
              <p className="text-sm text-muted">Select an appointment to view basic patient information.</p>
            )}
          </section>

          <section aria-labelledby="hours-heading" className="rounded-2xl border border-line bg-white p-5 shadow-sm">
            <h2 id="hours-heading" className="text-base font-semibold text-ink">
              Working hours
            </h2>
            <p className="mt-2 text-sm text-muted">{hoursSummary}</p>
            <p className="mt-1 text-sm text-muted">{doctor ? `${doctor.slotMinutes}-minute appointments` : ""}</p>
            <Link to="/doctor/availability" className={buttonClasses("outline", "sm", true, "mt-4")}>
              Manage availability
            </Link>
          </section>
        </aside>
      </div>

      <Modal open={panelOpen && !!focus && !!focusPatient} onClose={() => setPanelOpen(false)} title="Patient details">
        {focus && focusPatient && <PatientDetails appointment={focus} patient={focusPatient} completedVisits={focusVisits} />}
      </Modal>

      <CancelAppointmentDialog appointment={cancelTarget} by="doctor" onClose={() => setCancelTarget(null)} onDone={() => data.reload()} />
      <RescheduleModal appointment={rescheduleTarget} onClose={() => setRescheduleTarget(null)} onDone={() => data.reload()} />
    </div>
  );
}
