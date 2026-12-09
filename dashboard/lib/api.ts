"use client";
import { useCallback, useEffect, useState } from "react";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type J = any;

/** Session expired / not logged in: go to /login and come back afterwards. Login attempts themselves are excluded. */
function unauthorized(path: string) {
  if (typeof window === "undefined" || path.startsWith("/api/auth/login")) return;
  const here = window.location.pathname + window.location.search;
  if (window.location.pathname !== "/login") window.location.href = `/login?next=${encodeURIComponent(here)}`;
}

export type ApiState<T> = { data: T | null; error: string | null; loading: boolean; reload?: () => void };

export function useApi<T = J>(path: string | null): ApiState<T> {
  const [s, setS] = useState<ApiState<T>>({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    if (!path) return;
    let dead = false;
    setS((p) => ({ ...p, loading: true, error: null }));
    fetch(path)
      .then(async (r) => {
        if (r.status === 401) unauthorized(path);
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        return r.json();
      })
      .then((d) => !dead && setS({ data: d, error: null, loading: false }))
      .catch((e) => !dead && setS({ data: null, error: String(e.message || e), loading: false }));
    return () => {
      dead = true;
    };
  }, [path, tick]);
  return { ...s, reload };
}

/** JSON request helper for mutations. Throws Error(detail) on a non-2xx response. */
export async function send(path: string, method: string, body?: unknown): Promise<J> {
  const r = await fetch(path, {
    method,
    headers: { "X-Requested-With": "leadagent", ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (r.status === 401) unauthorized(path);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { msg = (await r.json()).detail || msg; } catch { /* keep default */ }
    throw new Error(msg);
  }
  return r.json();
}

export type Me = { auth_enabled: boolean; setup_needed: boolean; user: { id: number; email: string; name: string; role: "admin" | "member" } | null };

/** Current login state. auth_enabled is false until the first admin exists (open localhost mode). */
export function useMe(): ApiState<Me> {
  return useApi<Me>("/api/auth/me");
}
