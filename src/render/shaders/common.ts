/**
 * GLSL fragments shared between programs.
 *
 * Kept as strings rather than #include-style files so the whole shader set is
 * visible to the bundler and gets minified with everything else.
 */

/** Cheap hashes. Deterministic per particle, so nothing needs storing. */
export const HASH = `
float hash11(float p) {
  p = fract(p * 0.1031);
  p *= p + 33.33;
  p *= p + p;
  return fract(p);
}
vec2 hash21(float p) {
  vec3 p3 = fract(vec3(p) * vec3(0.1031, 0.1030, 0.0973));
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.xx + p3.yz) * p3.zy);
}
`;

/**
 * World space is x in [-aspect, aspect], y in [-1, 1], z toward the viewer.
 *
 * The view matrix carries the slow sway and the screen shake, and nothing
 * else — no re-render, no DOM, no second pass. The perspective divide is what
 * turns a word sprite's depth into parallax rather than just into a size.
 */
export const VIEW = `
uniform mat3 uView;
uniform float uAspect;
uniform float uCamZ;

vec4 toClip(vec2 world) {
  vec3 v = uView * vec3(world, 1.0);
  return vec4(v.x / uAspect, v.y, 0.0, 1.0);
}

// Returns xy = projected position, z = the scale factor depth gave it.
vec3 project(vec3 p) {
  float d = max(0.3, uCamZ - p.z);
  float k = uCamZ / d;
  return vec3(p.xy * k, k);
}
`;

export const SRGB = `
vec3 toneMap(vec3 c) {
  // ACES-ish filmic curve. Cheap, and it keeps the hot core of a swallow from
  // clipping to a flat white disc.
  c *= 0.9;
  return clamp((c * (2.51 * c + 0.03)) / (c * (2.43 * c + 0.59) + 0.14), 0.0, 1.0);
}
`;
