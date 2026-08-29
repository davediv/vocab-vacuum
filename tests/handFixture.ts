import { LM } from '../src/config';
import type { RawPoint } from '../src/landmarks';

/**
 * A synthetic hand, in RAW camera coordinates — i.e. not mirrored, exactly as
 * the landmarker would hand them over. Feeding these through HandFrame
 * exercises the real mirror and the real geometry rather than a stand-in.
 *
 * Layout is in units of hand size (wrist to middle MCP), laid out with the hand
 * upright. Local +x points toward the thumb side of the hand.
 */

const MCP: ReadonlyArray<readonly [number, number]> = [
  [0.38, -0.9], // index  (5)
  [0.05, -1.0], // middle (9)
  [-0.28, -0.95], // ring   (13)
  [-0.55, -0.85], // pinky  (17)
];

/** Splay direction for each finger, roughly "up" with a little fan. */
const DIR: ReadonlyArray<readonly [number, number]> = [
  [0.05, -0.999],
  [0.0, -1.0],
  [-0.08, -0.997],
  [-0.15, -0.989],
];

const FINGER_BASE = [LM.indexMcp, LM.middleMcp, LM.ringMcp, LM.pinkyMcp];

export interface HandOptions {
  /** Palm centre in display (mirrored) normalized coordinates. */
  cx?: number;
  cy?: number;
  /** Hand size — wrist to middle MCP — in normalized y units. */
  scale?: number;
  /**
   * 0 is a flat open hand, 1 is a closed fist. Fingertips are interpolated back
   * onto the knuckle line and the thumb folds across the palm, which is what a
   * real fist does — and it is what drives the mean fingertip-to-wrist distance
   * the app actually measures.
   */
  curl?: number;
  /** Frame aspect ratio, so normalized x and y stay isotropic. */
  aspect?: number;
}

/** Builds one hand's 21 landmarks in raw (un-mirrored) normalized coordinates. */
export function makeHand(opts: HandOptions = {}): RawPoint[] {
  const { cx = 0.5, cy = 0.5, scale = 0.12, curl = 0, aspect = 4 / 3 } = opts;

  const out: RawPoint[] = new Array(LM.count);
  const put = (index: number, lx: number, ly: number): void => {
    // Built in display space, then flipped back to raw. HandFrame will mirror
    // it again, and the two must cancel.
    out[index] = { x: 1 - (cx + (lx * scale) / aspect), y: cy + ly * scale };
  };

  put(LM.wrist, 0, 0);

  // The thumb folds across the palm rather than curling in, which is why its
  // tip distance falls less than the fingers' and why fistness has a smaller
  // range than a four-finger measure would.
  const tk = curl * 0.55;
  put(1, 0.28 - tk * 0.1, -0.16);
  put(LM.thumbMcp, 0.52 - tk * 0.22, -0.34 + tk * 0.05);
  put(3, 0.68 - tk * 0.36, -0.52 + tk * 0.12);
  put(LM.thumbTip, 0.8 - tk * 0.52, -0.68 + tk * 0.22);

  for (let f = 0; f < 4; f++) {
    const [mx, my] = MCP[f]!;
    const [dx, dy] = DIR[f]!;
    const base = FINGER_BASE[f]!;
    put(base, mx, my);
    put(base + 1, mx + dx * 0.42, my + dy * 0.42);
    put(base + 2, lerp(mx + dx * 0.68, mx * 0.95, curl), lerp(my + dy * 0.68, my * 0.95, curl));
    put(
      base + 3,
      lerp(mx + dx * 0.95, mx * 0.85, curl),
      lerp(my + dy * 0.95, my * 0.85, curl),
    );
  }

  return out;
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}
