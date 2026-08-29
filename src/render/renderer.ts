import { FIELD, FX, RGB } from '../config';
import { CELL_EM, GlyphAtlas } from './atlas';
import {
  createContext,
  createFramebuffer,
  createTexture,
  FullscreenTriangle,
  FULLSCREEN_VS,
  Program,
  type GLCaps,
} from './gl';
import { DRAW_FS, DRAW_VS, SIM_FS } from './shaders/particles';
import { BLOOM_BLUR_FS, BLOOM_DOWN_FS, COMPOSITE_FS } from './shaders/post';
import { LENS_FS, LENS_VS, POP_FS, POP_VS, WORD_FS, WORD_VS } from './shaders/scene';
import { VideoTexture } from './videoTexture';
import { View } from './view';

/** Everything the app tells the renderer about the well, mutated in place. */
export interface WellFx {
  /** A hand is tracked. Drives the lens and the disc fading in and out. */
  active: boolean;
  /** Palm centre, world space. */
  x: number;
  y: number;
  /** 0..1, eased. Zero means no lens and no disc at all. */
  alpha: number;
  /** The analog fist, 0..1. */
  fistness: number;
  /** 0..1 collapse, which leads fistness slightly and lingers after it. */
  collapse: number;
  horizonR: number;
  reachR: number;
  lensR: number;
}

const CAM_Z = 2.2;
const OVERSCAN = 1.06;
/** Concurrent pops of light. Eight is more than a good round ever needs at once. */
const MAX_POPS = 8;

export const Pop = { Swallow: 1, Reject: -1 } as const;

/**
 * The whole scene, in nine draw calls.
 *
 *   1  accretion solver     (fragment pass over a 96x96 state pair)
 *   2  camera frame + lens  (the only per-pixel pass; the dominant GPU cost)
 *   3  word glyphs          (one instanced draw for the entire field)
 *   4  accretion disc       (one instanced draw for 9,216 particles)
 *   5  pops of light        (one instanced draw for up to eight)
 *   6  bloom downsample     (quarter res)
 *   7  bloom blur X
 *   8  bloom blur Y
 *   9  composite to the screen
 *
 * Nothing in frame() allocates. Every buffer, texture and typed array below is
 * built during init.
 */
export class Renderer {
  readonly gl: WebGL2RenderingContext;
  readonly caps: GLCaps;
  readonly view = new View();
  readonly video: VideoTexture;
  readonly atlas: GlyphAtlas;

  readonly well: WellFx = {
    active: false,
    x: 0,
    y: 0,
    alpha: 0,
    fistness: 0,
    collapse: 0,
    horizonR: 0.16,
    reachR: 0.8,
    lensR: 0.2,
  };

  /** Global effect intensity, from the settings drawer. */
  intensity = 1;
  /**
   * Display mirroring. The landmark pipeline is *always* mirrored — that
   * invariant is what the unit tests protect — so turning this off flips the
   * whole composition instead: the video's u axis and the palm-to-world mapping
   * change sign together and stay in agreement.
   */
  mirror = true;

  drawCalls = 0;
  particlesDrawn = 0;
  glyphsDrawn = 0;
  lowPower = false;

  /**
   * The word state the field packs into every frame, and the glyph instances it
   * lays out when a word changes. Both are owned here so the buffers they
   * upload into never move.
   */
  readonly wordState: Float32Array;
  readonly glyphs = new Float32Array(FIELD.maxWords * FIELD.maxGlyphs * 4);
  glyphCount = 0;

  private readonly canvas: HTMLCanvasElement;
  private readonly tri: FullscreenTriangle;

  // Programs.
  private readonly pSim: Program;
  private readonly pParticles: Program;
  private readonly pLens: Program;
  private readonly pWords: Program;
  private readonly pPops: Program;
  private readonly pBloomDown: Program;
  private readonly pBloomBlur: Program;
  private readonly pComposite: Program;

