class PcmCapture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.ratio = sampleRate / options.processorOptions.targetRate;
    this.position = 0;
    this.sum = 0;
    this.count = 0;
    this.out = [];
    this.flushAt = Math.round(options.processorOptions.targetRate / 10);
    this.port.onmessage = (event) => {
      if (event.data === 'flush') this.flush();
    }
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;

    for (let i = 0; i < channel.length; i++) {
      this.sum += channel[i];
      this.count += 1;
      this.position += 1;

      if (this.position >= this.ratio) {
        this.position -= this.ratio;
        const sample = Math.max(-1, Math.min(1, this.sum / this.count));
        this.out.push(sample < 0 ? sample * 0x8000 : sample * 0x7fff);
        this.sum = 0;
        this.count = 0;
        if (this.out.length >= this.flushAt) this.flush();
      }
    }
    return true;
  }

  flush() {
    if (this.out.length === 0) return;
    const buffer = new Int16Array(this.out);
    this.out = [];
    this.port.postMessage(buffer.buffer, [buffer.buffer]);
  }
}

registerProcessor('pcm-capture', PcmCapture);