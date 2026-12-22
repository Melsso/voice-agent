import { Listener } from "./listener";
import type { ClientMessage } from "./protocol";

const MAX_BYTES = 16000 * 2 * 30;

function lastSeconds(pcm: ArrayBuffer): ArrayBuffer {
  return pcm.byteLength > MAX_BYTES
    ? pcm.slice(pcm.byteLength - MAX_BYTES)
    : pcm;
}

export function serverVoiceSupported(): boolean {
  return (
    typeof navigator.mediaDevices?.getUserMedia === "function" &&
    typeof AudioWorkletNode === "function"
  );
}

function decodePcm(encoded: string): Float32Array<ArrayBuffer> {
  const binary = atob(encoded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const ints = new Int16Array(bytes.buffer, 0, Math.floor(bytes.length / 2));
  const samples = new Float32Array(ints.length);
  for (let i = 0; i < ints.length; i++) samples[i] = ints[i] / 32768;
  return samples;
}

export class ServerVoice {
  private send: (message: ClientMessage) => boolean;
  private sendAudio: (chunk: ArrayBuffer) => boolean;
  private onChange: (listening: boolean) => void;
  private context: AudioContext | null = null;
  private listener: Listener | null = null;
  private wanted = false;
  private nextStart = 0;
  private playing = new Set<AudioBufferSourceNode>();

  constructor(
    send: (message: ClientMessage) => boolean,
    sendAudio: (chunk: ArrayBuffer) => boolean,
    onChange: (listening: boolean) => void,
  ) {
    this.send = send;
    this.sendAudio = sendAudio;
    this.onChange = onChange;
  }

  get active(): boolean {
    return this.wanted;
  }

  unlock(): void {
    const context = this.ensureContext();
    void context.resume();
  }

  start(): void {
    if (this.wanted) return;
    this.wanted = true;
    void this.begin();
  }

  stop(): void {
    this.wanted = false;
    const listener = this.listener;
    this.listener = null;
    void listener?.stop();
    this.onChange(false);
  }

  speak(id: string, _text: string, audio?: string, rate?: number): void {
    if (!audio || !rate) {
      this.send({ type: "speak_done", id });
      return;
    }
    const context = this.ensureContext();
    void context.resume();
    const samples = decodePcm(audio);
    const buffer = context.createBuffer(1, Math.max(samples.length, 1), rate);
    buffer.copyToChannel(samples, 0);
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    const when = Math.max(context.currentTime, this.nextStart);
    this.nextStart = when + buffer.duration;
    this.playing.add(source);
    source.onended = () => {
      if (!this.playing.delete(source)) return;
      this.send({ type: "speak_done", id });
    };
    source.start(when);
  }

  cancelSpeech(): void {
    const sources = [...this.playing];
    this.playing.clear();
    this.nextStart = 0;
    for (const source of sources) {
      source.onended = null;
      try {
        source.stop();
      } catch {
        continue;
      }
    }
  }

  private ensureContext(): AudioContext {
    this.context ??= new AudioContext();
    return this.context;
  }

  private async begin(): Promise<void> {
    const listener = new Listener();
    this.listener = listener;
    try {
      await listener.start({
        onSpeechStart: () => {
          this.cancelSpeech();
          this.send({ type: "speech_start" });
        },
        onSpeech: (pcm) => {
          this.sendAudio(lastSeconds(pcm));
        },
      });
    } catch {
      this.stop();
      return;
    }
    if (!this.wanted) await listener.stop();
    else this.onChange(true);
  }
}
