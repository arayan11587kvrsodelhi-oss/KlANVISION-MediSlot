import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ArrowRight, CalendarCheck, CheckCircle2, Clock, ListChecks, Search, Stethoscope, Users } from "lucide-react";
import { SPECIALIZATIONS } from "@/types";
import { api } from "@/services/api";
import { useAsync } from "@/hooks/useAsync";
import { Avatar } from "@/components/ui/Avatar";
import { Button, buttonClasses } from "@/components/ui/Button";
import { Select } from "@/components/ui/Select";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Input } from "@/components/ui/Input";

const PREVIEW_SLOTS = [
  { time: "09:00", state: "booked" },
  { time: "09:30", state: "open" },
  { time: "10:00", state: "selected" },
  { time: "10:30", state: "open" },
  { time: "11:00", state: "booked" },
  { time: "11:30", state: "open" },
] as const;

const STEPS = [
  { icon: Search, title: "Find the right doctor", text: "Search by name or specialization, then compare experience, location and next availability." },
  { icon: Clock, title: "Pick a time that works", text: "Available slots reflect the current demo schedule and existing sample bookings." },
  { icon: ListChecks, title: "Confirm and manage", text: "Get a clear confirmation, track its status, and reschedule or cancel within the policy window." },
];

export function LandingPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [specialty, setSpecialty] = useState("");
  const doctors = useAsync(() => api.getDoctors(), []);

  useEffect(() => {
    const target = (location.state as { scrollTo?: string } | null)?.scrollTo;
    if (target) document.getElementById(target)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [location.key, location.state]);

  const activeDoctors = useMemo(() => (doctors.data ?? []).filter((d) => d.active), [doctors.data]);
  const counts = useMemo(() => {
    const map: Record<string, number> = {};
    activeDoctors.forEach((d) => {
      map[d.specialization] = (map[d.specialization] ?? 0) + 1;
    });
    return map;
  }, [activeDoctors]);

  function onSearch(e: FormEvent) {
    e.preventDefault();
    const params = new URLSearchParams();
    if (query.trim()) params.set("q", query.trim());
    if (specialty) params.set("specialty", specialty);
    const qs = params.toString();
    navigate(qs ? `/doctors?${qs}` : "/doctors");
  }

  return (
    <div>
      {/* Hero */}
      <section className="mx-auto grid max-w-6xl items-center gap-12 px-4 py-14 sm:px-6 lg:grid-cols-2 lg:py-20">
        <div>
          <p className="inline-flex items-center gap-2 rounded-full border border-line bg-white px-3 py-1 text-xs font-medium text-muted">
            <span className="h-1.5 w-1.5 rounded-full bg-teal" aria-hidden="true" />
            Demonstration environment with synthetic data
          </p>
          <h1 className="mt-6 text-4xl font-bold leading-[1.1] tracking-tight text-ink sm:text-5xl lg:text-6xl">
            Healthcare Appointments, <span className="text-primary">Made Simpler.</span>
          </h1>
          <p className="mt-5 max-w-xl text-lg leading-relaxed text-muted">
            MediSlot connects patients, doctors and administrators in one clear workflow: find a specialist, book an
            open slot, and keep every appointment status up to date.
          </p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <Link to="/doctors" className={buttonClasses("primary", "lg")}>
              Find a Doctor <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
            <Link to="/register?role=doctor" className={buttonClasses("outline", "lg")}>
              Join as a Doctor
            </Link>
          </div>
          <ul className="mt-8 grid gap-2.5 text-sm text-slate-600 sm:grid-cols-2">
            {["Demo slot availability", "Clear status tracking", "Reschedule in a few taps", "Patient, doctor and admin views"].map((item) => (
              <li key={item} className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-teal" aria-hidden="true" />
                {item}
              </li>
            ))}
          </ul>
        </div>

        <div aria-label="Illustrative booking preview" className="rounded-2xl border border-line bg-white p-6 shadow-sm">
          <div className="flex items-center justify-between gap-3">
            <p className="text-sm font-medium text-muted">Booking preview</p>
            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">Illustrative only</span>
          </div>
          <div className="mt-5 flex items-center gap-4">
            <Avatar name="Elena Marsh" tone="blue" size="lg" />
            <div>
              <p className="font-semibold text-ink">Dr. Elena Marsh</p>
              <p className="text-sm text-primary">Cardiology · 14 years experience</p>
              <p className="text-xs text-muted">Sample profile</p>
            </div>
          </div>
          <p className="mt-6 text-sm font-medium text-ink">Choose a time</p>
          <div className="mt-3 grid grid-cols-3 gap-2">
            {PREVIEW_SLOTS.map((slot) => (
              <div
                key={slot.time}
                className={
                  slot.state === "selected"
                    ? "rounded-xl bg-primary px-2 py-2.5 text-center text-sm font-semibold text-white"
                    : slot.state === "booked"
                      ? "rounded-xl border border-dashed border-slate-300 bg-slate-100 px-2 py-2.5 text-center text-sm text-slate-500 line-through"
                      : "rounded-xl border border-line bg-white px-2 py-2.5 text-center text-sm font-semibold text-ink"
                }
              >
                {slot.time}
              </div>
            ))}
          </div>
          <div className="mt-6 flex items-center justify-between rounded-xl bg-primary-soft px-4 py-3">
            <span className="text-sm font-medium text-ink">Appointment status</span>
            <StatusBadge status="Scheduled" />
          </div>
        </div>
      </section>

      {/* Doctor search module */}
      <section aria-labelledby="search-heading" className="mx-auto max-w-6xl px-4 sm:px-6">
        <form onSubmit={onSearch} className="grid gap-4 rounded-2xl border border-line bg-white p-5 shadow-sm md:grid-cols-[1.4fr_1fr_auto] md:items-end md:p-6">
          <div className="md:col-span-3">
            <h2 id="search-heading" className="text-lg font-semibold text-ink">
              Search doctors
            </h2>
            <p className="text-sm text-muted">Use a doctor's name or a condition-related keyword.</p>
          </div>
          <Input
            label="Doctor name or keyword"
            placeholder="e.g. Marsh, heart, skin"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <Select label="Specialization" value={specialty} onChange={(e) => setSpecialty(e.target.value)}>
            <option value="">All specializations</option>
            {SPECIALIZATIONS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </Select>
          <Button type="submit" size="md" icon={<Search className="h-4 w-4" aria-hidden="true" />} className="w-full md:w-auto">
            Search
          </Button>
        </form>
      </section>

      {/* Specializations */}
      <section aria-labelledby="spec-heading" className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-end">
          <div>
            <h2 id="spec-heading" className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">
              Browse by specialization
            </h2>
            <p className="mt-2 text-muted">Sample doctors across {SPECIALIZATIONS.length} clinical areas.</p>
          </div>
          <p className="text-sm text-muted">{activeDoctors.length} sample profiles</p>
        </div>
        <ul className="mt-8 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {SPECIALIZATIONS.map((s) => (
            <li key={s}>
              <Link
                to={`/doctors?specialty=${encodeURIComponent(s)}`}
                className="flex h-full items-center justify-between gap-3 rounded-xl border border-line bg-white px-4 py-4 transition-colors hover:border-primary/40 hover:bg-primary-soft"
              >
                <span className="font-semibold text-ink">{s}</span>
                <span className="text-xs font-medium text-muted">{counts[s] ?? 0} doctors</span>
              </Link>
            </li>
          ))}
        </ul>
      </section>

      {/* How it works */}
      <section id="how-it-works" aria-labelledby="how-heading" className="scroll-mt-24 border-y border-line bg-white">
        <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
          <h2 id="how-heading" className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            How MediSlot Works
          </h2>
          <ol className="mt-10 grid gap-8 md:grid-cols-3">
            {STEPS.map((step, i) => {
              const Icon = step.icon;
              return (
                <li key={step.title} className="relative">
                  <div className="flex items-center gap-3">
                    <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary-soft text-primary">
                      <Icon className="h-5 w-5" aria-hidden="true" />
                    </span>
                    <span className="text-sm font-semibold text-muted">Step {i + 1}</span>
                  </div>
                  <h3 className="mt-4 text-lg font-semibold text-ink">{step.title}</h3>
                  <p className="mt-2 leading-relaxed text-muted">{step.text}</p>
                </li>
              );
            })}
          </ol>
        </div>
      </section>

      {/* Benefits */}
      <section aria-labelledby="benefits-heading" className="mx-auto max-w-6xl px-4 py-16 sm:px-6">
        <h2 id="benefits-heading" className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">
          Built for everyone in the care journey
        </h2>
        <div className="mt-10 grid gap-6 md:grid-cols-2">
          <div className="rounded-2xl border border-line bg-white p-7 shadow-sm">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-blue-50 text-primary">
              <Users className="h-5 w-5" aria-hidden="true" />
            </span>
            <h3 className="mt-5 text-xl font-semibold text-ink">For patients</h3>
            <ul className="mt-4 space-y-3 text-muted">
              {["Compare doctors by specialization, experience and availability", "Book only open times, with no double-booking", "See upcoming visits and full status history in one place", "Cancel or reschedule within the clinic's policy window"].map((b) => (
                <li key={b} className="flex gap-2.5">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                  {b}
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-2xl border border-line bg-white p-7 shadow-sm">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-teal-soft text-teal">
              <Stethoscope className="h-5 w-5" aria-hidden="true" />
            </span>
            <h3 className="mt-5 text-xl font-semibold text-ink">For doctors and clinics</h3>
            <ul className="mt-4 space-y-3 text-muted">
              {["Set working hours, slot length and unavailable dates", "See today's list and upcoming appointments at a glance", "Mark visits complete and reschedule with one action", "Give administrators a clear view of demand and status"].map((b) => (
                <li key={b} className="flex gap-2.5">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-teal" aria-hidden="true" />
                  {b}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      {/* CTA band */}
      <section className="mx-auto max-w-6xl px-4 pb-16 sm:px-6">
        <div className="flex flex-col items-start justify-between gap-6 rounded-2xl bg-ink px-6 py-10 text-white sm:flex-row sm:items-center sm:px-10">
          <div className="max-w-xl">
            <h2 className="text-2xl font-bold tracking-tight">Ready to see an open time?</h2>
            <p className="mt-2 text-slate-300">Browse sample doctors and their current demo availability, no account needed.</p>
          </div>
          <div className="flex flex-col gap-3 sm:flex-row">
            <Link to="/doctors" className={buttonClasses("primary", "lg")}>
              <CalendarCheck className="h-4 w-4" aria-hidden="true" /> Find a Doctor
            </Link>
            <Link to="/login" className={buttonClasses("outline", "lg", false, "border-slate-600 bg-transparent text-white hover:bg-slate-800 hover:text-white")}>
              Sign in
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
}
