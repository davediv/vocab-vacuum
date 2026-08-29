import { PERF } from '../config';
import type { Perf } from '../perf';

export interface HudInput {
  drawCalls: number;
  particles: number;
  glyphs: number;
  words: number;
  hand: boolean;
  delegate: string;
  state: string;
  fistness: number;
  rawFistness: number;
  tipDistance: number;
  horizonR: number;
  reachR: number;
  renderer: string;
}

const pad = (v: number, d = 2): string => v.toFixed(d).padStart(6);

const SPARK_W = 240;
const SPARK_H = 40;

/**
 * The performance readout, toggled with `d` and shipped in the production
 * build — a perf HUD you have to rebuild to get is a perf HUD nobody uses when
 * it matters, which is on a borrowed phone in another country.
 *
 * Plain DOM, refreshed a few times a second rather than every frame. Measuring
 * the frame is not allowed to cost the frame.
 *
 * The fist readout is here for a second reason: it is the only way to tell a
 * gesture that is not firing from a gesture that is firing on a signal which
 * never reaches the threshold, and those two need completely different fixes.
 */
export class Hud {
  visible = false;

  private readonly root: HTMLElement;
  private readonly text: HTMLElement;
  private readonly ctx: CanvasRenderingContext2D;
  private lastPaint = 0;

  constructor() {
    this.root = document.getElementById('hud') as HTMLElement;
    const text = document.createElement('span');
    this.text = text;
    const spark = document.createElement('canvas');
    spark.width = SPARK_W;
    spark.height = SPARK_H;
    spark.style.width = `${SPARK_W / 2}px`;
    spark.style.height = `${SPARK_H / 2}px`;
    const ctx = spark.getContext('2d');
    if (!ctx) throw new Error('no 2d context for the perf sparkline');
    this.ctx = ctx;
    this.root.append(text, spark);
  }

  toggle(): void {
    this.visible = !this.visible;
    this.root.hidden = !this.visible;
  }

  update(perf: Perf, input: HudInput, now: number): void {
    if (!this.visible) return;
    // Eight refreshes a second. Any faster and the numbers are unreadable
    // anyway, and innerHTML is not free.
    if (now - this.lastPaint < 125) return;
    this.lastPaint = now;

    const budget = (label: string, ms: number, cap: number): string => {
      const open = ms > cap ? '<i>' : '<b>';
      const close = ms > cap ? '</i>' : '</b>';
      return `${label.padEnd(9)}${open}${pad(ms)}${close} / ${cap.toFixed(1)}`;
    };

    const heap = perf.heapMb;
    this.text.innerHTML = [
      `${'fps'.padEnd(9)}<b>${pad(perf.fps, 1)}</b>${perf.lowPower ? '  <i>low power</i>' : ''}`,
      budget('frame', perf.averageMs, PERF.budgetMs),
      budget('render', perf.workMs, 10),
      `${'detect'.padEnd(9)}<b>${pad(perf.detectMs)}</b>   ${perf.detectHz.toFixed(0)} hz`,
      `${'draws'.padEnd(9)}<b>${String(input.drawCalls).padStart(6)}</b>`,
      `${'particles'.padEnd(9)}<b>${String(input.particles).padStart(6)}</b>`,
      `${'glyphs'.padEnd(9)}<b>${String(input.glyphs).padStart(6)}</b>  ${input.words} words`,
      `${'heap'.padEnd(9)}<b>${heap < 0 ? '     -' : pad(heap, 1)}</b> mb`,
      '',
      `${'hand'.padEnd(9)}${input.hand ? 'tracked' : 'none'}  ${input.delegate}`,
      `${'well'.padEnd(9)}${input.state}`,
      `${'fist'.padEnd(9)}${input.fistness.toFixed(3)}  raw ${input.rawFistness.toFixed(3)}`,
      `${'tipdist'.padEnd(9)}${input.tipDistance.toFixed(3)} hand-widths`,
      `${'radii'.padEnd(9)}horizon ${input.horizonR.toFixed(3)}  reach ${input.reachR.toFixed(3)}`,
      `${'gpu'.padEnd(9)}${input.renderer.slice(0, 26)}`,
      '',
      'frame time, last 120',
    ].join('\n');

    this.drawSparkline(perf);
  }

  /**
   * 120 frames of wall time. A sparkline shows a stutter that an average hides:
   * one 40 ms spike every second reads as "60 fps" in a mean and as a visible
   * hitch on a recording.
   */
  private drawSparkline(perf: Perf): void {
    const ctx = this.ctx;
    ctx.clearRect(0, 0, SPARK_W, SPARK_H);

    // Budget line at 16.6 ms, and the scale tops out at 33 ms — two frames.
    const scale = SPARK_H / 33;
    ctx.strokeStyle = 'rgba(242,244,240,0.22)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    const budgetY = SPARK_H - PERF.budgetMs * scale;
    ctx.moveTo(0, budgetY);
    ctx.lineTo(SPARK_W, budgetY);
    ctx.stroke();

    const n = PERF.history;
    const step = SPARK_W / n;
    ctx.beginPath();
    for (let i = 0; i < n; i++) {
      const v = perf.history[(perf.historyHead + i) % n]!;
      const y = SPARK_H - Math.min(SPARK_H, v * scale);
      const x = i * step;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = perf.averageMs > PERF.budgetMs ? '#FF3D7F' : '#3FD68C';
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }
}
