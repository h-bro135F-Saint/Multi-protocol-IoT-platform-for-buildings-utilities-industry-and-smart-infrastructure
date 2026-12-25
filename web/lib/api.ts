"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(public status: number, public detail?: unknown) {
    super(`HTTP ${status}`);
  }
}

export async function call<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  const response = await fetch(`/api/v1/${path}`, body === undefined ? { method } : {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => undefined);
    throw new ApiError(response.status, problem?.detail);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

/** Back to this page after signing in, so that a scanned label or a link from an email still leads somewhere. */
export function signIn() {
  window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
}

export type Change = "telemetry" | "alarm" | "work_order" | "notification";
type Listener = (changes: Change[]) => void;
const listeners = new Set<Listener>();
let source: EventSource | null = null;

export function subscribe(listener: Listener) {
  listeners.add(listener);
  if (!source) {
    source = new EventSource("/api/v1/stream");
    source.onmessage = (event) => listeners.forEach((l) => l(JSON.parse(event.data)));
  }
  return () => {
    listeners.delete(listener);
    if (!listeners.size) {
      source?.close();
      source = null;
    }
  };
}

const MIN_GAP_MS = 2000;
const FALLBACK_MS = 15000;

/** Loads a resource and keeps it fresh: at once when the server says it changed, and every 15 s regardless. */
export function useApi<T>(path: string | null, on: Change[] = []) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError | Error>();
  const watched = on.join();
  const latest = useRef(0);

  const reload = useCallback(async () => {
    if (!path) return;
    const request = ++latest.current;
    try {
      const result = await call<T>(path);
      if (request === latest.current) {
        setData(result);
        setError(undefined);
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) signIn();
      else if (request === latest.current) setError(e as Error);
    }
  }, [path]);

  useEffect(() => {
    setData(undefined);
    void reload();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let last = Date.now();
    const soon = () => {
      timer ??= setTimeout(() => {
        timer = undefined;
        last = Date.now();
        void reload();
      }, Math.max(0, MIN_GAP_MS - (Date.now() - last)));
    };
    const stop = watched ? subscribe((c) => c.some((x) => watched.split(",").includes(x)) && soon()) : undefined;
    const poll = setInterval(soon, FALLBACK_MS);
    return () => {
      stop?.();
      clearInterval(poll);
      clearTimeout(timer);
      latest.current++;
    };
  }, [reload, watched]);

  return { data, error, reload };
}
