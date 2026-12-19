// The candidate's side of a live interview: microphone in, interviewer audio out, over one WebSocket.
// Survives refreshes and server redeploys by reconnecting with the same token: the server resumes from its database.
import { WS } from "./api";

export type Phase = "connecting" | "speaking" | "listening" | "thinking" | "reconnecting" | "ended" | "blocked";
export type Line = { role: "ai" | "candidate"; text: string; interrupted?: boolean; live?: boolean };
export type Events = {
  phase: (p: Phase) => void;
  lines: (l: Line[]) => void;
  clock: (elapsed: number, remaining: number) => void;
  progress: (topic: number, topics: number) => void;
  level: (mic: number, ai: number) => void;
  notice: (text: string, level: string) => void;
  latency: (ms: number) => void;
  ended: (reason: string) => void;
  question?: (q: string) => void;   // the topic question, kept on screen while the candidate answers
};

const SR = 16000;

export class VoiceClient {
  private ws: WebSocket | null = null;
  private ctx: AudioContext | null = null;
  private mic: MediaStream | null = null;
  private node: AudioWorkletNode | null = null;
  private analyser: AnalyserNode | null = null;
  private out: GainNode | null = null;
  private sources: AudioBufferSourceNode[] = [];
  private fillerSources = new Set<AudioBufferSourceNode>();
  private aiRms = 0;
  private nextAt = 0;
  private utt = "";                 // the interviewer utterance currently playing
  private uttStart = 0;             // AudioContext time its first chunk started
  private uttDone = false;          // server has sent every chunk of it
  private pendingMeta: any = null;
  private lines: Line[] = [];
  private noise = 0.004;
  private loudRun = 0;
  private attempts = 0;
  private stopped = false;
  private phase: Phase = "connecting";
  private playedTimer: any = null;
  private rafId = 0;
  muted = false;

  constructor(private token: string, private ev: Events) {}

  async start(): Promise<void> {
    this.ctx = new AudioContext();
    await this.ctx.resume();                 // autoplay policies: we are inside the click that started the interview
    await this.ctx.audioWorklet.addModule("/mic-worklet.js");
    this.mic = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    const src = this.ctx.createMediaStreamSource(this.mic);
    this.node = new AudioWorkletNode(this.ctx, "mic-processor");
    this.node.port.onmessage = (e) => this.onMic(e.data.pcm, e.data.rms);
    src.connect(this.node);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 512;
    this.out = this.ctx.createGain();
    this.out.connect(this.analyser);
    this.analyser.connect(this.ctx.destination);
    this.loop();
    this.connect();
    this.playedTimer = setInterval(() => this.reportPlayed(), 300);
    document.addEventListener("visibilitychange", this.onVisibility);
    window.addEventListener("blur", this.onBlur);
    window.addEventListener("focus", this.onFocus);
  }

  // Leaving the interview tab is noted (when, for how long) for a person to look at; it never changes a score.
  private awayAt = 0;
  private onVisibility = () => { if (document.hidden) this.markAway(); else this.markBack(); };
  private onBlur = () => this.markAway();
  private onFocus = () => this.markBack();
  private markAway() { if (!this.awayAt && !this.stopped) this.awayAt = performance.now(); }
  private markBack() {
    if (!this.awayAt) return;
    const ms = Math.round(performance.now() - this.awayAt);
    this.awayAt = 0;
    if (ms >= 1500) this.send({ t: "integrity", kind: "tab_away", ms });
  }

  private setPhase(p: Phase) {
    if (this.phase === "ended" || this.phase === "blocked") return;
    this.phase = p;
    this.ev.phase(p);
  }

