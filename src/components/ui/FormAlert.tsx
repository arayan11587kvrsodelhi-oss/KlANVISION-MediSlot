import { AlertCircle } from "lucide-react";

interface FormAlertProps {
  message: string;
  tone?: "error" | "info";
}

/** Inline form-level message used above submit buttons. */
export function FormAlert({ message, tone = "error" }: FormAlertProps) {
  const styles =
    tone === "error"
      ? "border-red-200 bg-red-50 text-red-700"
      : "border-blue-200 bg-primary-soft text-primary";

  return (
    <div role="alert" className={`flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-sm ${styles}`}>
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <span>{message}</span>
    </div>
  );
}
