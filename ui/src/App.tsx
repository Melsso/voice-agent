import ChatBox from "./components/assistant/ChatBox";
import ChatInput from "./components/assistant/ChatControls";
import { useAssistant } from "./hooks/useAssistant";
import { SESSION_ID } from "./lib/session";
import type { ConnectionStatus, RunState, SessionStatus } from "./types/assistant";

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
  if (status === "connecting") return "Connecting…";
  if (status === "disconnected") return "Disconnected";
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

function SessionNotice({ status, sessionStatus, message, onTakeOver }: NoticeProps) {
  let text = "Starting your browser…";
  let showTakeOver = false;

  if (status !== "connected") {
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
  const ready = assistant.status === "connected" && assistant.sessionStatus === "ready";

  return (
    <div className="flex flex-row w-full h-screen text-white p-15 gap-15">

      <div className="w-[70%] h-full min-w-0 min-h-0 overflow-hidden bg-gray-900 rounded-xl">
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

      <div className="w-[30%] h-full flex flex-col bg-gray-900 rounded-xl">
        <div className="h-16 shrink-0 flex items-center justify-between px-4 border-b border-gray-800">
          <h2 className="font-semibold text-sm">
            Assistant
          </h2>
          <span className="text-xs text-gray-500">
            {statusLabel(
              assistant.status,
              assistant.sessionStatus,
              assistant.talking,
              assistant.transcribing,
              assistant.runState,
            )}
          </span>
        </div>

        <ChatBox messages={assistant.messages} />

        <div className={ready ? "shrink-0" : "shrink-0 pointer-events-none opacity-50"}>
          <ChatInput
            onSend={assistant.sendText}
            onPause={assistant.pause}
            onResume={assistant.resume}
            onStop={assistant.stop}
            onTalkStart={assistant.startTalking}
            onTalkEnd={assistant.stopTalking}
            talking={assistant.talking}
            paused={assistant.runState === "paused"}
            active={assistant.runState !== "idle"}
          />
        </div>
      </div>
    </div>
  );
}

export default App;
