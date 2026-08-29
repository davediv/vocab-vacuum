/**
 * The camera frame as a GL texture, uploaded straight from the <video> element.
 *
 * No 2D canvas ever sits in between. drawImage into a canvas and then reading
 * it back is a full extra copy through system memory every single frame, and
 * getImageData on top of that is a GPU stall. Neither happens here — which
 * matters more in this app than in most, because the lens distortion samples
 * this texture per pixel across the whole screen.
 */
export class VideoTexture {
  readonly texture: WebGLTexture;
  width = 0;
  height = 0;

  constructor(private readonly gl: WebGL2RenderingContext) {
    const tex = gl.createTexture();
    if (!tex) throw new Error('could not create video texture');
    gl.bindTexture(gl.TEXTURE_2D, tex);
    // Non-power-of-two is fine in WebGL2 with clamped wrapping and no mips,
    // which is exactly what a camera frame wants.
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.bindTexture(gl.TEXTURE_2D, null);
    this.texture = tex;
  }

  /**
   * texImage2D allocates storage; texSubImage2D reuses it. Only the first
   * upload at a given size has to allocate, and skipping the realloc is worth
   * roughly half the upload cost.
   */
  upload(video: HTMLVideoElement): void {
    const gl = this.gl;
    const w = video.videoWidth;
    const h = video.videoHeight;
    if (w === 0 || h === 0) return;

    gl.bindTexture(gl.TEXTURE_2D, this.texture);
    if (w !== this.width || h !== this.height) {
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, video);
      this.width = w;
      this.height = h;
    } else {
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, gl.RGBA, gl.UNSIGNED_BYTE, video);
    }
  }

  get aspect(): number {
    return this.height > 0 ? this.width / this.height : 4 / 3;
  }
}
