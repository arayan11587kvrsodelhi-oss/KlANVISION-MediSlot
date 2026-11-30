import { CalendarDays, CircleCheck, Info, Stethoscope, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "@/services/api";
import { useAsync } from "@/hooks/useAsync";
import { isActive } from "@/lib/appointments";
import { addDays, formatDateTime, todayISO } from "@/lib/date";
import type { AppointmentStatus } from "@/types";
import { buttonClasses } from "@/components/ui/Button";
import { DashboardStat } from "@/components/ui/DashboardStat";
import { LoadingState } from "@/components/ui/LoadingState";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { cn } from "@/utils/cn";

const STATUS_ORDER: AppointmentStatus[] = ["Scheduled", "Rescheduled", "Completed", "Cancelled"];
const BAR_CLASS: Record<AppointmentStatus, string> = {
  Scheduled: "bg-blue-600",
  Completed: "bg-green-600",
  Cancelled: "bg-red-600",
  Rescheduled: "bg-amber-500",
};

export function AdminOverviewPage() {
  const data = useAsync(
    async () => {
      const [doctors, patients, appointments] = await Promise.all([api.getDoctors(), api.getPatients(), api.getAppointments()]);
      return { doctors, patients, appointments };
    },
    [],
  );

  if (data.loading && !data.data) return <LoadingState lines={5} label="Loading platform overview" />;

  const doctors = data.data?.doctors ?? [];
  const patients = data.data?.patients ?? [];
  const appointments = data.data?.appointments ?? [];
  const today = todayISO();
  const weekEnd = addDays(today, 6);
  const monthAgo = addDays(today, -30);

  const counts = STATUS_ORDER.reduce<Record<AppointmentStatus, number>>(
    (acc, s) => ({ ...acc, [s]: appointments.filter((a) => a.status === s).length }),
    { Scheduled: 0, Completed: 0, Cancelled: 0, Rescheduled: 0 },
  );
  const total = appointments.length;
  const activeDoctors = doctors.filter((d) => d.active).length;
  const newPatients = patients.filter((p) => p.registeredOn >= monthAgo).length;
  const weekBookings = appointments.filter((a) => isActive(a) && a.date >= today && a.date <= weekEnd).length;
  const closed = counts.Completed + counts.Cancelled;
  const completionRate = closed > 0 ? Math.round((counts.Completed / closed) * 100) : 0;
  const recent = [...appointments].sort((a, b) => b.createdAt.localeCompare(a.createdAt)).slice(0, 6);
  const doctorOf = (id: string) => doctors.find((d) => d.id === id);
  const patientOf = (id: string) => patients.find((p) => p.id === id);

  return (
    <div className="space-y-8">
      <div role="note" className="flex gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
        <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <p>
          <strong className="font-semibold">Sample data.</strong> Every metric on this page is generated for demonstration and does not reflect a real organisation.
        </p>
      </div>

      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Platform overview</h1>
          <p className="mt-1 text-muted">Monitor patients, doctors and appointment activity across the sample network.</p>
        </div>
        <Link to="/admin/doctors" className={buttonClasses("outline", "md", false, "sm:shrink-0")}>
          Manage doctors
        </Link>
      </header>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <DashboardStat label="Registered patients" value={patients.length} hint={`${newPatients} joined in the last 30 days`} icon={Users} tone="blue" />
        <DashboardStat label="Active doctors" value={activeDoctors} hint={`${doctors.length} total profiles`} icon={Stethoscope} tone="teal" />
        <DashboardStat label="Bookings in next 7 days" value={weekBookings} hint="Scheduled or rescheduled" icon={CalendarDays} tone="amber" />
        <DashboardStat label="Completion rate" value={`${completionRate}%`} hint="Completed vs cancelled" icon={CircleCheck} tone="green" />
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <section aria-labelledby="distribution-heading" className="rounded-2xl border border-line bg-white p-6 shadow-sm">
          <h2 id="distribution-heading" className="text-lg font-semibold text-ink">
            Status distribution
          </h2>
          <p className="mt-1 text-sm text-muted">{total} sample appointments</p>

          <div className="mt-5 flex h-3 overflow-hidden rounded-full bg-slate-100" role="img" aria-label={STATUS_ORDER.map((s) => `${s} ${counts[s]}`).join(", ")}>
            {STATUS_ORDER.map((s) => (
              <div key={s} className={BAR_CLASS[s]} style={{ width: total ? `${(counts[s] / total) * 100}%` : "0%" }} />
            ))}
          </div>

          <ul className="mt-6 space-y-4">
            {STATUS_ORDER.map((s) => (
              <li key={s} className="flex items-center justify-between gap-3">
                <StatusBadge status={s} />
                <span className="text-sm text-ink">
                  <span className="font-semibold">{counts[s]}</span>{" "}
                  <span className="text-muted">({total ? Math.round((counts[s] / total) * 100) : 0}%)</span>
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="recent-heading" className="rounded-2xl border border-line bg-white shadow-sm lg:col-span-2">
          <div className="flex items-center justify-between border-b border-line px-6 py-4">
            <h2 id="recent-heading" className="text-lg font-semibold text-ink">
              Recent bookings
            </h2>
            <Link to="/admin/appointments" className="text-sm font-semibold text-primary hover:text-primary-hover">
              View all
            </Link>
          </div>
          <ul className="divide-y divide-line">
            {recent.map((a) => {
              const p = patientOf(a.patientId);
              const d = doctorOf(a.doctorId);
              return (
                <li key={a.id} className="flex flex-col gap-2 px-6 py-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold text-ink">{p?.name ?? "Patient"}</p>
                    <p className="truncate text-sm text-muted">
                      with {d?.name ?? "Doctor"} · {a.reason}
                    </p>
                  </div>
                  <div className="flex items-center gap-3 sm:shrink-0">
                    <span className="text-sm text-slate-600">{formatDateTime(a.date, a.time)}</span>
                    <StatusBadge status={a.status} className={cn("shrink-0")} />
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      </div>
    </div>
  );
}
