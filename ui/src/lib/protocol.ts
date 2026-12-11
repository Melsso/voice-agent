import type { RunState, SessionStatus } from "../types/assistant";

export type RunStatus = "completed" | "cancelled" | "failed" | "max_steps";

export type ServerMessage =
  | { type: "session_status"; status: SessionStatus; message?: string }
  | { type: "state_changed"; run_id: string | null; state: RunState }
  | { type: "run_started"; run_id: string | null; text: string }
  | { type: "user_message"; run_id: string | null; text: string }
  | { type: "text_delta"; run_id: string | null; text: string }
  | { type: "narration"; run_id: string | null; text: string }
  | { type: "speech_barrier"; run_id: string | null; token: string }
  | {
      type: "tool_called";
      run_id: string | null;
      call_id: string;
      name: string;
      arguments: Record<string, unknown>;
    }
  | {
      type: "tool_result";
      run_id: string | null;
      call_id: string;
      name: string;
      content: string;
      is_error: boolean;
    }
  | {
      type: "run_finished";
      run_id: string | null;
      status: RunStatus;
      message: string | null;
    }
  | { type: "error"; message: string }
  | { type: "tts_format"; sample_rate: number }
  | { type: "tts_stop" }
  | { type: "transcript"; text: string; submitted: boolean }
  | { type: "voice_error"; message: string };
