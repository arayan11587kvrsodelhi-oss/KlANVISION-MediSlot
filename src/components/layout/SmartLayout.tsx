import { useAuth } from "@/hooks/useAuth";
import { DashboardLayout } from "./DashboardLayout";
import { PublicLayout } from "./PublicLayout";

/** Browsing pages use the public chrome for visitors and the dashboard shell for signed-in users. */
export function SmartLayout() {
  const { user } = useAuth();
  return user ? <DashboardLayout /> : <PublicLayout />;
}
