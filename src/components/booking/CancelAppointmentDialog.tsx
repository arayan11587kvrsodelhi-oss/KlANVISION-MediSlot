import { useState } from "react";
import type { Appointment } from "@/types";
import { api } from "@/services/api";
import { useToast } from "@/context/ToastContext";
import { ConfirmationDialog } from "@/components/ui/ConfirmationDialog";

interface CancelAppointmentDialogProps {
  appointment: Appointment | null;
  by: "patient" | "doctor" | "admin";
  onClose: () => void;
  onDone?: () => void;
}

export function CancelAppointmentDialog({ appointment, by, onClose, onDone }: CancelAppointmentDialogProps) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);

  async function confirm() {
    if (!appointment) return;
    setBusy(true);
    try {
      await api.cancelAppointment(appointment.id, by);
      toast("Appointment cancelled. The time slot has been released.", "info");
      onDone?.();
    } catch (err) {
      toast(err instanceof Error ? err.message : "Could not cancel the appointment.", "error");
    } finally {
      setBusy(false);
      onClose();
    }
  }

  return (
    <ConfirmationDialog
      open={!!appointment}
      title="Cancel this appointment?"
      message="The cancelled appointment stays in the status history, and the time slot becomes available to other patients."
      confirmLabel="Cancel appointment"
      cancelLabel="Keep appointment"
      loading={busy}
      onConfirm={confirm}
      onCancel={onClose}
    />
  );
}
