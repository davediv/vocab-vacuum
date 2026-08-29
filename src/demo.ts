import { FIST, LM } from './config';
import type { RawPoint } from './landmarks';

/**
 * A scripted hand, for `?demo` — running the whole app with no camera and no
 * landmarker.
 *
 * Worth having for one reason: it exercises the real pipeline. The mirror, the
 * One Euro bank, the fistness maths, the recognizer, the field and the renderer
 * are all the production ones; only the twenty-one points at the very top are
 * synthetic. So a demo run that looks right is real evidence, and a demo run
 * that looks wrong is a real bug.
 */

/** Finger MCP knuckles in hand-size units, hand upright, local +x toward the thumb. */
const MCP: ReadonlyArray<readonly [number, number]> = [
  [0.38, -0.9],
  [0.05, -1.0],
  [-0.28, -0.95],
  [-0.55, -0.85],
];

const DIR: ReadonlyArray<readonly [number, number]> = [
  [0.05, -0.999],
  [0.0, -1.0],
  [-0.08, -0.997],
  [-0.15, -0.989],
];

const FINGER_BASE = [LM.indexMcp, LM.middleMcp, LM.ringMcp, LM.pinkyMcp];

export class DemoHand {
  present = true;
  readonly points: RawPoint[] = Array.from({ length: LM.count }, () => ({ x: 0.5, y: 0.5 }));

  private t0 = -1;

  update(nowMs: number): void {
    if (this.t0 < 0) this.t0 = nowMs;
    const t = (nowMs - this.t0) / 1000;

    // A lazy figure-of-eight around the frame, so the well is always steering.
    const cx = 0.5 + Math.sin(t * 0.55) * 0.22;
    const cy = 0.5 + Math.sin(t * 1.1) * 0.17;
    // Open, close, hold, open. Slow enough to watch the analog vortex respond
    // through the whole range rather than only at the ends.
    const cycle = (Math.sin(t * 0.72) + 1) / 2;
    const curl = cycle * cycle;
    const scale = 0.115 + Math.sin(t * 0.31) * 0.02;

    this.write(cx, cy, scale, curl);
  }

  /**
   * @param curl 0 flat open, 1 fully closed. Fingertips are interpolated toward
   *   the palm, which is exactly what raises the mean tip distance the app
   *   measures — so the demo drives fistness through the real calculation
   *   rather than setting it.
   */
  private write(cx: number, cy: number, scale: number, curl: number): void {
    const aspect = 4 / 3;
    const put = (index: number, lx: number, ly: number): void => {
      const p = this.points[index]!;
      // Built in mirrored display space, then flipped back to raw — the
      // landmarker hands over raw coordinates and HandFrame mirrors them, and
      // the demo must go through that same mirror or it would be testing a
      // path nothing else uses.
      (p as { x: number }).x = 1 - (cx + (lx * scale) / aspect);
      (p as { y: number }).y = cy + ly * scale;
    };

    put(LM.wrist, 0, 0);
    // The thumb folds across rather than curling in, which is what a real fist
    // does and what keeps its tip distance from collapsing as far as the rest.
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
      // Straight fingers reach out along dir; curled ones fold back onto the
      // knuckle line.
      const tipOut = 0.95 * (1 - curl);
      const foldX = mx * (0.85 + 0.1 * (1 - curl));
      const foldY = my * (0.85 + 0.1 * (1 - curl));
      put(base + 2, lerp(mx + dx * 0.68, mx * 0.95, curl), lerp(my + dy * 0.68, my * 0.95, curl));
      put(base + 3, lerp(mx + dx * tipOut, foldX, curl), lerp(my + dy * tipOut, foldY, curl));
    }
  }
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

/**
 * A canvas stream standing in for the webcam, so requestVideoFrameCallback
 * still drives the detection clock exactly as it does with a real camera.
 */
export function createDemoStream(): MediaStream {
  const canvas = document.createElement('canvas');
  canvas.width = 640;
  canvas.height = 480;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('demo mode needs a 2d context');

  let frame = 0;
  const paint = (): void => {
    frame++;
    const g = ctx.createLinearGradient(0, 0, 0, 480);
    g.addColorStop(0, '#16203a');
    g.addColorStop(1, '#0b0f1a');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 640, 480);
    ctx.fillStyle = 'rgba(63, 214, 140, 0.10)';
    for (let i = 0; i < 12; i++) {
      const x = ((i * 97 + frame) % 700) - 30;
      ctx.fillRect(x, i * 40, 22, 22);
    }
    ctx.fillStyle = 'rgba(242,244,240,0.5)';
    ctx.font = '600 22px system-ui, sans-serif';
    ctx.fillText('demo mode — no camera', 24, 44);
  };

  paint();
  setInterval(paint, 1000 / 30);
  return canvas.captureStream(30);
}

/** Exposed so the HUD can say what the demo hand is doing. */
export const DEMO_NOTE = `fist range ${FIST.openDist} - ${FIST.closedDist} hand-widths`;
