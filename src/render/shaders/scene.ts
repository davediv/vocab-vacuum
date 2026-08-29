import { HASH, VIEW } from './common';

/**
 * The camera frame, and the black hole in it.
 *
 * These are ONE PASS, not two. The lens distortion is a radial uv warp applied
 * while sampling the video, so it costs one extra normalize and one extra
 * divide per pixel over drawing the video flat — and it is still the dominant
 * GPU cost in the app, because it is the only thing here that touches every
 * pixel on the screen.
 *
 * As the fist closes, uLensR and uHorizonR grow. THE SHADER DOES NOT GET MORE
 * COMPLICATED — there is no branch that turns on at high collapse, no second
 * sample, no extra pass. Scaling the radius rather than the work is what lets
 * this hold 60 fps at full strength on a mid-range phone.
 *
 * Overscanned slightly so the sway and the shake — which are view matrix
 * changes and nothing else — can never pull a black edge into frame.
 */
export const LENS_VS = `#version 300 es
precision highp float;
layout(location = 0) in vec2 aCorner;

${VIEW}

uniform vec2 uCoverScale;
uniform float uOverscan;
// +1 mirrored, which is the default and the only orientation that feels
// natural to move a hand in. -1 shows the raw camera frame.
uniform float uMirror;

out vec2 vWorld;

void main() {
  // The fragment shader needs the pre-view world position, because that is the
  // space the well's centre and radius are given in. Passing it through rather
  // than deriving it from gl_FragCoord keeps the two in agreement for free
  // when the view matrix moves.
  vWorld = aCorner * vec2(uAspect, 1.0) * uOverscan;
  gl_Position = toClip(vWorld);
}
`;

export const LENS_FS = `#version 300 es
// highp, and not for the usual hand-wave about quality.
//
// Two hard reasons. First, uCoverScale/uOverscan/uMirror/uAspect are declared
// in both stages, and a uniform shared across stages whose precision differs
// makes the program fail to LINK — not to compile, to link, with a message
// nobody reads until they go looking. Second, this shader turns a world
// position into a uv and samples a 1920-wide texture with it: mediump is fp16,
// which near 1.0 resolves to about 1/2000, so the warp would visibly step.
precision highp float;

in vec2 vWorld;

uniform sampler2D uVideo;
uniform vec2 uCoverScale;
uniform float uOverscan;
uniform float uMirror;
uniform float uAspect;
uniform float uDim;

// The well. All in pre-view world units.
uniform vec2 uWell;
uniform float uWellAlpha;
uniform float uLensR;
uniform float uHorizonR;
uniform float uReachR;
uniform float uCollapse;
uniform float uIntensity;
uniform vec3 uRingColor;

out vec4 oCol;

/** Exact inverse of the vertex shader's world mapping. If one changes, so does this. */
vec2 uvFromWorld(vec2 w) {
  vec2 c = w / (vec2(uAspect, 1.0) * uOverscan);
  return vec2(0.5 - c.x * 0.5 * uCoverScale.x * uMirror,
              0.5 - c.y * 0.5 * uCoverScale.y);
}

void main() {
  vec2 d = vWorld - uWell;
  float r = length(d);
  vec2 nd = r > 1e-5 ? d / r : vec2(0.0, 1.0);

  // GRAVITATIONAL LENSING, as a radial offset of the sample point.
  //
  // A point mass deflects light by an angle going as 1/r, so sample points are
  // dragged inward by k/r. Softened by the lens radius for the same reason the
  // word physics is softened: an unbounded 1/r turns into garbage at the
  // centre. Clamped below r so the sample can never cross the middle and turn
  // the image inside out.
  float pull = uWellAlpha * uLensR * uLensR / max(r + uLensR * 0.35, 1e-4);
  vec2 sampleAt = vWorld - nd * min(pull, r * 0.94);

  vec3 c = texture(uVideo, uvFromWorld(sampleAt)).rgb;

  // A touch of lift toward the base navy keeps the effects sitting *on* the
  // person rather than fighting the camera's own contrast.
  c = mix(c, c * vec3(0.82, 0.88, 1.06) + vec3(0.02, 0.03, 0.06), 0.55);
  c *= uDim;

  // The hole itself. Everything inside the horizon goes to black — this is the
  // one place the effect is allowed to bury the person, and it is a disc the
  // width of their own hand.
  float core = smoothstep(uHorizonR, uHorizonR * 0.45, r);
  c *= 1.0 - core * uWellAlpha;

  // The photon ring, sitting just outside the horizon. Analytic: no second
  // sample, no second pass. It is what makes the black disc read as a black
  // hole rather than as a bug.
  float ringR = uHorizonR * 1.22;
  float ringW = max(uHorizonR * 0.30, 0.012);
  float ring = exp(-pow((r - ringR) / ringW, 2.0));
  c += uRingColor * ring * uWellAlpha * (0.35 + 1.9 * uCollapse) * uIntensity;

  // The reach boundary, drawn as a barely-there ring. Without some mark for it
  // the pull radius is invisible and the game is guesswork; with a loud one the
  // screen turns into a diagram.
  float edge = exp(-pow((r - uReachR) / 0.05, 2.0));
  c += uRingColor * edge * uWellAlpha * 0.05 * uIntensity;

  oCol = vec4(c, 1.0);
}
`;

