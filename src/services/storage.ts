import { createSeedState, STORAGE_VERSION } from "@/data/seed";
import type { DemoState } from "@/types";

/**
 * localStorage-backed demo store. Access it only through the service layer (api.ts).
 * Replace this module with network calls when connecting to the FastAPI backend.
 */
const STORAGE_KEY = "medislot.demo.v1";

type Listener = () => void;
const listeners = new Set<Listener>();
let cache: DemoState | null = null;

function read(): DemoState {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as DemoState;
      if (parsed.version === STORAGE_VERSION) return parsed;
    }
  } catch {
    /* corrupted data: fall back to a fresh seed */
  }
  return createSeedState();
}

function persist(state: DemoState): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    /* storage unavailable: keep state in memory only */
  }
}

export function getState(): DemoState {
  if (!cache) {
    cache = read();
    persist(cache);
  }
  return cache;
}

export function setState(next: DemoState): void {
  cache = next;
  persist(next);
  listeners.forEach((listener) => listener());
}

export function subscribe(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (event) => {
    if (event.key === STORAGE_KEY) {
      cache = null;
      listeners.forEach((listener) => listener());
    }
  });
}
