import { useId } from "react";
import { addDays, formatDateLong, parseISODate, todayISO, toISODate } from "@/lib/date";
import { cn } from "@/utils/cn";
import { Input } from "./Input";

interface DatePickerProps {
  label: string;
  value: string;
  onChange: (iso: string) => void;
  days?: number;
  error?: string;
  hint?: string;
  disabledDate?: (iso: string) => boolean;
}

/** Quick-pick strip of upcoming days plus a native date field for later dates. */
export function DatePicker({ label, value, onChange, days = 14, error, hint, disabledDate }: DatePickerProps) {
  const groupId = useId();
  const today = todayISO();
  const strip = Array.from({ length: days }, (_, i) => addDays(today, i));
  const inStrip = strip.includes(value);

  return (
    <div>
      <p id={groupId} className="mb-1.5 text-sm font-medium text-ink">
        {label}
      </p>
      <div role="radiogroup" aria-labelledby={groupId} className="-mx-1 flex gap-2 overflow-x-auto px-1 pb-1">
        {strip.map((iso) => {
          const d = parseISODate(iso);
          const selected = iso === value;
          const off = disabledDate?.(iso) ?? false;
          return (
            <button
              key={iso}
              type="button"
              role="radio"
              aria-checked={selected}
              aria-label={`${formatDateLong(iso)}${off ? ", unavailable" : ""}`}
              disabled={off}
              onClick={() => onChange(iso)}
              className={cn(
                "flex w-[68px] shrink-0 flex-col items-center rounded-xl border px-2 py-2.5 transition-colors disabled:cursor-not-allowed disabled:opacity-40",
                selected
                  ? "border-primary bg-primary text-white shadow-sm"
                  : "border-line bg-white text-ink hover:border-primary/50 hover:bg-primary-soft",
              )}
            >
              <span className={cn("text-xs font-medium", selected ? "text-blue-100" : "text-muted")}>
                {d.toLocaleDateString("en-US", { weekday: "short" })}
              </span>
              <span className="text-lg font-semibold leading-tight">{d.getDate()}</span>
              <span className={cn("text-xs", selected ? "text-blue-100" : "text-muted")}>
                {d.toLocaleDateString("en-US", { month: "short" })}
              </span>
            </button>
          );
        })}
      </div>
      <div className="mt-3">
        <Input
          label="Or choose another date"
          type="date"
          value={inStrip ? "" : value}
          min={today}
          max={toISODate(new Date(Date.now() + 120 * 86_400_000))}
          onChange={(e) => e.target.value && onChange(e.target.value)}
          error={error}
          hint={hint ?? `Selected: ${formatDateLong(value)}`}
        />
      </div>
    </div>
  );
}
