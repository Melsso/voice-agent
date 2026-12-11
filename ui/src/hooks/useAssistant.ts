import { useCallback, useEffect, useRef, useState } from "react";

import { AudioPlayer } from "../lib/audio";
import { Listener } from "../lib/listener";
import type { ServerMessage } from "../lib/protocol";
import { SESSION_ID } from "../lib/session";
import type {
  ChatMessage,
  ConnectionStatus,
  RunState,
  SessionStatus,
} from "../types/assistant";

const RECONNECT_DELAY_MS = 1500;
const RETRY_WINDOW_MS = 20_000;
const CLOSE_EXPIRED = 4001;
const DEFAULT_TTS_RATE = 22_050;

let counter = 0;
const nextId = () => String(++counter);

function socketUrl(): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/ws?session=${SESSION_ID}`;
}

export function useAssistant() {
  const [status, setStatus] = useState<ConnectionStatus>("idle");
  const [running, setRunning] = useState(false);
  const [sessionStatus, setSessionStatus] = useState<SessionStatus>("starting");
  const [sessionMessage, setSessionMessage] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [runState, setRunState] = useState<RunState>("idle");
  const [talking, setTalking] = useState(false);
  const [transcribing, setTranscribing] = useState(false);

  const socketRef = useRef<WebSocket | null>(null);
  const playerRef = useRef<AudioPlayer | null>(null);
  const listenerRef = useRef<Listener | null>(null);
  const wantedRef = useRef(false);
  const retryTimerRef = useRef<number | undefined>(undefined);
  const retryDeadlineRef = useRef(0);
  const connectRef = useRef<() => void>(() => {});

  const addSystem = useCallback((text: string) => {
    const id = nextId();
    setMessages((prev) => [...prev, { id, kind: "system", text }]);
  }, []);

  const sendJson = useCallback((payload: object): boolean => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify(payload));
    return true;
  }, []);

  const handle = useCallback(
    (data: ServerMessage) => {
      switch (data.type) {
        case "session_status":
          setSessionStatus(data.status);
          setSessionMessage(data.message ?? "");
          break;

        case "state_changed":
          setRunState(data.state);
          if (data.state === "paused" || data.state === "listening") {
            playerRef.current?.stop();
          }
          break;

        case "run_started":
        case "user_message": {
          const id = nextId();
          setMessages((prev) => [
            ...prev,
            { id, kind: "user", text: data.text },
          ]);
          break;
        }

        case "text_delta": {
          const id = nextId();
          setMessages((prev) => {
            const last = prev[prev.length - 1];
            if (
              last &&
              last.kind === "assistant" &&
              last.runId === data.run_id
            ) {
              return [
                ...prev.slice(0, -1),
                { ...last, text: last.text + data.text },
              ];
            }
            return [
              ...prev,
              { id, kind: "assistant", text: data.text, runId: data.run_id },
            ];
          });
          break;
        }

        case "narration": {
          const id = nextId();
          setMessages((prev) => [
            ...prev,
            { id, kind: "narration", text: data.text },
          ]);
          break;
        }

        case "tool_called": {
          const id = nextId();
          setMessages((prev) => [
            ...prev,
            {
              id,
              kind: "tool",
              callId: data.call_id,
              name: data.name,
              args: JSON.stringify(data.arguments),
            },
          ]);
          break;
        }

        case "tool_result":
          setMessages((prev) =>
            prev.map((m) =>
              m.kind === "tool" && m.callId === data.call_id
                ? { ...m, result: data.content, isError: data.is_error }
                : m,
            ),
          );
          break;

        case "run_finished":
          if (data.status !== "completed") {
            addSystem(
              `Run ${data.status}${data.message ? `: ${data.message}` : ""}`,
            );
          }
          break;

        case "error":
          addSystem(data.message);
          break;

        case "transcript":
          setTranscribing(false);
          if (data.text && !data.submitted) {
            const id = nextId();
            setMessages((prev) => [
              ...prev,
              { id, kind: "user", text: data.text },
            ]);
          }
          break;

        case "tts_format":
          if (!playerRef.current) {
            playerRef.current = new AudioPlayer(data.sample_rate);
          } else {
            playerRef.current.setRate(data.sample_rate);
          }
          break;

        case "tts_stop":
          playerRef.current?.stop();
          break;

        case "voice_error":
          setTranscribing(false);
          addSystem(data.message);
          break;

        case "speech_barrier":
          break;
      }
    },
    [addSystem],
  );

  const teardown = useCallback(async () => {
    wantedRef.current = false;
    window.clearTimeout(retryTimerRef.current);
    retryDeadlineRef.current = 0;

    const listener = listenerRef.current;
    listenerRef.current = null;

    socketRef.current?.close();
    playerRef.current?.close();
    playerRef.current = null;

    setRunning(false);
    setStatus("idle");
    setRunState("idle");
    setTalking(false);
    setTranscribing(false);
    setSessionStatus("starting");
    setSessionMessage("");

    await listener?.stop();
  }, []);

  const connect = useCallback(() => {
    const current = new WebSocket(socketUrl());
    current.binaryType = "arraybuffer";
    socketRef.current = current;

    current.onopen = () => {
      retryDeadlineRef.current = 0;
      setMessages([]);
      setRunState("idle");
      setSessionStatus("starting");
      setSessionMessage("");
      setStatus("connected");
    };

    current.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
      if (typeof event.data === "string") {
        try {
          handle(JSON.parse(event.data) as ServerMessage);
        } catch {
          console.warn("Ignoring unreadable server message");
        }
      } else {
        playerRef.current?.enqueue(event.data);
      }
    };

    current.onclose = (event) => {
      if (socketRef.current === current) socketRef.current = null;
      setRunState("idle");
      setTranscribing(false);
      setTalking(false);

      if (!wantedRef.current) {
        setStatus("idle");
        return;
      }
      if (event.code === CLOSE_EXPIRED) {
        void teardown();
        addSystem(
          "Your browser session expired. Press play to start a new one.",
        );
        return;
      }

      setStatus("disconnected");
      const now = Date.now();
      if (retryDeadlineRef.current === 0) {
        retryDeadlineRef.current = now + RETRY_WINDOW_MS;
      }
      if (now > retryDeadlineRef.current) {
        void teardown();
        addSystem(
          "Lost the connection to the server. Press play to try again.",
        );
        return;
      }
      retryTimerRef.current = window.setTimeout(() => {
        setStatus("connecting");
        connectRef.current();
      }, RECONNECT_DELAY_MS);
    };
  }, [addSystem, handle, teardown]);

  useEffect(() => {
    connectRef.current = connect;
  }, [connect]);

  useEffect(() => {
    return () => {
      wantedRef.current = false;
      window.clearTimeout(retryTimerRef.current);
      socketRef.current?.close();
      playerRef.current?.close();
      void listenerRef.current?.stop();
    };
  }, []);

  const start = useCallback(async () => {
    if (wantedRef.current) return;
    wantedRef.current = true;
    retryDeadlineRef.current = 0;
    setRunning(true);
    setStatus("connecting");

    if (!playerRef.current)
      playerRef.current = new AudioPlayer(DEFAULT_TTS_RATE);
    playerRef.current.unlock();

    connectRef.current();

    const listener = new Listener();
    listenerRef.current = listener;
    try {
      await listener.start({
        onSpeechStart: () => {
          playerRef.current?.stop();
          setTalking(true);
          sendJson({ type: "speech_start" });
        },
        onSpeech: (pcm) => {
          setTalking(false);
          const socket = socketRef.current;
          if (socket && socket.readyState === WebSocket.OPEN) {
            setTranscribing(true);
            socket.send(pcm);
            socket.send(JSON.stringify({ type: "speech_end" }));
          }
        },
      });
    } catch (error) {
      if (listenerRef.current === listener) listenerRef.current = null;
      addSystem(
        `Microphone unavailable: ${error instanceof Error ? error.message : String(error)}`,
      );
      return;
    }

    if (!wantedRef.current) await listener.stop();
  }, [addSystem, sendJson]);

  const stop = useCallback(() => {
    sendJson({ type: "playback_stop" });
    sendJson({ type: "cancel_run" });
    void teardown();
  }, [sendJson, teardown]);

  const sendText = useCallback(
    (text: string) => {
      playerRef.current?.unlock();

      const say = text.match(/^\/say\s+([\s\S]+)/);
      if (say) {
        if (!sendJson({ type: "speak", text: say[1] })) {
          addSystem("Not connected to the server.");
          return;
        }
        const id = nextId();
        setMessages((prev) => [...prev, { id, kind: "user", text }]);
        return;
      }

      if (!sendJson({ type: "user_input", text }))
        addSystem("Not connected to the server.");
    },
    [addSystem, sendJson],
  );

  const pause = useCallback(() => {
    playerRef.current?.stop();
    sendJson({ type: "pause_run" });
  }, [sendJson]);

  const resume = useCallback(() => {
    playerRef.current?.unlock();
    sendJson({ type: "resume_run" });
  }, [sendJson]);

  const takeOver = useCallback(() => {
    sendJson({ type: "take_over" });
  }, [sendJson]);

  return {
    status,
    running,
    sessionStatus,
    sessionMessage,
    messages,
    runState,
    talking,
    transcribing,
    start,
    stop,
    sendText,
    pause,
    resume,
    takeOver,
  };
}
