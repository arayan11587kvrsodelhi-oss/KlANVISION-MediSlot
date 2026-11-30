
import { Link, Route, Routes } from "react-router-dom";
import { SearchX } from "lucide-react";
import { ToastProvider } from "@/context/ToastContext";
import { PublicLayout } from "@/components/layout/PublicLayout";
import { SmartLayout } from "@/components/layout/SmartLayout";
import { RequireRole } from "@/components/layout/RequireRole";
import { EmptyState } from "@/components/ui/EmptyState";
import { buttonClasses } from "@/components/ui/Button";

import { LandingPage } from "@/pages/public/LandingPage";
import { ForgotPasswordPage, LoginPage, RegisterPage } from "@/pages/auth/AuthPages";

import { DoctorSearchPage } from "@/pages/patient/DoctorSearchPage";
import { DoctorProfilePage } from "@/pages/patient/DoctorProfilePage";
import { BookAppointmentPage } from "@/pages/patient/BookAppointmentPage";
import { PatientDashboardPage } from "@/pages/patient/PatientDashboardPage";
import { PatientAppointmentsPage } from "@/pages/patient/PatientAppointmentsPage";

import { DoctorDashboardPage } from "@/pages/doctor/DoctorDashboardPage";
import { DoctorAvailabilityPage } from "@/pages/doctor/DoctorAvailabilityPage";

import { AdminOverviewPage } from "@/pages/admin/AdminOverviewPage";
import { AdminDoctorApplicationsPage } from "@/pages/admin/AdminDoctorApplicationsPage";
import { AdminDoctorsPage } from "@/pages/admin/AdminDoctorsPage";
import { AdminPatientsPage } from "@/pages/admin/AdminPatientsPage";
import { AdminAppointmentsPage } from "@/pages/admin/AdminAppointmentsPage";

function NotFoundPage() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
      <EmptyState
        icon={SearchX}
        title="Page not found"
        description="The page you are looking for does not exist in this prototype."
        action={
          <Link to="/" className={buttonClasses("primary", "md")}>
            Back to home
          </Link>
        }
      />
    </div>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <Routes>
        <Route element={<PublicLayout />}>
          <Route index element={<LandingPage />} />
          <Route path="login" element={<LoginPage />} />
          <Route path="register" element={<RegisterPage />} />
          <Route path="forgot-password" element={<ForgotPasswordPage />} />
        </Route>

        <Route element={<SmartLayout />}>
          <Route path="doctors" element={<DoctorSearchPage />} />
          <Route path="doctors/:doctorId" element={<DoctorProfilePage />} />

          <Route
            path="book"
            element={
              <RequireRole role="patient">
                <BookAppointmentPage />
              </RequireRole>
            }
          />
          <Route
            path="patient"
            element={
              <RequireRole role="patient">
                <PatientDashboardPage />
              </RequireRole>
            }
          />
          <Route
            path="patient/appointments"
            element={
              <RequireRole role="patient">
                <PatientAppointmentsPage />
              </RequireRole>
            }
          />

          <Route
            path="doctor"
            element={
              <RequireRole role="doctor">
                <DoctorDashboardPage />
              </RequireRole>
            }
          />
          <Route
            path="doctor/availability"
            element={
              <RequireRole role="doctor">
                <DoctorAvailabilityPage />
              </RequireRole>
            }
          />

          <Route
            path="admin"
            element={
              <RequireRole role="admin">
                <AdminOverviewPage />
              </RequireRole>
            }
          />
          <Route
            path="admin/doctors"
            element={
              <RequireRole role="admin">
                <AdminDoctorsPage />
              </RequireRole>
            }
          />
          <Route
            path="admin/doctor-applications"
            element={
              <RequireRole role="admin">
                <AdminDoctorApplicationsPage />
              </RequireRole>
            }
          />
          <Route
            path="admin/patients"
            element={
              <RequireRole role="admin">
                <AdminPatientsPage />
              </RequireRole>
            }
          />
          <Route
            path="admin/appointments"
            element={
              <RequireRole role="admin">
                <AdminAppointmentsPage />
              </RequireRole>
            }
          />

          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </ToastProvider>
  );
}
