import { FIST } from './config';
import type { HandFrame } from './landmarks';

/**
 * The vortex recognizer.
 *
 *   Away ──open palm held openHoldMs──▶ Open ◀──────────────────┐
 *     ▲                                  │                      │
 *     │                    fist past collapseOn                 │ palm reopens
 *     │                    held minHoldMs │                     │ past collapseOff
 *     │                                   ▼                     │
 *     │                              Collapsed ─────────────────┤
 *     │                                   │                     │
 *     │                    held past maxCollapseMs              │
 *     │                                   ▼                     │
 *     └───────── hand lost ─────────── Spent ───────────────────┘
 *
 * Two things come out of this class and they are not the same thing:
 *
 *   `fistness`  the analog control, 0..1, smoothed, live every detection. The
 *               vortex strength, the horizon radius and the lens warp are all
 *               driven continuously off this. It is what makes the app feel
 *               good, and it is never thresholded.
 *
 *   `state`     the discrete machine above, which exists only to decide the
 *               moment a collapse fires and to stop a held fist from being a
 *               winning strategy. Every threshold in it is a pair with a hold
 *               time, because a bare threshold oscillates on the boundary and
 *               users read that as a broken app.
 */
export const Well = {
  Away: 0,
  Open: 1,
  Collapsed: 2,
  Spent: 3,
} as const;
export type WellState = (typeof Well)[keyof typeof Well];

export const WELL_NAME = ['away', 'open', 'collapsed', 'spent'] as const;

export class VacuumRecognizer {
  state: WellState = Well.Away;

  /** Smoothed fistness, 0 open .. 1 closed. The analog control. */
  fistness = 0;
  /** Raw, unsmoothed, for the HUD. */
  rawFistness = 0;

  /**
   * 0..1 collapse strength for the visuals, which is NOT the same as fistness.
   *
   * It ramps in while Collapsed and decays afterwards, so the lens warp keeps
   * expanding for a moment after the hand has already started to open. A warp
   * that tracked fistness exactly would snap shut the instant the fingers
   * moved, and the collapse would have no follow-through.
   */
  collapse01 = 0;

  /** One-update pulses, valid only for the update that set them. */
  collapsed = false;
  released = false;
  spent = false;

  /** How long the current collapse has been held, in ms. */
  collapseMs = 0;

  private aboveMs = 0;
  private belowMs = 0;
  private openMs = 0;
  private cooldownMs = 0;
  private lastMs = -1;
  private wasPresent = false;

  /**
   * Runs once per detection, not once per rendered frame. Gestures read the
   * measured landmarks; only the renderer reads the extrapolated ones. Judging
   * a fist from extrapolated positions would mean judging it partly from our
   * own guess about it.
   */
  update(hand: HandFrame, tMs: number): void {
    this.collapsed = false;
    this.released = false;
    this.spent = false;

    const dtMs = this.lastMs < 0 ? 0 : Math.min(200, tMs - this.lastMs);
    this.lastMs = tMs;

    if (!hand.present) {
      if (this.wasPresent) this.hardReset();
      this.wasPresent = false;
      // The collapse visual finishes even if the hand leaves mid-swallow.
      this.collapse01 *= Math.exp(-dtMs / 90);
      return;
    }

    // Re-acquisition: a hand that has just come back carries no history worth
    // keeping, and in particular must not inherit a half-accumulated hold.
    if (!this.wasPresent) {
      this.fistness = hand.fistness;
      this.aboveMs = 0;
      this.belowMs = 0;
      this.openMs = 0;
    }
    this.wasPresent = true;

    this.rawFistness = hand.fistness;
    this.fistness += (hand.fistness - this.fistness) * FIST.smooth;

    // Two independent dwell timers, one per threshold. Keeping them separate is
    // what makes the pair of thresholds a real hysteresis band rather than two
    // thresholds sharing one clock.
    if (this.fistness >= FIST.collapseOn) this.aboveMs += dtMs;
    else this.aboveMs = 0;

    if (this.fistness <= FIST.collapseOff) this.belowMs += dtMs;
    else this.belowMs = 0;

    if (this.fistness <= FIST.openOn) this.openMs += dtMs;
    else this.openMs = 0;

    if (this.cooldownMs > 0) this.cooldownMs -= dtMs;

    this.step(dtMs);
  }

  private step(dtMs: number): void {
    switch (this.state) {
      case Well.Away:
        // An open palm has to actually be shown before the vortex starts. A
        // hand entering the frame mid-curl must not read as a collapse.
        if (this.openMs >= FIST.openHoldMs) this.state = Well.Open;
        break;

      case Well.Open:
        if (this.aboveMs >= FIST.minHoldMs && this.cooldownMs <= 0) {
          this.state = Well.Collapsed;
          this.collapseMs = 0;
          this.collapsed = true;
        }
        break;

      case Well.Collapsed:
        this.collapseMs += dtMs;
        if (this.belowMs >= FIST.releaseHoldMs) {
          this.state = Well.Open;
          this.released = true;
          this.cooldownMs = FIST.cooldownMs;
          this.collapseMs = 0;
        } else if (this.collapseMs >= FIST.maxCollapseMs) {
          this.state = Well.Spent;
          this.spent = true;
        }
        break;

      case Well.Spent:
        // Only reopening the hand clears it. This is the whole reason the
        // state exists.
        if (this.belowMs >= FIST.releaseHoldMs) {
          this.state = Well.Open;
          this.released = true;
          this.cooldownMs = FIST.cooldownMs;
          this.collapseMs = 0;
        }
        break;
    }

    // Ramps in over about 90 ms and decays over about 130. Asymmetric on
    // purpose: the collapse should arrive faster than it leaves.
    const target = this.state === Well.Collapsed ? 1 : 0;
    const rate = target > this.collapse01 ? dtMs / 90 : dtMs / 130;
    this.collapse01 += (target - this.collapse01) * Math.min(1, rate);
    if (this.collapse01 < 1e-3) this.collapse01 = 0;
  }

  /** True while the well is allowed to swallow. */
  get swallowing(): boolean {
    return this.state === Well.Open || this.state === Well.Collapsed;
  }

  /** Drops every latch. Used when the hand leaves the frame. */
  hardReset(): void {
    this.state = Well.Away;
    this.fistness = 0;
    this.rawFistness = 0;
    this.collapsed = false;
    this.released = false;
    this.spent = false;
    this.collapseMs = 0;
    this.aboveMs = 0;
    this.belowMs = 0;
    this.openMs = 0;
    this.cooldownMs = 0;
  }

  get stateName(): string {
    return WELL_NAME[this.state] ?? '?';
  }
}
