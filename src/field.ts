import { FIELD } from './config';
import type { Rng } from './filters';
import type { RoundDeck, WordEntry } from './content/deck';

export const WordState = {
  Drift: 0,
  Swallowed: 1,
  Rejected: 2,
} as const;

export const Event = {
  Swallowed: 0,
  Rejected: 1,
} as const;

/** Everything the field needs to know about the gravity well this frame. */
export interface WellInput {
  /** A hand is tracked and the well has been engaged. */
  active: boolean;
  /** Palm centre, world space. */
  x: number;
  y: number;
  /** Event horizon radius, world units. Zero disables swallowing entirely. */
  horizonR: number;
  /** Pull radius, world units. Beyond this a word only drifts. */
  reachR: number;
  /**
   * Multiplier on the attraction, from the analog fistness. Negative when the
   * well is Spent, which pushes everything back out — the black hole burps.
   */
  pullScale: number;
  /** False while the well may not consume anything. */
  judging: boolean;
}

/**
 * The word field: 40-60 sprites under a gravity well, integrated on the CPU.
 *
 * Structure of arrays, all preallocated, all Float32Array. update() runs every
 * rendered frame and allocates nothing — no vector objects, no closures, no
 * array methods that build a new array. Sixty sprites is far too few to be
 * worth pushing onto the GPU, but it is easily enough that a per-frame
 * allocation here would be a GC pause somewhere else.
 *
 * The GPU never reads these arrays directly. `packState` folds them into a
 * 64x2 RGBA32F texture that the glyph vertex shader samples, so a word's
 * letters can never tear apart from one another: they all read the same texel.
 */
export class WordField {
  /** How many sprites are live. Set by the quality tier. */
  count: number = FIELD.count;

  readonly posX = new Float32Array(FIELD.maxWords);
  readonly posY = new Float32Array(FIELD.maxWords);
  readonly velX = new Float32Array(FIELD.maxWords);
  readonly velY = new Float32Array(FIELD.maxWords);
  /** Parallax depth. Positive is nearer the camera. */
  readonly depth = new Float32Array(FIELD.maxWords);
  readonly alpha = new Float32Array(FIELD.maxWords);
  /** Resting size of the word, in world units of cap height. */
  readonly size = new Float32Array(FIELD.maxWords);
  readonly state = new Uint8Array(FIELD.maxWords);
  readonly timer = new Float32Array(FIELD.maxWords);
  readonly isTarget = new Uint8Array(FIELD.maxWords);
  /** Seconds on the field clock before which this word cannot be judged again. */
  readonly immuneUntil = new Float32Array(FIELD.maxWords);
  /** Where this word's glyphs start in the glyph instance buffer, and how many. */
  readonly glyphStart = new Int32Array(FIELD.maxWords);
  readonly glyphCount = new Int32Array(FIELD.maxWords);

  /** The word each slot is currently showing. Object refs, never rebuilt per frame. */
  readonly entries: (WordEntry | null)[] = new Array(FIELD.maxWords).fill(null);

  /**
   * Events raised this frame, drained by the app. A preallocated ring rather
   * than an array of event objects, because the alternative is an allocation
   * on exactly the frames that are already the busiest.
   */
  readonly eventSlot = new Int32Array(32);
  readonly eventKind = new Uint8Array(32);
  eventCount = 0;

  /** The field's own clock, seconds. Used for the rejection immunity window. */
  private clock = 0;
  private aspect = 16 / 9;
  private deck: RoundDeck | null = null;

  /**
   * Set true whenever a slot's word changed, so the caller knows the glyph
   * instance buffer has to be re-uploaded. Cleared by the caller.
   */
  glyphsDirty = true;

  constructor(private readonly rng: Rng) {}

  setAspect(aspect: number): void {
    this.aspect = aspect;
  }

