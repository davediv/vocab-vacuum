import { beforeEach, describe, expect, it } from 'vitest';
import { FIELD } from '../src/config';
import { Deck, type Category } from '../src/content/deck';
import { Event, WordField, WordState, type WellInput } from '../src/field';
import { Rng } from '../src/filters';

/** Two tiny categories, so "is this a target" is unambiguous in every assertion. */
const CATEGORIES: Category[] = [
  {
    id: 'good',
    label: 'GOOD',
    words: Array.from({ length: 10 }, (_, i) => ({
      word: `good${i}`,
      meaning: `good word ${i}`,
      category: 'good',
    })),
  },
  {
    id: 'bad',
    label: 'BAD',
    words: Array.from({ length: 10 }, (_, i) => ({
      word: `bad${i}`,
      meaning: `bad word ${i}`,
      category: 'bad',
    })),
  },
];

const layout = (_slot: number, word: string): number => Math.min(word.length, FIELD.maxGlyphs);

function makeWell(over: Partial<WellInput> = {}): WellInput {
  return {
    active: true,
    x: 0,
    y: 0,
    horizonR: 0.2,
    reachR: 0.9,
    pullScale: 1,
    judging: true,
    ...over,
  };
}

describe('word field physics', () => {
  let field: WordField;

  beforeEach(() => {
    const deck = new Deck(CATEGORIES, 'test', 'test');
    const rng = new Rng(1234);
    field = new WordField(rng);
    field.setAspect(16 / 9);
    field.begin(deck.openRound(CATEGORIES[0]!, rng), 8, layout);
  });

  /** Narrows the field to one word and parks it at (x, y) at rest. */
  const park = (slot: number, x: number, y: number): void => {
    field.count = slot + 1;
    field.posX[slot] = x;
    field.posY[slot] = y;
    field.velX[slot] = 0;
    field.velY[slot] = 0;
    field.state[slot] = WordState.Drift;
    field.immuneUntil[slot] = 0;
  };

  it('accelerates toward the palm with a softened inverse-square falloff', () => {
    const dt = 1 / 60;
    const well = makeWell({ horizonR: 0 });

    const measure = (r: number): number => {
      park(0, r, 0);
      field.update(dt, well, layout);
      // Placed on the +x axis, so the radial term is entirely in x and the
      // tangential term is entirely in y.
      return -field.velX[0]!;
    };

    const damp = Math.exp(-FIELD.dragNear * dt);
    const predict = (r: number): number =>
      ((FIELD.pull * 1) / (r * r + FIELD.soft * FIELD.soft)) * dt * damp;

    for (const r of [0.15, 0.3, 0.5, 0.8]) {
      expect(measure(r)).toBeCloseTo(predict(r), 5);
    }

    // And the shape is genuinely steeper than linear without being the
    // unsoftened 1/r^2 that would launch a word across the room.
    const near = measure(0.15);
    const far = measure(0.3);
    expect(near / far).toBeGreaterThan(2);
    expect(near / far).toBeLessThan(4);
  });

  it('adds a tangential term, so paths curve instead of falling straight in', () => {
    const dt = 1 / 60;
    park(0, 0.3, 0);
    field.update(dt, makeWell({ horizonR: 0 }), layout);
    // Radially inward, and also sideways — which is the curve.
    expect(field.velX[0]!).toBeLessThan(0);
    expect(Math.abs(field.velY[0]!)).toBeGreaterThan(1e-4);
  });

  it('leaves words outside the reach alone', () => {
    const dt = 1 / 60;
    const well = makeWell({ reachR: 0.5, horizonR: 0 });
    park(0, 1.4, 0);
    field.update(dt, well, layout);
    // Only drag acted on it, and it started at rest.
    expect(Math.abs(field.velX[0]!)).toBeLessThan(1e-9);
    expect(Math.abs(field.velY[0]!)).toBeLessThan(1e-9);
  });

  it('pushes words away when the well is spent', () => {
    const dt = 1 / 60;
    park(0, 0.3, 0);
    field.update(dt, makeWell({ horizonR: 0, pullScale: -0.55 }), layout);
    expect(field.velX[0]!).toBeGreaterThan(0);
  });

  it('never lets a word exceed the speed clamp', () => {
    const well = makeWell({ horizonR: 0 });
    park(0, 0.02, 0);
    for (let i = 0; i < 200; i++) {
      field.velX[0] = 0;
      field.velY[0] = 0;
      field.posX[0] = 0.02;
      field.posY[0] = 0;
      field.update(1 / 60, well, layout);
      const speed = Math.hypot(field.velX[0]!, field.velY[0]!);
      expect(speed).toBeLessThanOrEqual(FIELD.maxSpeed + 1e-6);
    }
  });
});

