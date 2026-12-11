export type RunState =
  "idle" | "listening" | "thinking" | "acting" | "speaking" | "paused";

export type ConnectionStatus =
  "idle" | "connecting" | "connected" | "disconnected";

export type SessionStatus =
  "starting" | "ready" | "busy" | "taken" | "unavailable";

export type ChatMessage =
  | { id: string; kind: "user"; text: string }
  | { id: string; kind: "assistant"; text: string; runId: string | null }
  | { id: string; kind: "narration"; text: string }
  | {
      id: string;
      kind: "tool";
      callId: string;
      name: string;
      args: string;
      result?: string;
      isError?: boolean;
    }
  | { id: string; kind: "system"; text: string };

export type ChatBoxProps = {
  messages: ChatMessage[];
};

export type ChatInputProps = {
  onSend: (message: string) => void;
  onPlay: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  running: boolean;
  ready: boolean;
  listening?: boolean;
  paused?: boolean;
  active?: boolean;
  mode?: "all" | "controls" | "input";
};