/**
 * The word field: every glyph of every sprite in ONE instanced draw.
 *
 * The per-instance buffer holds four floats a glyph — which word it belongs to,
 * where it sits along that word's baseline, and its cell in the atlas — and is
 * rewritten only when a word is recycled, a few times a second. Everything that
 * changes per frame (position, velocity, size, fade, flash) lives in a 64x2
 * float texture that this shader looks up.
 *
 * That split is the whole design. It means the per-frame upload is two kilobytes
 * regardless of how many letters are on screen, and it means a word's letters
 * physically cannot tear apart from one another, because they all read the same
 * texel.
 */
export const WORD_VS = `#version 300 es
precision highp float;

layout(location = 0) in vec2 aCorner;
// x = word slot, y = offset along the baseline in em, zw = atlas cell origin.
layout(location = 1) in vec4 aGlyph;

${VIEW}

uniform sampler2D uState;
uniform float uCellUv;
uniform float uCellEm;
uniform float uWordScale;
uniform float uStretchSpeed;
uniform float uStretchMax;

out vec2 vUv;
out vec2 vBlurDir;
out float vStretch;
out float vAlpha;
out float vFlash;

void main() {
  vUv = vec2(0.0);
  vBlurDir = vec2(0.0);
  vStretch = 1.0;
  vAlpha = 0.0;
  vFlash = 0.0;

  // Each word owns a fixed-width region of instances and a short word leaves
  // the tail of its region unused, marked with a negative id. Bailing before
  // the texture fetch means an unused instance costs one comparison.
  if (aGlyph.x < -0.5) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }

  int slot = int(aGlyph.x + 0.5);
  vec4 A = texelFetch(uState, ivec2(slot, 0), 0);   // pos.xy, vel.xy
  vec4 B = texelFetch(uState, ivec2(slot, 1), 0);   // alpha, size, depth, flash

  float alpha = B.x;
  if (alpha < 0.004) {
    // Nothing to draw. Send the vertex outside the clip volume rather than
    // leaving a degenerate quad at the origin for the rasteriser to find.
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }

  float em = B.y * uWordScale;
  float depth = B.z;

  // STRETCH ALONG THE VELOCITY VECTOR.
  //
  // A word falling into the well is moving fast enough that a crisp sprite
  // reads as a teleport. Elongating it along its own velocity, and taking the
  // alpha down as it elongates, is a motion blur that costs one normalize.
  float speed = length(A.zw);
  vec2 dir = speed > 1e-4 ? A.zw / speed : vec2(1.0, 0.0);
  float stretch = 1.0 + (uStretchMax - 1.0) * clamp(speed / uStretchSpeed, 0.0, 1.0);

  // Glyph corner in the word's own frame, in em.
  vec2 local = vec2(aGlyph.y, 0.0) + aCorner * (uCellEm * 0.5);
  // Scale along the velocity direction only, leaving the perpendicular alone.
  vec2 perp = vec2(-dir.y, dir.x);
  local = dir * (dot(local, dir) * stretch) + perp * dot(local, perp);

  vec3 proj = project(vec3(A.xy + local * em, depth));
  gl_Position = toClip(proj.xy);

  // v runs down the atlas while world y runs up, so the y term is inverted.
  vUv = aGlyph.zw + vec2(aCorner.x * 0.5 + 0.5, 0.5 - aCorner.y * 0.5) * uCellUv;
  // The stretch was applied in the word's own frame, which is also the frame
  // the atlas cell is sampled in — so the blur direction is that same vector,
  // with y flipped to match uv.
  vBlurDir = vec2(dir.x, -dir.y);
  vStretch = stretch;
  // Conservation of ink: a sprite stretched to twice its length is half as
  // dense. Without this the fast words are the brightest things on screen.
  // Depth dims the far ones, which is the other half of the parallax cue.
  vAlpha = alpha / sqrt(stretch) * (0.70 + 0.30 * clamp(proj.z, 0.7, 1.3));
  vFlash = B.w;
}
`;

