import { FilesetResolver, HandLandmarker, type HandLandmarkerResult } from '@mediapipe/tasks-vision';
import { TRACKING, VIDEO } from './config';
import type { DemoHand } from './demo';
import { HandFrame } from './landmarks';

const assetUrl = (path: string): string =>
  new URL(`${import.meta.env.BASE_URL}${path}`, window.location.href).href;

/**
 * Hand tracking, decoupled from rendering.
 *
 * THIS IS THE MOST IMPORTANT ARCHITECTURAL DECISION IN THE APP.
 *
 * Detection runs on its own clock, driven by requestVideoFrameCallback, so it
 * fires exactly once per decoded camera frame — about 30 Hz — and never twice
 * on the same image. The render loop is a separate requestAnimationFrame at
 * display rate. The two never wait on each other: the render loop reads
 * whatever the last detection left behind and extrapolates forward from it
 * (see HandFrame.predict).
 *
 * If detection were awaited inside rAF the frame rate would be pinned to the
 * camera and every inference hitch would be a dropped frame — and here that
 * hitch would drag forty word sprites with it, because they are all following
 * the palm. This way the visuals stay at 60 even though the tracking underneath
 * them is at 30.
 */
export class Tracker {
  readonly hand = new HandFrame();
  delegate: 'GPU' | 'CPU' = 'GPU';
  /** Wall time of the most recent detectForVideo call, in ms. */
  detectMs = 0;
  /** Completed detections per second. */
  detectHz = 0;
  running = false;

  /** Called after every detection, on the detection clock. Gestures live here. */
  onDetect: ((tMs: number) => void) | null = null;

  /** Set in demo mode: a scripted hand stands in for the landmarker. */
  demo: DemoHand | null = null;

  private landmarker: HandLandmarker | null = null;
  private video: HTMLVideoElement | null = null;
  private lastTimestamp = -1;
  private rvfcHandle = 0;
  private pollTimer: ReturnType<typeof setTimeout> | null = null;
  private lastPolledTime = -1;
  private hzCount = 0;
  private hzSince = 0;

  async load(onProgress?: (msg: string) => void): Promise<void> {
    if (this.demo) {
      this.delegate = 'CPU';
      return;
    }
    onProgress?.('Loading hand model');
    const fileset = await FilesetResolver.forVisionTasks(assetUrl('wasm'));
    const options = {
      baseOptions: {
        modelAssetPath: assetUrl('models/hand_landmarker.task'),
        delegate: 'GPU' as const,
      },
      runningMode: 'VIDEO' as const,
      numHands: TRACKING.numHands,
      minHandDetectionConfidence: TRACKING.minHandDetectionConfidence,
      minHandPresenceConfidence: TRACKING.minHandPresenceConfidence,
      minTrackingConfidence: TRACKING.minTrackingConfidence,
    };

    try {
      this.landmarker = await HandLandmarker.createFromOptions(fileset, options);
      this.delegate = 'GPU';
    } catch {
      // Plenty of cheap Android GPUs advertise a delegate they cannot actually
      // run the graph on. CPU is slower but it is not a failure state.
      onProgress?.('Loading hand model (CPU)');
      this.landmarker = await HandLandmarker.createFromOptions(fileset, {
        ...options,
        baseOptions: { ...options.baseOptions, delegate: 'CPU' },
      });
      this.delegate = 'CPU';
    }
  }

  setVideoAspect(aspect: number): void {
    this.hand.setAspect(aspect);
  }

  /** Begins the detection clock. Safe to call once the video has real frames. */
  start(video: HTMLVideoElement): void {
    if (this.running) return;
    this.video = video;
    this.running = true;
    this.schedule();
  }

  stop(): void {
    this.running = false;
    if (this.pollTimer !== null) clearTimeout(this.pollTimer);
    this.pollTimer = null;
    if (this.video && this.rvfcHandle && 'cancelVideoFrameCallback' in this.video) {
      this.video.cancelVideoFrameCallback(this.rvfcHandle);
    }
    this.rvfcHandle = 0;
  }

  private schedule(): void {
    const video = this.video;
    if (!this.running || !video) return;

    if (typeof video.requestVideoFrameCallback === 'function') {
      this.rvfcHandle = video.requestVideoFrameCallback(this.onVideoFrame);
      return;
    }
    // Firefox has no requestVideoFrameCallback. Poll at camera rate and use
    // currentTime to avoid running inference twice on one frame.
    this.pollTimer = setTimeout(this.onPoll, 1000 / VIDEO.fps);
  }

  private readonly onVideoFrame = (): void => {
    this.rvfcHandle = 0;
    this.detect();
    this.schedule();
  };

  private readonly onPoll = (): void => {
    this.pollTimer = null;
    const video = this.video;
    if (video && video.currentTime !== this.lastPolledTime) {
      this.lastPolledTime = video.currentTime;
      this.detect();
    }
    this.schedule();
  };

  private detect(): void {
    const video = this.video;
    const landmarker = this.landmarker;
    if (!video || video.videoWidth === 0) return;
    if (this.demo) {
      this.detectDemo();
      return;
    }
    if (!landmarker) return;

    const now = performance.now();
    // detectForVideo rejects a timestamp that does not advance.
    const timestamp = now <= this.lastTimestamp ? this.lastTimestamp + 1 : now;
    this.lastTimestamp = timestamp;

    const t0 = performance.now();
    let result: HandLandmarkerResult | null = null;
    try {
      result = landmarker.detectForVideo(video, timestamp);
    } catch {
      // One dropped inference is not worth tearing down the loop over.
      result = null;
    }
    this.detectMs = performance.now() - t0;

    const points = result?.landmarks[0];
    if (points && points.length >= LM_MIN) this.hand.ingest(points, now);
    else this.hand.markMissing();

    this.countRate(now);
    this.onDetect?.(now);
  }

  /**
   * The demo path. Everything below the landmarker is identical: the same
   * mirror, the same One Euro bank, the same derived geometry, the same
   * onDetect callback on the same clock.
   */
  private detectDemo(): void {
    const demo = this.demo;
    if (!demo) return;
    const now = performance.now();
    demo.update(now);
    this.detectMs = 0;

    if (demo.present) this.hand.ingest(demo.points, now);
    else this.hand.markMissing();

    this.countRate(now);
    this.onDetect?.(now);
  }

  private countRate(now: number): void {
    if (this.hzSince === 0) this.hzSince = now;
    this.hzCount++;
    const elapsed = now - this.hzSince;
    if (elapsed >= 500) {
      this.detectHz = (this.hzCount * 1000) / elapsed;
      this.hzCount = 0;
      this.hzSince = now;
    }
  }

  /** Steps the tracked hand forward to the current display frame. */
  predict(nowMs: number): void {
    this.hand.predict(nowMs);
  }
}

const LM_MIN = 21;
