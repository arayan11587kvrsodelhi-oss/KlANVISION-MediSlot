import { useSyncExternalStore } from "react";
import { getState, subscribe } from "@/services/storage";

/** Subscribes a component to the demo store. Returns a new object reference after every change. */
export function useDemoState() {
  return useSyncExternalStore(subscribe, getState, getState);
}
