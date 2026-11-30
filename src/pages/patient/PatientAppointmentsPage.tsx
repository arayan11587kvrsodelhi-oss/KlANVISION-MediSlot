import { useState } from "react";
import { Link } from "react-router-dom";
import { CalendarDays, CircleX, History, RotateCw, XCircle } from "lucide-react";
import { api } from "@/services/api";
import { useAuth } from "@/hooks/useAuth";
import { useAsync } from "@/hooks/useAsync";
import { canPatientCancel, byStartAsc, byStartDesc, CANCEL_WINDOW_HOURS, patientBucketOf } from "@/lib/appointments";
import type { Appointment, Doctor } from "@/types";
import { AppointmentCard } from "@/components/ui/AppointmentCard";
import { Button, buttonClasses } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";
import { Tabs, type TabItem } from "@/components/ui/Tabs";
import { CancelAppointmentDialog } from "@/components/booking/CancelAppointmentDialog";

type Tab = "upcoming" | "previous" | "cancelled";

const EMPTY: Record<Tab, { icon: typeof CalendarDays; title: string; description: string }> = {
  upcoming: { icon: CalendarDays, title: "No upcoming appointments", description: "Book an open time with a doctor you trust." },
  previous: { icon: History, title: "No previous visits yet", description: "Completed visits appear here with their full status history." },
  cancelled: { icon: CircleX, title: "No cancelled appointments", description: "Cancelled bookings stay here so you can see what changed." },
};

export function PatientAppointmentsPage() {
  const { user } = useAuth();
  const patientId = user?.id ?? "";
  const [tab, setTab] = useState<Tab>("upcoming");
  const [cancelTarget, setCancelTarget] = useState<Appointment | null>(null);

  const data = useAsync(
    async () => {
      const [appointments, doctors] = await Promise.all([api.getAppointments({ patientId }), api.getDoctors()]);
      return { appointments, doctors: doctors as Doctor[] };
    },
    [patientId],
  );

  if (data.loading && !data.data) return <LoadingState lines={3} label="Loading appointments" />;

  const all = data.data?.appointments ?? [];
  const doctors = data.data?.doctors ?? [];
  const doctorOf = (id: string) => doctors.find((d) => d.id === id);
  const lists: Record<Tab, Appointment[]> = {
    upcoming: all.filter((a) => patientBucketOf(a) === "upcoming").sort(byStartAsc),
    previous: all.filter((a) => patientBucketOf(a) === "previous").sort(byStartDesc),
    cancelled: all.filter((a) => patientBucketOf(a) === "cancelled").sort(byStartDesc),
  };

  const tabs: TabItem<Tab>[] = [
    { id: "upcoming", label: "Upcoming", count: lists.upcoming.length },
    { id: "previous", label: "Previous", count: lists.previous.length },
    { id: "cancelled", label: "Cancelled", count: lists.cancelled.length },
  ];

  const visible = lists[tab];
  const empty = EMPTY[tab];

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">My appointments</h1>
          <p className="mt-1 text-muted">Track upcoming visits, review past care and see every status change.</p>
        </div>
        <Link to="/book" className={buttonClasses("primary", "md", false, "sm:shrink-0")}>
          Book an Appointment
        </Link>
      </header>

      <Tabs label="Appointment categories" tabs={tabs} value={tab} onChange={setTab} />

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="space-y-4">
        {visible.length === 0 ? (
          <EmptyState
            icon={empty.icon}
            title={empty.title}
            description={empty.description}
            action={
              tab === "upcoming" ? (
                <Link to="/book" className={buttonClasses("primary", "md")}>
                  Book an Appointment
                </Link>
              ) : undefined
            }
          />
        ) : (
          visible.map((a) => {
            const doctor = doctorOf(a.doctorId);
            let actions: React.ReactNode = null;
            if (tab === "upcoming") {
              actions = canPatientCancel(a) ? (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setCancelTarget(a)}
                  icon={<XCircle className="h-4 w-4 text-red-600" aria-hidden="true" />}
                  className="text-red-700"
                >
                  Cancel appointment
                </Button>
              ) : (
                <p className="text-sm text-muted">
                  Online cancellation closed. Visits can be cancelled up to {CANCEL_WINDOW_HOURS} hours before the start time.
                </p>
              );
            } else {
              actions = (
                <Link
                  to={`/book?doctor=${a.doctorId}`}
                  className={buttonClasses("outline", "sm", false, "gap-1.5")}
                >
                  <RotateCw className="h-4 w-4" aria-hidden="true" />
                  {a.status === "Completed" ? "Book follow-up" : "Book again"}
                </Link>
              );
            }
            return <AppointmentCard key={a.id} appointment={a} doctor={doctor} perspective="patient" actions={actions} />;
          })
        )}
      </div>

      <CancelAppointmentDialog appointment={cancelTarget} by="patient" onClose={() => setCancelTarget(null)} onDone={() => data.reload()} />
    </div>
  );
}
