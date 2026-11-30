import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import type { ToastItem } from "@/types";
import { cn } from "@/utils/cn";

const STYLES = {
  success: { cls: "border-teal-200 bg-white", icon: CheckCircle2, iconCls: "text-teal" },
  error: { cls: "border-red-200 bg-white", icon: AlertCircle, iconCls: "text-red-600" },
  info: { cls: "border-blue-200 bg-white", icon: Info, iconCls: "text-primary" },
} as const;

interface ToastNotificationProps {
  toast: ToastItem;
  onDismiss: () => void;
}

export function ToastNotification({ toast, onDismiss }: ToastNotificationProps) {
  const style = STYLES[toast.tone];
  const Icon = style.icon;
  return (
    <div
      role={toast.tone === "error" ? "alert" : "status"}
      className={cn(
        "animate-toast-in pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-xl border px-4 py-3 shadow-lg",
        style.cls,
      )}
    >
      <Icon className={cn("mt-0.5 h-5 w-5 shrink-0", style.iconCls)} aria-hidden="true" />
      <p className="flex-1 text-sm font-medium text-ink">{toast.message}</p>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Dismiss notification"
        className="-m-1 rounded-md p-1 text-muted hover:bg-slate-100 hover:text-ink"
      >
        <X className="h-4 w-4" aria-hidden="true" />
      </button>
    </div>
  );
}
