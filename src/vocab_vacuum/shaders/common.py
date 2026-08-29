"""GLSL fragments shared by multiple WebGL programs."""

HASH = r"""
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
"""

VIEW = r"""
uniform mat3 uView;
uniform float uAspect;
uniform float uCamZ;

vec4 toClip(vec2 world) {
  vec3 v = uView * vec3(world, 1.0);
  return vec4(v.x / uAspect, v.y, 0.0, 1.0);
}

vec3 project(vec3 p) {
  float d = max(0.3, uCamZ - p.z);
  float k = uCamZ / d;
  return vec3(p.xy * k, k);
}
"""

SRGB = r"""
vec3 toneMap(vec3 c) {
  c *= 0.9;
  return clamp((c * (2.51 * c + 0.03)) / (c * (2.43 * c + 0.59) + 0.14), 0.0, 1.0);
}
"""

FULLSCREEN_VERTEX = r"""#version 300 es
layout(location = 0) in vec2 aPos;
out vec2 vUv;
void main() {
  vUv = aPos * 0.5 + 0.5;
  gl_Position = vec4(aPos, 0.0, 1.0);
}
"""
