import { Link } from "react-router-dom";
import { CalendarDays, CalendarPlus, CircleCheck, CircleX, Clock, Heart, History, MapPin, Search, XCircle } from "lucide-react";
import { api } from "@/services/api";
import { useAuth } from "@/hooks/useAuth";
import { useAsync } from "@/hooks/useAsync";
import { canPatientCancel, byStartAsc, byStartDesc, patientBucketOf } from "@/lib/appointments";
import { formatDateTime, formatRelativeDay, greeting } from "@/lib/date";
import type { Appointment, Doctor, Patient } from "@/types";
import { Avatar } from "@/components/ui/Avatar";
import { AppointmentCard } from "@/components/ui/AppointmentCard";
import { Button, buttonClasses } from "@/components/ui/Button";
import { DashboardStat } from "@/components/ui/DashboardStat";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";
import { StatusBadge } from "@/components/ui/StatusBadge";

interface PatientData {
  patient: Patient | null;
  appointments: Appointment[];
  doctors: Doctor[];
}

export function PatientDashboardPage() {
  const { user } = useAuth();
  // Use the current user's ID for dashboard data — patient dashboard shows
  // the logged-in user's profile and their appointments. Admin endpoints
  // (/api/v1/admin/patients/{id}) are not accessible to patient users.
  const patientId = user?.id ?? "";

  const data = useAsync<PatientData>(
    async () => {
      // Only patient-role users can view the patient dashboard.
      // Admins should use the admin dashboard page instead.
      if (user?.role !== "patient") {
        return { patient: null, appointments: [], doctors: [] };
      }

      // Patient profile: use the me endpoint for the current authenticated user
      const patientProfile = await api.getMyProfile();

      // Patient's own appointments — filter by the user's ID.
      // The API expects 'patient_id' as the query parameter name.
      const appointments = await api.getAppointments({
        patientId: patientId ?? undefined,
      });

      // All doctors are available for reference (no patient filtering needed here)
      const doctors = await api.getDoctors();

      // Transform profile to Patient type for the dashboard
      const patient: Patient | null = patientProfile ? {
        id: patientProfile.id,
        email: patientProfile.email,
        name: "",
        phone: "",
        dateOfBirth: "",
        registeredOn: "",
        savedDoctorIds: [],
      } : null;

      return { patient, appointments, doctors };
    },
    [patientId],
  );

  if (data.loading && !data.data) return <LoadingState lines={4} label="Loading your dashboard" />;

  const appts = data.data?.appointments ?? [];
  const doctors = data.data?.doctors ?? [];
  const doctorOf = (id: string) => doctors.find((d) => d.id === id);
  const upcoming = appts.filter((a) => patientBucketOf(a) === "upcoming").sort(byStartAsc);
  const previous = appts.filter((a) => patientBucketOf(a) === "previous").sort(byStartDesc);
  const cancelledCount = appts.filter((a) => a.status === "Cancelled").length;
  const completedCount = appts.filter((a) => a.status === "Completed").length;
  const next = upcoming[0];
  const nextDoctor = next ? doctorOf(next.doctorId) : undefined;
  // Safely extract the first name — handle undefined/null/empty name
  const firstName = user?.name ? user.name.split(" ")[0] : "there";
  // Saved doctors for the sidebar
  const savedDoctors = data.data?.patient?.savedDoctorIds
    ? doctors.filter((d) => data.data?.patient?.savedDoctorIds.includes(d.id))
    : [];

  return (
    <div className="space-y-8">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-sm font-medium text-primary">{greeting()}</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            Welcome back, {firstName}
          </h1>
          <p className="mt-1 text-muted">Here is your care schedule at a glance.</p>
        </div>
        <Link to="/book" className={buttonClasses("primary", "lg", false, "sm:shrink-0")}>
          <CalendarPlus className="h-5 w-5" aria-hidden="true" /> Book an Appointment
        </Link>
      </header>

      <div className="grid gap-4 sm:grid-cols-3">
        <DashboardStat label="Upcoming visits" value={upcoming.length} hint={next ? `Next: ${formatRelativeDay(next.date)}` : "Nothing scheduled"} icon={CalendarDays} tone="blue" />
        <DashboardStat label="Completed visits" value={completedCount} hint="Full history below" icon={CircleCheck} tone="green" />
        <DashboardStat label="Cancelled" value={cancelledCount} hint="Kept for your records" icon={CircleX} tone="red" />
      </div>

      <div className="grid gap-8 lg:grid-cols-3">
        <div className="space-y-8 lg:col-span-2">
          <section aria-labelledby="next-heading">
            <h2 id="next-heading" className="mb-4 text-lg font-semibold text-ink">
              Next appointment
            </h2>
            {next && nextDoctor ? (
              <article className="rounded-2xl border border-primary/30 bg-white p-6 shadow-sm ring-1 ring-primary/10">
                <p className="text-sm font-semibold text-primary">Next appointment · {formatRelativeDay(next.date)}</p>
                <div className="mt-4 flex flex-col gap-5 sm:flex-row sm:items-center">
                  <Avatar name={nextDoctor.name} tone={nextDoctor.tone} size="lg" />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-lg font-semibold text-ink">{nextDoctor.name}</h3>
                      <StatusBadge status={next.status} />
                    </div>
                    <p className="text-sm text-muted">{nextDoctor.specialization}</p>
                    <ul className="mt-3 space-y-1.5 text-sm text-ink">
                      <li className="flex items-center gap-2">
                        <Clock className="h-4 w-4 text-muted" aria-hidden="true" />
                        {formatDateTime(next.date, next.time)}
                      </li>
                      <li className="flex items-center gap-2">
                        <MapPin className="h-4 w-4 text-muted" aria-hidden="true" />
                        {nextDoctor.location}
                      </li>
                    </ul>
                  </div>
                </div>
                <div className="mt-6 flex flex-col gap-3 border-t border-line pt-5 sm:flex-row sm:items-center sm:justify-between">
                  <p className="text-sm text-muted">
                    {canPatientCancel(next)
                      ? "You can cancel up to 2 hours before the start time."
                      : "The cancellation window for this visit has closed."}
                  </p>
                  <div className="flex gap-2">
                    <Link to="/patient/appointments" className={buttonClasses("outline", "md")}>
                      View details
                    </Link>
                    {next && canPatientCancel(next) && (
                      <Button variant="outline" icon={<XCircle className="h-4 w-4 text-red-600" aria-hidden="true" />} className="text-red-700">
                        Cancel
                      </Button>
                    )}
                  </div>
                </div>
              </article>
            ) : (
              <EmptyState
                icon={CalendarDays}
                title="No upcoming appointments"
                description="Find a doctor and book an open time in a few minutes."
                action={
                  <Link to="/book" className={buttonClasses("primary", "md")}>
                    Book an Appointment
                  </Link>
                }
              />
            )}
          </section>

          {upcoming.length > 1 && (
            <section aria-labelledby="upcoming-heading">
              <div className="mb-4 flex items-center justify-between">
                <h2 id="upcoming-heading" className="text-lg font-semibold text-ink">
                  Upcoming appointments
                </h2>
                <Link to="/patient/appointments" className="text-sm font-semibold text-primary hover:text-primary-hover">
                  View all
                </Link>
              </div>
              <div className="space-y-4">
                {upcoming.slice(1, 4).map((a) => (
                  <AppointmentCard
                    key={a.id}
                    appointment={a}
                    doctor={doctorOf(a.doctorId)}
                    perspective="patient"
                  />
                ))}
              </div>
            </section>
          )}

          <section aria-labelledby="history-heading">
            <div className="mb-4 flex items-center justify-between">
              <h2 id="history-heading" className="text-lg font-semibold text-ink">
                Recent history
              </h2>
              <Link to="/patient/appointments" className="text-sm font-semibold text-primary hover:text-primary-hover">
                Full history
              </Link>
            </div>
            {previous.length > 0 ? (
              <div className="space-y-4">
                {previous.slice(0, 3).map((a) => (
                  <AppointmentCard key={a.id} appointment={a} doctor={doctorOf(a.doctorId)} perspective="patient" />
                ))}
              </div>
            ) : (
              <EmptyState icon={History} title="No visit history yet" description="Completed visits will appear here with their status history." />
            )}
          </section>
        </div>
      </div>

      <aside className="space-y-6">
        <section aria-labelledby="quick-heading" className="rounded-2xl border border-line bg-white p-5 shadow-sm">
          <h2 id="quick-heading" className="text-base font-semibold text-ink">
            Quick actions
          </h2>
          <ul className="mt-3 space-y-1">
            {[
              { to: "/book", label: "Book an Appointment", icon: CalendarPlus },
              { to: "/doctors", label: "Find a Doctor", icon: Search },
              { to: "/patient/appointments", label: "View appointment history", icon: History },
            ].map((item) => (
              <li key={item.to}>
                <Link to={item.to} className="flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium text-ink hover:bg-primary-soft hover:text-primary">
                  <item.icon className="h-5 w-5 text-primary" aria-hidden="true" />
                  {item.label}
                </Link>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="saved-heading" className="rounded-2xl border border-line bg-white p-5 shadow-sm">
          <h2 id="saved-heading" className="flex items-center gap-2 text-base font-semibold text-ink">
            <Heart className="h-4 w-4 text-rose-500" aria-hidden="true" /> Saved doctors
          </h2>
          {savedDoctors.length > 0 ? (
            <ul className="mt-4 space-y-3">
              {savedDoctors.map((d) => (
                <li key={d.id} className="flex items-center gap-3">
                  <Avatar name={d.name} tone={d.tone} size="sm" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-ink">{d.name}</p>
                    <p className="truncate text-xs text-muted">{d.specialization}</p>
                  </div>
                  <Link to={`/book?doctor=${d.id}`} className="text-sm font-semibold text-primary hover:text-primary-hover">
                    Book
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm leading-relaxed text-muted">
              Save a doctor from their profile to see them here for quicker booking.
            </p>
          )}
        </section>
      </aside>
    </div>
  );
}