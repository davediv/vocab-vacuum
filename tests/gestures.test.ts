import { describe, expect, it } from 'vitest';
import { FIST } from '../src/config';
import { VacuumRecognizer, Well } from '../src/gestures';
import { fistnessFromDistance, HandFrame } from '../src/landmarks';
import { makeHand } from './handFixture';

const ASPECT = 4 / 3;
const STEP = 33; // one detection at camera rate

/** A minimal stand-in. The recognizer reads exactly these two fields. */
function hand(present: boolean, fistness: number): HandFrame {
  return { present, fistness } as HandFrame;
}

/** Feeds `ms` worth of detections at a fixed raw fistness. Returns the new clock. */
function drive(rec: VacuumRecognizer, fistness: number, ms: number, t = 0): number {
  const end = t + ms;
  let now = t;
  while (now < end) {
    now += STEP;
    rec.update(hand(true, fistness), now);
  }
  return now;
}

/** Opens the hand for long enough to leave Away. */
function engage(rec: VacuumRecognizer, t = 0): number {
  return drive(rec, 0, FIST.openHoldMs + STEP * 3, t);
}

describe('fistness, the analog control', () => {
  it('maps the open distance to 0 and the closed distance to 1', () => {
    expect(fistnessFromDistance(FIST.openDist)).toBeCloseTo(0, 6);
    expect(fistnessFromDistance(FIST.closedDist)).toBeCloseTo(1, 6);
  });

  it('clamps outside the calibrated range rather than running past it', () => {
    expect(fistnessFromDistance(FIST.openDist + 0.9)).toBe(0);
    expect(fistnessFromDistance(FIST.closedDist - 0.9)).toBe(1);
  });

  it('is monotonic and continuous across the range, not a step', () => {
    let previous = -1;
    const seen = new Set<number>();
    for (let d = FIST.closedDist; d <= FIST.openDist; d += 0.02) {
      const f = fistnessFromDistance(d);
      expect(f).toBeLessThanOrEqual(previous < 0 ? 1 : previous + 1e-9);
      previous = f;
      seen.add(Math.round(f * 100));
    }
    // A binary open/closed signal would produce two distinct values. The
    // vortex is driven off this, so it has to be a ramp.
    expect(seen.size).toBeGreaterThan(20);
  });

  it('reaches both ends from a real hand, with headroom at each', () => {
    const read = (curl: number): number => {
      const f = new HandFrame();
      f.setAspect(ASPECT);
      f.ingest(makeHand({ curl }), 0);
      return f.fistness;
    };
    expect(read(0)).toBe(0);
    expect(read(1)).toBe(1);
    // Neither end needs the pose taken to its extreme to register.
    expect(read(0.9)).toBe(1);
    expect(read(0.12)).toBe(0);
    expect(read(0.5)).toBeGreaterThan(0.35);
    expect(read(0.5)).toBeLessThan(0.7);
  });

  it('reads identically at 0.5 m and at 2 m from the camera', () => {
    // The whole point of dividing every distance by hand size. A gesture that
    // only works at one distance is a gesture that does not work.
    const read = (scale: number): number => {
      const f = new HandFrame();
      f.setAspect(ASPECT);
      f.ingest(makeHand({ curl: 0.5, scale }), 0);
      return f.fistness;
    };
    expect(read(0.26)).toBeCloseTo(read(0.07), 6);
    expect(read(0.26)).toBeCloseTo(read(0.12), 6);
  });

  it('reads identically wherever the hand is in frame', () => {
    const read = (cx: number, cy: number): number => {
      const f = new HandFrame();
      f.setAspect(ASPECT);
      f.ingest(makeHand({ curl: 0.5, cx, cy }), 0);
      return f.fistness;
    };
    expect(read(0.15, 0.2)).toBeCloseTo(read(0.85, 0.8), 6);
  });
});

