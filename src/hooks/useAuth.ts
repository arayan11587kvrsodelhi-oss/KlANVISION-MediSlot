
import { useEffect, useReducer } from "react";
import { getCurrentUser, ApiError } from "@/services/api";
import type { CurrentUser, Role, Session } from "@/types";

export type AuthStatus =
  | "loading"
  | "authenticated"
  | "unauthenticated"
  | "unavailable"
  | "error";

export interface AuthState {
  session: Session | null;
  user: CurrentUser | null;
  role: Role | null;
  status: AuthStatus;
  isUnauthenticated: boolean;
  isBackendUnavailable: boolean;
  isServerError: boolean;
  error: string | null;
  refresh: () => void;
}

interface Snapshot {
  user: CurrentUser | null;
  status: AuthStatus;
  error: string | null;
}

const isRole = (value: unknown): value is Role =>
  value === "patient" || value === "doctor" || value === "admin";

let snapshot: Snapshot = {
  user: null,
  status: "loading",
  error: null,
};

const listeners = new Set<() => void>();
let inFlight: Promise<void> | null = null;

function publish(next: Snapshot): void {
  snapshot = next;
  listeners.forEach((listener) => listener());
}

export function loadSession(): Promise<void> {
  if (inFlight) return inFlight;

  publish({
    user: snapshot.user,
    status: "loading",
    error: null,
  });

  inFlight = getCurrentUser()
    .then((currentUser) => {
      const normalizedRole =
        typeof currentUser?.role === "string"
          ? currentUser.role.toLowerCase()
          : "";

      if (
        currentUser?.id &&
        currentUser.email &&
        isRole(normalizedRole)
      ) {
        publish({
          user: {
            ...currentUser,
            name: currentUser.name || currentUser.email,
            role: normalizedRole,
          },
          status: "authenticated",
          error: null,
        });
      } else {
        publish({
          user: null,
          status: "error",
          error: "The session response contains invalid user details.",
        });
      }
    })
    .catch((err: unknown) => {
      if (err instanceof ApiError && err.status === 401) {
        publish({
          user: null,
          status: "unauthenticated",
          error: null,
        });
      } else if (err instanceof ApiError) {
        publish({
          user: null,
          status: "error",
          error: err.message,
        });
      } else {
        publish({
          user: null,
          status: "unavailable",
          error:
            "Cannot reach the MediSlot server. Check that the API is running and try again.",
        });
      }
    })
    .finally(() => {
      inFlight = null;
    });

  return inFlight;
}

export function resetSession(): void {
  inFlight = null;
  publish({
    user: null,
    status: "loading",
    error: null,
  });
}

function useSharedSession(): Snapshot {
  const [, forceRender] = useReducer((n: number) => n + 1, 0);

  useEffect(() => {
    const listener = () => forceRender();

    listeners.add(listener);

    if (snapshot.status === "loading" && !inFlight) {
      void loadSession();
    }

    return () => {
      listeners.delete(listener);
    };
  }, []);

  return snapshot;
}

export function useAuth(): AuthState {
  const { user, status, error } = useSharedSession();

  return {
    session: user
      ? ({
          role: user.role,
          userId: user.id,
        } satisfies Session)
      : null,
    user,
    role: user?.role ?? null,
    status,
    isUnauthenticated: status === "unauthenticated",
    isBackendUnavailable: status === "unavailable",
    isServerError: status === "error",
    error,
    refresh: () => {
      void loadSession();
    },
  };
}
