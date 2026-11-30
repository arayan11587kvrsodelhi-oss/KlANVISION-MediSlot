import { CalendarX, Check } from "lucide-react";
import type { SlotInfo } from "@/types";
import { formatTime } from "@/lib/date";
import { cn } from "@/utils/cn";
import { EmptyState } from "@/components/ui/EmptyState";
import { LoadingState } from "@/components/ui/LoadingState";

interface SlotGridProps {
  slots?: SlotInfo[];
  loading?: boolean;
  selected?: string;
  onSelect: (time: string) => void;
  emptyTitle?: string;
  emptyDescription?: string;
}

/** Time-slot picker. Unavailable slots are disabled and labelled, not just greyed out. */
export function SlotGrid({ slots, loading, selected, onSelect, emptyTitle, emptyDescription }: SlotGridProps) {
  if (loading && !slots) return <LoadingState lines={2} label="Loading available times" />;
  if (!slots || slots.length === 0) {
    return (
      <EmptyState
        icon={CalendarX}
        title={emptyTitle ?? "No availability on this day"}
        description={emptyDescription ?? "The doctor is not working on this date. Choose another day to see open times."}
      />
    );
  }

  const openCount = slots.filter((s) => s.available).length;

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted">
        <span className="flex items-center gap-1.5">
          <span className="h-3 w-3 rounded border border-slate-400 bg-white" aria-hidden="true" /> Available
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-3 w-3 rounded bg-primary" aria-hidden="true" /> Selected
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-3 w-3 rounded border border-dashed border-slate-400 bg-slate-100" aria-hidden="true" /> Booked or passed
        </span>
        <span className="ml-auto font-medium text-ink">{openCount} open</span>
      </div>
      <div role="radiogroup" aria-label="Available time slots" className="grid grid-cols-3 gap-2 sm:grid-cols-4 xl:grid-cols-5">
        {slots.map((slot) => {
          const isSelected = slot.time === selected;
          return (
            <button
              key={slot.time}
              type="button"
              role="radio"
              aria-checked={isSelected}
              aria-label={`${formatTime(slot.time)}${slot.available ? "" : ", unavailable"}`}
              disabled={!slot.available}
              onClick={() => onSelect(slot.time)}
              className={cn(
                "flex min-h-11 flex-col items-center justify-center gap-0.5 rounded-xl border px-2 py-2 text-sm font-semibold transition-colors",
                isSelected && "border-primary bg-primary text-white shadow-sm",
                !isSelected && slot.available && "border-line bg-white text-ink hover:border-primary hover:bg-primary-soft",
                !slot.available && "cursor-not-allowed border-dashed border-slate-300 bg-slate-100 text-slate-500",
              )}
            >
              <span className="flex items-center gap-1">
                {isSelected && <Check className="h-3.5 w-3.5" aria-hidden="true" />}
                <span className={cn(!slot.available && "line-through")}>{formatTime(slot.time)}</span>
              </span>
              {!slot.available && (
                <span className="text-[11px] font-medium">{slot.reason === "past" ? "Passed" : "Booked"}</span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
