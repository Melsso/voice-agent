import { useEffect, useState } from "react";

import Controls from "./components/Controls";
import Gate, { Progress } from "./components/Gate";
import Panel from "./components/Panel";
import ScreenView from "./components/ScreenView";
import { useAgent, type AgentView } from "./hooks/useAgent";
import type { StateValue } from "./lib/protocol";
import { FrameRenderer } from "./lib/screen";

const STATE_LABELS: Record<StateValue, string> = {
  idle: "Ready",
  thinking: "Thinking…",
  acting: "Working…",
  speaking: "Speaking…",
  held: "On hold",
  paused: "Paused",
};

function statusLabel(view: AgentView): string {
  switch (view.phase) {
    case "idle":
      return "Press play to start";
    case "connecting":
      return "Connecting…";
    case "starting":
      return "Starting the browser…";
    case "ready":
      return view.micPending
        ? "Enabling the microphone…"
        : STATE_LABELS[view.agentState];
    case "ended":
      return "Session ended";
    case "disconnected":
      return "Connection lost";
  }
}

function useTimer(running: boolean): number {
  const [ms, setMs] = useState(0);
  useEffect(() => {
    if (!running) return;
    const started = Date.now();
    const id = window.setInterval(() => setMs(Date.now() - started), 250);
    return () => {
      window.clearInterval(id);
      setMs(0);
    };
  }, [running]);
  return ms;
}

function formatTime(ms: number): string {
  const total = Math.floor(ms / 1000);
  const minutes = String(Math.floor(total / 60)).padStart(2, "0");
  const seconds = String(total % 60).padStart(2, "0");
  return `${minutes}:${seconds}`;
}

function formatReturn(epochSeconds: number): string {
  return new Date(epochSeconds * 1000).toLocaleString([], {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

const LLM_OFF_REASON: Record<string, string> = {
  visitor: "You have used your share of model calls for today.",
  daily: "The demo's daily model budget is used up.",
  total: "The demo's model budget is used up.",
};

function App() {
  const [renderer] = useState(() => new FrameRenderer());
  const agent = useAgent(renderer.push);
  const live = agent.phase === "ready";
  const ready = live && !agent.micPending;
  const between =
    agent.phase === "idle" ||
    agent.phase === "ended" ||
    agent.phase === "disconnected";
  const sinceStart = useTimer(ready);
  const elapsed = ready ? sinceStart + agent.elapsedMs : 0;

  function handleStop(): void {
    agent.stop();
    renderer.clear();
  }

  return (
    <div className="flex h-dvh flex-col gap-3 p-4">
      <header className="flex items-center justify-between">
        <h1 className="text-lg font-semibold">CRM voice agent</h1>
        <div className="flex items-center gap-4 text-sm text-gray-400">
          {live && (
            <span className="text-xs text-gray-500" title="Speech engine">
              {agent.voice ? "Voice on" : "Text only"}
            </span>
          )}
          {live && agent.llm.mode === "scripted" && (
            <span
              className="rounded bg-amber-900/60 px-2 py-0.5 text-xs text-amber-300"
              title={`${LLM_OFF_REASON[agent.llm.reason ?? ""] ?? "Limit reached."} Only the scripted model answers: it can create a contact or tell you what it did.`}
            >
              LLM OFF: limit reached
              {agent.llm.resetsAt
                ? `, back ${formatReturn(agent.llm.resetsAt)}`
                : ""}
            </span>
          )}
          <span
            className="font-mono tabular-nums"
            title="Session time and the session limit"
          >
            {formatTime(elapsed)} / {formatTime(agent.ttlS * 1000)}
          </span>
          <span role="status">{statusLabel(agent)}</span>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 gap-4">
        <div className="relative min-h-0 min-w-0 flex-1">
          <ScreenView renderer={renderer} visible={live} />
        </div>

        <Panel items={agent.items}>
          {agent.error && (
            <p className="px-4 pb-2 text-sm text-amber-400" role="alert">
              {agent.error}
            </p>
          )}
          <Controls
            phase={agent.phase}
            agentState={agent.agentState}
            listening={agent.listening}
            micSupported={agent.micSupported}
            onPlay={agent.start}
            onPause={agent.pause}
            onResume={agent.resume}
            onStop={handleStop}
            onMic={agent.toggleMic}
            onSend={agent.sendText}
          />
        </Panel>
      </div>

      <p className="text-center text-xs text-gray-500">
        Speak over the agent to interrupt it. Use headphones. The agent can make
        mistakes, so check the saved record.
      </p>

      {!ready &&
        (between ? (
          <Gate
            view={agent}
            onStart={agent.start}
            onTakeOver={agent.takeOver}
          />
        ) : (
          <Progress view={agent} />
        ))}
    </div>
  );
}

export default App;
