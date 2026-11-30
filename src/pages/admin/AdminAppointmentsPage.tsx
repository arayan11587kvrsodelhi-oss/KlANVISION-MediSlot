import { useEffect, useMemo, useState } from "react";
import { CircleCheck, RotateCw, XCircle } from "lucide-react";
import { api } from "@/services/api";
import { useAsync } from "@/hooks/useAsync";
import { useToast } from "@/context/ToastContext";
import { byStartDesc, isActive, isFuture } from "@/lib/appointments";
import { formatDayShort, formatTime } from "@/lib/date";
import type { Appointment, AppointmentStatus, Doctor, Patient } from "@/types";
import { AppointmentCard } from "@/components/ui/AppointmentCard";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Pagination } from "@/components/ui/Pagination";
import { Select } from "@/components/ui/Select";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { CancelAppointmentDialog } from "@/components/booking/CancelAppointmentDialog";
import { RescheduleModal } from "@/components/booking/RescheduleModal";
import { CalendarX } from "lucide-react";

const PAGE_SIZE = 8;
const STATUSES: AppointmentStatus[] = ["Scheduled", "Rescheduled", "Completed", "Cancelled"];

interface AdminAppointmentsData {
  appointments: Appointment[];
  doctors: Doctor[];
  patients: Patient[];
}

export function AdminAppointmentsPage() {
  const toast = useToast();
  const data = useAsync<AdminAppointmentsData>(
    async () => {
      const [appointments, doctors, patients] = await Promise.all([api.getAppointments(), api.getDoctors(), api.getPatients()]);
      return { appointments, doctors, patients };
    },
    [],
  );

  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<"all" | AppointmentStatus>("all");
  const [timeframe, setTimeframe] = useState<"all" | "upcoming" | "past">("all");
  const [page, setPage] = useState(1);
  const [cancelTarget, setCancelTarget] = useState<Appointment | null>(null);
  const [rescheduleTarget, setRescheduleTarget] = useState<Appointment | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => setPage(1), [search, status, timeframe]);

  const appointments = data.data?.appointments ?? [];
  const doctors = data.data?.doctors ?? [];
  const patients = data.data?.patients ?? [];
  const doctorOf = (id: string) => doctors.find((d) => d.id === id);
  const patientOf = (id: string) => patients.find((p) => p.id === id);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return appointments
      .filter((a) => {
        if (status !== "all" && a.status !== status) return false;
        if (timeframe === "upcoming" && !isFuture(a)) return false;
        if (timeframe === "past" && isFuture(a)) return false;
        if (q) {
          const p = patients.find((x) => x.id === a.patientId)?.name ?? "";
          const d = doctors.find((x) => x.id === a.doctorId)?.name ?? "";
          if (!`${p} ${d}`.toLowerCase().includes(q)) return false;
        }
        return true;
      })
      .sort(byStartDesc);
  }, [appointments, patients, doctors, search, status, timeframe]);

  if (data.loading && !data.data) return <LoadingState lines={5} label="Loading appointments" />;

  const pageItems = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  async function complete(a: Appointment) {
    setBusyId(a.id);
    try {
      await api.completeAppointment(a.id);
      toast("Appointment marked as completed.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not update the appointment.", "error");
    } finally {
      setBusyId(null);
    }
  }

  const actionsFor = (a: Appointment) =>
    isActive(a) ? (
      <>
        <Button size="sm" variant="teal" icon={<CircleCheck className="h-4 w-4" aria-hidden="true" />} loading={busyId === a.id} onClick={() => complete(a)}>
          Complete
        </Button>
        <Button size="sm" variant="outline" icon={<RotateCw className="h-4 w-4" aria-hidden="true" />} onClick={() => setRescheduleTarget(a)}>
          Reschedule
        </Button>
        <Button size="sm" variant="outline" className="text-red-700" icon={<XCircle className="h-4 w-4 text-red-600" aria-hidden="true" />} onClick={() => setCancelTarget(a)}>
          Cancel
        </Button>
      </>
    ) : null;

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Appointments</h1>
        <p className="mt-1 text-muted">Monitor every booking, filter by status or timeframe, and take action where needed.</p>
      </header>

      <section aria-label="Filters" className="grid gap-4 rounded-2xl border border-line bg-white p-5 shadow-sm md:grid-cols-3">
        <Input label="Search patient or doctor" placeholder="e.g. Okafor or Marsh" value={search} onChange={(e) => setSearch(e.target.value)} />
        <Select label="Status" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
          <option value="all">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        <Select label="Timeframe" value={timeframe} onChange={(e) => setTimeframe(e.target.value as typeof timeframe)}>
          <option value="all">All dates</option>
          <option value="upcoming">Upcoming</option>
          <option value="past">Past</option>
        </Select>
      </section>

      {pageItems.length === 0 ? (
        <EmptyState icon={CalendarX} title="No appointments match these filters" description="Clear the search or change the status and timeframe." />
      ) : (
        <>
          {/* Desktop table */}
          <div className="hidden overflow-hidden rounded-2xl border border-line bg-white shadow-sm md:block">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Appointments</caption>
              <thead className="border-b border-line bg-slate-50 text-xs font-semibold text-muted">
                <tr>
                  <th scope="col" className="px-5 py-3">Date and time</th>
                  <th scope="col" className="px-5 py-3">Patient</th>
                  <th scope="col" className="px-5 py-3">Doctor</th>
                  <th scope="col" className="px-5 py-3">Status</th>
                  <th scope="col" className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {pageItems.map((a) => (
                  <tr key={a.id} className="align-top hover:bg-slate-50/70">
                    <td className="px-5 py-4">
                      <p className="font-semibold text-ink">{formatDayShort(a.date)}</p>
                      <p className="text-xs text-muted">{formatTime(a.time)} · {a.reason}</p>
                    </td>
                    <td className="px-5 py-4 text-slate-700">{patientOf(a.patientId)?.name ?? "—"}</td>
                    <td className="px-5 py-4 text-slate-700">{doctorOf(a.doctorId)?.name ?? "—"}</td>
                    <td className="px-5 py-4">
                      <StatusBadge status={a.status} />
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex flex-wrap justify-end gap-2">{actionsFor(a)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Pagination page={page} pageSize={PAGE_SIZE} total={filtered.length} onPageChange={setPage} />
          </div>

          {/* Mobile cards */}
          <div className="space-y-4 md:hidden">
            {pageItems.map((a) => (
              <AppointmentCard
                key={a.id}
                appointment={a}
                doctor={doctorOf(a.doctorId)}
                patient={patientOf(a.patientId)}
                perspective="admin"
                actions={actionsFor(a)}
              />
            ))}
            <div className="rounded-2xl border border-line bg-white shadow-sm">
              <Pagination page={page} pageSize={PAGE_SIZE} total={filtered.length} onPageChange={setPage} />
            </div>
          </div>
        </>
      )}

      <CancelAppointmentDialog appointment={cancelTarget} by="admin" onClose={() => setCancelTarget(null)} onDone={() => data.reload()} />
      <RescheduleModal appointment={rescheduleTarget} onClose={() => setRescheduleTarget(null)} onDone={() => data.reload()} />
    </div>
  );
}
