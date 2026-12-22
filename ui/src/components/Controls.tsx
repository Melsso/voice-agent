import { useState } from "react";
import { ArrowUp, Mic, MicOff, Pause, Play, Square } from "lucide-react";

import type { Phase } from "../hooks/useAgent";
import { MAX_TEXT_CHARS, type StateValue } from "../lib/protocol";

type Props = {
  phase: Phase;
  agentState: StateValue;
  listening: boolean;
  micSupported: boolean;
  onPlay: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onMic: () => void;
  onSend: (text: string) => void;
};

const BUTTON =
  "flex h-10 w-10 shrink-0 items-center justify-center rounded-xl text-gray-300 transition-colors hover:bg-gray-800 hover:text-white disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-gray-300";

export default function Controls({
  phase,
  agentState,
  listening,
  micSupported,
  onPlay,
  onPause,
  onResume,
  onStop,
  onMic,
  onSend,
}: Props) {
  const [text, setText] = useState("");
  const ready = phase === "ready";
  const running = phase === "connecting" || phase === "starting" || ready;
  const paused = ready && agentState === "paused";

  function submit(): void {
    const trimmed = text.trim();
    if (!trimmed || !ready) return;
    onSend(trimmed);
    setText("");
  }

  return (
    <div className="flex flex-col gap-2 border-t border-gray-800 p-3">
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={paused ? onResume : onPlay}
          disabled={running && !paused}
          title={paused ? "Resume" : "Start: opens a browser for you"}
          aria-label={paused ? "Resume" : "Start"}
          className={`${BUTTON} ${paused ? "text-amber-400" : running ? "text-green-400" : ""}`}
        >
          <Play size={20} strokeWidth={1.6} />
        </button>
        <button
          type="button"
          onClick={onPause}
          disabled={!ready || paused}
          title="Pause"
          aria-label="Pause"
          className={BUTTON}
        >
          <Pause size={20} strokeWidth={1.6} />
        </button>
        <button
          type="button"
          onClick={onStop}
          disabled={!running}
          title="Stop: ends the session and closes the browser"
          aria-label="Stop"
          className={`${BUTTON} hover:text-red-400`}
        >
          <Square size={18} strokeWidth={1.6} />
        </button>
        <button
          type="button"
          onClick={onMic}
          disabled={!ready || !micSupported}
          title={
            micSupported
              ? listening
                ? "Microphone on: click to mute"
                : "Microphone off: click to talk"
              : "Voice is off"
          }
          aria-label="Microphone"
          className={`${BUTTON} ${listening ? "text-green-400" : ""}`}
        >
          {listening ? (
            <Mic size={20} strokeWidth={1.6} />
          ) : (
            <MicOff size={20} strokeWidth={1.6} />
          )}
        </button>
      </div>

      <div className="flex items-center gap-2">
        <input
          type="text"
          value={text}
          maxLength={MAX_TEXT_CHARS}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              submit();
            }
          }}
          disabled={!ready}
          placeholder={
            ready ? "Talk, or type a request…" : "Press play to start"
          }
          className="h-10 min-w-0 flex-1 rounded-xl bg-gray-800 px-3 text-sm outline-none placeholder:text-gray-500 focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
        />
        <button
          type="button"
          onClick={submit}
          disabled={!ready || !text.trim()}
          title="Send"
          aria-label="Send"
          className={`${BUTTON} text-blue-400 hover:text-blue-300`}
        >
          <ArrowUp size={20} strokeWidth={1.8} />
        </button>
      </div>
    </div>
  );
}