describe('the event horizon', () => {
  let field: WordField;

  const setup = (): void => {
    const deck = new Deck(CATEGORIES, 'test', 'test');
    const rng = new Rng(99);
    field = new WordField(rng);
    field.setAspect(16 / 9);
    field.begin(deck.openRound(CATEGORIES[0]!, rng), 8, layout);
  };

  /**
   * One word, right on top of the well. The field is narrowed to a single slot
   * so that every event these tests see can only have come from this word —
   * parking the others off screen would not do, because the wrap brings them
   * straight back.
   */
  const stage = (target: boolean): void => {
    field.count = 1;
    field.posX[0] = 0.02;
    field.posY[0] = 0;
    field.velX[0] = 0;
    field.velY[0] = 0;
    field.state[0] = WordState.Drift;
    field.immuneUntil[0] = 0;
    field.isTarget[0] = target ? 1 : 0;
  };

  beforeEach(setup);

  it('swallows a target word that crosses it', () => {
    stage(true);
    field.update(1 / 60, makeWell(), layout);
    expect(field.eventCount).toBe(1);
    expect(field.eventKind[0]).toBe(Event.Swallowed);
    expect(field.state[0]).toBe(WordState.Swallowed);
  });

  it('bounces a wrong word back out and flags it rejected', () => {
    stage(false);
    field.update(1 / 60, makeWell(), layout);
    expect(field.eventCount).toBe(1);
    expect(field.eventKind[0]).toBe(Event.Rejected);
    expect(field.state[0]).toBe(WordState.Rejected);
    // Thrown outward along the radius it came in on.
    expect(field.velX[0]!).toBeGreaterThan(0);
    expect(Math.hypot(field.velX[0]!, field.velY[0]!)).toBeCloseTo(FIELD.rejectSpeed, 4);
  });

  it('charges one penalty per bounce, not one per frame', () => {
    // The bug this guards against is brutal in play: a wrong word sitting in
    // the horizon for half a second would drain nine seconds off the clock.
    stage(false);
    let rejections = 0;
    for (let i = 0; i < 40; i++) {
      // Pin it in place so it can never physically escape the horizon.
      field.posX[0] = 0.02;
      field.posY[0] = 0;
      field.update(1 / 60, makeWell(), layout);
      for (let e = 0; e < field.eventCount; e++) {
        if (field.eventKind[e] === Event.Rejected) rejections++;
      }
    }
    expect(rejections).toBe(1);
  });

  it('lets a bounced word be judged again once the immunity lapses', () => {
    stage(false);
    let rejections = 0;
    // Well past rejectImmuneSec, still pinned inside the horizon.
    for (let i = 0; i < 120; i++) {
      field.posX[0] = 0.02;
      field.posY[0] = 0;
      field.update(1 / 30, makeWell(), layout);
      for (let e = 0; e < field.eventCount; e++) {
        if (field.eventKind[e] === Event.Rejected) rejections++;
      }
    }
    expect(rejections).toBeGreaterThan(1);
  });

  it('grows with the fist: a word out of reach of a small mouth is inside a big one', () => {
    // This is the analog control, restated as a property of the field.
    const at = (horizonR: number): number => {
      setup();
      stage(true);
      field.posX[0] = 0.24;
      field.update(1 / 60, makeWell({ horizonR }), layout);
      return field.eventCount;
    };
    expect(at(0.12)).toBe(0);
    expect(at(0.34)).toBe(1);
  });

  it('swallows nothing while the well is not judging', () => {
    stage(true);
    field.update(1 / 60, makeWell({ judging: false }), layout);
    expect(field.eventCount).toBe(0);
    expect(field.state[0]).toBe(WordState.Drift);
  });

  it('swallows nothing when the horizon has collapsed to zero', () => {
    stage(true);
    field.update(1 / 60, makeWell({ horizonR: 0 }), layout);
    expect(field.eventCount).toBe(0);
  });

  it('recycles a swallowed word onto a new one', () => {
    stage(true);
    const before = field.entries[0];
    field.update(1 / 60, makeWell(), layout);
    // Long enough for the whole swallow animation to run out.
    for (let i = 0; i < 40; i++) field.update(1 / 60, makeWell({ judging: false }), layout);
    expect(field.state[0]).toBe(WordState.Drift);
    expect(field.entries[0]).not.toBe(before);
    expect(field.alpha[0]!).toBeLessThan(1);
  });
});

