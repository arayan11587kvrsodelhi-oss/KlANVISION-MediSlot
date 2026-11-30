import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Briefcase, Heart, Info, Languages, Mail, MapPin, Phone, Star } from "lucide-react";
import { api } from "@/services/api";
import { useAuth } from "@/hooks/useAuth";
import { useAsync } from "@/hooks/useAsync";
import { useToast } from "@/context/ToastContext";
import type { SlotInfo } from "@/types";
import { formatDayShort, formatTime, todayISO, WEEK_ORDER, WEEKDAY_LONG, formatDateLong } from "@/lib/date";
import { Avatar } from "@/components/ui/Avatar";
import { Button } from "@/components/ui/Button";
import { DatePicker } from "@/components/ui/DatePicker";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";
import { SlotGrid } from "@/components/booking/SlotGrid";
import { cn } from "@/utils/cn";
import { CalendarX } from "lucide-react";

function Panel({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-2xl border border-line bg-white p-6 shadow-sm", className)}>
      <h2 className="text-lg font-semibold text-ink">{title}</h2>
      <div className="mt-4">{children}</div>
    </section>
  );
}

export function DoctorProfilePage() {
  const { doctorId = "" } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const toast = useToast();
  const { user } = useAuth();

  const doctor = useAsync(() => api.getDoctor(doctorId), [doctorId]);
  const patient = useAsync(() => (user?.role === "patient" ? api.getPatient(user.id) : Promise.resolve(null)), [user?.id]);
  const [date, setDate] = useState(todayISO());
  const [time, setTime] = useState("");
  const slots = useAsync<SlotInfo[]>(() => api.getDaySlots(doctorId, date), [doctorId, date]);

  if (doctor.loading && !doctor.data) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-10 sm:px-6">
        <LoadingState lines={4} label="Loading doctor profile" />
      </div>
    );
  }

  const d = doctor.data;
  if (!d) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-10 sm:px-6">
        <EmptyState
          icon={CalendarX}
          title="Doctor profile not found"
          description="This profile may have been deactivated or the link is incorrect."
          action={
            <Link to="/doctors" className="font-semibold text-primary hover:text-primary-hover">
              Back to search
            </Link>
          }
        />
      </div>
    );
  }

  const saved = !!patient.data?.savedDoctorIds.includes(d.id);
  const bookHref = `/book?doctor=${d.id}&date=${date}&time=${time}`;
  const upcomingUnavailable = d.unavailableDates.filter((iso) => iso >= todayISO()).sort();

  async function toggleSave() {
    if (!user) {
      navigate("/login", { state: { from: location.pathname } });
      return;
    }
    if (user.role !== "patient") return;
    const nowSaved = await api.toggleSavedDoctor(user.id, d!.id);
    toast(nowSaved ? `${d!.name} saved to your doctors.` : `${d!.name} removed from saved doctors.`, "info");
  }

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:py-10">
      <Link to="/doctors" className="inline-flex items-center gap-1.5 rounded-md text-sm font-medium text-muted hover:text-ink">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to search
      </Link>

      <div role="note" className="mt-5 flex gap-3 rounded-xl border border-blue-200 bg-primary-soft px-4 py-3 text-sm text-blue-900">
        <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <p>
          <strong className="font-semibold">Sample profile.</strong> This doctor is a synthetic demonstration profile and
          does not represent a real practitioner.
        </p>
      </div>

      <section className="mt-6 rounded-2xl border border-line bg-white p-6 shadow-sm sm:p-8">
        <div className="flex flex-col gap-6 md:flex-row md:items-center">
          <Avatar name={d.name} tone={d.tone} size="xl" />
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">{d.name}</h1>
            <p className="mt-1 text-base font-medium text-primary">{d.specialization}</p>
            <ul className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted">
              <li className="flex items-center gap-1.5">
                <Briefcase className="h-4 w-4" aria-hidden="true" /> {d.experienceYears} years experience
              </li>
              <li className="flex items-center gap-1.5">
                <Star className="h-4 w-4 fill-amber-400 text-amber-400" aria-hidden="true" />
                {d.reviewCount > 0 ? `${d.rating.toFixed(1)} (${d.reviewCount} reviews)` : "New sample profile"}
              </li>
              <li className="flex items-center gap-1.5">
                <Languages className="h-4 w-4" aria-hidden="true" /> {d.languages.join(", ")}
              </li>
              <li className="flex items-center gap-1.5">
                <MapPin className="h-4 w-4" aria-hidden="true" /> {d.location}
              </li>
            </ul>
          </div>
          <Button
            variant="outline"
            onClick={toggleSave}
            aria-pressed={saved}
            icon={<Heart className={cn("h-4 w-4", saved && "fill-rose-500 text-rose-500")} aria-hidden="true" />}
            className="shrink-0"
          >
            {!user ? "Sign in to save" : saved ? "Saved" : "Save doctor"}
          </Button>
        </div>
      </section>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Panel title="About">
            <p className="leading-relaxed text-slate-600">{d.bio}</p>
          </Panel>

          <Panel title="Contact">
            <ul className="grid gap-3 text-sm sm:grid-cols-2">
              <li className="flex items-center gap-3 text-ink">
                <Mail className="h-4 w-4 text-muted" aria-hidden="true" />
                <a href={`mailto:${d.email}`} className="rounded-md hover:text-primary hover:underline">
                  {d.email}
                </a>
              </li>
              <li className="flex items-center gap-3 text-ink">
                <Phone className="h-4 w-4 text-muted" aria-hidden="true" />
                <a href={`tel:${d.phone.replace(/\s/g, "")}`} className="rounded-md hover:text-primary hover:underline">
                  {d.phone}
                </a>
              </li>
              <li className="flex items-center gap-3 text-ink sm:col-span-2">
                <MapPin className="h-4 w-4 text-muted" aria-hidden="true" />
                {d.location}
              </li>
            </ul>
          </Panel>

          <Panel title="Availability schedule">
            <p className="mb-4 text-sm text-muted">Appointments last {d.slotMinutes} minutes.</p>
            <dl className="divide-y divide-line">
              {WEEK_ORDER.map((dow) => {
                const day = d.availability.find((a) => a.day === dow);
                return (
                  <div key={dow} className="flex items-center justify-between py-3 text-sm">
                    <dt className="font-medium text-ink">{WEEKDAY_LONG[dow]}</dt>
                    <dd className={day?.enabled ? "font-medium text-teal-800" : "text-muted"}>
                      {day?.enabled ? `${formatTime(day.start)} – ${formatTime(day.end)}` : "Not in clinic"}
                    </dd>
                  </div>
                );
              })}
            </dl>
            {upcomingUnavailable.length > 0 && (
              <div className="mt-5 rounded-xl bg-slate-50 p-4">
                <p className="text-sm font-semibold text-ink">Unavailable dates</p>
                <ul className="mt-2 flex flex-wrap gap-2">
                  {upcomingUnavailable.map((iso) => (
                    <li key={iso} className="rounded-full bg-white px-3 py-1 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-200">
                      {formatDateLong(iso)}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </Panel>
        </div>

        <aside className="lg:col-span-1">
          <div className="rounded-2xl border border-line bg-white p-6 shadow-sm lg:sticky lg:top-24">
            <h2 className="text-lg font-semibold text-ink">Available times</h2>
            <p className="mt-1 text-sm text-muted">Pick a day, then a time. You will confirm on the next step.</p>
            <div className="mt-5">
              <DatePicker
                label="Date"
                value={date}
                onChange={(iso) => {
                  setDate(iso);
                  setTime("");
                }}
              />
            </div>
            <div className="mt-6">
              <SlotGrid
                slots={slots.data}
                loading={slots.loading}
                selected={time}
                onSelect={setTime}
              />
            </div>
            <div className="mt-6 border-t border-line pt-5">
              <p className="mb-3 text-sm text-muted">
                {time ? (
                  <>
                    Selected: <span className="font-semibold text-ink">{formatDayShort(date)} at {formatTime(time)}</span>
                  </>
                ) : (
                  "No time selected yet"
                )}
              </p>
              <Button
                fullWidth
                size="lg"
                disabled={!time}
                onClick={() => {
                  if (!user) {
                    navigate("/login", { state: { from: bookHref } });
                    return;
                  }
                  navigate(bookHref);
                }}
              >
                {user ? "Book appointment" : "Sign in to book"}
              </Button>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
