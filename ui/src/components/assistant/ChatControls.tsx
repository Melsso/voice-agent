import { useState } from 'react'
import type { ChatInputProps } from '../../types/assistant'

function ChatInput({
  onSend,
  onPause,
  onResume,
  onStop,
  onTalkStart,
  onTalkEnd,
  talking = false,
  paused = false,
  active = false,
}: ChatInputProps) {
  const [message, setMessage] = useState('')

  function handleSubmit() {
    if (!message.trim()) return

    onSend(message.trim())
    setMessage('')
  }

  const buttonClass = "w-11 h-11 shrink-0 flex items-center justify-center rounded-xl text-xl transition-colors";
  const quietButton = "bg-gray-800 text-gray-400 hover:text-white disabled:opacity-40 disabled:hover:text-gray-400";

  return (
    <div className="shrink-0 p-4 border-t border-gray-800">
      <div className="flex items-center gap-2">
        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              handleSubmit()
            }
          }}
          placeholder="Ask anything..."
          rows={1}
          className="flex-1 min-w-0 h-11 resize-none overflow-y-auto bg-gray-800 rounded-xl outline-none text-sm leading-normal px-3 py-3 placeholder:text-gray-500 focus:ring-1 focus:ring-blue-500"
        />

        <button
          type="button"
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId)
            onTalkStart?.()
          }}
          onPointerUp={() => onTalkEnd?.()}
          onPointerCancel={() => onTalkEnd?.()}
          onContextMenu={(e) => e.preventDefault()}
          title="Hold to talk"
          className={`${buttonClass} select-none touch-none ${
            talking ? 'bg-red-600 text-white' : 'bg-gray-800 text-gray-400 hover:text-white'
          }`}
        >
          🎙
        </button>

        <button
          type="button"
          onClick={paused ? onResume : onPause}
          disabled={!active}
          title={paused ? 'Resume the run' : 'Pause the run'}
          className={`${buttonClass} ${quietButton}`}
        >
          {paused ? '▶' : '⏸'}
        </button>

        <button
          type="button"
          onClick={onStop}
          title="Stop: ends the run and silences playback"
          className={`${buttonClass} ${quietButton}`}
        >
          ■
        </button>

        <button
          type="button"
          onClick={handleSubmit}
          disabled={!message.trim()}
          title="Send message"
          className={`${buttonClass} bg-blue-600 text-white hover:bg-blue-500 disabled:opacity-40`}
        >
          ↑
        </button>
      </div>

      <p className="text-[10px] text-gray-600 text-center mt-2">
        AI can make mistakes. Review browser actions.
      </p>
    </div>
  )
}

export default ChatInput;