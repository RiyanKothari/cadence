// Proctoring, entirely in the candidate's browser: no video or image ever leaves the device, only events
// ("looked down for 6 s at 4:12"). What it watches, as proctoring tools do:
//   camera   face present, more than one face, head and eyes turned down (a phone or notes) or away, a phone or a
//            second screen in view (object detection), a virtual camera standing in for a real one
//   screen   leaving the tab (in voice.ts), more than one display, the window shrunk to share the screen,
//            leaving full screen, typing or copy-paste during a spoken interview
// Every event is a note for a person with an innocent reading; nothing here changes a score.

type Ev = { kind: string; ms?: number; count?: number; pct?: number; detail?: string };
const PHONE_WARN = "A phone is in view. Please put it away for the rest of the interview.";
export type ProctorView = { ready: boolean; face: "ok" | "none" | "many" | "loading" | "off"; looking: boolean; warn: string; err: string; calibrated: boolean };

const WASM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.5.0/wasm";
const FACE_MODEL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";
const OBJ_MODEL = "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite";
const VIRTUAL_CAM = /virtual|obs|manycam|snap camera|xsplit|droidcam|epoccam|camo|mmhmm|ndi|e2esoft|splitcam/i;

export class Proctor {
  video: HTMLVideoElement | null = null;
  private stream: MediaStream | null = null;
  private face: any = null;
  private obj: any = null;
  private timer: any = 0;
  private objTimer: any = 0;
  private statsTimer: any = 0;
  private stopped = false;
  private sink: ((e: Ev) => void) | null = null;
  private queue: Ev[] = [];
  private view: ProctorView = { ready: false, face: "loading", looking: true, warn: "", err: "", calibrated: false };
  // baseline head pose, learnt in the first seconds while the candidate looks at the screen
  private base: { pitch: number; yaw: number } | null = null;
  private calib: { pitch: number; yaw: number }[] = [];
  private since: Record<string, number> = {};
  private stats = { samples: 0, face: 0, looking: 0 };
  private phoneHits = 0;
  private screenHits = 0;
  private personHits = 0;
  private keys: number[] = [];
  private fsWanted = false;

  constructor(private camera: boolean, private onView: (v: ProctorView) => void, private noGaze = false) {}

  /** Where events go. Until the interview connects they wait in a queue. */
  connect(send: (e: Ev) => void) {
    this.sink = send;
    for (const e of this.queue.splice(0)) send(e);
  }

  private emit(e: Ev) {
    if (this.stopped) return;
    if (this.sink) this.sink(e); else if (this.queue.length < 200) this.queue.push(e);
  }

  private set(p: Partial<ProctorView>) {
    this.view = { ...this.view, ...p };
    this.onView(this.view);
  }

