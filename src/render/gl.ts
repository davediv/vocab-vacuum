/**
 * Thin WebGL2 helpers. Everything in here runs at init. Nothing allocates once
 * the frame loop has started.
 */

export interface GLCaps {
  /** Renderable 32-bit float colour. The accretion solver wants it. */
  colorFloat: boolean;
  colorHalfFloat: boolean;
  floatLinear: boolean;
  renderer: string;
  maxTextureSize: number;
}

export function createContext(canvas: HTMLCanvasElement): {
  gl: WebGL2RenderingContext;
  caps: GLCaps;
} {
  const gl = canvas.getContext('webgl2', {
    alpha: false,
    depth: false,
    stencil: false,
    // Everything lands in an offscreen HDR target and comes back through one
    // composite pass, so the default framebuffer never needs MSAA.
    antialias: false,
    premultipliedAlpha: false,
    preserveDrawingBuffer: false,
    powerPreference: 'high-performance',
    desynchronized: true,
  });
  if (!gl) throw new Error('WebGL2 is not available in this browser.');

  const colorFloat = gl.getExtension('EXT_color_buffer_float') !== null;
  const colorHalfFloat = colorFloat || gl.getExtension('EXT_color_buffer_half_float') !== null;
  const floatLinear = gl.getExtension('OES_texture_float_linear') !== null;

  const dbg = gl.getExtension('WEBGL_debug_renderer_info');
  const renderer = dbg
    ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL))
    : String(gl.getParameter(gl.RENDERER));

  if (!colorHalfFloat) {
    throw new Error('This GPU cannot render to float textures, which the effects need.');
  }

  return {
    gl,
    caps: {
      colorFloat,
      colorHalfFloat,
      floatLinear,
      renderer,
      maxTextureSize: gl.getParameter(gl.MAX_TEXTURE_SIZE) as number,
    },
  };
}

function compile(gl: WebGL2RenderingContext, type: number, src: string, label: string): WebGLShader {
  const sh = gl.createShader(type);
  if (!sh) throw new Error(`could not create shader ${label}`);
  gl.shaderSource(sh, src);
  gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
    const log = gl.getShaderInfoLog(sh) ?? '';
    gl.deleteShader(sh);
    throw new Error(`${label} failed to compile:\n${log}\n${numberLines(src)}`);
  }
  return sh;
}

function numberLines(src: string): string {
  return src
    .split('\n')
    .map((l, i) => `${String(i + 1).padStart(4)} | ${l}`)
    .join('\n');
}

/**
 * A linked program with its uniform locations resolved lazily and then cached.
 * Every program in the app is built during init; the frame loop never compiles.
 */
export class Program {
  readonly handle: WebGLProgram;
  private readonly locs = new Map<string, WebGLUniformLocation | null>();

  constructor(
    private readonly gl: WebGL2RenderingContext,
    vertexSrc: string,
    fragmentSrc: string,
    readonly label: string,
  ) {
    const vs = compile(gl, gl.VERTEX_SHADER, vertexSrc, `${label}.vert`);
    const fs = compile(gl, gl.FRAGMENT_SHADER, fragmentSrc, `${label}.frag`);
    const p = gl.createProgram();
    if (!p) throw new Error(`could not create program ${label}`);
    gl.attachShader(p, vs);
    gl.attachShader(p, fs);
    gl.linkProgram(p);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
      const log = gl.getProgramInfoLog(p) ?? '';
      gl.deleteProgram(p);
      throw new Error(`${label} failed to link:\n${log}`);
    }
    this.handle = p;
  }

  use(): this {
    this.gl.useProgram(this.handle);
    return this;
  }

  loc(name: string): WebGLUniformLocation | null {
    let l = this.locs.get(name);
    if (l === undefined) {
      l = this.gl.getUniformLocation(this.handle, name);
      this.locs.set(name, l);
    }
    return l;
  }

  int(name: string, v: number): this {
    this.gl.uniform1i(this.loc(name), v);
    return this;
  }

  float(name: string, v: number): this {
    this.gl.uniform1f(this.loc(name), v);
    return this;
  }

  vec2(name: string, x: number, y: number): this {
    this.gl.uniform2f(this.loc(name), x, y);
    return this;
  }

  vec3(name: string, x: number, y: number, z: number): this {
    this.gl.uniform3f(this.loc(name), x, y, z);
    return this;
  }

  mat3(name: string, v: Float32Array): this {
    this.gl.uniformMatrix3fv(this.loc(name), false, v);
    return this;
  }

  /** Binds `tex` to `unit` and points the named sampler at it. */
  tex(name: string, unit: number, tex: WebGLTexture | null): this {
    const gl = this.gl;
    gl.activeTexture(gl.TEXTURE0 + unit);
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform1i(this.loc(name), unit);
    return this;
  }
}

export interface TextureOptions {
  filter?: number;
  internalFormat?: number;
  format?: number;
  type?: number;
  data?: ArrayBufferView | null;
}

export function createTexture(
  gl: WebGL2RenderingContext,
  width: number,
  height: number,
  opts: TextureOptions = {},
): WebGLTexture {
  const tex = gl.createTexture();
  if (!tex) throw new Error('could not create texture');
  const filter = opts.filter ?? gl.NEAREST;
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.texImage2D(
    gl.TEXTURE_2D,
    0,
    opts.internalFormat ?? gl.RGBA32F,
    width,
    height,
    0,
    opts.format ?? gl.RGBA,
    opts.type ?? gl.FLOAT,
    opts.data ?? null,
  );
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.bindTexture(gl.TEXTURE_2D, null);
  return tex;
}

export function createFramebuffer(
  gl: WebGL2RenderingContext,
  attachments: readonly WebGLTexture[],
): WebGLFramebuffer {
  const fb = gl.createFramebuffer();
  if (!fb) throw new Error('could not create framebuffer');
  gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
  for (let i = 0; i < attachments.length; i++) {
    gl.framebufferTexture2D(
      gl.FRAMEBUFFER,
      gl.COLOR_ATTACHMENT0 + i,
      gl.TEXTURE_2D,
      attachments[i]!,
      0,
    );
  }
  const status = gl.checkFramebufferStatus(gl.FRAMEBUFFER);
  if (status !== gl.FRAMEBUFFER_COMPLETE) {
    throw new Error(`framebuffer incomplete: 0x${status.toString(16)}`);
  }
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  return fb;
}

/**
 * One oversized triangle covering the viewport. Cheaper than a quad and it has
 * no diagonal seam where two halves would meet.
 */
export class FullscreenTriangle {
  private readonly vao: WebGLVertexArrayObject;

  constructor(private readonly gl: WebGL2RenderingContext) {
    const vao = gl.createVertexArray();
    const vbo = gl.createBuffer();
    if (!vao || !vbo) throw new Error('could not create fullscreen triangle');
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    this.vao = vao;
  }

  draw(): void {
    this.gl.bindVertexArray(this.vao);
    this.gl.drawArrays(this.gl.TRIANGLES, 0, 3);
  }
}

export const FULLSCREEN_VS = `#version 300 es
layout(location = 0) in vec2 aPos;
out vec2 vUv;
void main() {
  vUv = aPos * 0.5 + 0.5;
  gl_Position = vec4(aPos, 0.0, 1.0);
}
`;
