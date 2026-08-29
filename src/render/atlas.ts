/**
 * The condensed display face.
 *
 * Deliberately a system stack rather than a webfont: this app runs on camp wifi
 * and a 40 KB font request that times out means no words on screen at all — in
 * an app whose entire content is words. On Android `sans-serif-condensed`
 * resolves to Roboto Condensed, which is exactly the shape we want; iOS lands
 * on Avenir Next Condensed; desktop takes whatever narrow grotesque it has.
 */
export const DISPLAY_FONT =
  "'Archivo Narrow', 'Roboto Condensed', 'Avenir Next Condensed', 'Helvetica Neue Condensed', 'Arial Narrow', sans-serif-condensed, Impact, system-ui, sans-serif";

/** 8x8 cells of 128 px in a 1024 px square. 64 slots, and no texture over 1024. */
const GRID = 8;
const CELL = 128;
const TEX = GRID * CELL;

/** Rasterisation size. The 40 px of slack inside the cell is mip padding. */
const FONT_PX = 88;
/** Baseline position inside the cell, in pixels from the cell top. */
const BASELINE = 96;

/**
 * Uppercase only. It is what the display face is for, it is what a word looks
 * like when it has to be read at 24 px across a room, and it halves the number
 * of glyph slots.
 */
const CHARSET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-'.,!?&/()";

/** Tracking, in em. Negative: the spec asks for the display face set tight. */
const TRACKING_EM = -0.02;
/** Advance of a space, in em, since no glyph is drawn for it. */
const SPACE_EM = 0.26;

/** Cell size in em. The glyph quad is a square of this side. */
export const CELL_EM = CELL / FONT_PX;

/**
 * Every glyph in the app, baked into one 1024x1024 texture at startup.
 *
 * This runs once, behind the loading screen — not on category change, and
 * certainly not per frame. Afterwards a word costs nothing to display: laying
 * one out is a walk over its characters writing four floats each into a buffer
 * that is already on the GPU.
 *
 * The alternative — one DOM element or one mesh per word — is 48 draw calls or
 * 48 layout-triggering style writes every frame. This is one draw call for the
 * entire field.
 */
export class GlyphAtlas {
  readonly texture: WebGLTexture;
  /** Advance width per charset index, in em. */
  private readonly advance = new Float32Array(CHARSET.length);
  private readonly index = new Map<string, number>();

  constructor(gl: WebGL2RenderingContext) {
    const canvas = document.createElement('canvas');
    canvas.width = TEX;
    canvas.height = TEX;
    const ctx = canvas.getContext('2d', { willReadFrequently: false });
    if (!ctx) throw new Error('could not rasterise the glyph atlas');

    ctx.clearRect(0, 0, TEX, TEX);
    ctx.font = `800 ${FONT_PX}px ${DISPLAY_FONT}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = '#fff';

    for (let i = 0; i < CHARSET.length; i++) {
      const ch = CHARSET[i]!;
      this.index.set(ch, i);
      this.advance[i] = ctx.measureText(ch).width / FONT_PX;

      const col = i % GRID;
      const row = (i / GRID) | 0;
      // Every glyph shares one baseline inside its cell. Centring each glyph on
      // its own ink box instead would make a word bounce letter by letter,
      // which is unreadable and looks like a bug in the physics.
      ctx.fillText(ch, col * CELL + CELL / 2, row * CELL + BASELINE);
    }

    const tex = gl.createTexture();
    if (!tex) throw new Error('could not create the glyph atlas texture');
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, canvas);
    // Mipmapped because a word at the far end of the parallax range is
    // minified, and an unmipmapped minified glyph shimmers as it drifts.
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.bindTexture(gl.TEXTURE_2D, null);
    this.texture = tex;
  }

  /** Uv size of one cell. Uploaded as a uniform; every cell is the same size. */
  get cellUv(): number {
    return 1 / GRID;
  }

  /** Width of a word in em, including tracking. Used to centre it. */
  measure(word: string): number {
    let w = 0;
    for (let i = 0; i < word.length; i++) {
      const ch = word.charCodeAt(i);
      const idx = this.slotFor(ch);
      w += (idx < 0 ? SPACE_EM : this.advance[idx]!) + TRACKING_EM;
    }
    return Math.max(0, w - TRACKING_EM);
  }

  /**
   * Writes one word's glyph instances into the shared buffer.
   *
   * Four floats per glyph: the word slot it belongs to, its own offset from the
   * word's centre in em, and the top-left uv of its atlas cell. Everything else
   * — where the word is, how big, how fast, how faded — lives in the word state
   * texture and is looked up in the vertex shader, so this buffer only has to
   * be rewritten when the *word* changes, a few times a second at most.
   *
   * @returns how many glyph instances were written.
   */
  layout(out: Float32Array, start: number, limit: number, slot: number, word: string): number {
    const text = word.toUpperCase();
    const total = this.measure(text);
    let pen = -total / 2;
    let n = 0;

    for (let i = 0; i < text.length && n < limit; i++) {
      const code = text.charCodeAt(i);
      const idx = this.slotFor(code);
      if (idx < 0) {
        pen += SPACE_EM + TRACKING_EM;
        continue;
      }
      const adv = this.advance[idx]!;
      const o = (start + n) * 4;
      out[o] = slot;
      out[o + 1] = pen + adv / 2;
      out[o + 2] = (idx % GRID) / GRID;
      out[o + 3] = ((idx / GRID) | 0) / GRID;
      pen += adv + TRACKING_EM;
      n++;
    }
    return n;
  }

  /** Charset index for a character code, or -1 for a space or anything unknown. */
  private slotFor(code: number): number {
    // Fast path for A-Z, which is almost every character in the deck.
    if (code >= 65 && code <= 90) return code - 65;
    if (code >= 48 && code <= 57) return 26 + (code - 48);
    const idx = this.index.get(String.fromCharCode(code));
    return idx === undefined ? -1 : idx;
  }
}