  async start(video: HTMLVideoElement) {
    this.video = video;
    this.watchScreen();
    if (!this.camera) { this.set({ ready: true, face: "off", calibrated: true }); return; }
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" }, audio: false });
    } catch {
      this.set({ err: "Camera blocked. This interview needs your camera: allow it in your browser's address bar, then try again.", face: "off" });
      throw new Error("camera");
    }
    const label = this.stream.getVideoTracks()[0]?.label || "";
    if (VIRTUAL_CAM.test(label)) this.emit({ kind: "virtual_camera", detail: label.slice(0, 60) });
    this.stream.getVideoTracks()[0]?.addEventListener("ended", () => this.emit({ kind: "camera_off" }));
    video.srcObject = this.stream;
    video.muted = true;
    video.playsInline = true;
    await video.play().catch(() => {});
    try {
      const { FilesetResolver, FaceLandmarker, ObjectDetector } = await import("@mediapipe/tasks-vision");
      const files = await FilesetResolver.forVisionTasks(WASM);
      this.face = await FaceLandmarker.createFromOptions(files, {
        baseOptions: { modelAssetPath: FACE_MODEL, delegate: "GPU" }, runningMode: "VIDEO", numFaces: 3, outputFaceBlendshapes: true,
      });
      ObjectDetector.createFromOptions(files, {
        baseOptions: { modelAssetPath: OBJ_MODEL, delegate: "GPU" }, runningMode: "VIDEO", scoreThreshold: 0.35, maxResults: 6,
        categoryAllowlist: ["cell phone", "person", "laptop", "tv", "book"],
      }).then((d) => { this.obj = d; this.objTimer = setInterval(() => this.objects(), 700); }).catch(() => {});
    } catch {
      // The checks could not load (old browser, blocked network): the interview goes on and the reviewer is told.
      this.emit({ kind: "camera_checks_unavailable" });
      this.set({ ready: true, face: "off", calibrated: true });
      return;
    }
    this.timer = setInterval(() => this.tick(), 250);
    this.statsTimer = setInterval(() => this.flushStats(), 20000);
  }

  private tick() {
    const v = this.video;
    if (!v || !this.face || v.readyState < 2 || this.stopped) return;
    let r: any;
    try { r = this.face.detectForVideo(v, performance.now()); } catch { return; }
    const n = r.faceLandmarks?.length || 0;
    this.stats.samples++;
    if (n === 0) {
      this.hold("face_missing", true, 3000, "We can't see your face. Please stay in view of the camera.");
      this.hold("looking_down", false); this.hold("looking_away", false);
      this.set({ face: "none", ready: this.view.ready });
      return;
    }
    this.hold("face_missing", false);
    this.stats.face++;
    this.hold("multiple_faces", n > 1, 1200, "It looks like someone else is in view. The interview should be just you.");
    const lm = r.faceLandmarks[0];
    const bs: Record<string, number> = {};
    for (const c of r.faceBlendshapes?.[0]?.categories || []) bs[c.categoryName] = c.score;
    // head pose from landmark geometry: nose against the eye line and chin (pitch), against the cheeks (yaw)
    const eyeY = (lm[33].y + lm[263].y) / 2, chinY = lm[152].y, noseY = lm[1].y;
    const pitch = (noseY - eyeY) / Math.max(0.01, chinY - eyeY);
    const yaw = (lm[1].x - lm[234].x) / Math.max(0.01, lm[454].x - lm[234].x);
    if (!this.base) {
      this.calib.push({ pitch, yaw });
      if (this.calib.length >= 12) {   // three seconds of a steady face
        const med = (k: "pitch" | "yaw") => [...this.calib.map((c) => c[k])].sort((a, b) => a - b)[6];
        this.base = { pitch: med("pitch"), yaw: med("yaw") };
        this.set({ calibrated: true, ready: true });
      }
      this.set({ face: n > 1 ? "many" : "ok" });
      return;
    }
    const blink = ((bs.eyeBlinkLeft || 0) + (bs.eyeBlinkRight || 0)) / 2;
    const eyesDown = ((bs.eyeLookDownLeft || 0) + (bs.eyeLookDownRight || 0)) / 2;
    const eyesSide = Math.max(((bs.eyeLookOutLeft || 0) + (bs.eyeLookInRight || 0)) / 2, ((bs.eyeLookInLeft || 0) + (bs.eyeLookOutRight || 0)) / 2);
    const down = pitch - this.base.pitch > 0.09 || (eyesDown > 0.55 && blink < 0.45);
    const away = Math.abs(yaw - this.base.yaw) > 0.17 || eyesSide > 0.65;
    const looking = !down && !away;
    if (looking) this.stats.looking++;
    if (!this.noGaze) {   // the candidate asked for no gaze checks: their eyes are never noted, only who is in view
      this.hold("looking_down", down, 2500);
      this.hold("looking_away", away && !down, 3500);
    }
    this.set({ face: n > 1 ? "many" : "ok", looking });
  }

  /** A condition becomes an event only once it has lasted `after` ms; its length is reported when it ends. */
  private hold(kind: string, on: boolean, after = 0, warn = "") {
    const t = performance.now();
    if (on) {
      if (!this.since[kind]) this.since[kind] = t;
      else if (warn && t - this.since[kind] > after && this.view.warn !== warn) this.set({ warn });
      return;
    }
    const s = this.since[kind];
    if (!s) return;
    delete this.since[kind];
    const ms = Math.round(t - s);
    if (ms >= after) this.emit({ kind, ms });
    if (warn && this.view.warn === warn) this.set({ warn: "" });
  }

  private objects() {
    const v = this.video;
    if (!v || !this.obj || v.readyState < 2 || this.stopped) return;
    let r: any;
    try { r = this.obj.detectForVideo(v, performance.now()); } catch { return; }
    const cats = (r.detections || []).map((d: any) => d.categories?.[0]).filter(Boolean);
    const has = (n: string, s = 0.5) => cats.some((c: any) => c.categoryName === n && c.score >= s);
    // two sightings in a row before anything is noted: one frame is not evidence
    // A phone is noted the moment it is seen, and the candidate is asked to put it away; the warning clears once it is gone.
    const phone = has("cell phone", 0.4);
    this.phoneHits = phone ? this.phoneHits + 1 : 0;
    if (this.phoneHits === 1) { this.emit({ kind: "phone_seen" }); this.set({ warn: PHONE_WARN }); }
    else if (!phone && this.view.warn === PHONE_WARN) this.set({ warn: "" });
    this.screenHits = has("laptop", 0.55) || has("tv", 0.55) ? this.screenHits + 1 : 0;
    if (this.screenHits === 2) this.emit({ kind: "screen_in_view" });
    this.personHits = cats.filter((c: any) => c.categoryName === "person" && c.score >= 0.55).length > 1 ? this.personHits + 1 : 0;
    if (this.personHits === 2) this.emit({ kind: "multiple_people" });
  }

  private flushStats() {
    const s = this.stats;
    if (!s.samples) return;
    this.emit({ kind: "camera_stats", pct: Math.round((100 * s.face) / s.samples), count: Math.round((100 * s.looking) / Math.max(1, s.face)) });
  }

  // ---- the screen ----
  private onResize = () => {
    clearTimeout((this as any)._rs);
    (this as any)._rs = setTimeout(() => {
      const narrow = window.innerWidth < screen.availWidth * 0.62;
      this.hold("split_screen", narrow, 3000);
    }, 600);
  };
  private onKey = (e: KeyboardEvent) => {
    if ((e.target as HTMLElement)?.closest?.("input,textarea,[contenteditable]")) return;
    const t = performance.now();
    this.keys = [...this.keys.filter((k) => t - k < 10000), t];
    if (this.keys.length === 20) this.emit({ kind: "typing", count: 20 });
  };
  private onClip = (e: ClipboardEvent) => this.emit({ kind: e.type === "paste" ? "paste" : "copy" });
  private onFs = () => {
    if (!document.fullscreenElement && this.fsWanted) { this.since.fullscreen_exit = performance.now(); this.set({ warn: "You left full screen. Please return to it for the rest of the interview." }); }
    else if (document.fullscreenElement && this.since.fullscreen_exit) { this.hold("fullscreen_exit", false); this.set({ warn: "" }); }
  };

  private watchScreen() {
    if ((window.screen as any).isExtended) this.emit({ kind: "multiple_screens" });
    window.addEventListener("resize", this.onResize);
    document.addEventListener("keydown", this.onKey, true);
    document.addEventListener("copy", this.onClip, true);
    document.addEventListener("paste", this.onClip, true);
    document.addEventListener("fullscreenchange", this.onFs);
    this.onResize();
  }

  /** The page moved on to a new screen: keep watching through the new <video> element. */
  rebind(video: HTMLVideoElement | null) {
    if (!video || video === this.video || !this.stream) return;
    this.video = video;
    video.srcObject = this.stream;
    video.muted = true;
    video.playsInline = true;
    video.play().catch(() => {});
  }

  get started() { return !!this.video; }

  async fullscreen() {
    this.fsWanted = true;
    try { await document.documentElement.requestFullscreen({ navigationUI: "hide" }); } catch {}
    if (this.view.warn.startsWith("You left full screen")) this.set({ warn: "" });
  }

  stop() {
    this.flushStats();
    for (const k of Object.keys(this.since)) this.hold(k, false);
    this.stopped = true;
    clearInterval(this.timer); clearInterval(this.objTimer); clearInterval(this.statsTimer);
    window.removeEventListener("resize", this.onResize);
    document.removeEventListener("keydown", this.onKey, true);
    document.removeEventListener("copy", this.onClip, true);
    document.removeEventListener("paste", this.onClip, true);
    document.removeEventListener("fullscreenchange", this.onFs);
    this.stream?.getTracks().forEach((t) => t.stop());
    try { this.face?.close(); this.obj?.close(); } catch {}
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }
}
