import { PERF } from './config';
import { RollingMean } from './filters';

/**
 * Frame timing and the low-power governor.
 *
 * The frame budget is 16.6 ms and it is measured, not assumed. Two numbers are
 * tracked separately because they fail differently:
 *
 *   wall  — time between frames. What the user actually experiences.
 *   work  — time spent inside our own render callback. What we can fix.
 *
 * A wall time over budget with low work means something else is eating the
 * device: another tab, thermal throttling, the encoder during a recording. A
 * high work time is ours.
 */
export class Perf {
  /** Wall-clock delta of the last frame, ms. */
  frameMs = 16.6;
  /** Time inside the render callback, ms. */
  renderMs = 0;
  /** Cost of the last detection, ms. Reported by the tracker, off our clock. */
  detectMs = 0;
  detectHz = 0;

  lowPower = false;
  /** True when the governor turned it on rather than the user. */
  autoLowPower = false;
  onLowPower: (() => void) | null = null;

  /** Ring of the last 120 frame times, for the sparkline. */
  readonly history = new Float32Array(PERF.history);
  historyHead = 0;

  private readonly wall = new RollingMean(PERF.window);
  private readonly work = new RollingMean(PERF.window);
  private lastFrame = -1;
  private overBudgetMs = 0;
  private frameStart = 0;

  beginFrame(now: number): number {
    const dt = this.lastFrame < 0 ? 16.6 : Math.min(200, now - this.lastFrame);
    this.lastFrame = now;
    this.frameMs = dt;
    this.frameStart = now;

    this.wall.push(dt);
    this.history[this.historyHead] = dt;
    this.historyHead = (this.historyHead + 1) % PERF.history;
    return dt;
  }

  endFrame(now: number): void {
    this.renderMs = now - this.frameStart;
    this.work.push(this.renderMs);
    this.governor(this.frameMs);
  }

  /**
   * Two seconds of rolling average over 20 ms and the app drops to low power on
   * its own — and says so, because a silent quality drop reads as the app
   * getting worse for no reason.
   *
   * It latches. Climbing back out on its own would mean oscillating for anyone
   * sitting right at the boundary, which looks far worse than staying down.
   */
  private governor(dt: number): void {
    if (this.lowPower || !this.wall.full) return;
    if (this.wall.mean > PERF.degradeMs) {
      this.overBudgetMs += dt;
      if (this.overBudgetMs >= PERF.degradeHoldMs) {
        this.lowPower = true;
        this.autoLowPower = true;
        this.onLowPower?.();
      }
    } else {
      this.overBudgetMs = 0;
    }
  }

  setLowPower(on: boolean): void {
    this.lowPower = on;
    this.autoLowPower = false;
    this.overBudgetMs = 0;
  }

  get fps(): number {
    const m = this.wall.mean;
    return m > 0 ? 1000 / m : 0;
  }

  get averageMs(): number {
    return this.wall.mean;
  }

  get workMs(): number {
    return this.work.mean;
  }

  /** Chrome only. Undefined everywhere else, and the HUD says so. */
  get heapMb(): number {
    const mem = (performance as unknown as { memory?: { usedJSHeapSize: number } }).memory;
    return mem ? mem.usedJSHeapSize / 1048576 : -1;
  }
}
