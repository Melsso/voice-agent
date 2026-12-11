export class AudioPlayer {
  private rate: number;
  private context: AudioContext | null = null;
  private nextStart = 0;
  private sources = new Set<AudioBufferSourceNode>();

  constructor(rate: number) {
    this.rate = rate;
  }

  setRate(rate: number): void {
    this.rate = rate;
  }

  unlock(): void {
    const context = this.ensureContext();
    if (context.state === "suspended") void context.resume();
  }

  enqueue(data: ArrayBuffer): void {
    const context = this.ensureContext();
    const samples = new Int16Array(data);
    const floats = new Float32Array(samples.length);
    for (let i = 0; i < samples.length; i++) floats[i] = samples[i] / 32768;

    const buffer = context.createBuffer(1, floats.length, this.rate);
    buffer.copyToChannel(floats, 0);

    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);

    const start = Math.max(context.currentTime + 0.02, this.nextStart);
    source.start(start);
    this.nextStart = start + buffer.duration;

    this.sources.add(source);
    source.onended = () => this.sources.delete(source);
  }

  stop(): void {
    for (const source of this.sources) {
      try {
        source.stop();
      } catch {
        // Already finished.
      }
    }
    this.sources.clear();
    this.nextStart = 0;
  }

  close(): void {
    this.stop();
    void this.context?.close();
    this.context = null;
  }

  private ensureContext(): AudioContext {
    if (!this.context) this.context = new AudioContext();
    return this.context;
  }
}
