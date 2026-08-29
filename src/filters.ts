import { TRACKING } from './config';

/**
 * One Euro filter bank — one filter per landmark per axis.
 *
 * Stored as flat typed arrays rather than an array of filter objects so that
 * smoothing 42 channels costs nothing per frame and stays in cache. All state
 * is allocated once in the constructor.
 *
 * Casiez, Roussel & Vogel, "1e Filter" (CHI 2012):
 *   alpha  = 1 / (1 + tau/dt),  tau = 1 / (2*pi*cutoff)
 *   cutoff = minCutoff + beta * |dxHat|
 *
 * The point of the beta term: slow movement gets heavy smoothing (kills
 * jitter), fast movement gets light smoothing (kills lag). A plain low-pass
 * has to pick one and is wrong half the time.
 */
export class OneEuroBank {
  private readonly xHat: Float32Array;
  private readonly dxHat: Float32Array;
  private readonly primed: Uint8Array;

  constructor(readonly channels: number) {
    this.xHat = new Float32Array(channels);
    this.dxHat = new Float32Array(channels);
    this.primed = new Uint8Array(channels);
  }

  /** Drops history so a re-detected hand snaps to place instead of easing in from stale state. */
  reset(): void {
    this.primed.fill(0);
  }

  /** @param dt seconds since this channel's previous sample, clamped by the caller. */
  filter(channel: number, value: number, dt: number): number {
    if (!this.primed[channel]) {
      this.primed[channel] = 1;
      this.xHat[channel] = value;
      this.dxHat[channel] = 0;
      return value;
    }

    const prevX = this.xHat[channel]!;
    const dx = (value - prevX) / dt;

    const aD = alpha(TRACKING.dCutoff, dt);
    const dxHat = this.dxHat[channel]! + aD * (dx - this.dxHat[channel]!);
    this.dxHat[channel] = dxHat;

    const cutoff = TRACKING.minCutoff + TRACKING.beta * Math.abs(dxHat);
    const aX = alpha(cutoff, dt);
    const xHat = prevX + aX * (value - prevX);
    this.xHat[channel] = xHat;
    return xHat;
  }
}

function alpha(cutoff: number, dt: number): number {
  const tau = 1 / (2 * Math.PI * cutoff);
  return 1 / (1 + tau / dt);
}

/** Fixed-length rolling mean over a preallocated ring. */
export class RollingMean {
  private readonly buf: Float32Array;
  private head = 0;
  private filled = 0;
  private sum = 0;

  constructor(readonly size: number) {
    this.buf = new Float32Array(size);
  }

  push(v: number): number {
    if (this.filled === this.size) this.sum -= this.buf[this.head]!;
    else this.filled++;
    this.buf[this.head] = v;
    this.sum += v;
    this.head = (this.head + 1) % this.size;
    return this.mean;
  }

  get mean(): number {
    return this.filled === 0 ? 0 : this.sum / this.filled;
  }

  get full(): boolean {
    return this.filled === this.size;
  }

  clear(): void {
    this.head = 0;
    this.filled = 0;
    this.sum = 0;
  }
}

/**
 * xorshift32. Deterministic, allocation-free, and good enough for scattering
 * word sprites — which is all it is asked to do.
 *
 * Deliberately not Math.random(): a seeded generator means a round can be
 * reproduced exactly when something looks wrong, and the atlas and the spawn
 * layout come out identical on every device.
 */
export class Rng {
  private state: number;

  constructor(seed = 0x2f6e2b1) {
    this.state = seed >>> 0 || 1;
  }

  /** Uniform in [0, 1). */
  next(): number {
    let s = this.state;
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    this.state = s >>> 0;
    return (this.state & 0xffffff) / 0x1000000;
  }

  /** Uniform in [lo, hi). */
  range(lo: number, hi: number): number {
    return lo + this.next() * (hi - lo);
  }

  /** Uniform integer in [0, n). */
  int(n: number): number {
    return Math.min(n - 1, (this.next() * n) | 0);
  }
}
