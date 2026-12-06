const TARGET_RATE = 16000

export class AudioPlayer {
  readonly rate: number;
  private context: AudioContext | null = null;
  private nextStart = 0;
  private sources = new Set<AudioBufferSourceNode>();

  constructor(rate: number) {
    this.rate = rate;
  }

  unlock(): void {
    const context = this.ensureContext();
    if (context.state === 'suspended') void context.resume();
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

export class MicCapture {
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private node: AudioWorkletNode | null = null;

  async start(onChunk: (pcm: ArrayBuffer) => void): Promise<void> {
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      this.context = new AudioContext();
      await this.context.audioWorklet.addModule('/pcm-capture-worklet.js');

      const source = this.context.createMediaStreamSource(this.stream);
      const node = new AudioWorkletNode(this.context, 'pcm-capture', {
        processorOptions: { targetRate: TARGET_RATE },
      });
      node.port.onmessage = (event: MessageEvent<ArrayBuffer>) => onChunk(event.data);

      const mute = this.context.createGain();
      mute.gain.value = 0;
      source.connect(node);
      node.connect(mute);
      mute.connect(this.context.destination);

      this.node = node;
    } catch (error) {
      await this.release();
      throw error;
    }
  }

  async stop(): Promise<void> {
    if (this.node) {
      this.node.port.postMessage('flush');
      await new Promise((resolve) => setTimeout(resolve, 60));
    }
    await this.release();
  }

  private async release(): Promise<void> {
    this.node?.disconnect();
    this.node = null;
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    if (this.context) {
      await this.context.close().catch(() => undefined);
      this.context = null;
    }
  }
}