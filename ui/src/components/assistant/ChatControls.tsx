import { useState } from "react";
import { ArrowUp, Pause, Play, Square } from "lucide-react";
import type { ChatInputProps } from "../../types/assistant";

function ChatInput({
  onSend,
  onPlay,
  onPause,
  onResume,
  onStop,
  running,
  ready,
  listening = false,
  paused = false,
  active = false,
  mode = "all",
}: ChatInputProps) {
  const [message, setMessage] = useState("");

  function handleSubmit() {
    if (!message.trim()) return;

    onSend(message.trim());
    setMessage("");
  }

  const buttonClass =
    "w-10 h-10 shrink-0 flex items-center justify-center rounded-xl transition-colors";
  const quietButton =
    "text-gray-400 hover:text-white hover:bg-gray-700/50 disabled:opacity-40 disabled:hover:text-gray-400 disabled:hover:bg-transparent";

  const showInput = mode !== "controls";
  const showControls = mode !== "input";

  const playClass = listening
    ? "text-red-400 bg-red-500/10 animate-pulse"
    : running
      ? "text-green-400 bg-green-500/10"
      : quietButton;

  return (
    <div
      className={
        mode === "all"
          ? "shrink-0 p-4 border-t border-gray-800"
          : mode === "input"
            ? "shrink-0 p-3 border-t border-gray-800"
            : "shrink-0"
      }
    >
      <div
        className={
          mode === "controls"
            ? "flex items-center justify-center gap-3"
            : "flex items-center gap-2"
        }
      >
        {showInput && (
          <textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSubmit();
              }
            }}
            disabled={!ready}
            placeholder={ready ? "Ask anything..." : "Press play to start"}
            rows={1}
            className="flex-1 min-w-0 h-11 resize-none overflow-y-auto bg-gray-800 rounded-xl outline-none text-sm leading-normal px-3 py-3 placeholder:text-gray-500 focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
          />
        )}

        {showControls && (
          <>
            <button
              type="button"
              onClick={onPlay}
              disabled={running}
              title={
                running ? "Listening" : "Start: opens your browser and listens"
              }
              aria-label="Start"
              className={`${buttonClass} ${playClass}`}
            >
              <Play size={20} strokeWidth={1.6} />
            </button>

            <button
              type="button"
              onClick={paused ? onResume : onPause}
              disabled={!ready || !active}
              title={paused ? "Resume the run" : "Pause the run"}
              aria-label={paused ? "Resume the run" : "Pause the run"}
              className={`${buttonClass} ${paused ? "text-amber-400 bg-amber-500/10" : quietButton}`}
            >
              <Pause size={20} strokeWidth={1.6} />
            </button>

            <button
              type="button"
              onClick={onStop}
              disabled={!running}
              title="Stop: ends the session and closes your browser"
              aria-label="Stop the session"
              className={`${buttonClass} ${quietButton} hover:text-red-400`}
            >
              <Square size={18} strokeWidth={1.6} />
            </button>
          </>
        )}

        {showInput && (
          <button
            type="button"
            onClick={handleSubmit}
            disabled={!ready || !message.trim()}
            title="Send message"
            aria-label="Send message"
            className={`${buttonClass} text-blue-400 hover:text-blue-300 hover:bg-blue-500/10 disabled:opacity-40`}
          >
            <ArrowUp size={20} strokeWidth={1.8} />
          </button>
        )}
      </div>

      {mode === "all" && (
        <p className="text-[10px] text-gray-600 text-center mt-2">
          AI can make mistakes. Review browser actions.
        </p>
      )}
    </div>
  );
}

export default ChatInput;
