import { CalendarClock, CircleCheck, CircleX, RotateCw, type LucideIcon } from "lucide-react";
import type { AppointmentStatus } from "@/types";
import { cn } from "@/utils/cn";

/** Status colours are paired with an icon and a text label so meaning never relies on colour alone. */
export const STATUS_META: Record<AppointmentStatus, { className: string; icon: LucideIcon; description: string }> = {
  Scheduled: { className: "bg-blue-50 text-blue-700 ring-blue-200", icon: CalendarClock, description: "Confirmed and upcoming" },
  Completed: { className: "bg-green-50 text-green-700 ring-green-200", icon: CircleCheck, description: "Visit finished" },
  Cancelled: { className: "bg-red-50 text-red-700 ring-red-200", icon: CircleX, description: "No longer taking place" },
  Rescheduled: { className: "bg-amber-50 text-amber-800 ring-amber-300", icon: RotateCw, description: "Moved to a new time" },
};

export function StatusBadge({ status, className }: { status: AppointmentStatus; className?: string }) {
  const meta = STATUS_META[status];
  const Icon = meta.icon;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset",
        meta.className,
        className,
      )}
    >
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
      {status}
    </span>
  );
}
