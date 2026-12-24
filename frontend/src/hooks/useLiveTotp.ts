import { useCallback, useEffect, useRef, useState } from "react";
import type { TotpPreview } from "../types";

const TICK_MS = 250;
const EXPIRY_GRACE_MS = 250;
const RETRY_BASE_MS = 1_500;
const RETRY_MAX_MS = 10_000;

export interface LiveTotpOptions {
  enabled: boolean;
  fetcher: () => Promise<TotpPreview>;
  onError?: (error: unknown, willRetry: boolean) => void;
  /** Any change restarts the live cycle (account, saved secret, etc.). */
  resetKey: string | number | null;
}

export interface LiveTotpResult {
  error: string | null;
  refresh: () => void;
  remaining: number;
  retrying: boolean;
  syncing: boolean;
  totp: TotpPreview | null;
}

function isRetryableError(error: unknown): boolean {
  const status = (error as { status?: unknown } | null)?.status;
  if (typeof status !== "number") {
    return true;
  }
  return status === 408 || status === 429 || status >= 500;
}

/**
 * Keeps a TOTP code live: counts down locally from the server deadline,
 * automatically fetches the next code at expiry, retries transient failures
 * with backoff, and re-syncs immediately when the tab becomes visible again.
 */
export function useLiveTotp({
  enabled,
  fetcher,
  onError,
  resetKey,
}: LiveTotpOptions): LiveTotpResult {
  const [totp, setTotp] = useState<TotpPreview | null>(null);
  const [remaining, setRemaining] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);

  const fetcherRef = useRef(fetcher);
  const onErrorRef = useRef(onError);
  fetcherRef.current = fetcher;
  onErrorRef.current = onError;

  const refresh = useCallback(() => {
    setRefreshToken((token) => token + 1);
  }, []);

  useEffect(() => {
    if (!enabled) {
      setTotp(null);
      setRemaining(0);
      setRetrying(false);
      setSyncing(false);
      setError(null);
      return;
    }

    let cancelled = false;
    let inFlight = false;
    let expiresAt = 0;
    let nextAttemptAt = 0;
    let retryDelay = RETRY_BASE_MS;
    let stopped = false;

    setTotp(null);
    setRemaining(0);
    setRetrying(false);
    setError(null);
    setSyncing(true);

    const handleFailure = (err: unknown) => {
      if (cancelled) {
        return;
      }
      const willRetry = isRetryableError(err);
      const message = err instanceof Error ? err.message : String(err);
      setError(message);
      setRemaining(0);
      setRetrying(willRetry);
      onErrorRef.current?.(err, willRetry);
      if (willRetry) {
        nextAttemptAt = Date.now() + retryDelay;
        retryDelay = Math.min(RETRY_MAX_MS, retryDelay * 2);
      } else {
        stopped = true;
      }
    };

    const fetchLatest = async () => {
      if (cancelled || inFlight || stopped) {
        return;
      }
      inFlight = true;
      setSyncing(true);
      try {
        const res = await fetcherRef.current();
        if (cancelled) {
          return;
        }
        const interval = res.interval || 30;
        const safeRemaining = Math.max(
          0,
          Math.min(interval, res.remaining_seconds)
        );
        expiresAt = Date.now() + safeRemaining * 1000;
        setTotp(res);
        setRemaining(safeRemaining);
        setRetrying(false);
        setError(null);
        retryDelay = RETRY_BASE_MS;
        nextAttemptAt = 0;
      } catch (err) {
        handleFailure(err);
      } finally {
        inFlight = false;
        if (!cancelled) {
          setSyncing(false);
        }
      }
    };

    const tick = () => {
      if (cancelled || inFlight || stopped) {
        return;
      }
      const now = Date.now();
      if (expiresAt === 0) {
        if (nextAttemptAt > 0 && now >= nextAttemptAt) {
          void fetchLatest();
        }
        return;
      }
      const msLeft = expiresAt - now;
      setRemaining(Math.max(0, Math.ceil(msLeft / 1000)));
      if (msLeft <= -EXPIRY_GRACE_MS && now >= nextAttemptAt) {
        void fetchLatest();
      }
    };

    void fetchLatest();
    const timer = window.setInterval(tick, TICK_MS);
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        tick();
      }
    };
    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
    // `resetKey` and `refreshToken` are intentional restart triggers.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, resetKey, refreshToken]);

  return { error, refresh, remaining, retrying, syncing, totp };
}
