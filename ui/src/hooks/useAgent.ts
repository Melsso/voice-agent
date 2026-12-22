import { useCallback, useEffect, useRef, useState } from "react";

import {
  parseServerMessage,
  type ActionStatus,
  type ClientMessage,
  type EffectValue,
  type ServerMessage,
  type StateValue,
} from "../lib/protocol";
import { ServerVoice, serverVoiceSupported } from "../lib/serverVoice";

export type Phase =
  "idle" | "connecting" | "starting" | "ready" | "ended" | "disconnected";

export type LlmView = {
  mode: "live" | "scripted";
  reason: string | null;
  resetsAt: number | null;
};

export type AgentView = {
  phase: Phase;
  message: string;
  agentState: StateValue;
  error: string | null;
  listening: boolean;
  voice: boolean;
  micPending: boolean;
  elapsedMs: number;
  ttlS: number;
  llm: LlmView;
};

export type Line = {
  id: string;
  tool: string;
  effect: EffectValue | "reply";
  status: ActionStatus;
  text: string;
  summary?: string;
  waitMs: number | null;
  toolMs?: number;
  confirmMs?: number;
};

export type Group = { kind: "agent"; id: string; lines: Line[] };

export type ChatItem = { kind: "user"; id: string; text: string } | Group;

type ActionMessage = Extract<ServerMessage, { type: "action" }>;

const INITIAL: AgentView = {
  phase: "idle",
  message: "",
  agentState: "idle",
  error: null,
  listening: false,
  voice: false,
  micPending: false,
  elapsedMs: 0,
  ttlS: 600,
  llm: { mode: "live", reason: null, resetsAt: null },
};

const FINAL_PHASES: ReadonlySet<Phase> = new Set(["idle", "ended"]);

let counter = 0;
const nextId = () => String(++counter);

function socketUrl(takeover: boolean): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  const query = takeover ? "?takeover=1" : "";
  return `${scheme}://${window.location.host}/ws${query}`;
}

function updateGroup(
  items: ChatItem[],
  change: (group: Group) => Group,
): ChatItem[] {
  const last = items[items.length - 1];
  if (last?.kind === "agent") {
    return [...items.slice(0, -1), change(last)];
  }
  return [...items, change({ kind: "agent", id: nextId(), lines: [] })];
}

function addText(
  items: ChatItem[],
  turn: number,
  delta: string,
  waitMs: number | null,
): ChatItem[] {
  return updateGroup(items, (group) => {
    const id = `text-${turn}`;
    const index = group.lines.findIndex((line) => line.id === id);
    if (index === -1) {
      const line: Line = {
        id,
        tool: "reply",
        effect: "reply",
        status: "done",
        text: delta,
        waitMs,
      };
      return { ...group, lines: [...group.lines, line] };
    }
    const lines = group.lines.map((line, i) =>
      i === index ? { ...line, text: line.text + delta } : line,
    );
    return { ...group, lines };
  });
}

function startAction(
  items: ChatItem[],
  message: ActionMessage,
  waitMs: number | null,
): ChatItem[] {
  return updateGroup(items, (group) => {
    const line: Line = {
      id: message.id,
      tool: message.tool,
      effect: message.effect,
      status: message.status,
      text: typeof message.args.say === "string" ? message.args.say : "",
      summary: message.summary,
      toolMs: message.ms,
      confirmMs: message.confirm_ms,
      waitMs,
    };
    return { ...group, lines: [...group.lines, line] };
  });
}

function finishAction(items: ChatItem[], message: ActionMessage): ChatItem[] {
  for (let i = items.length - 1; i >= 0; i--) {
    const item = items[i];
    if (item.kind !== "agent") continue;
    const index = item.lines.findIndex((line) => line.id === message.id);
    if (index === -1) continue;
    const lines = item.lines.map((line, j) =>
      j === index
        ? {
            ...line,
            status: message.status,
            summary: message.summary,
            toolMs: message.ms,
            confirmMs: message.confirm_ms,
          }
        : line,
    );
    return [...items.slice(0, i), { ...item, lines }, ...items.slice(i + 1)];
  }
  return startAction(items, message, null);
}

