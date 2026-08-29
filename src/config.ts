/**
 * Every tunable in the app, in one place.
 *
 * Nothing here is read inside the hot path more than once per frame, and none
 * of these objects are ever mutated at runtime.
 */

export const VIDEO = {
  /**
   * 640x480 is deliberate. Halving the input resolution roughly halves
   * detection cost and the landmarker does not get meaningfully better above
   * this for a hand that fills a decent part of the frame. Raise it only if
   * tracking quality actually demands it.
   */
  width: 640,
  height: 480,
  fps: 30,
} as const;

/** Landmark indices. 0 wrist; 1-4 thumb; 5-8 index; 9-12 middle; 13-16 ring; 17-20 pinky. */
export const LM = {
  count: 21,
  wrist: 0,
  thumbMcp: 2,
  thumbTip: 4,
  indexMcp: 5,
  indexPip: 6,
  indexTip: 8,
  middleMcp: 9,
  middlePip: 10,
  middleTip: 12,
  ringMcp: 13,
  ringPip: 14,
  ringTip: 16,
  pinkyMcp: 17,
  pinkyPip: 18,
  pinkyTip: 20,
} as const;

/** The five fingertips, in the order fistness averages them. */
export const TIPS: readonly number[] = [
  LM.thumbTip,
  LM.indexTip,
  LM.middleTip,
  LM.ringTip,
  LM.pinkyTip,
];

/** MCP knuckles, averaged with the wrist to get the palm centre. */
export const MCPS: readonly number[] = [LM.indexMcp, LM.middleMcp, LM.ringMcp, LM.pinkyMcp];

export const TRACKING = {
  /** One hand. A second well would halve the frame budget and confuse the game. */
  numHands: 1,
  minHandDetectionConfidence: 0.5,
  minHandPresenceConfidence: 0.5,
  minTrackingConfidence: 0.5,

  // One Euro filter. Raw MediaPipe landmarks jitter by a couple of pixels every
  // frame; on a gravity well steered by the palm that reads as the whole word
  // field buzzing.
  minCutoff: 1.0,
  beta: 0.007,
  dCutoff: 1.0,

  /**
   * Render-side extrapolation. Detection lands at ~30 Hz and the render loop
   * runs at 60, so half of all frames have no fresh data. Those frames step
   * the last known velocity forward instead of freezing, which is the
   * difference between silk and a 30 Hz stutter.
   */
  maxExtrapolateMs: 40,
  /** Hard cap on how far a single extrapolation may move a landmark, in normalized units. */
  maxExtrapolateStep: 0.05,
  /**
   * Velocity is trusted at full weight for one detection interval. Past that
   * the detection was probably dropped rather than the hand still moving, so
   * confidence falls off and the hand coasts to a stop instead of flying off.
   */
  extrapolateHoldMs: 34,
  extrapolateFalloff: 0.5,

  /** Detections without a hand before the filter state is dropped. */
  forgetFrames: 5,
} as const;

/**
 * The fist signal.
 *
 * fistness is the mean distance from the five fingertips to the wrist, divided
 * by hand size (wrist to middle MCP), then remapped so an open hand reads 0 and
 * a closed fist reads 1. Dividing by hand size is what makes it behave
 * identically at 0.5 m and at 2 m from the camera.
 *
 * The two calibration distances were measured off the synthetic hand in
 * tests/handFixture.ts, which is built to real proportions: a flat open hand
 * averages about 1.75 hand-widths, a closed one about 0.89. The live range is
 * set slightly inside those so a real hand reaches both ends without having to
 * hyperextend, and both ends clamp.
 */
export const FIST = {
  /** Mean tip distance, in hand-widths, that reads as fully open. */
  openDist: 1.62,
  /** Mean tip distance that reads as fully closed. */
  closedDist: 0.98,

  /**
   * Smoothing on the analog value, as a per-detection lerp coefficient.
   *
   * The vortex is driven continuously off this, so it has to be smooth — but
   * not laggy, or the collapse stops feeling caused by the hand. Applied on
   * the detection clock at ~30 Hz.
   */
  smooth: 0.42,

  /**
   * The state machine. Every threshold below is one of a pair — one value to
   * enter a state and a different value to leave it — plus a hold time. A bare
   * threshold oscillates whenever the signal sits on the boundary, and a black
   * hole that strobes reads as a broken app rather than as a hand held midway.
   */

  /** Fistness at or below which the palm counts as open, and how long it must hold. */
  openOn: 0.42,
  openHoldMs: 110,

  /** Fistness at or above which the fist is closing, and how long it must hold. */
  collapseOn: 0.62,
  minHoldMs: 70,

  /** Fistness at or below which the fist counts as released, and how long it must hold. */
  collapseOff: 0.40,
  releaseHoldMs: 60,

  /**
   * A collapse cannot be held indefinitely. Past this the well goes Spent and
   * stops swallowing until the palm opens again.
   *
   * Without it the dominant strategy is to close a fist at the start of the
   * round and never open it, which throws away the entire analog mechanic and
   * turns the app into a game about holding still.
   */
  maxCollapseMs: 900,

  /** After a release, before another collapse may fire. */
  cooldownMs: 180,
} as const;

/**
 * The word field.
 *
 * World space is x in [-aspect, aspect], y in [-1, 1] — so the screen is two
 * units tall and every distance below is a fraction of screen height.
 */
