import ChatBox from "./components/assistant/ChatBox";
import ChatInput from "./components/assistant/ChatControls";
import { useAssistant } from "./hooks/useAssistant";
import type { ConnectionStatus, RunState } from "./types/assistant";

const RUN_LABELS: Record<RunState, string> = {
  idle: "Ready",
  listening: "Listening…",
  thinking: "Thinking…",
  acting: "Working…",
  speaking: "Speaking…",
  paused: "Paused",
};

function statusLabel(
  status: ConnectionStatus,
  talking: boolean,
  transcribing: boolean,
  runState: RunState,
): string {
  if (status === "connecting") return "Connecting…";
  if (status === "disconnected") return "Disconnected";
  if (talking) return "Listening…";
  if (transcribing) return "Transcribing…";
  return RUN_LABELS[runState];
}

function App() {
  const assistant = useAssistant();

  return (
    <div className="flex flex-row w-full h-screen text-white p-15 gap-15">

      <div className="w-[70%] h-full min-w-0 min-h-0 overflow-hidden bg-gray-900 rounded-xl">
        <iframe src="/api/browser/" title="Browser" className="block w-full h-full border-0"/>
      </div>

      <div className="w-[30%] h-full flex flex-col bg-gray-900 rounded-xl">
        <div className="h-16 shrink-0 flex items-center justify-between px-4 border-b border-gray-800">
          <h2 className="font-semibold text-sm">
            Assistant
          </h2>
          <span className="text-xs text-gray-500">
            {statusLabel(
              assistant.status,
              assistant.talking,
              assistant.transcribing,
              assistant.runState,
            )}
          </span>
        </div>

        <ChatBox messages={assistant.messages} />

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
  );
}

export default App;
