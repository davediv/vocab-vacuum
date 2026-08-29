import { describe, expect, it } from 'vitest';
import { LM } from '../src/config';
import { HandFrame, handSizeOf, mirrorX, palmCenterX } from '../src/landmarks';
import { makeHand } from './handFixture';

const ASPECT = 4 / 3;

/**
 * The mirror is the highest-consequence, lowest-visibility transform in the
 * app. Nothing throws when it is wrong; the gravity well just drifts the wrong
 * way under the hand and the whole thing feels subtly broken.
 */
describe('mirror transform', () => {
  it('maps x to 1 - x and is its own inverse', () => {
    expect(mirrorX(0)).toBe(1);
    expect(mirrorX(1)).toBe(0);
    expect(mirrorX(0.5)).toBe(0.5);
    expect(mirrorX(0.25)).toBeCloseTo(0.75, 12);
    for (const x of [0, 0.13, 0.5, 0.87, 1]) {
      expect(mirrorX(mirrorX(x))).toBeCloseTo(x, 12);
    }
  });

  it('flips every landmark x and leaves y untouched', () => {
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    const raw = makeHand({ cx: 0.3, cy: 0.6 });
    frame.ingest(raw, 0);

    for (let i = 0; i < LM.count; i++) {
      expect(frame.lm[i * 2]).toBeCloseTo(1 - raw[i]!.x, 5);
      expect(frame.lm[i * 2 + 1]).toBeCloseTo(raw[i]!.y, 5);
    }
  });

  it('puts a hand on the raw frame right onto the display left', () => {
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    // Display x 0.15 means raw x near 0.85 — the right-hand side of the
    // un-mirrored camera image.
    const raw = makeHand({ cx: 0.15, cy: 0.5 });
    expect(raw[LM.wrist]!.x).toBeGreaterThan(0.8);
    frame.ingest(raw, 0);
    expect(frame.palmX).toBeLessThan(0.3);
    expect(palmCenterX(frame.lm)).toBeCloseTo(frame.palmX, 6);
  });

  it('mirrors before deriving geometry, so hand size is unchanged by it', () => {
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    frame.ingest(makeHand({ scale: 0.12 }), 0);
    expect(frame.handSize).toBeCloseTo(0.12, 2);
    expect(handSizeOf(frame.lm, ASPECT)).toBeCloseTo(frame.handSize, 6);
  });

  it('leaves the well steering the same way the hand moves', () => {
    // A hand moving to the user's own right is +x on the mirrored display. If
    // the mirror were dropped or applied twice, this would run backwards, and
    // that is the single symptom hardest to spot by eye.
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    frame.ingest(makeHand({ cx: 0.3 }), 0);
    const before = frame.palmX;
    frame.ingest(makeHand({ cx: 0.7 }), 33);
    expect(frame.palmX).toBeGreaterThan(before);
  });
});

describe('extrapolation', () => {
  it('steps landmarks forward along the measured velocity', () => {
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    // Three samples 33 ms apart, hand travelling +0.03 in x per sample.
    frame.ingest(makeHand({ cx: 0.4 }), 0);
    frame.ingest(makeHand({ cx: 0.43 }), 33);
    frame.ingest(makeHand({ cx: 0.46 }), 66);

    const atSample = frame.view[LM.wrist * 2]!;
    frame.predict(66 + 16);
    const ahead = frame.view[LM.wrist * 2]!;
    // The One Euro filter damps the measured velocity, so the step is smaller
    // than the raw motion — but it has to move, and it has to move forward.
    expect(ahead).toBeGreaterThan(atSample);
    expect(ahead - atSample).toBeLessThan(0.03);
  });

  it('never moves a landmark further than the clamp allows', () => {
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    frame.ingest(makeHand({ cx: 0.2 }), 0);
    frame.ingest(makeHand({ cx: 0.8 }), 16);
    const base = frame.lm[LM.wrist * 2]!;
    // Ask for a step far past the extrapolation horizon.
    frame.predict(16 + 5000);
    expect(Math.abs(frame.view[LM.wrist * 2]! - base)).toBeLessThanOrEqual(0.0501);
  });

  it('holds still for a hand that is not moving', () => {
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    for (let i = 0; i < 8; i++) frame.ingest(makeHand({ cx: 0.5 }), i * 33);
    frame.predict(8 * 33 + 16);
    expect(frame.view[LM.wrist * 2]!).toBeCloseTo(frame.lm[LM.wrist * 2]!, 4);
  });

  it('extrapolates the palm centre alongside the landmarks', () => {
    const frame = new HandFrame();
    frame.setAspect(ASPECT);
    frame.ingest(makeHand({ cx: 0.4 }), 0);
    frame.ingest(makeHand({ cx: 0.44 }), 33);
    frame.ingest(makeHand({ cx: 0.48 }), 66);
    const measured = frame.palmX;
    frame.predict(66 + 16);
    expect(frame.viewPalmX).toBeGreaterThan(measured);
    expect(frame.viewPalmX).toBeCloseTo(palmCenterX(frame.view), 6);
  });
});