export const WORD_FS = `#version 300 es
// highp because uCellUv is declared in the vertex shader too, and a uniform
// shared across stages at two different precisions will not link. Cheap here:
// glyph quads cover a small fraction of the screen.
precision highp float;

in vec2 vUv;
in vec2 vBlurDir;
in float vStretch;
in float vAlpha;
in float vFlash;

uniform sampler2D uAtlas;
uniform float uCellUv;
uniform vec3 uInk;
uniform vec3 uReject;
uniform vec3 uSwallow;
uniform float uIntensity;

out vec4 oCol;

void main() {
  if (vAlpha < 0.004) discard;

  float a = texture(uAtlas, vUv).a;
  if (vStretch > 1.12) {
    // Three taps along the direction of travel. Stretching the quad alone
    // gives a smeared but still hard-edged glyph; this is what actually makes
    // it look like it is moving rather than like it has been scaled.
    vec2 off = vBlurDir * uCellUv * 0.13 * (vStretch - 1.0);
    a = (a + texture(uAtlas, vUv + off).a + texture(uAtlas, vUv - off).a) * 0.3333;
  }
  a *= vAlpha;
  if (a < 0.004) discard;

  // vFlash is signed and the two states are mutually exclusive: positive is a
  // wrong-word rejection, negative is a word being swallowed.
  vec3 col = uInk;
  col = mix(col, uReject, clamp(vFlash, 0.0, 1.0));
  col = mix(col, uSwallow, clamp(-vFlash, 0.0, 1.0));
  // The flashes are pushed well past 1.0 so the bloom picks them up and the
  // event is readable from across a room without reading the word.
  float hot = 1.0 + 2.4 * abs(vFlash);

  // Premultiplied, blended ONE / ONE_MINUS_SRC_ALPHA. Words have to be legible
  // over a bright camera frame, which additive blending cannot do.
  oCol = vec4(col * a * hot * uIntensity, a);
}
`;

/**
 * The pop of light fired by every swallowed word, and the magenta burst fired
 * by every rejection.
 *
 * Up to eight at once, in one instanced draw, entirely procedural — no texture,
 * no geometry, no per-pop allocation. The array of eight vec4s is preallocated
 * and uploaded whole.
 */
export const POP_VS = `#version 300 es
precision highp float;
layout(location = 0) in vec2 aCorner;

${VIEW}

// xy = world position, z = age 0..1, w = +1 swallow / -1 rejection.
uniform vec4 uPops[8];
uniform float uPopSize;

out vec2 vP;
out float vAge;
out float vKind;

void main() {
  vec4 pop = uPops[gl_InstanceID];
  vP = aCorner;
  vAge = pop.z;
  vKind = pop.w;
  if (pop.z >= 1.0 || pop.w == 0.0) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  // Expands as it fades, which is what makes a flash read as an impact rather
  // than as a light being switched off.
  float size = uPopSize * (0.35 + 1.5 * pop.z);
  gl_Position = toClip(pop.xy + aCorner * size);
}
`;

export const POP_FS = `#version 300 es
precision mediump float;

in vec2 vP;
in float vAge;
in float vKind;

uniform vec3 uSwallow;
uniform vec3 uReject;
uniform float uIntensity;

out vec4 oCol;

${HASH}

void main() {
  float r = length(vP);
  if (r > 1.0) discard;

  float fade = 1.0 - vAge;
  // Ring plus core: the ring carries the expansion, the core carries the
  // brightness. A plain disc reads as a blob.
  float ring = exp(-pow((r - vAge * 0.85) / 0.17, 2.0));
  float core = exp(-6.0 * r * r) * (1.0 - vAge * 0.6);
  // Eight radial spikes, so a swallow reads as a spark and not as a bubble.
  float ang = atan(vP.y, vP.x);
  float spikes = 0.5 + 0.5 * cos(ang * 8.0);
  float a = (ring * (0.5 + 0.7 * spikes) + core * 1.6) * fade * fade;
  if (a < 0.004) discard;

  vec3 col = vKind > 0.0 ? uSwallow : uReject;
  oCol = vec4(col * a * uIntensity, a);
}
`;
