import { MicVAD } from "@ricky0123/vad-web";

const VAD_PATH = "/vad/";

export type ListenerHandlers = {
  onSpeechStart: () => void;
  onSpeech: (pcm: ArrayBuffer) => void;
};

function toPcm16(samples: Float32Array): ArrayBuffer {
  const out = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    out[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return out.buffer;
}

export class Listener {
  private vad: MicVAD | null = null;

  async start(handlers: ListenerHandlers): Promise<void> {
    this.vad = await MicVAD.new({
      model: "v5",
      baseAssetPath: VAD_PATH,
      onnxWASMBasePath: VAD_PATH,
      ortConfig: (ort) => {
        ort.env.wasm.numThreads = 1;
      },
      getStream: () =>
        navigator.mediaDevices.getUserMedia({
          audio: {
            channelCount: 1,
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          },
        }),
      positiveSpeechThreshold: 0.5,
      negativeSpeechThreshold: 0.35,
      minSpeechMs: 200,
      redemptionMs: 800,
      preSpeechPadMs: 300,
      onSpeechRealStart: () => {
        console.debug("[listener] speech start");
        handlers.onSpeechStart();
      },
      onVADMisfire: () => {
        console.debug("[listener] misfire: too short, dropped");
      },
      onSpeechEnd: (audio) => {
        console.debug(
          `[listener] speech end: ${(audio.length / 16000).toFixed(2)}s sent`,
        );
        handlers.onSpeech(toPcm16(audio));
      },
    });
    await this.vad.start();
  }

  async stop(): Promise<void> {
    const vad = this.vad;
    this.vad = null;
    await vad?.destroy();
  }
}
