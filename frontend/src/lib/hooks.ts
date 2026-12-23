"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { wsUrl } from "./api";

/** Ticking clock for countdown timers. */
export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState<number>(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

interface PollingState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  refresh: () => Promise<T | null>;
}

/** Fetch immediately and on an interval. Errors keep the previous data. */
export function usePolling<T>(fetcher: () => Promise<T>, intervalMs = 4000, enabled = true): PollingState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(enabled);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const aliveRef = useRef(true);
  const inFlightRef = useRef(false);

  const refresh = useCallback(async (): Promise<T | null> => {
    if (inFlightRef.current) return null;
    inFlightRef.current = true;
    try {
      const result = await fetcherRef.current();
      if (aliveRef.current) {
        setData(result);
        setError(null);
      }
      return result;
    } catch (err) {
      if (aliveRef.current) setError(err instanceof Error ? err.message : "Request failed");
      return null;
    } finally {
      inFlightRef.current = false;
      if (aliveRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    aliveRef.current = true;
    if (!enabled) {
      setLoading(false);
      return () => {
        aliveRef.current = false;
      };
    }
    setLoading(true);
    void refresh();
    const id = window.setInterval(() => {
      void refresh();
    }, intervalMs);
    return () => {
      aliveRef.current = false;
      window.clearInterval(id);
    };
  }, [enabled, intervalMs, refresh]);

  return { data, error, loading, refresh };
}

/** Subscribe to the live dashboard WebSocket; reconnects automatically. */
export function useLiveEvents(token: string | null, onEvent: () => void, enabled = true): boolean {
  const [connected, setConnected] = useState(false);
  const callbackRef = useRef(onEvent);
  callbackRef.current = onEvent;

  useEffect(() => {
    if (!token || !enabled) {
      setConnected(false);
      return;
    }
    let socket: WebSocket | null = null;
    let stopped = false;
    let retryTimer: number | undefined;
    let debounceTimer: number | undefined;

    const connect = () => {
      try {
        socket = new WebSocket(wsUrl(`/ws/events?token=${encodeURIComponent(token)}`));
      } catch {
        retryTimer = window.setTimeout(connect, 3000);
        return;
      }
      socket.onopen = () => {
        if (!stopped) setConnected(true);
      };
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(String(event.data)) as { type?: string };
          if (!message.type || message.type === "hello" || message.type === "ping") return;
          if (debounceTimer) window.clearTimeout(debounceTimer);
          debounceTimer = window.setTimeout(() => callbackRef.current(), 250);
        } catch {
          /* ignore malformed frames */
        }
      };
      socket.onclose = () => {
        setConnected(false);
        if (!stopped) retryTimer = window.setTimeout(connect, 3000);
      };
      socket.onerror = () => {
        socket?.close();
      };
    };

    connect();
    return () => {
      stopped = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      if (debounceTimer) window.clearTimeout(debounceTimer);
      socket?.close();
    };
  }, [token, enabled]);

  return connected;
}

/** Small local-storage backed session helper for the portals. */
export interface StoredSession<U> {
  token: string;
  user: U;
}

export function useStoredSession<U>(storageKey: string) {
  const [session, setSession] = useState<StoredSession<U> | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(storageKey);
      if (raw) setSession(JSON.parse(raw) as StoredSession<U>);
    } catch {
      /* ignore corrupt storage */
    }
    setReady(true);
  }, [storageKey]);

  const save = useCallback(
    (next: StoredSession<U>) => {
      window.localStorage.setItem(storageKey, JSON.stringify(next));
      setSession(next);
    },
    [storageKey],
  );

  const clear = useCallback(() => {
    window.localStorage.removeItem(storageKey);
    setSession(null);
  }, [storageKey]);

  return { session, ready, save, clear };
}
