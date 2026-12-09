"use client";

import { useEffect, useRef } from "react";

type PollingOptions = {
  enabled: boolean;
  isActive: boolean;
  fastMs?: number;
  idleMs?: number;
};

/**
 * Adaptive visibility-aware polling hook:
 * polls quickly while tasks/goals are actively progressing, slows down when idle,
 * and pauses while the browser tab is hidden.
 */
export function useAdaptivePolling(
  callback: () => Promise<void> | void,
  { enabled, isActive, fastMs = 2500, idleMs = 15000 }: PollingOptions,
) {
  const callbackRef = useRef(callback);
  callbackRef.current = callback;

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let timerId: number | null = null;

    const schedule = () => {
      if (cancelled) return;
      const delay = isActive ? fastMs : idleMs;
      timerId = window.setTimeout(async () => {
        if (cancelled) return;
        if (document.visibilityState === "visible") {
          try {
            await callbackRef.current();
          } catch {
            // Errors are surfaced by the caller's state handler.
          }
        }
        schedule();
      }, delay);
    };

    const onVisibility = () => {
      if (document.visibilityState === "visible" && !cancelled) {
        void callbackRef.current();
      }
    };

    schedule();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      if (timerId !== null) window.clearTimeout(timerId);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [enabled, isActive, fastMs, idleMs]);
}
