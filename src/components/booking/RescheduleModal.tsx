import { useEffect, useState } from "react";
import type { Appointment, SlotInfo } from "@/types";
import { addDays, todayISO } from "@/lib/date";
import { api } from "@/services/api";
import { useAsync } from "@/hooks/useAsync";
import { useToast } from "@/context/ToastContext";
import { Button } from "@/components/ui/Button";
import { DatePicker } from "@/components/ui/DatePicker";
import { Modal } from "@/components/ui/Modal";
import { SlotGrid } from "./SlotGrid";

interface RescheduleModalProps {
  appointment: Appointment | null;
  onClose: () => void;
  onDone: () => void;
}

export function RescheduleModal({ appointment, onClose, onDone }: RescheduleModalProps) {
  const toast = useToast();
  const [date, setDate] = useState(addDays(todayISO(), 1));
  const [time, setTime] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const appointmentId = appointment?.id ?? "";
  const doctorId = appointment?.doctorId ?? "";

  useEffect(() => {
    setDate(addDays(todayISO(), 1));
    setTime("");
    setError("");
  }, [appointmentId]);

  const slots = useAsync<SlotInfo[]>(
    () => (appointmentId && date ? api.getDaySlots(doctorId, date) : Promise.resolve([])),
    [appointmentId, doctorId, date],
  );

  const chosen = slots.data?.find((s) => s.time === time && s.available);

  async function save() {
    if (!appointment || !chosen) {
      setError("Select an available time to continue.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      await api.rescheduleAppointment(appointment.id, date, time);
      toast("Appointment rescheduled.", "success");
      onDone();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reschedule. Please try again.");
      slots.reload();
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open={!!appointment}
      onClose={onClose}
      title="Reschedule appointment"
      description="Pick a new date and time. The original slot is released immediately."
      size="lg"
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={saving}>
            Keep current time
          </Button>
          <Button onClick={save} loading={saving} disabled={!chosen}>
            Confirm new time
          </Button>
        </>
      }
    >
      <div className="space-y-6">
        <DatePicker
          label="New date"
          value={date}
          onChange={(iso) => {
            setDate(iso);
            setTime("");
          }}
        />
        <div>
          <p className="mb-2 text-sm font-medium text-ink">Available times</p>
          <SlotGrid slots={slots.data} loading={slots.loading} selected={time} onSelect={setTime} />
        </div>
        {error && (
          <p role="alert" className="rounded-xl bg-red-50 px-4 py-3 text-sm font-medium text-red-700">
            {error}
          </p>
        )}
      </div>
    </Modal>
  );
}
