import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { ROLE_HOME } from "@/config/navigation";
import { useAuth } from "@/hooks/useAuth";
import type { Role } from "@/types";

/**
 * Routes a page to its demo role. Visitors go to sign-in; other roles go to their own home.
 * Client-side only: a production system must enforce authorization on the server.
 */
export function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { session, user, status, error, refresh } = useAuth();
  const location = useLocation();

  // Unknown yet: do not bounce a signed-in user to /login on a pending request.
  if (status === "loading") {
    return (
      <div className="mx-auto max-w-3xl px-4 py-16 text-center text-sm text-muted sm:px-6" role="status">
        Checking your session…
      </div>
    );
  }

  // Backend unreachable or faulty: this is not a signed-out state.
  if (status !== "authenticated") {
    return (
      <div className="mx-auto max-w-3xl px-4 py-16 sm:px-6">
        <div className="rounded-2xl border border-line bg-white p-6 text-center shadow-sm">
          <h1 className="text-lg font-semibold text-ink">
            {status === "unavailable" ? "Cannot reach the MediSlot server" : "The session check failed"}
          </h1>
          <p className="mt-2 text-sm text-muted" role="alert">
            {error ?? "Please try again."}
          </p>
          <button
            type="button"
            onClick={refresh}
            className="mt-4 rounded-xl bg-primary px-4 py-2 text-sm font-semibold text-white hover:bg-primary-hover"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  const from = location.pathname + location.search;
  const signedInRole = session?.role ?? user?.role;
  if (!user || !signedInRole) {
    return <Navigate to={`/login?next=${encodeURIComponent(from)}`} replace />;
  }
  if (signedInRole !== role) {
    return <Navigate to={ROLE_HOME[signedInRole]} replace />;
  }
  return <>{children}</>;
}