describe('field bookkeeping', () => {
  let field: WordField;

  beforeEach(() => {
    const deck = new Deck(CATEGORIES, 'test', 'test');
    const rng = new Rng(7);
    field = new WordField(rng);
    field.setAspect(16 / 9);
    field.begin(deck.openRound(CATEGORIES[0]!, rng), 12, layout);
  });

  it('gives every slot its own glyph region, with no overlap', () => {
    for (let i = 0; i < field.count; i++) {
      expect(field.glyphStart[i]).toBe(i * FIELD.maxGlyphs);
      expect(field.glyphCount[i]!).toBeLessThanOrEqual(FIELD.maxGlyphs);
      expect(field.glyphCount[i]!).toBeGreaterThan(0);
    }
  });

  it('opens with roughly the configured share of target words', () => {
    let targets = 0;
    for (let i = 0; i < field.count; i++) targets += field.isTarget[i]!;
    expect(targets).toBe(Math.round(field.count * FIELD.targetShare));
  });

  it('keeps every word on screen, wrapping rather than losing them', () => {
    const well = makeWell({ active: false, judging: false });
    const limitX = 16 / 9 + FIELD.wrapMargin;
    const limitY = 1 + FIELD.wrapMargin;
    for (let i = 0; i < 2000; i++) field.update(1 / 60, well, layout);
    for (let i = 0; i < field.count; i++) {
      expect(Math.abs(field.posX[i]!)).toBeLessThanOrEqual(limitX + 1e-6);
      expect(Math.abs(field.posY[i]!)).toBeLessThanOrEqual(limitY + 1e-6);
    }
  });

  it('packs state into the two rows the glyph shader reads', () => {
    const width = FIELD.maxWords;
    const out = new Float32Array(width * 2 * 4);
    field.posX[0] = 0.4;
    field.posY[0] = -0.2;
    field.velX[0] = 1.1;
    field.velY[0] = -0.3;
    field.alpha[0] = 0.75;
    field.size[0] = 0.09;
    field.depth[0] = 0.2;
    field.state[0] = WordState.Drift;
    field.packState(out, width);

    expect(out[0]).toBeCloseTo(0.4, 6);
    expect(out[1]).toBeCloseTo(-0.2, 6);
    expect(out[2]).toBeCloseTo(1.1, 6);
    expect(out[3]).toBeCloseTo(-0.3, 6);

    const row1 = width * 4;
    expect(out[row1]).toBeCloseTo(0.75, 6);
    expect(out[row1 + 1]).toBeCloseTo(0.09, 6);
    expect(out[row1 + 2]).toBeCloseTo(0.2, 6);
    expect(out[row1 + 3]).toBe(0);
  });

  it('signs the flash channel so reject and swallow can share it', () => {
    const width = FIELD.maxWords;
    const out = new Float32Array(width * 2 * 4);
    const row1 = width * 4;

    field.state[0] = WordState.Rejected;
    field.timer[0] = 0;
    field.state[1] = WordState.Swallowed;
    field.timer[1] = FIELD.swallowSec * 0.5;
    field.packState(out, width);

    expect(out[row1 + 3]!).toBeGreaterThan(0);
    expect(out[row1 + 7]!).toBeLessThan(0);
  });

  it('blanks the state rows for slots beyond the live count', () => {
    const width = FIELD.maxWords;
    const out = new Float32Array(width * 2 * 4).fill(9);
    field.packState(out, width);
    const row1 = width * 4;
    for (let i = field.count; i < FIELD.maxWords; i++) {
      expect(out[row1 + i * 4]).toBe(0);
    }
  });
});
