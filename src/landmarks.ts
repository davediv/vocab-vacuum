import { FIST, LM, MCPS, TIPS, TRACKING } from './config';
import { OneEuroBank } from './filters';

/**
 * THE MIRROR.
 *
 * The video is displayed CSS-flipped with scaleX(-1) so the user sees
 * themselves in a mirror, which is the only orientation that feels natural to
 * move a hand in. The landmarker, however, sees the raw un-flipped frame.
 *
 * Every landmark x is flipped to (1 - x) the instant it arrives, before any
 * other code touches it. Get this wrong and nothing crashes — the gravity well
 * just drifts the wrong way under the hand, and you will spend an evening
 * looking in the wrong place for it.
 *
 * This is the only mirror in the codebase. Nothing downstream flips anything.
 */
export const mirrorX = (x: number): number => 1 - x;

export interface RawPoint {
  readonly x: number;
  readonly y: number;
}

const COORDS = LM.count * 2;

/**
 * Normalized landmark coordinates run 0..1 across the frame, so an x unit is
 * 640 px wide and a y unit is 480 px tall. Every distance must scale x by the
 * aspect ratio or a hand held sideways would measure differently from the same
 * hand held upright.
 */
export function distNorm(lm: Float32Array, a: number, b: number, aspect: number): number {
  const dx = (lm[a * 2]! - lm[b * 2]!) * aspect;
  const dy = lm[a * 2 + 1]! - lm[b * 2 + 1]!;
  return Math.sqrt(dx * dx + dy * dy);
}

/**
 * Hand size: wrist to middle-finger MCP. Every other distance in the app is
 * divided by this, which is what makes the fist read the same at 0.5 m and at
 * 2 m from the camera.
 */
export function handSizeOf(lm: Float32Array, aspect: number): number {
  return Math.max(1e-4, distNorm(lm, LM.wrist, LM.middleMcp, aspect));
}

/** Palm centre: the centroid of the wrist and the four MCP knuckles. */
export function palmCenterX(lm: Float32Array): number {
  let sum = lm[LM.wrist * 2]!;
  for (let i = 0; i < MCPS.length; i++) sum += lm[MCPS[i]! * 2]!;
  return sum / (MCPS.length + 1);
}

export function palmCenterY(lm: Float32Array): number {
  let sum = lm[LM.wrist * 2 + 1]!;
  for (let i = 0; i < MCPS.length; i++) sum += lm[MCPS[i]! * 2 + 1]!;
  return sum / (MCPS.length + 1);
}

/**
 * Mean fingertip-to-wrist distance, in hand-widths.
 *
 * This is the raw signal the whole app is built on. All five tips (4, 8, 12,
 * 16, 20) against the wrist (0), divided by hand size. A flat open hand reads
 * about 1.75; a closed fist about 0.89. Nothing else about the pose matters,
 * which is exactly why it survives the hand being rotated, tilted, or held at
 * an angle the palm-facing test would reject.
 */
export function meanTipDistance(lm: Float32Array, aspect: number, handSize: number): number {
  let sum = 0;
  for (let i = 0; i < TIPS.length; i++) sum += distNorm(lm, TIPS[i]!, LM.wrist, aspect);
  return sum / (TIPS.length * handSize);
}

/**
 * Mean tip distance remapped to 0 (open) .. 1 (closed), and clamped.
 *
 * Kept as a plain function of one number so the calibration can be tested
 * directly, and so the analog curve is visible in one place. It is deliberately
 * linear: smoothstepping here would flatten the middle of the range, and the
 * middle of the range is where the user is actually steering the vortex.
 */
export function fistnessFromDistance(meanDist: number): number {
  const t = (FIST.openDist - meanDist) / (FIST.openDist - FIST.closedDist);
  return t < 0 ? 0 : t > 1 ? 1 : t;
}

/**
 * One tracked hand: mirrored, smoothed landmarks plus the handful of derived
 * quantities the well and the recognizer need.
 *
 * Everything is preallocated. ingest() and predict() do not allocate.
 */
export class HandFrame {
  present = false;
  /** Detections missed in a row. */
  missing = 999;

  /** Mirrored, filtered landmarks in video-normalized space: [x0,y0, x1,y1, ...]. */
  readonly lm = new Float32Array(COORDS);
  /** Per-channel velocity, normalized units per second, smoothed. */
  readonly vel = new Float32Array(COORDS);
  /** What the renderer reads: lm stepped forward to the current display frame. */
  readonly view = new Float32Array(COORDS);

  handSize = 0.1;
  palmX = 0.5;
  palmY = 0.5;
  /** Palm centre for the current display frame, extrapolated alongside `view`. */
  viewPalmX = 0.5;
  viewPalmY = 0.5;
  /** Mean fingertip-to-wrist distance in hand-widths, before the 0..1 remap. */
  tipDistance = 1.6;
  /** 0 open, 1 closed. Raw for this detection; the recognizer owns the smoothed one. */
  fistness = 0;

