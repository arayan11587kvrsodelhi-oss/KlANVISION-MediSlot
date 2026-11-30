import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Eye, Plus, Power, PowerOff } from "lucide-react";
import { api } from "@/services/api";
import { useAsync } from "@/hooks/useAsync";
import { useToast } from "@/context/ToastContext";
import { isActive } from "@/lib/appointments";
import { todayISO } from "@/lib/date";
import { SPECIALIZATIONS, type Doctor, type Specialization } from "@/types";
import { Avatar } from "@/components/ui/Avatar";
import { Button, buttonClasses } from "@/components/ui/Button";
import { ConfirmationDialog } from "@/components/ui/ConfirmationDialog";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Modal } from "@/components/ui/Modal";
import { Pagination } from "@/components/ui/Pagination";
import { Select } from "@/components/ui/Select";
import { cn } from "@/utils/cn";

const PAGE_SIZE = 6;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

interface DoctorForm {
  name: string;
  email: string;
  password: string;
  phone: string;
  specialization: Specialization;
  experience: number;
  location: string;
}

const EMPTY_FORM: DoctorForm = { name: "", email: "", password: "", phone: "", specialization: "" as Specialization, experience: 0, location: "" };

export function AdminDoctorsPage() {
  const toast = useToast();
  const data = useAsync(
    async () => {
      const [doctors, appointments] = await Promise.all([api.getDoctors(), api.getAppointments()]);
      return { doctors, appointments };
    },
    [],
  );

  const [search, setSearch] = useState("");
  const [spec, setSpec] = useState("");
  const [status, setStatus] = useState<"all" | "active" | "inactive">("all");
  const [page, setPage] = useState(1);
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState<DoctorForm>(EMPTY_FORM);
  const [errors, setErrors] = useState<Partial<Record<keyof DoctorForm, string>>>({});
  const [saving, setSaving] = useState(false);
  const [toggleTarget, setToggleTarget] = useState<Doctor | null>(null);

  useEffect(() => setPage(1), [search, spec, status]);

  const doctors = data.data?.doctors ?? [];
  const appointments = data.data?.appointments ?? [];
  const today = todayISO();

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return doctors.filter((d) => {
      if (q && ![d.name, d.email, d.location].some((v) => v.toLowerCase().includes(q))) return false;
      if (spec && d.specialization !== spec) return false;
      if (status === "active" && !d.active) return false;
      if (status === "inactive" && d.active) return false;
      return true;
    });
  }, [doctors, search, spec, status]);

  if (data.loading && !data.data) return <LoadingState lines={5} label="Loading doctors" />;

  const pageItems = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  function validate(): boolean {
    const e: typeof errors = {};
    if (form.name.trim().length < 2) e.name = "Enter the doctor's full name.";
    if (!EMAIL_RE.test(form.email.trim())) e.email = "Enter a valid work email address.";
    if (form.phone.trim().length < 7) e.phone = "Enter a contact phone number.";
    if (!form.specialization) e.specialization = "Choose a specialization.";
    if (!Number.isInteger(form.experience) || form.experience < 0 || form.experience > 60) e.experience = "Enter whole years between 0 and 60.";
    if (form.location.trim().length < 3) e.location = "Enter the clinic or location.";
    setErrors(e);
    return Object.keys(e).length === 0;
  }

  async function addDoctor(ev: FormEvent) {
    ev.preventDefault();
    if (!validate()) return;
    setSaving(true);
    try {
      const doctor = await api.addDoctor({
        name: form.name,
        email: form.email,
        password: form.password,
        phone: form.phone,
        specialization: form.specialization as Specialization,
        experienceYears: Number(form.experience),
        location: form.location,
      });
      toast(`${doctor.name} added. Default hours are Monday to Friday, 9:00 to 17:00.`, "success");
      setAddOpen(false);
      setForm(EMPTY_FORM);
      setErrors({});
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not add the doctor.", "error");
    } finally {
      setSaving(false);
    }
  }

  async function confirmToggle() {
    if (!toggleTarget) return;
    setSaving(true);
    try {
      await api.toggleDoctorActive(toggleTarget.id, !toggleTarget.active);
      toast(toggleTarget.active ? `${toggleTarget.name} deactivated.` : `${toggleTarget.name} activated.`, "info");
    } finally {
      setSaving(false);
      setToggleTarget(null);
    }
  }

  const field = (key: keyof DoctorForm) => ({
    value: form[key],
    error: errors[key],
    onChange: (v: string) => setForm((f) => ({ ...f, [key]: v })),
  });

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Doctors</h1>
          <p className="mt-1 text-muted">Add sample doctor profiles and control whether they accept new bookings.</p>
        </div>
        <Button icon={<Plus className="h-4 w-4" aria-hidden="true" />} onClick={() => setAddOpen(true)} className="sm:shrink-0">
          Add Doctor
        </Button>
      </header>

      <section aria-label="Filters" className="grid gap-4 rounded-2xl border border-line bg-white p-5 shadow-sm md:grid-cols-3">
        <Input label="Search" placeholder="Name, email or location" value={search} onChange={(e) => setSearch(e.target.value)} />
        <Select label="Specialization" value={spec} onChange={(e) => setSpec(e.target.value)}>
          <option value="">All specializations</option>
          {SPECIALIZATIONS.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        <Select label="Status" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
          <option value="all">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
        </Select>
      </section>

      <div className="overflow-hidden rounded-2xl border border-line bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-left text-sm">
            <caption className="sr-only">Doctor directory</caption>
            <thead className="border-b border-line bg-slate-50 text-xs font-semibold text-muted">
              <tr>
                <th scope="col" className="px-5 py-3">Doctor</th>
                <th scope="col" className="px-5 py-3">Specialization</th>
                <th scope="col" className="px-5 py-3">Experience</th>
                <th scope="col" className="px-5 py-3">Upcoming</th>
                <th scope="col" className="px-5 py-3">Status</th>
                <th scope="col" className="px-5 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {pageItems.map((d) => {
                const upcoming = appointments.filter((a) => a.doctorId === d.id && isActive(a) && a.date >= today).length;
                return (
                  <tr key={d.id} className="hover:bg-slate-50/70">
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-3">
                        <Avatar name={d.name} tone={d.tone} size="sm" />
                        <div className="min-w-0">
                          <p className="font-semibold text-ink">{d.name}</p>
                          <p className="truncate text-xs text-muted">{d.email}</p>
                        </div>
                      </div>
                    </td>
                    <td className="px-5 py-4 text-slate-700">{d.specialization}</td>
                    <td className="px-5 py-4 text-slate-700">{d.experienceYears} years</td>
                    <td className="px-5 py-4 text-slate-700">{upcoming}</td>
                    <td className="px-5 py-4">
                      <span
                        className={cn(
                          "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset",
                          d.active ? "bg-teal-soft text-teal-800 ring-teal-200" : "bg-slate-100 text-slate-600 ring-slate-300",
                        )}
                      >
                        {d.active ? <Power className="h-3.5 w-3.5" aria-hidden="true" /> : <PowerOff className="h-3.5 w-3.5" aria-hidden="true" />}
                        {d.active ? "Active" : "Inactive"}
                      </span>
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex justify-end gap-2">
                        <Link to={`/doctors/${d.id}`} className={buttonClasses("ghost", "sm")} aria-label={`View public profile of ${d.name}`}>
                          <Eye className="h-4 w-4" aria-hidden="true" /> Profile
                        </Link>
                        <Button size="sm" variant={d.active ? "outline" : "secondary"} onClick={() => setToggleTarget(d)}>
                          {d.active ? "Deactivate" : "Activate"}
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {pageItems.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-5 py-10 text-center text-sm text-muted">
                    No doctors match these filters.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pagination page={page} pageSize={PAGE_SIZE} total={filtered.length} onPageChange={setPage} />
      </div>

      <Modal
        open={addOpen}
        onClose={() => setAddOpen(false)}
        title="Add a doctor"
        description="Creates a sample profile with Monday to Friday hours. The doctor can refine availability after sign-in."
        size="lg"
        footer={
          <>
            <Button variant="outline" onClick={() => setAddOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" form="add-doctor-form" loading={saving}>
              Add doctor
            </Button>
          </>
        }
      >
        <form id="add-doctor-form" onSubmit={addDoctor} noValidate className="grid gap-5 sm:grid-cols-2">
          <Input label="Full name" placeholder="Dr. Jane Doe" {...field("name")} onChange={(e) => field("name").onChange(e.target.value)} />
          <Input label="Work email" type="email" placeholder="name@clinic.example" {...field("email")} onChange={(e) => field("email").onChange(e.target.value)} />
          <Input label="Password" type="password" {...field("password")} onChange={(e) => field("password").onChange(e.target.value)} />
          <Input label="Phone" type="tel" placeholder="+1 555 010 0200" {...field("phone")} onChange={(e) => field("phone").onChange(e.target.value)} />
          <Select label="Specialization" {...field("specialization")} onChange={(e) => field("specialization").onChange(e.target.value)}>
            <option value="">Select a specialization</option>
            {SPECIALIZATIONS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </Select>
          <Input label="Years of experience" type="number" min={0} max={60} {...field("experience")} onChange={(e) => field("experience").onChange(e.target.value)} />
          <Input label="Clinic or location" placeholder="Clinic name and suite" {...field("location")} onChange={(e) => field("location").onChange(e.target.value)} />
        </form>
      </Modal>

      <ConfirmationDialog
        open={!!toggleTarget}
        title={toggleTarget?.active ? "Deactivate this doctor?" : "Activate this doctor?"}
        message={
          toggleTarget?.active
            ? "Inactive doctors are hidden from patient search and cannot receive new bookings. Existing appointments are not changed."
            : "This doctor will appear in patient search again and can receive bookings within their working hours."
        }
        confirmLabel={toggleTarget?.active ? "Deactivate" : "Activate"}
        tone={toggleTarget?.active ? "danger" : "primary"}
        loading={saving}
        onConfirm={confirmToggle}
        onCancel={() => setToggleTarget(null)}
      />
    </div>
  );
}