describe('the well state machine', () => {
  it('starts away and needs an open palm held before it engages', () => {
    const rec = new VacuumRecognizer();
    expect(rec.state).toBe(Well.Away);
    // One detection is not a hold.
    rec.update(hand(true, 0), STEP);
    expect(rec.state).toBe(Well.Away);
    drive(rec, 0, FIST.openHoldMs + STEP * 2, STEP);
    expect(rec.state).toBe(Well.Open);
  });

  it('never collapses for a hand that arrives already closed', () => {
    // A hand entering the frame mid-curl must not read as a collapse. Without
    // the open-palm gate the app fires the moment anyone walks past.
    const rec = new VacuumRecognizer();
    drive(rec, 1, 2000);
    expect(rec.state).toBe(Well.Away);
    expect(rec.collapsed).toBe(false);
  });

  it('collapses once the fist is held past the enter threshold', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    expect(rec.state).toBe(Well.Open);
    t = drive(rec, 1, FIST.minHoldMs + STEP * 3, t);
    expect(rec.state).toBe(Well.Collapsed);
  });

  it('fires the collapse pulse exactly once per collapse', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    let pulses = 0;
    const end = t + 900;
    while (t < end) {
      t += STEP;
      rec.update(hand(true, 1), t);
      if (rec.collapsed) pulses++;
    }
    expect(pulses).toBe(1);
  });

  it('does not collapse on a brief twitch past the threshold', () => {
    const rec = new VacuumRecognizer();
    const t = engage(rec);
    // One detection above the line is not a hold, and the smoothing has not
    // caught up either.
    rec.update(hand(true, 1), t + STEP);
    expect(rec.state).toBe(Well.Open);
    expect(rec.collapsed).toBe(false);
  });

  /**
   * The property the whole hysteresis design exists for. A bare threshold with
   * a hand parked on the boundary strobes the black hole on and off several
   * times a second, and users read that as a broken app.
   */
  it('does not oscillate with the hand parked between the thresholds', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    const mid = (FIST.collapseOn + FIST.collapseOff) / 2;

    let transitions = 0;
    let last = rec.state;
    // Five seconds of a hand held dead on the boundary, with the jitter a real
    // landmarker produces on top.
    for (let i = 0; i < 150; i++) {
      t += STEP;
      const jitter = Math.sin(i * 2.7) * 0.05 + Math.sin(i * 11.3) * 0.03;
      rec.update(hand(true, mid + jitter), t);
      if (rec.state !== last) {
        transitions++;
        last = rec.state;
      }
    }
    expect(transitions).toBe(0);
    expect(rec.state).toBe(Well.Open);
  });

  it('stays collapsed while the fist eases back into the hysteresis band', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    t = drive(rec, 1, FIST.minHoldMs + STEP * 3, t);
    expect(rec.state).toBe(Well.Collapsed);
    // Halfway back out — past the enter threshold but not past the exit one.
    t = drive(rec, (FIST.collapseOn + FIST.collapseOff) / 2, 400, t);
    expect(rec.state).toBe(Well.Collapsed);
  });

  it('releases only once the hand opens past the exit threshold', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    t = drive(rec, 1, FIST.minHoldMs + STEP * 3, t);
    expect(rec.state).toBe(Well.Collapsed);
    t = drive(rec, 0, FIST.releaseHoldMs + STEP * 4, t);
    expect(rec.state).toBe(Well.Open);
  });

  /**
   * The cooldown is measured from the release, not from whenever the test
   * happens to stop driving — so this walks the clock and records the two
   * moments rather than assuming where they land.
   */
  it('holds a cooldown between a release and the next collapse', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    let releasedAt = -1;
    let nextCollapseAt = -1;

    // Closed, open, closed again, each phase driven as hard as the signal can
    // move — a hand being pumped as fast as anyone could pump it.
    const phases: ReadonlyArray<readonly [number, number]> = [
      [1, 400],
      [0, 200],
      [1, 600],
    ];
    for (const [f, ms] of phases) {
      const end = t + ms;
      while (t < end) {
        t += STEP;
        rec.update(hand(true, f), t);
        if (rec.released && releasedAt < 0) releasedAt = t;
        if (rec.collapsed && releasedAt >= 0 && nextCollapseAt < 0) nextCollapseAt = t;
      }
    }

    expect(releasedAt).toBeGreaterThan(0);
    expect(nextCollapseAt).toBeGreaterThan(0);
    expect(nextCollapseAt - releasedAt).toBeGreaterThanOrEqual(FIST.cooldownMs);
  });

  it('rate-limits collapses when the hand is pumped repeatedly', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    const fired: number[] = [];
    // Six seconds of opening and closing on a 330 ms cycle.
    for (let i = 0; i < 180; i++) {
      t += STEP;
      rec.update(hand(true, i % 10 < 5 ? 1 : 0), t);
      if (rec.collapsed) fired.push(t);
    }
    expect(fired.length).toBeGreaterThan(2);
    for (let i = 1; i < fired.length; i++) {
      expect(fired[i]! - fired[i - 1]!).toBeGreaterThanOrEqual(FIST.cooldownMs);
    }
  });

  /**
   * The smoothing and the hold time compound: the analog value needs about two
   * detections to cross the enter threshold and then has to stay there for the
   * hold. The effective commitment is therefore around 130 ms rather than the
   * 70 ms the constant alone suggests, and that is the number that matters
   * when tuning it — so it is pinned here.
   */
  it('takes a deliberate fist rather than a flick, but not a slow one', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    const start = t;
    let firedAt = -1;
    for (let i = 0; i < 30 && firedAt < 0; i++) {
      t += STEP;
      rec.update(hand(true, 1), t);
      if (rec.collapsed) firedAt = t;
    }
    expect(firedAt - start).toBeGreaterThan(90);
    expect(firedAt - start).toBeLessThan(200);
  });

  it('goes spent when the fist is simply held, and only an open hand clears it', () => {
    // Otherwise the winning strategy is to close a fist at the start of the
    // round and never open it, which throws the analog control away.
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    t = drive(rec, 1, FIST.maxCollapseMs + 400, t);
    expect(rec.state).toBe(Well.Spent);
    expect(rec.swallowing).toBe(false);

    t = drive(rec, 1, 3000, t);
    expect(rec.state).toBe(Well.Spent);

    t = drive(rec, 0, FIST.releaseHoldMs + STEP * 4, t);
    expect(rec.state).toBe(Well.Open);
    expect(rec.swallowing).toBe(true);
  });

  it('drops everything when the hand leaves and re-arms from scratch', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    t = drive(rec, 1, FIST.minHoldMs + STEP * 3, t);
    expect(rec.state).toBe(Well.Collapsed);

    t += STEP;
    rec.update(hand(false, 0), t);
    expect(rec.state).toBe(Well.Away);
    expect(rec.fistness).toBe(0);

    // A hand coming back already fisted must not resume the collapse.
    t = drive(rec, 1, 1000, t);
    expect(rec.state).toBe(Well.Away);
  });

  it('does not accumulate a hold across a dropout', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    t = drive(rec, 1, FIST.minHoldMs * 0.5, t);
    expect(rec.state).toBe(Well.Open);

    t += STEP;
    rec.update(hand(false, 0), t);
    t = engage(rec, t);
    // Half a hold before the dropout plus half after must not add up to one.
    t = drive(rec, 1, FIST.minHoldMs * 0.5, t);
    expect(rec.state).toBe(Well.Open);
  });
});