  // Geometry.
  private readonly quadVao: WebGLVertexArrayObject;
  private readonly particleVao: WebGLVertexArrayObject;
  private readonly glyphVao: WebGLVertexArrayObject;
  private readonly glyphVbo: WebGLBuffer;

  // Accretion state, ping-ponged.
  private readonly texSize: number;
  private readonly maxParticles: number;
  private readonly posTex: WebGLTexture[] = [];
  private readonly velTex: WebGLTexture[] = [];
  private readonly simFbo: WebGLFramebuffer[] = [];
  private readonly spawnTex: WebGLTexture;
  private pingPong = 0;
  private spawnId = 1;

  // Word state texture: 64 wide, 2 tall, RGBA32F.
  private readonly stateTex: WebGLTexture;
  private readonly stateW = FIELD.maxWords;
  private readonly stateH = 2;

  // Render targets.
  private sceneTex: WebGLTexture | null = null;
  private sceneFbo: WebGLFramebuffer | null = null;
  private bloomTex: WebGLTexture[] = [];
  private bloomFbo: WebGLFramebuffer[] = [];
  private bufferW = 1;
  private bufferH = 1;
  private bloomW = 1;
  private bloomH = 1;

  /** Preallocated: gl.drawBuffers takes an array, and frame() must not allocate. */
  private readonly simTargets: number[] = [];
  private readonly screenTarget: number[] = [];

  /** Up to eight pops, as xy = world, z = age 0..1, w = kind. Uploaded whole. */
  private readonly pops = new Float32Array(MAX_POPS * 4);
  private popCursor = 0;
  private popsLive = 0;

  private aspect = 16 / 9;
  private coverX = 1;
  private coverY = 1;
  private time = 0;