  /** performance.now() of the detection that produced `lm`. */
  sampleMs = -1;

  private aspect = 4 / 3;
  private readonly filters = new OneEuroBank(COORDS);
  private primed = false;

  setAspect(aspect: number): void {
    this.aspect = aspect;
  }

  /** Folds one detection into this frame: mirror, smooth, differentiate, derive. */
  ingest(points: ArrayLike<RawPoint>, tMs: number): void {
    // Clamped so a stalled tab cannot hand the filter a dt that makes it either
    // a passthrough or a brick wall.
    const dt =
      this.sampleMs < 0 ? 1 / 30 : Math.min(0.2, Math.max(1e-3, (tMs - this.sampleMs) / 1000));
    const invDt = 1 / dt;

    for (let i = 0; i < LM.count; i++) {
      const p = points[i]!;
      // MIRROR FIRST. Everything below this line, and everything downstream of
      // this class, sees only mirrored coordinates.
      const mx = mirrorX(p.x);
      const my = p.y;

      const fx = this.filters.filter(i * 2, mx, dt);
      const fy = this.filters.filter(i * 2 + 1, my, dt);

      if (this.primed) {
        // Velocity is itself smoothed. Differentiating an already-smoothed
        // signal amplifies whatever noise survived, and extrapolating on a
        // noisy velocity looks worse than not extrapolating at all.
        const vx = (fx - this.lm[i * 2]!) * invDt;
        const vy = (fy - this.lm[i * 2 + 1]!) * invDt;
        this.vel[i * 2] = this.vel[i * 2]! + (vx - this.vel[i * 2]!) * 0.5;
        this.vel[i * 2 + 1] = this.vel[i * 2 + 1]! + (vy - this.vel[i * 2 + 1]!) * 0.5;
      }

      this.lm[i * 2] = fx;
      this.lm[i * 2 + 1] = fy;
      this.view[i * 2] = fx;
      this.view[i * 2 + 1] = fy;
    }

    this.present = true;
    this.missing = 0;
    this.primed = true;
    this.sampleMs = tMs;

    this.handSize = handSizeOf(this.lm, this.aspect);
    this.palmX = palmCenterX(this.lm);
    this.palmY = palmCenterY(this.lm);
    this.viewPalmX = this.palmX;
    this.viewPalmY = this.palmY;
    this.tipDistance = meanTipDistance(this.lm, this.aspect, this.handSize);
    this.fistness = fistnessFromDistance(this.tipDistance);
  }

  /** Marks a detection cycle in which no hand was seen. */
  markMissing(): void {
    this.present = false;
    this.missing++;
    if (this.missing === TRACKING.forgetFrames) this.reset();
  }

  reset(): void {
    this.filters.reset();
    this.vel.fill(0);
    this.primed = false;
    this.sampleMs = -1;
    this.fistness = 0;
    this.tipDistance = FIST.openDist;
  }

  /**
   * Steps the landmarks forward to `nowMs` for rendering.
   *
   * Detection lands at 30 Hz; the display runs at 60. Without this, every other
   * rendered frame repeats the previous one and the gravity well visibly
   * stair-steps across the screen — and it drags forty word sprites with it, so
   * the stutter is multiplied rather than hidden.
   *
   * Two clamps keep a bad velocity from throwing the well across the screen:
   * the time step is capped, and each channel's step is capped in absolute
   * terms. Past a normal detection interval, confidence in the velocity falls
   * off — a gap that long usually means the detection was dropped, not that the
   * hand is still moving the way it was.
   */
  predict(nowMs: number): void {
    if (!this.primed || this.sampleMs < 0) return;
    const gapMs = nowMs - this.sampleMs;
    if (gapMs <= 0) return;

    const stepSec = Math.min(gapMs, TRACKING.maxExtrapolateMs) / 1000;
    const over = Math.max(0, gapMs - TRACKING.extrapolateHoldMs);
    const span = Math.max(1, TRACKING.maxExtrapolateMs - TRACKING.extrapolateHoldMs);
    const conf = 1 - TRACKING.extrapolateFalloff * Math.min(1, over / span);
    const k = stepSec * conf;
    const cap = TRACKING.maxExtrapolateStep;

    for (let i = 0; i < COORDS; i++) {
      let step = this.vel[i]! * k;
      if (step > cap) step = cap;
      else if (step < -cap) step = -cap;
      this.view[i] = this.lm[i]! + step;
    }

    this.viewPalmX = palmCenterX(this.view);
    this.viewPalmY = palmCenterY(this.view);
  }
}