  /**
   * Starts a round: every slot gets a fresh word and a fresh position.
   *
   * @param layout called for each slot to lay its glyphs out into the shared
   *   instance buffer, returning how many glyphs it wrote.
   */
  begin(
    deck: RoundDeck,
    count: number,
    layout: (slot: number, word: string, start: number) => number,
  ): void {
    this.deck = deck;
    this.count = Math.min(count, FIELD.maxWords);
    this.clock = 0;
    this.eventCount = 0;

    for (let i = 0; i < this.count; i++) {
      // The target share is enforced by position in the loop rather than by a
      // coin flip per slot, so the field always opens with the intended mix
      // instead of whatever the rng felt like. The order is then scrambled by
      // where each word spawns, which is random.
      const wantTarget = i < Math.round(this.count * FIELD.targetShare);
      this.assign(i, deck.next(wantTarget), layout);
      this.scatter(i, false, 0, 0, 0);
      // Opening positions do not fade in — the field is simply already there
      // when the round starts, rather than materialising in the user's face.
      this.alpha[i] = 1;
    }
    for (let i = this.count; i < FIELD.maxWords; i++) {
      this.glyphCount[i] = 0;
      this.alpha[i] = 0;
      this.entries[i] = null;
    }
    this.glyphsDirty = true;
  }

  /**
   * Every slot owns a fixed region of FIELD.maxGlyphs instances, whether it
   * uses them all or not.
   *
   * Packing the regions tightly would be a few hundred bytes smaller and would
   * be a bug: a slot recycled from "egg" onto "sightseeing" would write eight
   * glyphs into the next word's region. The unused tail of each region is
   * marked with a negative word id and discarded in the vertex shader.
   */
  private assign(
    slot: number,
    entry: WordEntry,
    layout: (slot: number, word: string, start: number) => number,
  ): void {
    this.entries[slot] = entry;
    this.isTarget[slot] = this.deck!.isTarget(entry) ? 1 : 0;
    const start = slot * FIELD.maxGlyphs;
    this.glyphStart[slot] = start;
    this.glyphCount[slot] = layout(slot, entry.word, start);
  }

  /**
   * Places a word somewhere it can drift from.
   *
   * When the well is active the spawn is pushed outside its reach, or a fresh
   * word would appear already falling and the user would never get to read it.
   */
  private scatter(slot: number, avoid: boolean, wx: number, wy: number, reach: number): void {
    const marginX = this.aspect + FIELD.wrapMargin;
    let x = 0;
    let y = 0;
    for (let attempt = 0; attempt < 8; attempt++) {
      x = this.rng.range(-marginX, marginX);
      y = this.rng.range(-1 - FIELD.wrapMargin, 1 + FIELD.wrapMargin);
      if (!avoid) break;
      const dx = x - wx;
      const dy = y - wy;
      if (dx * dx + dy * dy > reach * reach * 1.3) break;
    }
    this.posX[slot] = x;
    this.posY[slot] = y;

    const a = this.rng.range(0, Math.PI * 2);
    const s = FIELD.driftSpeed * this.rng.range(0.5, 1.5);
    this.velX[slot] = Math.cos(a) * s;
    this.velY[slot] = Math.sin(a) * s;

    this.depth[slot] = this.rng.range(FIELD.depthFar, FIELD.depthNear);
    // Nearer words are drawn larger by the projection already; this adds a
    // little independent variation so the field does not read as one ruler.
    this.size[slot] = this.rng.range(FIELD.wordEmMin, FIELD.wordEmMax);
    this.state[slot] = WordState.Drift;
    this.timer[slot] = 0;
    this.alpha[slot] = 0;
    this.immuneUntil[slot] = 0;
  }

  /** Recycles one slot onto a new word. */
  private recycle(
    slot: number,
    well: WellInput,
    layout: (slot: number, word: string, start: number) => number,
  ): void {
    const deck = this.deck;
    if (!deck) return;
    // Roughly the configured share of replacements are target words, decided
    // per draw so the mix stays honest as the round is played out.
    const wantTarget = this.rng.next() < FIELD.targetShare;
    this.assign(slot, deck.next(wantTarget), layout);
    this.scatter(slot, well.active, well.x, well.y, well.reachR);
    this.glyphsDirty = true;
  }

