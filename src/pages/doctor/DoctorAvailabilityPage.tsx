import { useEffect, useMemo, useState } from "react";
import { CalendarOff, Plus, Save, X } from "lucide-react";
import { api } from "@/services/api";
import { useAuth } from "@/hooks/useAuth";
import { useAsync } from "@/hooks/useAsync";
import { useToast } from "@/context/ToastContext";
import type { DayAvailability, Doctor } from "@/types";
import { addDays, formatDayShort, formatTime, parseISODate, timeToMinutes, todayISO, TIME_OPTIONS, WEEK_ORDER, WEEKDAY_LONG } from "@/lib/date";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Select } from "@/components/ui/Select";
import { cn } from "@/utils/cn";

const SLOT_OPTIONS = [15, 20, 30, 45, 60];
const DAY_START = 360; // 06:00
const DAY_SPAN = 900; // 06:00 – 21:00

function countSlots(day: DayAvailability, slotMinutes: number): number {
  const span = timeToMinutes(day.end) - timeToMinutes(day.start);
  return span > 0 ? Math.floor(span / slotMinutes) : 0;
}

export function DoctorAvailabilityPage() {
  const { user } = useAuth();
  const doctorId = user?.id ?? "";
  const toast = useToast();
  const doctor = useAsync<Doctor | null>(() => api.getDoctor(doctorId), [doctorId]);

  const [days, setDays] = useState<DayAvailability[]>([]);
  const [slotMinutes, setSlotMinutes] = useState(30);
  const [unavailable, setUnavailable] = useState<string[]>([]);
  const [newDate, setNewDate] = useState("");
  const [newDateError, setNewDateError] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (doctor.data) {
      setDays(doctor.data.availability);
      setSlotMinutes(doctor.data.slotMinutes);
      setUnavailable([...doctor.data.unavailableDates].sort());
      setDirty(false);
    }
    // Initialise the editor once per doctor so live store updates do not wipe unsaved edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doctor.data?.id]);

  const dayErrors = useMemo(() => {
    const errors: Record<number, string> = {};
    days.forEach((d) => {
      if (!d.enabled) return;
      const span = timeToMinutes(d.end) - timeToMinutes(d.start);
      if (span <= 0) errors[d.day] = "End time must be after the start time.";
      else if (span < slotMinutes) errors[d.day] = `This window must fit at least one ${slotMinutes}-minute slot.`;
    });
    return errors;
  }, [days, slotMinutes]);

  if (doctor.loading && !doctor.data) return <LoadingState lines={4} label="Loading availability" />;
  if (!doctor.data || days.length === 0) return null;

  const noWorkingDays = !days.some((d) => d.enabled);
  const hasErrors = Object.keys(dayErrors).length > 0 || noWorkingDays;

  function updateDay(dow: number, patch: Partial<DayAvailability>) {
    setDays((list) => list.map((d) => (d.day === dow ? { ...d, ...patch } : d)));
    setDirty(true);
  }

  function addUnavailable() {
    const today = todayISO();
    if (!newDate) return setNewDateError("Choose a date to block.");
    if (newDate < today) return setNewDateError("Choose today or a future date.");
    if (unavailable.includes(newDate)) return setNewDateError("This date is already blocked.");
    setUnavailable((list) => [...list, newDate].sort());
    setNewDate("");
    setNewDateError("");
    setDirty(true);
  }

  async function save() {
    if (hasErrors) return;
    setSaving(true);
    try {
      await api.saveDoctorAvailability(doctorId, { availability: days, slotMinutes, unavailableDates: unavailable });
      setDirty(false);
      toast("Availability saved. Patients now see these times.", "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not save availability.", "error");
    } finally {
      setSaving(false);
    }
  }

  const preview = Array.from({ length: 7 }, (_, i) => addDays(todayISO(), i)).map((iso) => {
    const dow = parseISODate(iso).getDay();
    const cfg = days.find((d) => d.day === dow);
    if (unavailable.includes(iso)) return { iso, label: "Blocked", tone: "amber" as const };
    if (!cfg?.enabled || dayErrors[dow]) return { iso, label: "Closed", tone: "slate" as const };
    return { iso, label: `${countSlots(cfg, slotMinutes)} open slots`, tone: "teal" as const };
  });

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Availability</h1>
        <p className="mt-1 max-w-2xl text-muted">
          Set your weekly working hours, appointment length and any dates you cannot see patients. Patients can only book
          open slots inside these hours.
        </p>
      </header>

      <div className="grid gap-8 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <section aria-labelledby="weekly-heading" className="rounded-2xl border border-line bg-white p-5 shadow-sm sm:p-6">
            <h2 id="weekly-heading" className="text-lg font-semibold text-ink">
              Weekly schedule
            </h2>
            <div className="mt-2 flex justify-between pl-0 text-xs text-muted md:pl-[13.5rem]">
              <span>06:00</span>
              <span>12:00</span>
              <span>18:00</span>
              <span>21:00</span>
            </div>

            <ul className="mt-3 divide-y divide-line">
              {WEEK_ORDER.map((dow) => {
                const day = days.find((d) => d.day === dow)!;
                const error = dayErrors[dow];
                const left = ((timeToMinutes(day.start) - DAY_START) / DAY_SPAN) * 100;
                const width = ((timeToMinutes(day.end) - timeToMinutes(day.start)) / DAY_SPAN) * 100;
                return (
                  <li key={dow} className="py-4">
                    <div className="grid gap-3 md:grid-cols-[13.5rem_1fr] md:items-center md:gap-6">
                      <label className="flex min-h-11 cursor-pointer items-center gap-3">
                        <input
                          type="checkbox"
                          checked={day.enabled}
                          onChange={(e) => updateDay(dow, { enabled: e.target.checked })}
                          aria-label={`Working on ${WEEKDAY_LONG[dow]}`}
                          className="h-5 w-5 rounded border-slate-300 accent-primary focus:ring-primary"
                        />
                        <span className={cn("font-medium", day.enabled ? "text-ink" : "text-muted")}>{WEEKDAY_LONG[dow]}</span>
                      </label>
                      <div className="grid grid-cols-2 gap-3">
                        <Select label={`${WEEKDAY_LONG[dow]} start`} value={day.start} disabled={!day.enabled} onChange={(e) => updateDay(dow, { start: e.target.value })}>
                          {TIME_OPTIONS.slice(0, -1).map((t) => (
                            <option key={t} value={t}>
                              {formatTime(t)}
                            </option>
                          ))}
                        </Select>
                        <Select label={`${WEEKDAY_LONG[dow]} end`} value={day.end} disabled={!day.enabled} onChange={(e) => updateDay(dow, { end: e.target.value })} error={error}>
                          {TIME_OPTIONS.slice(1).map((t) => (
                            <option key={t} value={t}>
                              {formatTime(t)}
                            </option>
                          ))}
                        </Select>
                      </div>
                    </div>
                    <div className="mt-3 md:pl-[13.5rem]">
                      <div className="relative h-2.5 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
                        {day.enabled && width > 0 && (
                          <div className="absolute inset-y-0 rounded-full bg-primary" style={{ left: `${left}%`, width: `${width}%` }} />
                        )}
                      </div>
                      <p className="mt-1.5 text-xs text-muted">
                        {!day.enabled
                          ? "Not working. Patients cannot book on this day."
                          : error
                            ? "Adjust the hours to continue."
                            : `${countSlots(day, slotMinutes)} bookable ${slotMinutes}-minute slots`}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ul>
            {noWorkingDays && (
              <p role="alert" className="mt-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700">
                Enable at least one working day so patients can book appointments.
              </p>
            )}
          </section>

          <section aria-labelledby="length-heading" className="rounded-2xl border border-line bg-white p-5 shadow-sm sm:p-6">
            <h2 id="length-heading" className="text-lg font-semibold text-ink">
              Appointment length
            </h2>
            <div className="mt-4 max-w-xs">
              <Select
                label="Slot duration"
                value={slotMinutes}
                hint="Each booking reserves one slot of this length."
                onChange={(e) => {
                  setSlotMinutes(Number(e.target.value));
                  setDirty(true);
                }}
              >
                {SLOT_OPTIONS.map((m) => (
                  <option key={m} value={m}>
                    {m} minutes
                  </option>
                ))}
              </Select>
            </div>
          </section>

          <section aria-labelledby="unavailable-heading" className="rounded-2xl border border-line bg-white p-5 shadow-sm sm:p-6">
            <h2 id="unavailable-heading" className="text-lg font-semibold text-ink">
              Unavailable dates
            </h2>
            <p className="mt-1 text-sm text-muted">Block leave, conferences or other days you will not see patients.</p>
            <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="flex-1">
                <Input
                  label="Date to block"
                  type="date"
                  min={todayISO()}
                  value={newDate}
                  onChange={(e) => {
                    setNewDate(e.target.value);
                    setNewDateError("");
                  }}
                  error={newDateError || undefined}
                />
              </div>
              <Button variant="outline" onClick={addUnavailable} icon={<Plus className="h-4 w-4" aria-hidden="true" />} className="sm:mb-px">
                Add date
              </Button>
            </div>
            {unavailable.length > 0 ? (
              <ul className="mt-5 flex flex-wrap gap-2" aria-label="Blocked dates">
                {unavailable.map((iso) => (
                  <li key={iso} className="flex items-center gap-1.5 rounded-full bg-amber-50 py-1 pl-3 pr-1 text-sm font-medium text-amber-900 ring-1 ring-inset ring-amber-300">
                    {formatDayShort(iso)}
                    <button
                      type="button"
                      aria-label={`Remove ${formatDayShort(iso)}`}
                      onClick={() => {
                        setUnavailable((list) => list.filter((d) => d !== iso));
                        setDirty(true);
                      }}
                      className="flex h-7 w-7 items-center justify-center rounded-full text-amber-900 hover:bg-amber-100"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-5 flex items-center gap-2 text-sm text-muted">
                <CalendarOff className="h-4 w-4" aria-hidden="true" /> No blocked dates.
              </p>
            )}
          </section>

          <div className="sticky bottom-4 flex flex-col gap-3 rounded-2xl border border-line bg-white p-4 shadow-md sm:flex-row sm:items-center sm:justify-between">
            <p className="text-sm font-medium text-ink" aria-live="polite">
              {dirty ? "You have unsaved changes." : "All changes are saved."}
            </p>
            <Button onClick={save} disabled={!dirty || hasErrors} loading={saving} icon={<Save className="h-4 w-4" aria-hidden="true" />}>
              Save availability
            </Button>
          </div>
        </div>

        <aside className="lg:col-span-1">
          <section aria-labelledby="preview-heading" className="rounded-2xl border border-line bg-white p-5 shadow-sm lg:sticky lg:top-24">
            <h2 id="preview-heading" className="text-lg font-semibold text-ink">
              Next 7 days
            </h2>
            <p className="mt-1 text-sm text-muted">Preview of what patients will see before you save.</p>
            <ul className="mt-4 divide-y divide-line">
              {preview.map((p) => (
                <li key={p.iso} className="flex items-center justify-between py-3 text-sm">
                  <span className="font-medium text-ink">{formatDayShort(p.iso)}</span>
                  <span
                    className={cn(
                      "rounded-full px-2.5 py-1 text-xs font-semibold",
                      p.tone === "teal" && "bg-teal-soft text-teal-800",
                      p.tone === "amber" && "bg-amber-50 text-amber-900",
                      p.tone === "slate" && "bg-slate-100 text-slate-600",
                    )}
                  >
                    {p.label}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}
