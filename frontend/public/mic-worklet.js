// Captures the microphone, resamples to 16 kHz mono PCM16 and posts 100 ms chunks plus a loudness reading.
class MicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.phase = 0; this.sum = 0; this.n = 0;
    this.out = new Int16Array(1600); this.o = 0; this.sq = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      this.sum += ch[i]; this.n++; this.phase += 1;
      if (this.phase >= this.ratio) {
        const v = Math.max(-1, Math.min(1, this.sum / this.n));
        this.out[this.o++] = v < 0 ? v * 32768 : v * 32767;
        this.sq += v * v;
        this.sum = 0; this.n = 0; this.phase -= this.ratio;
        if (this.o === 1600) {
          const rms = Math.sqrt(this.sq / 1600);
          this.port.postMessage({ pcm: this.out.buffer, rms }, [this.out.buffer]);
          this.out = new Int16Array(1600); this.o = 0; this.sq = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("mic-processor", MicProcessor);
