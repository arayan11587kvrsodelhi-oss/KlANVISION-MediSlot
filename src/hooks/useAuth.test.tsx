
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import { useAuth, resetSession, type AuthState } from "@/hooks/useAuth";

// Create mocks before importing the API module.
// The hook and tests must use the same ApiError class.
const getCurrentUser = vi.hoisted(() => vi.fn());

const ApiError = vi.hoisted(() => {
  return class ApiError extends Error {
    readonly status: number;

    constructor(message: string, status: number) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  };
});

vi.mock("@/services/api", () => ({
  getCurrentUser,
  ApiError,
}));

(globalThis as unknown as {
  IS_REACT_ACT_ENVIRONMENT: boolean;
}).IS_REACT_ACT_ENVIRONMENT = true;

const initial = (): AuthState => ({
  session: null,
  user: null,
  role: null,
  status: "loading",
  isUnauthenticated: false,
  isBackendUnavailable: false,
  isServerError: false,
  error: null,
  refresh: () => {},
});

const mountedRoots: Root[] = [];

async function renderAuth(): Promise<{ current: AuthState }> {
  const ref: { current: AuthState } = {
    current: initial(),
  };

  function Probe() {
    ref.current = useAuth();
    return null;
  }

  const container = document.createElement("div");
  const root = createRoot(container);

  mountedRoots.push(root);

  await act(async () => {
    root.render(createElement(Probe));
  });

  // Flush pending promise callbacks and React updates.
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });

  return ref;
}

describe("useAuth status mapping", () => {
  beforeEach(() => {
    getCurrentUser.mockReset();

    // Reset the module-level authentication store.
    resetSession();
  });

  afterEach(async () => {
    // Unmount every React root inside act().
    await act(async () => {
      for (const root of mountedRoots.splice(0)) {
        root.unmount();
      }
    });

    vi.clearAllMocks();
    getCurrentUser.mockReset();
  });

  it("200 with a user => authenticated", async () => {
    getCurrentUser.mockResolvedValue({
      id: "u1",
      name: "A",
      email: "a@example.com",
      role: "patient",
    });

    const ref = await renderAuth();

    expect(ref.current.status).toBe("authenticated");
    expect(ref.current.role).toBe("patient");
    expect(ref.current.session).toEqual({
      role: "patient",
      userId: "u1",
    });
  });

  it("2xx without a usable user => server error", async () => {
    getCurrentUser.mockResolvedValue(undefined as never);

    const ref = await renderAuth();

    expect(ref.current.status).toBe("error");
    expect(ref.current.isUnauthenticated).toBe(false);
  });

  it("401 => unauthenticated (the only signed-out state)", async () => {
    getCurrentUser.mockRejectedValue(
      new ApiError("Authentication required", 401),
    );

    const ref = await renderAuth();

    expect(ref.current.status).toBe("unauthenticated");
    expect(ref.current.isUnauthenticated).toBe(true);
    expect(ref.current.user).toBeNull();
  });

  it("network failure => unavailable, not signed out", async () => {
    getCurrentUser.mockRejectedValue(
      new TypeError("Failed to fetch"),
    );

    const ref = await renderAuth();

    expect(ref.current.status).toBe("unavailable");
    expect(ref.current.isBackendUnavailable).toBe(true);
    expect(ref.current.isUnauthenticated).toBe(false);
    expect(ref.current.error).toMatch(/cannot reach/i);
  });

  it("500 => server error, not signed out", async () => {
    getCurrentUser.mockRejectedValue(
      new ApiError("Internal server error", 500),
    );

    const ref = await renderAuth();

    expect(ref.current.status).toBe("error");
    expect(ref.current.isServerError).toBe(true);
    expect(ref.current.isUnauthenticated).toBe(false);
  });
});
