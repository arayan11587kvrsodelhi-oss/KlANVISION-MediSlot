import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { SearchX } from "lucide-react";
import { SPECIALIZATIONS, type DoctorListItem } from "@/types";
import { api } from "@/services/api";
import { addDays, todayISO } from "@/lib/date";
import { useAsync } from "@/hooks/useAsync";
import { Button } from "@/components/ui/Button";
import { DoctorCard } from "@/components/ui/DoctorCard";
import { EmptyState } from "@/components/ui/EmptyState";
import { Input } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Select } from "@/components/ui/Select";

const EXPERIENCE_OPTIONS = [
  { value: "any", label: "Any experience" },
  { value: "0-5", label: "Up to 5 years" },
  { value: "6-10", label: "6 to 10 years" },
  { value: "11+", label: "11 years or more" },
];

function matchesExperience(years: number, band: string): boolean {
  if (band === "0-5") return years <= 5;
  if (band === "6-10") return years >= 6 && years <= 10;
  if (band === "11+") return years >= 11;
  return true;
}

export function DoctorSearchPage() {
  const [params] = useSearchParams();
  const [query, setQuery] = useState(params.get("q") ?? "");
  const [specialty, setSpecialty] = useState(params.get("specialty") ?? "");
  const [experience, setExperience] = useState("any");
  const [soonOnly, setSoonOnly] = useState(false);
  const directory = useAsync<DoctorListItem[]>(() => api.getDoctorDirectory(), []);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    const weekLimit = addDays(todayISO(), 7);
    return (directory.data ?? [])
      .filter(({ doctor: d, nextAvailable }) => {
        if (q && ![d.name, d.specialization, d.location].some((v) => v.toLowerCase().includes(q))) return false;
        if (specialty && d.specialization !== specialty) return false;
        if (!matchesExperience(d.experienceYears, experience)) return false;
        if (soonOnly && !(nextAvailable && nextAvailable.date <= weekLimit)) return false;
        return true;
      })
      .sort((a, b) => {
        const ka = a.nextAvailable ? `${a.nextAvailable.date}${a.nextAvailable.time}` : "9999";
        const kb = b.nextAvailable ? `${b.nextAvailable.date}${b.nextAvailable.time}` : "9999";
        return ka.localeCompare(kb);
      });
  }, [directory.data, query, specialty, experience, soonOnly]);

  const filtersActive = query !== "" || specialty !== "" || experience !== "any" || soonOnly;

  function clearFilters() {
    setQuery("");
    setSpecialty("");
    setExperience("any");
    setSoonOnly(false);
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink sm:text-3xl">Find a doctor</h1>
        <p className="mt-1 text-muted">Browse sample doctor profiles and check current demo availability before booking.</p>
      </div>

      <section aria-label="Search filters" className="grid gap-4 rounded-2xl border border-line bg-white p-5 shadow-sm md:grid-cols-2 xl:grid-cols-[1.4fr_1fr_1fr]">
        <Input label="Search by name" placeholder="Doctor name, specialization or clinic" value={query} onChange={(e) => setQuery(e.target.value)} />
        <Select label="Specialization" value={specialty} onChange={(e) => setSpecialty(e.target.value)}>
          <option value="">All specializations</option>
          {SPECIALIZATIONS.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        <Select label="Experience" value={experience} onChange={(e) => setExperience(e.target.value)}>
          {EXPERIENCE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
        <div className="flex flex-col gap-3 border-t border-line pt-4 sm:flex-row sm:items-center sm:justify-between md:col-span-2 xl:col-span-3">
          <label className="flex min-h-11 cursor-pointer items-center gap-3 text-sm font-medium text-ink">
            <input
              type="checkbox"
              checked={soonOnly}
              onChange={(e) => setSoonOnly(e.target.checked)}
              className="h-5 w-5 rounded border-slate-300 text-primary focus:ring-primary"
            />
            Available within the next 7 days
          </label>
          <Button variant="ghost" size="sm" onClick={clearFilters} disabled={!filtersActive} className="self-start sm:self-auto">
            Clear filters
          </Button>
        </div>
      </section>

      {directory.loading && !directory.data && <LoadingState lines={4} label="Loading doctors" />}
      {directory.error && (
        <p role="alert" className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700">
          {directory.error}
        </p>
      )}

      {directory.data && (
        <>
          <p className="text-sm text-muted" aria-live="polite">
            <span className="font-semibold text-ink">{results.length}</span> sample {results.length === 1 ? "doctor" : "doctors"} match your search.
          </p>
          {results.length > 0 ? (
            <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
              {results.map((item) => (
                <DoctorCard key={item.doctor.id} item={item} />
              ))}
            </div>
          ) : (
            <EmptyState
              icon={SearchX}
              title="No doctors match these filters"
              description="Try a different name or specialization, or widen the experience range."
              action={
                <Button variant="outline" onClick={clearFilters}>
                  Clear all filters
                </Button>
              }
            />
          )}
        </>
      )}

      <p className="text-xs text-muted">Doctor profiles on this page are synthetic samples created for demonstration.</p>
    </div>
  );
}