  /**
   * One integration step.
   *
   * Runs on the render clock at display rate, reading the extrapolated palm
   * position — the well has to sit under the hand the user can see, not under
   * the hand as it was at the last detection.
   */
  update(
    dt: number,
    well: WellInput,
    layout: (slot: number, word: string, start: number) => number,
  ): void {
    this.clock += dt;
    this.eventCount = 0;

    const wrapX = this.aspect + FIELD.wrapMargin;
    const wrapY = 1 + FIELD.wrapMargin;
    const spanX = wrapX * 2;
    const spanY = wrapY * 2;
    const soft2 = FIELD.soft * FIELD.soft;
    const reach2 = well.reachR * well.reachR;
    const horizon2 = well.horizonR * well.horizonR;
    const fadeStep = dt / FIELD.fadeInSec;

    for (let i = 0; i < this.count; i++) {
      const st = this.state[i]!;

      // --- swallowed: spiral into the well and disappear ---
      if (st === WordState.Swallowed) {
        const t = (this.timer[i]! += dt);
        const k = Math.min(1, t / FIELD.swallowSec);
        // Eased so the last stretch into the centre is the fastest part, which
        // is what makes it read as falling in rather than sliding in.
        const e = Math.min(1, k * k * 1.8);
        this.posX[i] = this.posX[i]! + (well.x - this.posX[i]!) * e;
        this.posY[i] = this.posY[i]! + (well.y - this.posY[i]!) * e;
        this.velX[i] = 0;
        this.velY[i] = 0;
        this.alpha[i] = 1 - k;
        if (t >= FIELD.swallowSec) this.recycle(i, well, layout);
        continue;
      }

      // --- rejected: still physical, just flashing and briefly immune ---
      if (st === WordState.Rejected) {
        this.timer[i] = this.timer[i]! + dt;
        if (this.timer[i]! >= FIELD.rejectSec) {
          this.state[i] = WordState.Drift;
          this.timer[i] = 0;
        }
      }

      // --- fade in ---
      if (this.alpha[i]! < 1) {
        this.alpha[i] = Math.min(1, this.alpha[i]! + fadeStep);
      }

      let vx = this.velX[i]!;
      let vy = this.velY[i]!;
      let drag: number = FIELD.drag;

      if (well.active && well.pullScale !== 0) {
        const dx = well.x - this.posX[i]!;
        const dy = well.y - this.posY[i]!;
        const r2 = dx * dx + dy * dy;

        if (r2 < reach2) {
          const r = Math.sqrt(r2) || 1e-5;
          const inv = 1 / r;
          const nx = dx * inv;
          const ny = dy * inv;

          // INVERSE-SQUARE FALLOFF, softened.
          //
          // The softening term is not a detail. A true 1/r^2 goes to infinity
          // at the centre, and the first word to get close is launched off the
          // screen in a single step. soft also sets the radius at which the
          // curve stops steepening, which is where the accretion disc forms.
          const a = (FIELD.pull * well.pullScale) / (r2 + soft2);

          // The tangential term is what curves the path. Without it words fall
          // straight at the palm and the whole thing reads as rain.
          const t = (FIELD.swirl * Math.abs(well.pullScale)) / (r + FIELD.soft);

          vx += (nx * a - ny * t) * dt;
          vy += (ny * a + nx * t) * dt;
          drag = FIELD.dragNear;
        }
      }

      const damp = Math.exp(-drag * dt);
      vx *= damp;
      vy *= damp;

      const sp2 = vx * vx + vy * vy;
      if (sp2 > FIELD.maxSpeed * FIELD.maxSpeed) {
        const k = FIELD.maxSpeed / Math.sqrt(sp2);
        vx *= k;
        vy *= k;
      }

      this.velX[i] = vx;
      this.velY[i] = vy;
      let x = this.posX[i]! + vx * dt;
      let y = this.posY[i]! + vy * dt;

      // Toroidal wrap, so the field never empties and nothing is ever lost off
      // the side of the screen where the user cannot get it back.
      //
      // Written as a modulo rather than a single add or subtract. One step is
      // enough for a word travelling at the speed clamp, but a resized window
      // or a slot placed off-screen would then take many frames to crawl back
      // in — visibly drifting across the field on the way.
      if (x > wrapX || x < -wrapX) x -= Math.floor((x + wrapX) / spanX) * spanX;
      if (y > wrapY || y < -wrapY) y -= Math.floor((y + wrapY) / spanY) * spanY;

      this.posX[i] = x;
      this.posY[i] = y;

      // --- the horizon ---
      if (!well.judging || horizon2 <= 0) continue;
      if (this.clock < this.immuneUntil[i]!) continue;
      const hx = well.x - x;
      const hy = well.y - y;
      if (hx * hx + hy * hy > horizon2) continue;

      if (this.isTarget[i] === 1) {
        this.state[i] = WordState.Swallowed;
        this.timer[i] = 0;
        this.raise(i, Event.Swallowed);
      } else {
        // Bounced straight back out along the radius it came in on, hard
        // enough to clear the horizon before the immunity expires. A wrong
        // word that limped back in would be two penalties for one mistake.
        const d = Math.sqrt(hx * hx + hy * hy) || 1e-5;
        this.velX[i] = (-hx / d) * FIELD.rejectSpeed;
        this.velY[i] = (-hy / d) * FIELD.rejectSpeed;
        this.state[i] = WordState.Rejected;
        this.timer[i] = 0;
        this.immuneUntil[i] = this.clock + FIELD.rejectImmuneSec;
        this.raise(i, Event.Rejected);
      }
    }
  }