export const FIELD = {
  /** Sprites alive at once. The spec's range is 40-60; low power stays inside it. */
  count: 48,
  countLow: 40,
  /** Hard ceiling on the preallocated arrays. */
  maxWords: 64,
  /** Longest word the atlas layout will lay out. */
  maxGlyphs: 14,

  /** Fraction of the field that belongs to the target category. */
  targetShare: 0.42,

  /**
   * Sprite size, as world units per em of the glyph atlas.
   *
   * The screen is two world units tall and the display face's cap height is
   * about 0.72 em, so 0.09 em puts a word at roughly 3.2% of screen height —
   * about 26 px on a 800 px phone, before the parallax projection scales it.
   * Below this it stops being a vocabulary app.
   */
  wordEmMin: 0.078,
  wordEmMax: 0.104,

  /** Drift speed of an untouched word, world units per second. */
  driftSpeed: 0.085,
  /** Parallax depth range. Negative is further away. */
  depthNear: 0.34,
  depthFar: -0.40,

  /**
   * Inverse-square attraction: a = pull / (r^2 + soft^2), toward the palm.
   *
   * The softening term is not optional — a true inverse square goes to
   * infinity at the centre and a word that gets close enough is launched
   * across the room in one step. soft also sets where the curve stops
   * steepening, which is roughly where the accretion disc forms.
   */
  pull: 0.44,
  soft: 0.12,
  /** Pull multiplier at fistness 0 and the amount added at fistness 1. */
  pullBase: 0.30,
  pullGain: 0.85,

  /**
   * Tangential acceleration, falling off as 1/r. This is what curves the
   * paths. Without it words fall straight at the palm and read as rain.
   */
  swirl: 0.55,

  /** Velocity damping per second, as exp(-drag * dt). */
  drag: 0.62,
  /** Extra damping inside the pull radius, so words settle into orbit instead of slingshotting away. */
  dragNear: 1.05,
  /** Nothing may exceed this, world units per second. */
  maxSpeed: 3.4,

  /** Pull radius as a multiple of the horizon, and its clamps. */
  reachScale: 4.6,
  reachMin: 0.62,
  reachMax: 1.35,

  /** Event horizon as a multiple of hand size in world units, at fistness 0 and 1. */
  horizonBase: 0.55,
  horizonGain: 0.80,
  /** Hand size in world units is clamped into this range before the horizon is taken from it. */
  handWorldMin: 0.16,
  handWorldMax: 0.40,

  /** Speed at which a word is fully stretched along its velocity vector. */
  stretchSpeed: 2.1,
  /** Longest a sprite may be stretched, as a multiple of its resting length. */
  stretchMax: 2.6,

  /** Seconds a swallowed word spends collapsing into the well before it is recycled. */
  swallowSec: 0.28,
  /** Seconds a rejected word flashes magenta. */
  rejectSec: 0.55,
  /** Outward speed given to a rejected word, world units per second. */
  rejectSpeed: 1.9,
  /** A rejected word cannot be judged again for this long, so one bounce is one penalty. */
  rejectImmuneSec: 1.1,

  /** New words fade in over this, so nothing pops into existence. */
  fadeInSec: 0.5,
  /** Margin outside the screen at which a drifting word is wrapped back in. */
  wrapMargin: 0.22,
} as const;

/** Round structure. */
export const ROUND = {
  seconds: 30,
  /** Time removed from the clock by one wrong word. */
  penaltySec: 1.5,
  /** Countdown before the clock starts, so nobody loses two seconds to finding their hand. */
  readySeconds: 3,
} as const;

export const PERF = {
  /** Rolling window for the frame-time average, in frames. */
  window: 60,
  /** Rolling average frame time above this for degradeHoldMs auto-enables low power. */
  degradeMs: 20,
  degradeHoldMs: 2000,
  /** Frame budget line drawn in the HUD. */
  budgetMs: 16.6,
  /** Sparkline depth. */
  history: 120,
} as const;

/** Effect sizing. The low-power tier halves particles and drops bloom resolution. */
export const FX = {
  /**
   * 96x96 = 9,216 accretion particles. The texture is square and power-of-two
   * so the solver pass is a clean fullscreen triangle over it.
   */
  particleTex: 96,
  particleTexLow: 64,
  bloomDivisor: 4,
  bloomDivisorLow: 8,
  /** Seconds a swallow flash takes to decay. */
  popLife: 0.42,
  /** Screen shake decay, in seconds. */
  shakeLife: 0.42,
  /** Chromatic aberration pulse decay, in seconds. */
  aberrationLife: 0.5,
} as const;

export const RECORD = {
  width: 1080,
  height: 1920,
  widthLow: 720,
  heightLow: 1280,
  fps: 30,
  maxSeconds: 30,
  countdownSeconds: 3,
  bitrate: 8_000_000,
  mimeCandidates: [
    'video/mp4;codecs=avc1',
    'video/webm;codecs=vp9',
    'video/webm;codecs=vp8',
    'video/webm',
  ],
} as const;

export const COLORS = {
  base: '#0B0F1A',
  green: '#3FD68C',
  yellow: '#FFC531',
  magenta: '#FF3D7F',
  text: '#F2F4F0',
} as const;

/** The same palette as linear-ish RGB triples, for the shaders. */
export const RGB = {
  green: [0.25, 0.84, 0.55] as const,
  yellow: [1.0, 0.77, 0.19] as const,
  magenta: [1.0, 0.24, 0.5] as const,
  text: [0.95, 0.96, 0.94] as const,
} as const;

export const STORAGE_KEY = 'vocab-vacuum.v1';