export function useAgent(onFrame: (jpeg: ArrayBuffer) => void) {
  const [view, setView] = useState<AgentView>(INITIAL);
  const [items, setItems] = useState<ChatItem[]>([]);
  const socketRef = useRef<WebSocket | null>(null);
  const voiceRef = useRef<ServerVoice | null>(null);
  const onFrameRef = useRef(onFrame);
  const markRef = useRef<number | null>(null);

  useEffect(() => {
    onFrameRef.current = onFrame;
  }, [onFrame]);

  const send = useCallback((message: ClientMessage): boolean => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return false;
    socket.send(JSON.stringify(message));
    return true;
  }, []);

  const sendAudio = useCallback((chunk: ArrayBuffer): boolean => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return false;
    socket.send(chunk);
    return true;
  }, []);

  const setListening = useCallback((listening: boolean): void => {
    setView((prev) => ({ ...prev, listening, micPending: false }));
  }, []);

  const voice = useCallback((): ServerVoice => {
    voiceRef.current ??= new ServerVoice(send, sendAudio, setListening);
    return voiceRef.current;
  }, [send, sendAudio, setListening]);

  const stopVoice = useCallback((): void => {
    voiceRef.current?.stop();
    voiceRef.current?.cancelSpeech();
  }, []);

  const handle = useCallback(
    (root: ServerMessage): void => {
      const apply = (message: ServerMessage, replay: boolean): void => {
        const at = replay ? null : performance.now();
        const wait = (): number | null =>
          at === null || markRef.current === null ? null : at - markRef.current;
        switch (message.type) {
          case "session_status": {
            const available = message.voice === true && serverVoiceSupported();
            const ready = message.status === "ready";
            setView((prev) => ({
              ...prev,
              phase: message.status,
              message: message.message ?? "",
              voice: available,
              micPending: ready && available,
              elapsedMs: (message.elapsed_s ?? 0) * 1000,
              ttlS: message.ttl_s ?? prev.ttlS,
            }));
            if (ready && available) voice().start();
            if (message.status === "ended") stopVoice();
            break;
          }
          case "llm_status":
            setView((prev) => ({
              ...prev,
              llm: {
                mode: message.mode,
                reason: message.reason ?? null,
                resetsAt: message.resets_at ?? null,
              },
            }));
            break;
          case "state":
            if (at !== null && message.value === "thinking") {
              markRef.current = at;
            }
            setView((prev) => ({ ...prev, agentState: message.value }));
            break;
          case "error":
            setView((prev) => ({ ...prev, error: message.message }));
            break;
          case "transcript":
            if (at !== null) markRef.current = at;
            setItems((prev) => [
              ...prev,
              { kind: "user", id: nextId(), text: message.text },
            ]);
            break;
          case "agent_text": {
            const waited = wait();
            setItems((prev) =>
              addText(prev, message.turn, message.delta, waited),
            );
            break;
          }
          case "action": {
            const waited = wait();
            setItems((prev) =>
              message.status === "started"
                ? startAction(prev, message, waited)
                : finishAction(prev, message),
            );
            break;
          }
          case "history":
            for (const entry of message.messages) apply(entry, true);
            break;
          case "speak":
            if (!replay) {
              voice().speak(
                message.id,
                message.text,
                message.audio,
                message.rate,
              );
            }
            break;
          case "speak_stop":
            if (!replay) voice().cancelSpeech();
            break;
        }
      };
      apply(root, false);
    },
    [voice, stopVoice],
  );

  const connect = useCallback(
    (takeover: boolean): void => {
      if (socketRef.current) return;
      setView({ ...INITIAL, phase: "connecting" });
      setItems([]);
      markRef.current = null;
      if (serverVoiceSupported()) voice().unlock();

      const socket = new WebSocket(socketUrl(takeover));
      socket.binaryType = "arraybuffer";
      socketRef.current = socket;

      socket.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
        if (typeof event.data === "string") {
          const message = parseServerMessage(event.data);
          if (message) handle(message);
          return;
        }
        onFrameRef.current(event.data);
      };

      socket.onclose = () => {
        if (socketRef.current === socket) socketRef.current = null;
        stopVoice();
        setView((prev) =>
          FINAL_PHASES.has(prev.phase)
            ? prev
            : {
                ...prev,
                phase: "disconnected",
                micPending: false,
                message: "The connection was lost.",
              },
        );
      };
    },
    [handle, voice, stopVoice],
  );

  const start = useCallback((): void => connect(false), [connect]);
  const takeOver = useCallback((): void => connect(true), [connect]);

  const stop = useCallback((): void => {
    const socket = socketRef.current;
    if (!socket) return;
    send({ type: "stop" });
    socketRef.current = null;
    socket.close();
    stopVoice();
    setView(INITIAL);
    setItems([]);
  }, [send, stopVoice]);

  const pause = useCallback((): void => {
    send({ type: "pause" });
  }, [send]);

  const resume = useCallback((): void => {
    send({ type: "resume" });
  }, [send]);

  const sendText = useCallback(
    (text: string): void => {
      setView((prev) => ({ ...prev, error: null }));
      send({ type: "user_input", text });
    },
    [send],
  );

  const toggleMic = useCallback((): void => {
    const current = voice();
    if (current.active) current.stop();
    else current.start();
  }, [voice]);

  useEffect(() => {
    return () => {
      socketRef.current?.close();
      socketRef.current = null;
      stopVoice();
    };
  }, [stopVoice]);

  return {
    ...view,
    items,
    micSupported: view.voice,
    start,
    takeOver,
    stop,
    pause,
    resume,
    sendText,
    toggleMic,
  };
}