describe('collapse ramp', () => {
  it('leads into the collapse faster than it leaves it', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    t = drive(rec, 1, FIST.minHoldMs + STEP * 2, t);
    expect(rec.state).toBe(Well.Collapsed);

    // 100 ms in.
    const rising = drive(rec, 1, 100, t);
    const inValue = rec.collapse01;
    t = rising;

    // Release, then measure 100 ms of decay from wherever it had got to.
    t = drive(rec, 0, FIST.releaseHoldMs + STEP * 2, t);
    const startedFalling = rec.collapse01;
    t = drive(rec, 0, 100, t);
    const fell = startedFalling - rec.collapse01;

    expect(inValue).toBeGreaterThan(0.5);
    // The follow-through: a warp that snapped shut the instant the fingers
    // moved would have no weight to it.
    expect(fell).toBeLessThan(inValue);
    expect(rec.collapse01).toBeGreaterThan(0);
  });

  it('settles to zero once the hand is open', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    t = drive(rec, 1, FIST.minHoldMs + STEP * 2, t);
    t = drive(rec, 0, 1500, t);
    expect(rec.collapse01).toBe(0);
  });
});

describe('smoothing', () => {
  it('follows a moving hand without lagging a whole gesture behind it', () => {
    const rec = new VacuumRecognizer();
    let t = engage(rec);
    // 200 ms of closing, which is a brisk but ordinary fist.
    t = drive(rec, 1, 200, t);
    expect(rec.fistness).toBeGreaterThan(0.8);
  });

  it('damps a single-detection spike', () => {
    const rec = new VacuumRecognizer();
    const t = engage(rec);
    rec.update(hand(true, 1), t + STEP);
    // One bad detection must not carry the analog value most of the way across.
    expect(rec.fistness).toBeLessThan(FIST.collapseOn);
  });
});
