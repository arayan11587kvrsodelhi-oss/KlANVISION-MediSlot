import { useEffect, useMemo, useState } from "react";
import { Eye } from "lucide-react";
import { api } from "@/services/api";
import { useAsync } from "@/hooks/useAsync";
import { isActive, byStartDesc } from "@/lib/appointments";
import { ageFrom, formatShortDate, todayISO } from "@/lib/date";
import type { Appointment, Doctor, Patient } from "@/types";
import { Avatar } from "@/components/ui/Avatar";
import { AppointmentCard } from "@/components/ui/AppointmentCard";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { Pagination } from "@/components/ui/Pagination";

const PAGE_SIZE = 8;

interface PatientsData {
  patients: Patient[];
  appointments: Appointment[];
  doctors: Doctor[];
}

export function AdminPatientsPage() {
  const data = useAsync<PatientsData>(
    async () => {
      const [patients, appointments, doctors] = await Promise.all([api.getPatients(), api.getAppointments(), api.getDoctors()]);
      return { patients, appointments, doctors };
    },
    [],
  );
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [viewing, setViewing] = useState<Patient | null>(null);

  useEffect(() => setPage(1), [search]);

  const patients = data.data?.patients ?? [];
  const appointments = data.data?.appointments ?? [];
  const doctors = data.data?.doctors ?? [];
  const today = todayISO();

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return patients.filter((p) => !q || [p.name, p.email, p.phone].some((v) => v.toLowerCase().includes(q)));
  }, [patients, search]);

  if (data.loading && !data.data) return <LoadingState lines={5} label="Loading patients" />;

  const pageItems = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const viewingAppts = viewing ? appointments.filter((a) => a.patientId === viewing.id).sort(byStartDesc) : [];

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Patients</h1>
        <p className="mt-1 text-muted">Sample patient records with contact details and appointment activity.</p>
      </header>

      <section aria-label="Search" className="rounded-2xl border border-line bg-white p-5 shadow-sm">
        <div className="max-w-md">
          <Input label="Search patients" placeholder="Name, email or phone" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
      </section>

      <div className="overflow-hidden rounded-2xl border border-line bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <caption className="sr-only">Patient records</caption>
            <thead className="border-b border-line bg-slate-50 text-xs font-semibold text-muted">
              <tr>
                <th scope="col" className="px-5 py-3">Patient</th>
                <th scope="col" className="px-5 py-3">Phone</th>
                <th scope="col" className="px-5 py-3">Age</th>
                <th scope="col" className="px-5 py-3">Registered</th>
                <th scope="col" className="px-5 py-3">Appointments</th>
                <th scope="col" className="px-5 py-3">Upcoming</th>
                <th scope="col" className="px-5 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {pageItems.map((p) => {
                const mine = appointments.filter((a) => a.patientId === p.id);
                const upcoming = mine.filter((a) => isActive(a) && a.date >= today).length;
                return (
                  <tr key={p.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-3">
                        <Avatar name={p.name} size="sm" />
                        <div className="min-w-0">
                          <p className="font-semibold text-ink">{p.name}</p>
                          <p className="truncate text-xs text-muted">{p.email}</p>
                        </div>
                      </div>
                    </td>
                    <td className="px-5 py-4 text-slate-700">{p.phone}</td>
                    <td className="px-5 py-4 text-slate-700">{ageFrom(p.dateOfBirth)}</td>
                    <td className="px-5 py-4 text-slate-700">{formatShortDate(p.registeredOn)}</td>
                    <td className="px-5 py-4 text-slate-700">{mine.length}</td>
                    <td className="px-5 py-4 text-slate-700">{upcoming}</td>
                    <td className="px-5 py-4">
                      <div className="flex justify-end">
                        <Button size="sm" variant="ghost" icon={<Eye className="h-4 w-4" aria-hidden="true" />} onClick={() => setViewing(p)}>
                          View
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {pageItems.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-5 py-10 text-center text-sm text-muted">
                    No patients match this search.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pagination page={page} pageSize={PAGE_SIZE} total={filtered.length} onPageChange={setPage} />
      </div>

      <Modal
        open={!!viewing}
        onClose={() => setViewing(null)}
        title={viewing?.name ?? "Patient"}
        description="Sample record. Contact details are synthetic."
        size="lg"
      >
        {viewing && (
          <div className="space-y-6">
            <dl className="grid gap-4 text-sm sm:grid-cols-2">
              {[
                ["Email", viewing.email],
                ["Phone", viewing.phone],
                ["Date of birth", `${formatShortDate(viewing.dateOfBirth)} (${ageFrom(viewing.dateOfBirth)} years)`],
                ["Registered", formatShortDate(viewing.registeredOn)],
              ].map(([label, value]) => (
                <div key={label} className="rounded-xl bg-slate-50 px-4 py-3">
                  <dt className="text-xs font-medium text-muted">{label}</dt>
                  <dd className="mt-0.5 font-medium text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            <section aria-labelledby="patient-appts">
              <h3 id="patient-appts" className="mb-3 text-base font-semibold text-ink">
                Appointments ({viewingAppts.length})
              </h3>
              {viewingAppts.length === 0 ? (
                <p className="text-sm text-muted">No appointments on record.</p>
              ) : (
                <div className="space-y-3">
                  {viewingAppts.slice(0, 5).map((a) => (
                    <AppointmentCard
                      key={a.id}
                      appointment={a}
                      doctor={doctors.find((d) => d.id === a.doctorId)}
                      patient={viewing}
                      perspective="admin"
                    />
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </Modal>
    </div>
  );
}