  private raise(slot: number, kind: number): void {
    if (this.eventCount >= this.eventSlot.length) return;
    this.eventSlot[this.eventCount] = slot;
    this.eventKind[this.eventCount] = kind;
    this.eventCount++;
  }

  /**
   * Folds the field into the 64x2 RGBA32F state texture the glyph shader reads.
   *
   *   row 0 : posX, posY, velX, velY
   *   row 1 : alpha, size, depth, reject flash
   *
   * Stretch is deliberately not in here — the vertex shader derives it from the
   * velocity it already has, which is one less channel to keep in sync.
   */
  packState(out: Float32Array, texWidth: number): void {
    const row1 = texWidth * 4;
    for (let i = 0; i < FIELD.maxWords; i++) {
      const o = i * 4;
      if (i >= this.count) {
        out[row1 + o] = 0;
        continue;
      }
      out[o] = this.posX[i]!;
      out[o + 1] = this.posY[i]!;
      out[o + 2] = this.velX[i]!;
      out[o + 3] = this.velY[i]!;

      const st = this.state[i]!;
      const swallowing = st === WordState.Swallowed;
      // A swallowed word shrinks as it falls in, which sells the collapse far
      // better than fading alone.
      const shrink = swallowing ? 1 - Math.min(1, this.timer[i]! / FIELD.swallowSec) * 0.7 : 1;

      out[row1 + o] = this.alpha[i]!;
      out[row1 + o + 1] = this.size[i]! * shrink;
      out[row1 + o + 2] = this.depth[i]!;
      // ONE SIGNED CHANNEL FOR BOTH FLASHES. The two states are mutually
      // exclusive, so positive means a wrong word bouncing and negative means a
      // right one being swallowed. The shader reads it as two clamps.
      if (st === WordState.Rejected) {
        out[row1 + o + 3] = 1 - Math.min(1, this.timer[i]! / FIELD.rejectSec);
      } else if (swallowing) {
        // Hot the instant it is caught, hotter as it goes in. Ramping up from
        // zero would mean the word looks untouched for the first frames of the
        // one event the player is trying to cause.
        out[row1 + o + 3] = -(0.35 + 0.65 * Math.min(1, this.timer[i]! / FIELD.swallowSec));
      } else {
        out[row1 + o + 3] = 0;
      }
    }
  }

  /**
   * Instances to draw. Regions are fixed-width, so this is the whole span up to
   * the last live slot — the unused instances inside it cost one comparison
   * each in the vertex shader and never reach the rasteriser.
   */
  get glyphTotal(): number {
    return this.count * FIELD.maxGlyphs;
  }

  /** How many target words are currently on screen. Drives the "none left" hint. */
  get targetsVisible(): number {
    let n = 0;
    for (let i = 0; i < this.count; i++) {
      if (this.isTarget[i] === 1 && this.state[i] !== WordState.Swallowed) n++;
    }
    return n;
  }
}
