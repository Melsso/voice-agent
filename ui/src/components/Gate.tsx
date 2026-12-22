import type { ReactNode } from "react";

import type { AgentView } from "../hooks/useAgent";
import { useStatus } from "../hooks/useStatus";

const BUTTON =
  "mt-4 rounded-lg bg-blue-600 px-5 py-2 text-sm font-medium text-white hover:bg-blue-500";

function clock(seconds: number): string {
  const minutes = String(Math.floor(seconds / 60)).padStart(2, "0");
  return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
}

function Frame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-gray-950/50 p-6 backdrop-blur-md"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div className="w-full max-w-md rounded-2xl border border-gray-800 bg-gray-900 p-6 text-center shadow-2xl">
        <h2 className="text-lg font-semibold">{title}</h2>
        {children}
      </div>
    </div>
  );
}

type GateProps = {
  view: AgentView;
  onStart: () => void;
  onTakeOver: () => void;
};

export default function Gate({ view, onStart, onTakeOver }: GateProps) {
  const { status, refresh } = useStatus();
  const note =
    view.phase === "ended" || view.phase === "disconnected" ? view.message : "";
  const aside = note ? (
    <p className="mt-2 text-sm text-amber-400">{note}</p>
  ) : null;

  switch (status.kind) {
    case "loading":
      return (
        <Frame title="CRM voice agent">
          {aside}
          <p className="mt-2 text-sm text-gray-400">Checking the demo…</p>
        </Frame>
      );
    case "error":
      return (
        <Frame title="Cannot reach the server">
          {aside}
          <button type="button" onClick={refresh} className={BUTTON}>
            Try again
          </button>
        </Frame>
      );
    case "blocked":
      return (
        <Frame title="Too many requests">
          {aside}
          <p className="mt-2 text-sm text-gray-400">
            Your address is blocked for about{" "}
            {Math.max(1, Math.round(status.retryS / 60))} min.
          </p>
          <button type="button" onClick={refresh} className={BUTTON}>
            Check again
          </button>
        </Frame>
      );
    case "busy":
      return (
        <Frame title="A session is already running">
          {aside}
          <p className="mt-2 text-sm text-gray-400">
            It is {clock(status.elapsedS)} into its {clock(status.ttlS)}. Taking
            it over gives you the same browser and conversation, and the current
            visitor is disconnected.
          </p>
          <button type="button" onClick={onTakeOver} className={BUTTON}>
            Take over the session
          </button>
        </Frame>
      );
    case "free":
      return (
        <Frame title="CRM voice agent">
          {aside}
          <p className="mt-2 text-sm text-gray-400">
            Talk to an agent that operates the EspoCRM demo in a browser you can
            watch. It creates, finds, edits and deletes contacts, and you can
            interrupt it at any time. Use headphones, otherwise it hears itself.
            The session lasts {clock(status.ttlS)}.
          </p>
          <button type="button" onClick={onStart} className={BUTTON}>
            Start a session
          </button>
        </Frame>
      );
  }
}

export function Progress({ view }: { view: AgentView }) {
  let title = "Connecting…";
  let body = "Reaching the server.";
  if (view.phase === "starting") {
    title = "Starting the browser…";
    body = "Logging in to the CRM. This takes a few seconds.";
  } else if (view.phase === "ready") {
    title = "Almost ready…";
    body =
      "Allow the microphone if your browser asks. The timer starts when this closes.";
  }
  return (
    <Frame title={title}>
      <p className="mt-2 text-sm text-gray-400">{body}</p>
    </Frame>
  );
}