  constructor(canvas: HTMLCanvasElement) {
    this.canvas = canvas;
    const { gl, caps } = createContext(canvas);
    this.gl = gl;
    this.caps = caps;

    this.texSize = FX.particleTex;
    this.maxParticles = this.texSize * this.texSize;
    this.wordState = new Float32Array(this.stateW * this.stateH * 4);

    this.tri = new FullscreenTriangle(gl);
    this.video = new VideoTexture(gl);
    this.atlas = new GlyphAtlas(gl);

    this.pSim = new Program(gl, FULLSCREEN_VS, SIM_FS, 'accretion-sim');
    this.pParticles = new Program(gl, DRAW_VS, DRAW_FS, 'accretion-draw');
    this.pLens = new Program(gl, LENS_VS, LENS_FS, 'lens');
    this.pWords = new Program(gl, WORD_VS, WORD_FS, 'words');
    this.pPops = new Program(gl, POP_VS, POP_FS, 'pops');
    this.pBloomDown = new Program(gl, FULLSCREEN_VS, BLOOM_DOWN_FS, 'bloom-down');
    this.pBloomBlur = new Program(gl, FULLSCREEN_VS, BLOOM_BLUR_FS, 'bloom-blur');
    this.pComposite = new Program(gl, FULLSCREEN_VS, COMPOSITE_FS, 'composite');

    const cornerVbo = this.buildCornerBuffer();
    this.quadVao = this.buildQuadVao(cornerVbo);
    this.particleVao = this.buildParticleVao(cornerVbo);
    const glyph = this.buildGlyphVao(cornerVbo);
    this.glyphVao = glyph.vao;
    this.glyphVbo = glyph.vbo;
    this.spawnTex = this.buildSpawnTexture();
    this.stateTex = createTexture(gl, this.stateW, this.stateH, {
      internalFormat: gl.RGBA32F,
      type: gl.FLOAT,
      filter: gl.NEAREST,
    });
    this.buildParticleState();

    this.simTargets.push(gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1);
    this.screenTarget.push(gl.BACK);

    // Every glyph instance starts unused; the field marks the live ones.
    for (let i = 0; i < FIELD.maxWords * FIELD.maxGlyphs; i++) this.glyphs[i * 4] = -1;

    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.CULL_FACE);
    gl.clearColor(0.043, 0.059, 0.102, 1);
  }

  // ---------------------------------------------------------------- setup ---

  private buildCornerBuffer(): WebGLBuffer {
    const gl = this.gl;
    const vbo = gl.createBuffer();
    if (!vbo) throw new Error('could not create corner buffer');
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    return vbo;
  }

  private buildQuadVao(cornerVbo: WebGLBuffer): WebGLVertexArrayObject {
    const gl = this.gl;
    const vao = gl.createVertexArray();
    if (!vao) throw new Error('could not create quad vao');
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, cornerVbo);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    return vao;
  }

  /** Per-particle static attribute: each particle's own texel in the state textures. */
  private buildParticleVao(cornerVbo: WebGLBuffer): WebGLVertexArrayObject {
    const gl = this.gl;
    const uv = new Float32Array(this.maxParticles * 2);
    const inv = 1 / this.texSize;
    for (let i = 0; i < this.maxParticles; i++) {
      uv[i * 2] = ((i % this.texSize) + 0.5) * inv;
      uv[i * 2 + 1] = (Math.floor(i / this.texSize) + 0.5) * inv;
    }

    const vao = gl.createVertexArray();
    const uvVbo = gl.createBuffer();
    if (!vao || !uvVbo) throw new Error('could not create particle vao');
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, cornerVbo);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, uvVbo);
    gl.bufferData(gl.ARRAY_BUFFER, uv, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 0, 0);
    gl.vertexAttribDivisor(1, 1);
    gl.bindVertexArray(null);
    return vao;
  }

  /** The glyph instance buffer. DYNAMIC_DRAW: rewritten when a word is recycled. */
  private buildGlyphVao(cornerVbo: WebGLBuffer): {
    vao: WebGLVertexArrayObject;
    vbo: WebGLBuffer;
  } {
    const gl = this.gl;
    const vao = gl.createVertexArray();
    const vbo = gl.createBuffer();
    if (!vao || !vbo) throw new Error('could not create glyph vao');
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, cornerVbo);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, this.glyphs.byteLength, gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 0, 0);
    gl.vertexAttribDivisor(1, 1);
    gl.bindVertexArray(null);
    return { vao, vbo };
  }

  /**
   * Spawn directions and seeds, precomputed into a static float texture at init.
   *
   * This is what makes re-seeding the disc free: the solver reads a particle's
   * spawn angle, radius and seed from here, so restarting it only has to change
   * a uniform. Nothing is generated, allocated or uploaded at run time.
   */
  private buildSpawnTexture(): WebGLTexture {
    const gl = this.gl;
    const data = new Float32Array(this.maxParticles * 4);
    let rng = 0x12345678;
    const rand = (): number => {
      rng ^= rng << 13;
      rng ^= rng >>> 17;
      rng ^= rng << 5;
      rng >>>= 0;
      return (rng & 0xffffff) / 0x1000000;
    };

    for (let i = 0; i < this.maxParticles; i++) {
      const a = rand() * Math.PI * 2;
      data[i * 4] = Math.cos(a);
      data[i * 4 + 1] = Math.sin(a);
      // Radius fraction, biased outward so the disc feeds from the rim.
      data[i * 4 + 2] = Math.sqrt(rand());
      data[i * 4 + 3] = rand();
    }

    return createTexture(gl, this.texSize, this.texSize, {
      internalFormat: gl.RGBA32F,
      format: gl.RGBA,
      type: gl.FLOAT,
      data,
    });
  }

  private buildParticleState(): void {
    const gl = this.gl;
    // RGBA32F where it exists. Half-float positions quantise to about 0.001 of
    // a world unit, which is visible as stepping on a slow outer orbit.
    const internalFormat = this.caps.colorFloat ? gl.RGBA32F : gl.RGBA16F;
    const type = this.caps.colorFloat ? gl.FLOAT : gl.HALF_FLOAT;

    for (let i = 0; i < 2; i++) {
      const pos = createTexture(gl, this.texSize, this.texSize, { internalFormat, type });
      const vel = createTexture(gl, this.texSize, this.texSize, { internalFormat, type });
      this.posTex.push(pos);
      this.velTex.push(vel);
      this.simFbo.push(createFramebuffer(gl, [pos, vel]));
    }
  }

  /** Rebuilds the scene and bloom targets. Called on resize only. */
  resize(width: number, height: number): void {
    const gl = this.gl;
    const w = Math.max(1, Math.floor(width));
    const h = Math.max(1, Math.floor(height));
    if (w === this.bufferW && h === this.bufferH) return;

    this.canvas.width = w;
    this.canvas.height = h;
    this.bufferW = w;
    this.bufferH = h;
    this.aspect = w / h;

    const div = this.lowPower ? FX.bloomDivisorLow : FX.bloomDivisor;
    this.bloomW = Math.max(1, Math.floor(w / div));
    this.bloomH = Math.max(1, Math.floor(h / div));

    if (this.sceneTex) gl.deleteTexture(this.sceneTex);
    if (this.sceneFbo) gl.deleteFramebuffer(this.sceneFbo);
    for (const t of this.bloomTex) gl.deleteTexture(t);
    for (const f of this.bloomFbo) gl.deleteFramebuffer(f);
    this.bloomTex = [];
    this.bloomFbo = [];

    // Half float for the scene: a swallow flash runs well over 1.0 and 8-bit
    // would clip it flat before bloom ever saw it.
    this.sceneTex = createTexture(gl, w, h, {
      internalFormat: gl.RGBA16F,
      type: gl.HALF_FLOAT,
      filter: gl.LINEAR,
    });
    this.sceneFbo = createFramebuffer(gl, [this.sceneTex]);

    for (let i = 0; i < 2; i++) {
      const tex = createTexture(gl, this.bloomW, this.bloomH, {
        internalFormat: gl.RGBA16F,
        type: gl.HALF_FLOAT,
        filter: gl.LINEAR,
      });
      this.bloomTex.push(tex);
      this.bloomFbo.push(createFramebuffer(gl, [tex]));
    }
  }

  /**
   * Flags the new tier and invalidates the targets. The caller follows with a
   * resize(), because the pixel budget changes at the same time and rebuilding
   * twice for one event is wasteful.
   */
  setLowPower(low: boolean): void {
    if (low === this.lowPower) return;
    this.lowPower = low;
    this.bufferW = 0;
  }

  /**
   * Compiles and *runs* every shader before the first visible frame.
   *
   * Linking is not enough — plenty of drivers defer the real compile until a
   * draw actually uses the program, and paying for that mid-session is a
   * several-hundred-millisecond stall that would land exactly on the first
   * collapse. So the whole chain is pushed through once while the loading
   * screen is still up, with values chosen to clear every early-out the real
   * frame has.
   */
  warmup(): void {
    const saveAlpha = this.well.alpha;
    const saveActive = this.well.active;
    const saveCount = this.glyphCount;

    this.well.active = true;
    this.well.alpha = 0.02;
    this.well.collapse = 0.02;
    // One live word and one live pop, so neither draw is skipped.
    this.wordState[0] = 0;
    this.wordState[1] = 0;
    this.wordState[2] = 0.1;
    this.wordState[3] = 0.1;
    const row1 = this.stateW * 4;
    this.wordState[row1] = 0.02;
    this.wordState[row1 + 1] = 0.09;
    this.wordState[row1 + 2] = 0;
    this.wordState[row1 + 3] = 0.5;
    this.glyphs[0] = 0;
    this.glyphs[1] = 0;
    this.glyphs[2] = 0;
    this.glyphs[3] = 0;
    this.glyphCount = 1;
    this.uploadGlyphs();
    this.pop(0, 0, Pop.Swallow);

    this.frame(1 / 60, 0);
    this.frame(1 / 60, 1 / 60);

    this.pops.fill(0);
    this.popsLive = 0;
    this.wordState.fill(0);
    this.glyphs[0] = -1;
    this.glyphCount = saveCount;
    this.uploadGlyphs();
    this.well.alpha = saveAlpha;
    this.well.active = saveActive;
    this.well.collapse = 0;
    this.gl.finish();
  }

  // ----------------------------------------------------------- coordinates ---

  setVideoAspect(videoAspect: number): void {
    // Cover fit: crop the long axis rather than letterbox.
    if (videoAspect > this.aspect) {
      this.coverX = this.aspect / videoAspect;
      this.coverY = 1;
    } else {
      this.coverX = 1;
      this.coverY = videoAspect / this.aspect;
    }
  }

  /**
   * Video-normalized (already mirrored) x to world x. The exact inverse of the
   * uv mapping in LENS_VS — if one changes the other has to.
   */
  worldXFromVideo(u: number): number {
    const sign = this.mirror ? 1 : -1;
    return sign * ((2 * (u - 0.5)) / this.coverX) * this.aspect * OVERSCAN;
  }

  worldYFromVideo(v: number): number {
    return ((2 * (0.5 - v)) / this.coverY) * OVERSCAN;
  }

  /** World units per unit of normalized video y — used to size the horizon. */
  get worldPerVideoY(): number {
    return (2 / this.coverY) * OVERSCAN;
  }

  get screenAspect(): number {
    return this.aspect;
  }

  /**
   * Word sizes are set in world units, so they are already consistent as a
   * fraction of screen height at any aspect. A phone held upright is simply
   * narrow, though, and forty-eight words at desktop size is a wall — so
   * portrait gets a modest trim. Never below 0.8: legibility is the product.
   */
  get wordScale(): number {
    return Math.max(0.8, Math.min(1, 0.66 + 0.34 * (this.aspect / 0.75)));
  }

  // ---------------------------------------------------------------- events ---

  /** Re-seeds the whole disc. Increments a float; uploads nothing. */
  respawnDisc(): void {
    this.spawnId = (this.spawnId % 500) + 1;
  }

  /** Fires a pop of light. Oldest slot is reused once all eight are busy. */
  pop(x: number, y: number, kind: number): void {
    const o = this.popCursor * 4;
    this.pops[o] = x;
    this.pops[o + 1] = y;
    this.pops[o + 2] = 0;
    this.pops[o + 3] = kind;
    this.popCursor = (this.popCursor + 1) % MAX_POPS;
    this.popsLive = Math.min(MAX_POPS, this.popsLive + 1);
  }

  /** Uploads the glyph instance buffer. Called only when a word changed. */
  uploadGlyphs(): void {
    const gl = this.gl;
    gl.bindBuffer(gl.ARRAY_BUFFER, this.glyphVbo);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.glyphs);
    gl.bindBuffer(gl.ARRAY_BUFFER, null);
  }

  // ----------------------------------------------------------------- frame ---

  frame(dtSec: number, nowSec: number): void {
    const gl = this.gl;
    this.time = nowSec;
    this.drawCalls = 0;
    this.view.update(dtSec);
    this.agePops(dtSec);
    this.uploadState();
    this.simulate(dtSec);

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.sceneFbo);
    gl.viewport(0, 0, this.bufferW, this.bufferH);
    gl.clear(gl.COLOR_BUFFER_BIT);

    this.drawLens();

    gl.enable(gl.BLEND);
    // Premultiplied "over". Words must stay legible against a bright camera
    // frame, which additive blending cannot do.
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    this.drawWords();

    // Everything that glows is additive.
    gl.blendFunc(gl.ONE, gl.ONE);
    this.drawParticles();
    this.drawPops();
    gl.disable(gl.BLEND);

    this.bloom();
    this.composite();
  }

  private agePops(dtSec: number): void {
    if (this.popsLive === 0) return;
    const step = dtSec / FX.popLife;
    let live = 0;
    for (let i = 0; i < MAX_POPS; i++) {
      const o = i * 4;
      if (this.pops[o + 3] === 0) continue;
      const age = this.pops[o + 2]! + step;
      if (age >= 1) {
        this.pops[o + 3] = 0;
        continue;
      }
      this.pops[o + 2] = age;
      live++;
    }
    this.popsLive = live;
  }

  private uploadState(): void {
    const gl = this.gl;
    gl.bindTexture(gl.TEXTURE_2D, this.stateTex);
    gl.texSubImage2D(
      gl.TEXTURE_2D,
      0,
      0,
      0,
      this.stateW,
      this.stateH,
      gl.RGBA,
      gl.FLOAT,
      this.wordState,
    );
    gl.bindTexture(gl.TEXTURE_2D, null);
  }

  private simulate(dtSec: number): void {
    const gl = this.gl;
    const src = this.pingPong;
    const dst = src ^ 1;

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.simFbo[dst]!);
    gl.drawBuffers(this.simTargets);
    gl.viewport(0, 0, this.texSize, this.texSize);
    gl.disable(gl.BLEND);

    this.pSim
      .use()
      .tex('uPos', 0, this.posTex[src]!)
      .tex('uVel', 1, this.velTex[src]!)
      .tex('uSpawn', 2, this.spawnTex)
      .float('uDt', Math.min(1 / 30, dtSec))
      .float('uTime', this.time)
      .float('uHorizonR', this.well.horizonR)
      .float('uReachR', this.well.reachR)
      .float('uFistness', this.well.fistness)
      .float('uActive', this.well.active ? 1 : 0)
      .float('uSpawnId', this.spawnId);
    this.tri.draw();
    this.drawCalls++;

    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.drawBuffers(this.screenTarget);
    this.pingPong = dst;
  }

  private drawLens(): void {
    const gl = this.gl;
    gl.disable(gl.BLEND);
    this.pLens
      .use()
      .tex('uVideo', 0, this.video.texture)
      .mat3('uView', this.view.matrix)
      .float('uAspect', this.aspect)
      .float('uCamZ', CAM_Z)
      .vec2('uCoverScale', this.coverX, this.coverY)
      .float('uOverscan', OVERSCAN)
      .float('uMirror', this.mirror ? 1 : -1)
      // Pulled down a touch so the words sit *on* the person rather than
      // competing with a bright room. The face stays clearly readable, which is
      // the thing that decides whether a clip gets posted.
      .float('uDim', 0.88)
      .vec2('uWell', this.well.x, this.well.y)
      .float('uWellAlpha', this.well.alpha)
      .float('uLensR', this.well.lensR)
      .float('uHorizonR', this.well.horizonR)
      .float('uReachR', this.well.reachR)
      .float('uCollapse', this.well.collapse)
      .float('uIntensity', this.intensity)
      .vec3('uRingColor', RGB.yellow[0], RGB.yellow[1], RGB.yellow[2]);
    gl.bindVertexArray(this.quadVao);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    this.drawCalls++;
  }

  private drawWords(): void {
    const gl = this.gl;
    if (this.glyphCount <= 0) {
      this.glyphsDrawn = 0;
      return;
    }
    this.glyphsDrawn = this.glyphCount;
    this.pWords
      .use()
      .tex('uState', 0, this.stateTex)
      .tex('uAtlas', 1, this.atlas.texture)
      .mat3('uView', this.view.matrix)
      .float('uAspect', this.aspect)
      .float('uCamZ', CAM_Z)
      .float('uCellUv', this.atlas.cellUv)
      .float('uCellEm', CELL_EM)
      .float('uWordScale', this.wordScale)
      .float('uStretchSpeed', FIELD.stretchSpeed)
      .float('uStretchMax', FIELD.stretchMax)
      .vec3('uInk', RGB.text[0], RGB.text[1], RGB.text[2])
      .vec3('uReject', RGB.magenta[0], RGB.magenta[1], RGB.magenta[2])
      .vec3('uSwallow', RGB.yellow[0], RGB.yellow[1], RGB.yellow[2])
      .float('uIntensity', this.intensity);
    gl.bindVertexArray(this.glyphVao);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.glyphCount);
    this.drawCalls++;
  }

  private drawParticles(): void {
    const gl = this.gl;
    if (this.well.alpha < 0.004) {
      this.particlesDrawn = 0;
      return;
    }
    const count = this.lowPower ? this.maxParticles >> 1 : this.maxParticles;
    this.particlesDrawn = count;

    this.pParticles
      .use()
      .tex('uPos', 0, this.posTex[this.pingPong]!)
      .tex('uVel', 1, this.velTex[this.pingPong]!)
      .tex('uSpawn', 2, this.spawnTex)
      .mat3('uView', this.view.matrix)
      .float('uAspect', this.aspect)
      .float('uCamZ', CAM_Z)
      .vec2('uWell', this.well.x, this.well.y)
      .float('uSize', 0.0055)
      .float('uAlpha', this.well.alpha)
      .float('uHorizonR', this.well.horizonR)
      .vec3('uCool', RGB.green[0], RGB.green[1], RGB.green[2])
      .vec3('uHot', RGB.yellow[0], RGB.yellow[1], RGB.yellow[2])
      .float('uIntensity', this.intensity);
    gl.bindVertexArray(this.particleVao);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count);
    this.drawCalls++;
  }

  private drawPops(): void {
    const gl = this.gl;
    if (this.popsLive === 0) return;
    this.pPops
      .use()
      .mat3('uView', this.view.matrix)
      .float('uAspect', this.aspect)
      .float('uCamZ', CAM_Z)
      .float('uPopSize', 0.19)
      .vec3('uSwallow', RGB.yellow[0], RGB.yellow[1], RGB.yellow[2])
      .vec3('uReject', RGB.magenta[0], RGB.magenta[1], RGB.magenta[2])
      .float('uIntensity', this.intensity);
    gl.uniform4fv(this.pPops.loc('uPops'), this.pops);
    gl.bindVertexArray(this.quadVao);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, MAX_POPS);
    this.drawCalls++;
  }

  private bloom(): void {
    const gl = this.gl;
    gl.disable(gl.BLEND);
    gl.viewport(0, 0, this.bloomW, this.bloomH);

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFbo[0]!);
    this.pBloomDown
      .use()
      .tex('uScene', 0, this.sceneTex)
      .vec2('uTexel', 1 / this.bufferW, 1 / this.bufferH)
      // Above the resting brightness of a word, so the field glows only gently
      // and a swallow or a rejection is what actually blows out.
      .float('uThreshold', 0.78)
      .float('uKnee', 0.32);
    this.tri.draw();
    this.drawCalls++;

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFbo[1]!);
    this.pBloomBlur
      .use()
      .tex('uSrc', 0, this.bloomTex[0]!)
      .vec2('uDir', 1 / this.bloomW, 0);
    this.tri.draw();
    this.drawCalls++;

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFbo[0]!);
    this.pBloomBlur
      .use()
      .tex('uSrc', 0, this.bloomTex[1]!)
      .vec2('uDir', 0, 1 / this.bloomH);
    this.tri.draw();
    this.drawCalls++;
  }

  private composite(): void {
    const gl = this.gl;
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, this.bufferW, this.bufferH);
    this.pComposite
      .use()
      .tex('uScene', 0, this.sceneTex)
      .tex('uBloom', 1, this.bloomTex[0]!)
      .float('uBloomAmount', (this.lowPower ? 0.85 : 1.1) * this.intensity)
      .float('uAberration', this.view.aberration * 0.02)
      .float('uTime', this.time)
      .float('uVignette', 0.5)
      .float('uFlash', this.view.flash * 0.3)
      .vec3('uFlashColor', this.flashR, this.flashG, this.flashB);
    this.tri.draw();
    this.drawCalls++;
  }

  /** Colour of the full-screen flash, set by the app alongside view.pulse(). */
  flashR: number = RGB.yellow[0];
  flashG: number = RGB.yellow[1];
  flashB: number = RGB.yellow[2];

  setFlashColor(c: readonly [number, number, number]): void {
    this.flashR = c[0];
    this.flashG = c[1];
    this.flashB = c[2];
  }
}