  private connect() {
    if (this.stopped) return;
    const ws = new WebSocket(`${WS}/ws/${this.token}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onmessage = (m) => (typeof m.data === "string" ? this.onJson(JSON.parse(m.data)) : this.onAudio(m.data));
    ws.onclose = (e) => {
      if (this.ws !== ws || this.stopped) return;
      this.stopPlayback();
      if (e.code === 4403 || e.code === 4404) return this.setPhase("blocked");
      if (this.phase === "ended" || this.phase === "blocked") return;
      this.setPhase("reconnecting");
      const wait = Math.min(8000, 250 * 2 ** this.attempts++);
      setTimeout(() => this.connect(), wait);
    };
  }

  private send(o: object) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(o));
  }

  // Proctoring notes wait out a reconnect rather than being lost.
  private pendingIntegrity: object[] = [];
  integrity(e: object) {
    const m = { t: "integrity", ...e };
    if (this.ws?.readyState === WebSocket.OPEN && this.phase !== "connecting") this.send(m);
    else if (this.pendingIntegrity.length < 200) this.pendingIntegrity.push(m);
  }

  private onJson(m: any) {
    switch (m.t) {
      case "ready":
        this.attempts = 0;
        this.lines = (m.history || []).map((h: any) => ({ role: h.role, text: h.text, interrupted: h.interrupted }));
        this.ev.lines([...this.lines]);
        this.setPhase("thinking");
        if (m.topics) this.ev.progress(m.topic || 0, m.topics);
        this.ev.question?.(m.question || "");
        if (m.remaining_s != null) this.ev.clock(m.elapsed_s, m.remaining_s);
        for (const q of this.pendingIntegrity.splice(0)) this.send(q);
        if (m.resume) this.ev.notice("Reconnected. Your interview was saved, and the clock was paused while you were away.", "info");
        break;
      case "ai_start":
        this.utt = m.utt; this.uttDone = false; this.uttStart = 0;
        if (m.question) this.ev.question?.(m.question);
        else if (["qa_invite", "qa_answer", "wrap"].includes(m.act)) this.ev.question?.("");
        this.lines.push({ role: "ai", text: "", live: true });
        this.ev.lines([...this.lines]);
        break;
      case "ai_text": {
        const last = this.lines[this.lines.length - 1];
        if (last?.role === "ai" && last.live) last.text = (last.text + " " + m.text).trim();
        this.ev.lines([...this.lines]);
        break;
      }
      case "audio":
        this.pendingMeta = m;
        break;
      case "ai_done":
        this.uttDone = true;
        { const last = this.lines[this.lines.length - 1]; if (last?.live) last.live = false; }
        this.ev.lines([...this.lines]);
        if (!this.sources.length) this.finishedPlaying();
        break;
      case "stop_audio":
        if (m.utt === "filler") this.stopFillers();
        else this.stopPlayback();
        break;
      case "candidate_speaking":
        this.setPhase("listening");
        break;
      case "candidate_text":
        if (m.text) {
          const last = this.lines[this.lines.length - 1];
          if (m.merged && last?.role === "candidate") last.text = (last.text + " " + m.text).trim();
          else this.lines.push({ role: "candidate", text: m.text });
          this.ev.lines([...this.lines]);
          this.setPhase("thinking");
        }
        break;
      case "clock":
        this.ev.clock(m.elapsed_s, m.remaining_s);
        break;
      case "progress":
        this.ev.progress(m.topic, m.topics);
        break;
      case "metrics":
        if (m.first_audio_ms) this.ev.latency(m.first_audio_ms);
        break;
      case "notice":
        this.ev.notice(m.text, m.level);
        break;
      case "closing":
        if (m.reason === "superseded") { this.stopped = true; this.ev.notice("This interview was opened in another tab, so it continues there.", "warn"); this.setPhase("blocked"); }
        else this.ev.notice("The server is restarting. Reconnecting automatically: nothing is lost.", "info");
        break;
      case "ended":
        this.setPhase("ended");
        this.ev.ended(m.reason);
        this.stop(false);
        break;
      case "error":
        if (m.code === "no_consent") this.setPhase("blocked");
        break;
    }
  }

  private onAudio(buf: ArrayBuffer) {
    if (!this.ctx || !this.out) return;
    const meta = this.pendingMeta || {};
    const pcm = new Int16Array(buf);
    const f = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i++) f[i] = pcm[i] / 32768;
    const ab = this.ctx.createBuffer(1, f.length, SR);
    ab.copyToChannel(f, 0);
    const s = this.ctx.createBufferSource();
    s.buffer = ab;
    s.connect(this.out);
    const at = Math.max(this.ctx.currentTime + 0.03, this.nextAt);
    s.start(at);
    this.nextAt = at + ab.duration;
    if (!meta.filler && meta.utt === this.utt && !this.uttStart) this.uttStart = at;
    this.sources.push(s);
    if (meta.filler) this.fillerSources.add(s);
    this.setPhase("speaking");
    s.onended = () => {
      this.fillerSources.delete(s);
      this.sources = this.sources.filter((x) => x !== s);
      if (!this.sources.length && this.uttDone) this.finishedPlaying();
    };
  }

  private playedMs(): number {
    if (!this.ctx || !this.uttStart) return 0;
    return Math.max(0, Math.round((this.ctx.currentTime - this.uttStart) * 1000));
  }

  private reportPlayed() {
    if (this.sources.length && this.utt) this.send({ t: "played", utt: this.utt, ms: this.playedMs() });
  }

  private finishedPlaying() {
    if (this.utt) this.send({ t: "playback_done", utt: this.utt });
    if (this.phase === "speaking") this.setPhase("listening");
  }

  private stopFillers() {
    for (const s of this.fillerSources) { try { s.onended = null; s.stop(); } catch {} }
    this.sources = this.sources.filter((x) => !this.fillerSources.has(x));
    this.fillerSources.clear();
    if (!this.sources.length) this.nextAt = 0;
  }

  private stopPlayback() {
    for (const s of this.sources) { try { s.onended = null; s.stop(); } catch {} }
    this.sources = [];
    this.fillerSources.clear();
    this.nextAt = 0;
    const last = this.lines[this.lines.length - 1];
    if (last?.role === "ai" && last.live) { last.live = false; last.interrupted = true; this.ev.lines([...this.lines]); }
  }

  private onMic(pcm: ArrayBuffer, rms: number) {
    if (this.muted) return;
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(pcm);
    // Local barge-in: the candidate talks over the interviewer. Stop playback at once, then tell the server what was heard.
    const playing = this.sources.length > 0;
    const onlyFiller = playing && this.sources.every((x) => this.fillerSources.has(x));
    if (!playing) this.noise = 0.95 * this.noise + 0.05 * Math.min(rms, 0.05);
    // While Maya is audible, some of her own voice leaks back through speakers even after echo cancellation,
    // so the bar rises with her loudness: only a voice clearly louder than her echo counts as the candidate.
    const bar = playing ? Math.max(0.025, this.noise * 4, this.aiRms * 0.5) : Math.max(0.02, this.noise * 3.5);
    this.loudRun = rms > bar ? this.loudRun + 1 : 0;
    if (playing && this.loudRun >= 3) {
      if (onlyFiller) this.stopFillers();
      else {
        this.send({ t: "barge_in", utt: this.utt, ms: this.playedMs() });
        this.stopPlayback();
      }
      this.setPhase("listening");
      this.loudRun = 0;
    }
    this.micLevel = Math.min(1, rms * 12);
  }

  private micLevel = 0;

  private loop = () => {
    let ai = 0;
    if (this.analyser) {
      const d = new Uint8Array(this.analyser.fftSize);
      this.analyser.getByteTimeDomainData(d);
      let s = 0;
      for (const v of d) s += ((v - 128) / 128) ** 2;
      this.aiRms = Math.sqrt(s / d.length);
      ai = Math.min(1, this.aiRms * 6);
    }
    this.ev.level(this.micLevel, ai);
    this.micLevel *= 0.85;
    this.rafId = requestAnimationFrame(this.loop);
  };

  /** Chaos mode: drop the connection as a flaky network would. The client reconnects and the server resumes. */
  simulateDrop() {
    this.ws?.close();
  }

  endInterview() {
    this.send({ t: "end" });
  }

  /** "Repeat the question" / "Give me a moment" as buttons, for candidates who would rather not say it. */
  control(action: "repeat" | "moment") {
    this.send({ t: "control", action });
  }

  stop(close = true) {
    this.stopped = true;
    document.removeEventListener("visibilitychange", this.onVisibility);
    window.removeEventListener("blur", this.onBlur);
    window.removeEventListener("focus", this.onFocus);
    clearInterval(this.playedTimer);
    cancelAnimationFrame(this.rafId);
    if (close) this.ws?.close();
    this.mic?.getTracks().forEach((t) => t.stop());
    setTimeout(() => { if (this.ctx && this.ctx.state !== "closed") this.ctx.close().catch(() => {}); }, 1500);
  }
}

// Mic check before the interview: level meter only, nothing is sent anywhere.
export async function micCheck(onLevel: (l: number) => void): Promise<() => void> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  const ctx = new AudioContext();
  const an = ctx.createAnalyser();
  an.fftSize = 512;
  ctx.createMediaStreamSource(stream).connect(an);
  const d = new Uint8Array(an.fftSize);
  let id = 0;
  const tick = () => {
    an.getByteTimeDomainData(d);
    let s = 0;
    for (const v of d) s += ((v - 128) / 128) ** 2;
    onLevel(Math.min(1, Math.sqrt(s / d.length) * 10));
    id = requestAnimationFrame(tick);
  };
  tick();
  return () => { cancelAnimationFrame(id); stream.getTracks().forEach((t) => t.stop()); if (ctx.state !== "closed") ctx.close().catch(() => {}); };
}

/** Record a few seconds at 16 kHz PCM16, the same way the interview does, for the practice step. */
export async function recordSample(seconds: number): Promise<ArrayBuffer> {
  const ctx = new AudioContext();
  await ctx.resume();
  await ctx.audioWorklet.addModule("/mic-worklet.js");
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  const node = new AudioWorkletNode(ctx, "mic-processor");
  const chunks: ArrayBuffer[] = [];
  node.port.onmessage = (e) => chunks.push(e.data.pcm);
  ctx.createMediaStreamSource(stream).connect(node);
  await new Promise((r) => setTimeout(r, seconds * 1000));
  stream.getTracks().forEach((t) => t.stop());
  if (ctx.state !== "closed") await ctx.close().catch(() => {});
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.byteLength, 0));
  let o = 0;
  for (const c of chunks) { out.set(new Uint8Array(c), o); o += c.byteLength; }
  return out.buffer;
}
