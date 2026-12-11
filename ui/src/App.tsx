import { useState } from "react";
import { MessageSquare, X } from "lucide-react";

import ChatBox from "./components/assistant/ChatBox";
import ChatInput from "./components/assistant/ChatControls";
import { useAssistant } from "./hooks/useAssistant";
import { SESSION_ID } from "./lib/session";
import type {
  ConnectionStatus,
  RunState,
  SessionStatus,
} from "./types/assistant";

const RUN_LABELS: Record<RunState, string> = {
  idle: "Ready",
  listening: "Listening…",
  thinking: "Thinking…",
  acting: "Working…",
  speaking: "Speaking…",
  paused: "Paused",
};

const SESSION_LABELS: Record<SessionStatus, string> = {
  starting: "Starting browser…",
  ready: "Ready",
  busy: "In use in another tab",
  taken: "Taken over",
  unavailable: "Unavailable",
};

function statusLabel(
  status: ConnectionStatus,
  sessionStatus: SessionStatus,
  talking: boolean,
  transcribing: boolean,
  runState: RunState,
): string {
  if (status === "idle") return "Press play to start";
  if (status === "connecting") return "Connecting…";
  if (status === "disconnected") return "Reconnecting…";
  if (sessionStatus !== "ready") return SESSION_LABELS[sessionStatus];
  if (talking) return "Listening…";
  if (transcribing) return "Transcribing…";
  return RUN_LABELS[runState];
}

type NoticeProps = {
  status: ConnectionStatus;
  sessionStatus: SessionStatus;
  message: string;
  onTakeOver: () => void;
};

function SessionNotice({
  status,
  sessionStatus,
  message,
  onTakeOver,
}: NoticeProps) {
  let text = "Starting your browser…";
  let showTakeOver = false;

  if (status === "idle") {
    text = "Press play to start your browser.";
  } else if (status !== "connected") {
    text = "Connecting…";
  } else if (sessionStatus === "unavailable") {
    text = message || "No browser is available right now.";
  } else if (sessionStatus === "busy") {
    text = "This session is open in another tab.";
    showTakeOver = true;
  } else if (sessionStatus === "taken") {
    text = "This session was taken over in another tab.";
    showTakeOver = true;
  }

  return (
    <div className="w-full h-full flex flex-col items-center justify-center gap-4 text-sm text-gray-400">
      <p>{text}</p>
      {showTakeOver && (
        <button
          type="button"
          onClick={onTakeOver}
          className="rounded-xl bg-blue-600 px-4 py-2 text-white hover:bg-blue-500"
        >
          Take over
        </button>
      )}
    </div>
  );
}

function App() {
  const assistant = useAssistant();
  const [chatOpen, setChatOpen] = useState(false);

  const ready =
    assistant.status === "connected" && assistant.sessionStatus === "ready";

  const currentStatus = statusLabel(
    assistant.status,
    assistant.sessionStatus,
    assistant.talking,
    assistant.transcribing,
    assistant.runState,
  );

  const controls = {
    onSend: assistant.sendText,
    onPlay: assistant.start,
    onPause: assistant.pause,
    onResume: assistant.resume,
    onStop: assistant.stop,
    running: assistant.running,
    ready,
    listening: assistant.talking,
    paused: assistant.runState === "paused",
    active: assistant.runState !== "idle",
  };

  return (
    <div className="portrait-only-app relative flex flex-col lg:flex-row w-full h-dvh overflow-hidden text-white lg:p-15 lg:gap-15">
      {/* Browser */}
      <div className="absolute inset-x-0 top-0 bottom-[calc(60px+env(safe-area-inset-bottom))] min-w-0 min-h-0 overflow-hidden bg-gray-900 lg:relative lg:inset-auto lg:w-[70%] lg:h-full lg:flex-none lg:rounded-xl">
        {ready ? (
          <iframe
            src={`/api/browser/${SESSION_ID}/`}
            title="Browser"
            className="block w-full h-full border-0"
          />
        ) : (
          <SessionNotice
            status={assistant.status}
            sessionStatus={assistant.sessionStatus}
            message={assistant.sessionMessage}
            onTakeOver={assistant.takeOver}
          />
        )}
      </div>

      {/* Desktop chat */}
      <div className="hidden lg:flex lg:w-[30%] lg:h-full lg:min-h-0 lg:flex-col bg-gray-900 rounded-xl">
        <div className="h-16 shrink-0 flex items-center justify-between px-4 border-b border-gray-800">
          <h2 className="font-semibold text-sm">Assistant</h2>
          <span className="text-xs text-gray-500">{currentStatus}</span>
        </div>

        <ChatBox messages={assistant.messages} />

        <ChatInput {...controls} mode="all" />
      </div>

      {/* Mobile status */}
      <div className="absolute top-[calc(12px+env(safe-area-inset-top))] left-3 right-3 z-20 flex justify-center lg:hidden pointer-events-none">
        <div className="max-w-full rounded-full bg-gray-950/90 border border-gray-700/80 shadow-lg px-4 py-2">
          <span className="block text-xs text-gray-200 truncate">
            {currentStatus}
          </span>
        </div>
      </div>

      {/* Mobile chat panel */}
      <div
        aria-hidden={!chatOpen}
        className={`absolute z-30 left-3 right-3 top-[calc(56px+env(safe-area-inset-top))] bottom-[calc(68px+env(safe-area-inset-bottom))] flex flex-col overflow-hidden rounded-2xl border border-gray-700 bg-gray-900 shadow-2xl transition-all duration-300 lg:hidden ${
          chatOpen
            ? "translate-y-0 opacity-100 pointer-events-auto"
            : "translate-y-6 opacity-0 pointer-events-none"
        }`}
      >
        <div className="h-14 shrink-0 flex items-center justify-between px-4 border-b border-gray-800">
          <h2 className="font-semibold text-sm">Assistant</h2>

          <button
            type="button"
            onClick={() => setChatOpen(false)}
            aria-label="Close chat"
            className="w-9 h-9 flex items-center justify-center rounded-lg text-gray-400 hover:text-white hover:bg-gray-800"
          >
            <X size={19} />
          </button>
        </div>

        <ChatBox messages={assistant.messages} />

        <ChatInput {...controls} mode="input" />
      </div>

      {/* Mobile bottom controls */}
      <div className="absolute z-20 bottom-0 left-0 right-0 flex items-center justify-center gap-3 px-4 pt-2 pb-[calc(8px+env(safe-area-inset-bottom))] bg-gray-950 border-t border-gray-700 shadow-[0_-8px_24px_rgba(0,0,0,0.35)] lg:hidden">
        <button
          type="button"
          onClick={() => setChatOpen(!chatOpen)}
          aria-label={chatOpen ? "Close chat" : "Open chat"}
          title={chatOpen ? "Close chat" : "Open chat"}
          className={`w-11 h-11 shrink-0 flex items-center justify-center rounded-xl border transition-colors ${
            chatOpen
              ? "bg-blue-600 border-blue-500 text-white"
              : "bg-gray-800 border-gray-700 text-gray-300 hover:text-white"
          }`}
        >
          {chatOpen ? <X size={20} /> : <MessageSquare size={20} />}
        </button>

        <ChatInput {...controls} mode="controls" />
      </div>

      <div className="orientation-lock" role="status">
        <div className="text-center px-8">
          <p className="text-lg font-semibold text-white">
            Portrait mode required
          </p>
          <p className="mt-2 text-sm text-gray-400">
            Rotate your phone back to portrait to use the browser.
          </p>
        </div>
      </div>
    </div>
  );
}

export default App;
