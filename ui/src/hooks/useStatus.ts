import { useCallback, useEffect, useState } from "react";

export type Availability =
  | { kind: "loading" }
  | { kind: "free"; ttlS: number }
  | { kind: "busy"; elapsedS: number; ttlS: number }
  | { kind: "blocked"; retryS: number }
  | { kind: "error" };

type StatusBody = { state?: string; elapsed_s?: number; ttl_s?: number };

export function useStatus() {
  const [status, setStatus] = useState<Availability>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const response = await fetch("/status", { cache: "no-store" });
        if (cancelled) return;
        if (response.status === 429) {
          const retry = Number(response.headers.get("Retry-After"));
          setStatus({ kind: "blocked", retryS: retry > 0 ? retry : 300 });
          return;
        }
        if (!response.ok) throw new Error(String(response.status));
        const body = (await response.json()) as StatusBody;
        if (cancelled) return;
        const ttlS = body.ttl_s ?? 600;
        setStatus(
          body.state === "busy"
            ? { kind: "busy", elapsedS: body.elapsed_s ?? 0, ttlS }
            : { kind: "free", ttlS },
        );
      } catch {
        if (!cancelled) setStatus({ kind: "error" });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  const refresh = useCallback((): void => {
    setStatus({ kind: "loading" });
    setAttempt((n) => n + 1);
  }, []);

  return { status, refresh };
}
