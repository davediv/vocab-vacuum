import { FX } from '../config';

/**
 * The view matrix: a slow sway, plus screen shake and the aberration pulse.
 *
 * Shake is a change to nine floats and nothing else. It never re-renders, never
 * touches the DOM, and never moves the canvas element — those all cost a layout
 * or a second pass.
 *
 * THE SWAY IS WHAT MAKES THE PARALLAX READ.
 *
 * Word sprites carry a depth and are run through a perspective divide, but with
 * a perfectly static camera depth only ever changes their size — and a field of
 * differently sized words reads as a field of differently sized words, not as a
 * room. A continuous, very slow camera drift is what turns that size difference
 * into motion difference, which is the cue the eye actually uses for depth. The
 * amplitude is deliberately below the threshold at which anyone notices the
 * camera moving at all.
 */
export class View {
  /** Column-major mat3, uploaded as uView. */
  readonly matrix = new Float32Array([1, 0, 0, 0, 1, 0, 0, 0, 1]);

  /** 0..1, decays after a pulse. */
  shake = 0;
  aberration = 0;
  flash = 0;
  private t = 0;

  /** Kicks the camera. `strength` is roughly 0..1.5. */
  pulse(strength: number): void {
    this.shake = Math.min(1.6, this.shake + strength);
    this.aberration = Math.min(1.4, this.aberration + strength);
    this.flash = Math.min(1, this.flash + strength * 0.45);
  }

  update(dtSec: number): void {
    this.t += dtSec;

    this.shake *= Math.exp(-dtSec / (FX.shakeLife / 3));
    this.aberration *= Math.exp(-dtSec / (FX.aberrationLife / 3));
    this.flash *= Math.exp(-dtSec / 0.06);
    if (this.shake < 1e-3) this.shake = 0;
    if (this.aberration < 1e-4) this.aberration = 0;
    if (this.flash < 1e-3) this.flash = 0;

    // Sway: two incommensurate periods per axis, so it never visibly repeats.
    const swayX = Math.sin(this.t * 0.21) * 0.010 + Math.sin(this.t * 0.13) * 0.006;
    const swayY = Math.cos(this.t * 0.17) * 0.008 + Math.sin(this.t * 0.11) * 0.005;

    // Shake: fast, incommensurate, and settling smoothly rather than stopping
    // dead. No rng, no allocation.
    const s = this.shake;
    const k = s * s * 0.09;
    const tx = swayX + k * (Math.sin(this.t * 61.0) * 0.6 + Math.sin(this.t * 37.3) * 0.4);
    const ty = swayY + k * (Math.sin(this.t * 53.7) * 0.6 + Math.sin(this.t * 29.1) * 0.4);
    const rot = s * s * 0.022 * Math.sin(this.t * 43.1);
    // A small punch-in keeps the shake from ever showing an edge and reads as
    // recoil rather than as a glitch.
    const zoom = 1 + s * 0.03;

    const c = Math.cos(rot) * zoom;
    const sn = Math.sin(rot) * zoom;
    const m = this.matrix;
    m[0] = c;
    m[1] = sn;
    m[2] = 0;
    m[3] = -sn;
    m[4] = c;
    m[5] = 0;
    m[6] = tx;
    m[7] = ty;
    m[8] = 1;
  }

  reset(): void {
    this.shake = 0;
    this.aberration = 0;
    this.flash = 0;
    this.update(0);
  }
}
