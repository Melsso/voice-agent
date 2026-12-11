import { useCallback, useEffect, useRef, useState } from 'react';

import { AudioPlayer, MicCapture } from '../lib/audio';
import type { ServerMessage } from '../lib/protocol';
import { SESSION_ID } from '../lib/session';
import type {
  ChatMessage,
  ConnectionStatus,
  RunState,
  SessionStatus,
} from '../types/assistant';

const RECONNECT_DELAY_MS = 1500;

let counter = 0;
const nextId = () => String(++counter);

function socketUrl(): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  return `${scheme}://${window.location.host}/api/ws?session=${SESSION_ID}`;
}

export function useAssistant() {
  const [status, setStatus] = useState<ConnectionStatus>('connecting');
  const [sessionStatus, setSessionStatus] = useState<SessionStatus>('starting');
  const [sessionMessage, setSessionMessage] = useState('');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [runState, setRunState] = useState<RunState>('idle');
  const [talking, setTalking] = useState(false);
  const [transcribing, setTranscribing] = useState(false);

  const socketRef = useRef<WebSocket | null>(null);
  const playerRef = useRef<AudioPlayer | null>(null);
  const micRef = useRef<MicCapture | null>(null);
  const holdingRef = useRef(false);
  const startingRef = useRef(false);

  const addSystem = useCallback((text: string) => {
    const id = nextId();
    setMessages((prev) => [...prev, { id, kind: 'system', text }]);
  }, []);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retryTimer: number | undefined;
    let disposed = false;

    const handle = (data: ServerMessage) => {
      switch (data.type) {
        case 'session_status':
          setSessionStatus(data.status);
          setSessionMessage(data.message ?? '');
          break;

        case 'state_changed':
          setRunState(data.state);
          if (data.state === 'paused') playerRef.current?.stop();
          break;

        case 'run_started': {
          const id = nextId();
          setMessages((prev) => [...prev, { id, kind: 'user', text: data.text }]);
          break;
        }

        case 'text_delta': {
          const id = nextId();
          setMessages((prev) => {
            const last = prev[prev.length - 1];
            if (last && last.kind === 'assistant' && last.runId === data.run_id) {
              return [...prev.slice(0, -1), { ...last, text: last.text + data.text }];
            }
            return [...prev, { id, kind: 'assistant', text: data.text, runId: data.run_id }];
          });
          break;
        }

        case 'narration': {
          const id = nextId();
          setMessages((prev) => [...prev, { id, kind: 'narration', text: data.text }]);
          break;
        }

        case 'tool_called': {
          const id = nextId();
          setMessages((prev) => [
            ...prev,
            {
              id,
              kind: 'tool',
              callId: data.call_id,
              name: data.name,
              args: JSON.stringify(data.arguments),
            },
          ]);
          break;
        }

        case 'tool_result':
          setMessages((prev) =>
            prev.map((m) =>
              m.kind === 'tool' && m.callId === data.call_id
                ? { ...m, result: data.content, isError: data.is_error }
                : m,
            ),
          );
          break;

        case 'run_finished':
          if (data.status !== 'completed') {
            addSystem(`Run ${data.status}${data.message ? `: ${data.message}` : ''}`);
          }
          break;

        case 'error':
          addSystem(data.message);
          break;

        case 'transcript': {
          setTranscribing(false);
          // A submitted transcript already shows up through run_started.
          if (data.text && !data.submitted) {
            const id = nextId();
            setMessages((prev) => [...prev, { id, kind: 'user', text: data.text }]);
          }
          break;
        }

        case 'tts_format':
          if (playerRef.current?.rate !== data.sample_rate) {
            playerRef.current?.close();
            playerRef.current = new AudioPlayer(data.sample_rate);
          }
          break;

        case 'tts_stop':
          playerRef.current?.stop();
          break;

        case 'voice_error':
          setTranscribing(false);
          addSystem(data.message);
          break;

        case 'speech_barrier':
          break;
      }
    };

    const open = () => {
      const current = new WebSocket(socketUrl());
      current.binaryType = 'arraybuffer';
      socket = current;

      current.onopen = () => {
        socketRef.current = current;
        setMessages([]);
        setRunState('idle');
        setSessionStatus('starting');
        setSessionMessage('');
        setStatus('connected');
      };

      current.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
        if (typeof event.data === 'string') {
          try {
            handle(JSON.parse(event.data) as ServerMessage);
          } catch {
            console.warn('Ignoring unreadable server message');
          }
        } else {
          playerRef.current?.enqueue(event.data);
        }
      };

      current.onclose = () => {
        if (socketRef.current === current) socketRef.current = null;
        setStatus('disconnected');
        setRunState('idle');
        setTranscribing(false);
        if (!disposed) {
          retryTimer = window.setTimeout(() => {
            setStatus('connecting');
            open();
          }, RECONNECT_DELAY_MS);
        }
      };
    };

    open();

    return () => {
      disposed = true;
      window.clearTimeout(retryTimer);
      socket?.close();
      playerRef.current?.close();
      playerRef.current = null;
    };
  }, [addSystem]);

  const sendJson = useCallback((payload: object): boolean => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify(payload));
    return true;
  }, []);

  const sendText = useCallback(
    (text: string) => {
      playerRef.current?.unlock();

      const say = text.match(/^\/say\s+([\s\S]+)/);
      if (say) {
        if (!sendJson({ type: 'speak', text: say[1] })) {
          addSystem('Not connected to the server.');
          return;
        }
        const id = nextId();
        setMessages((prev) => [...prev, { id, kind: 'user', text }]);
        return;
      }

      if (!sendJson({ type: 'start_run', text })) addSystem('Not connected to the server.');
    },
    [addSystem, sendJson],
  );

  const pause = useCallback(() => {
    playerRef.current?.stop();
    sendJson({ type: 'pause_run' });
  }, [sendJson]);

  const resume = useCallback(() => {
    playerRef.current?.unlock();
    sendJson({ type: 'resume_run' });
  }, [sendJson]);

  const stop = useCallback(() => {
    playerRef.current?.stop();
    sendJson({ type: 'playback_stop' });
    sendJson({ type: 'cancel_run' });
  }, [sendJson]);

  const takeOver = useCallback(() => {
    sendJson({ type: 'take_over' });
  }, [sendJson]);

  const finishTalking = useCallback(async () => {
    const mic = micRef.current;
    micRef.current = null;
    setTalking(false);
    if (mic) await mic.stop();
    setTranscribing(true);
    if (!sendJson({ type: 'ptt_end' })) setTranscribing(false);
  }, [sendJson]);

  const startTalking = useCallback(async () => {
    if (holdingRef.current) return;
    holdingRef.current = true;

    playerRef.current?.unlock();
    playerRef.current?.stop();

    if (!sendJson({ type: 'ptt_start' })) {
      holdingRef.current = false;
      addSystem('Not connected to the server.');
      return;
    }
    setTalking(true);

    const mic = new MicCapture();
    micRef.current = mic;
    startingRef.current = true;
    try {
      await mic.start((chunk) => {
        const socket = socketRef.current;
        if (socket && socket.readyState === WebSocket.OPEN) socket.send(chunk);
      });
    } catch (error) {
      startingRef.current = false;
      holdingRef.current = false;
      micRef.current = null;
      setTalking(false);
      sendJson({ type: 'ptt_end' });
      addSystem(`Microphone unavailable: ${error instanceof Error ? error.message : String(error)}`);
      return;
    }
    startingRef.current = false;

    // The button was released while the microphone was still starting.
    if (!holdingRef.current) await finishTalking();
  }, [addSystem, finishTalking, sendJson]);

  const stopTalking = useCallback(async () => {
    if (!holdingRef.current) return;
    holdingRef.current = false;
    if (startingRef.current) return;
    await finishTalking();
  }, [finishTalking]);

  return {
    status,
    sessionStatus,
    sessionMessage,
    messages,
    runState,
    talking,
    transcribing,
    sendText,
    pause,
    resume,
    stop,
    takeOver,
    startTalking,
    stopTalking,
  };
}