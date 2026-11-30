
import {
  CalendarClock,
  CalendarDays,
  CalendarPlus,
  Clock,
  LayoutDashboard,
  Search,
  Stethoscope,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { Role } from "@/types";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
}

export const ROLE_LABEL: Record<Role, string> = {
  patient: "Patient",
  doctor: "Doctor",
  admin: "Administrator",
};

export const ROLE_HOME: Record<Role, string> = {
  patient: "/patient",
  doctor: "/doctor",
  admin: "/admin",
};

export const NAV_ITEMS: Record<Role, NavItem[]> = {
  patient: [
    {
      to: "/patient",
      label: "Dashboard",
      icon: LayoutDashboard,
      end: true,
    },
    {
      to: "/doctors",
      label: "Find a Doctor",
      icon: Search,
    },
    {
      to: "/book",
      label: "Book Appointment",
      icon: CalendarPlus,
    },
    {
      to: "/patient/appointments",
      label: "My Appointments",
      icon: CalendarDays,
    },
  ],

  doctor: [
    {
      to: "/doctor",
      label: "Dashboard",
      icon: LayoutDashboard,
      end: true,
    },
    {
      to: "/doctor/availability",
      label: "Availability",
      icon: Clock,
    },
  ],

  admin: [
    {
      to: "/admin",
      label: "Overview",
      icon: LayoutDashboard,
      end: true,
    },
    {
      to: "/admin/doctors",
      label: "Doctors",
      icon: Stethoscope,
    },
    {
      to: "/admin/patients",
      label: "Patients",
      icon: Users,
    },
    {
      to: "/admin/appointments",
      label: "Appointments",
      icon: CalendarClock,
    },
    {
      to: "/admin/doctor-applications",
      label: "Doctor Applications",
      icon: CalendarClock,
    },
  ],
};
