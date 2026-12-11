import { useState } from 'react'
import { Mic, Pause, Play, Square, ArrowUp } from 'lucide-react'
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

  const buttonClass = "w-9 h-9 shrink-0 flex items-center justify-center rounded-lg transition-colors";
  const quietButton = "text-gray-400 hover:text-white hover:bg-gray-700/50 disabled:opacity-40 disabled:hover:text-gray-400";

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
            talking ? 'text-red-400 bg-red-500/10' : 'text-gray-400 hover:text-white hover:bg-gray-700/50'
          }`}
        >
          <Mic size={19} strokeWidth={1.6} />
        </button>

        <button
          type="button"
          onClick={paused ? onResume : onPause}
          disabled={!active}
          title={paused ? 'Resume the run' : 'Pause the run'}
          className={`${buttonClass} ${quietButton}`}
        >
          {paused ? <Play size={19} strokeWidth={1.6} /> : <Pause size={19} strokeWidth={1.6} />}
        </button>

        <button
          type="button"
          onClick={onStop}
          title="Stop: ends the run and silences playback"
          className={`${buttonClass} ${quietButton} hover:text-red-400`}
        >
          <Square size={17} strokeWidth={1.6} />
        </button>

        <button
          type="button"
          onClick={handleSubmit}
          disabled={!message.trim()}
          title="Send message"
          className={`${buttonClass} text-blue-400 hover:text-blue-300 hover:bg-blue-500/10 disabled:opacity-40`}
        >
          <ArrowUp size={20} strokeWidth={1.8} />
        </button>
      </div>

      <p className="text-[10px] text-gray-600 text-center mt-2">
        AI can make mistakes. Review browser actions.
      </p>
    </div>
  )
}

export default ChatInput;