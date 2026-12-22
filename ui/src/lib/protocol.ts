export const MAX_TEXT_CHARS = 500;

export type SessionStatusValue = "starting" | "ready" | "ended";

export type StateValue =
  "idle" | "thinking" | "acting" | "speaking" | "held" | "paused";

export type EffectValue = "observe" | "edit" | "commit" | "destructive";
export type ActionStatus = "started" | "done" | "aborted" | "error";

export type ServerMessage =
  | {
      type: "session_status";
      status: SessionStatusValue;
      message?: string;
      voice?: boolean;
      elapsed_s?: number;
      ttl_s?: number;
    }
  | { type: "state"; value: StateValue }
  | { type: "transcript"; text: string }
  | { type: "agent_text"; delta: string; turn: number }
  | {
      type: "speak";
      id: string;
      text: string;
      audio?: string;
      rate?: number;
    }
  | { type: "speak_stop" }
  | {
      type: "action";
      id: string;
      tool: string;
      args: Record<string, unknown>;
      effect: EffectValue;
      status: ActionStatus;
      summary?: string;
      ms?: number;
      confirm_ms?: number;
    }
  | {
      type: "llm_status";
      mode: "live" | "scripted";
      reason?: string;
      resets_at?: number;
    }
  | { type: "history"; messages: ServerMessage[] }
  | { type: "error"; message: string };

export type ClientMessage =
  | { type: "speech_start" }
  | { type: "speech_end" }
  | { type: "speak_done"; id: string }
  | { type: "user_input"; text: string }
  | { type: "pause" }
  | { type: "resume" }
  | { type: "stop" };

export function parseServerMessage(raw: string): ServerMessage | null {
  try {
    const data: unknown = JSON.parse(raw);
    if (
      typeof data === "object" &&
      data !== null &&
      typeof (data as { type?: unknown }).type === "string"
    ) {
      return data as ServerMessage;
    }
  } catch {
    return null;
  }
  return null;
}
