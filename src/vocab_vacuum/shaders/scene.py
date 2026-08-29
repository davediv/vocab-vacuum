"""Camera lensing, batched glyph, and impact-pop shaders."""

from .common import HASH, VIEW

LENS_VERTEX = (
    r"""#version 300 es
precision highp float;
layout(location = 0) in vec2 aCorner;

"""
    + VIEW
    + r"""

uniform vec2 uCoverScale;
uniform float uOverscan;
uniform float uMirror;

out vec2 vWorld;

void main() {
  vWorld = aCorner * vec2(uAspect, 1.0) * uOverscan;
  gl_Position = toClip(vWorld);
}
"""
)

LENS_FRAGMENT = r"""#version 300 es
precision highp float;

in vec2 vWorld;

uniform sampler2D uVideo;
uniform vec2 uCoverScale;
uniform float uOverscan;
uniform float uMirror;
uniform float uAspect;
uniform float uDim;
uniform vec2 uWell;
uniform float uWellAlpha;
uniform float uLensR;
uniform float uHorizonR;
uniform float uReachR;
uniform float uCollapse;
uniform float uIntensity;
uniform vec3 uRingColor;

out vec4 oCol;

vec2 uvFromWorld(vec2 w) {
  vec2 c = w / (vec2(uAspect, 1.0) * uOverscan);
  return vec2(0.5 - c.x * 0.5 * uCoverScale.x * uMirror,
              0.5 - c.y * 0.5 * uCoverScale.y);
}

void main() {
  vec2 d = vWorld - uWell;
  float r = length(d);
  vec2 nd = r > 1e-5 ? d / r : vec2(0.0, 1.0);

  float pull = uWellAlpha * uLensR * uLensR / max(r + uLensR * 0.35, 1e-4);
  vec2 sampleAt = vWorld - nd * min(pull, r * 0.94);
  vec3 c = texture(uVideo, uvFromWorld(sampleAt)).rgb;
  c = mix(c, c * vec3(0.82, 0.88, 1.06) + vec3(0.02, 0.03, 0.06), 0.55);
  c *= uDim;

  float core = smoothstep(uHorizonR, uHorizonR * 0.45, r);
  c *= 1.0 - core * uWellAlpha;

  float ringR = uHorizonR * 1.22;
  float ringW = max(uHorizonR * 0.30, 0.012);
  float ring = exp(-pow((r - ringR) / ringW, 2.0));
  c += uRingColor * ring * uWellAlpha * (0.35 + 1.9 * uCollapse) * uIntensity;

  float edge = exp(-pow((r - uReachR) / 0.05, 2.0));
  c += uRingColor * edge * uWellAlpha * 0.05 * uIntensity;
  oCol = vec4(c, 1.0);
}
"""

WORD_VERTEX = (
    r"""#version 300 es
precision highp float;

layout(location = 0) in vec2 aCorner;
layout(location = 1) in vec4 aGlyph;

"""
    + VIEW
    + r"""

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

  if (aGlyph.x < -0.5) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }

  int slot = int(aGlyph.x + 0.5);
  vec4 A = texelFetch(uState, ivec2(slot, 0), 0);
  vec4 B = texelFetch(uState, ivec2(slot, 1), 0);

  float alpha = B.x;
  if (alpha < 0.004) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }

  float em = B.y * uWordScale;
  float depth = B.z;
  float speed = length(A.zw);
  vec2 dir = speed > 1e-4 ? A.zw / speed : vec2(1.0, 0.0);
  float stretch = 1.0 + (uStretchMax - 1.0) * clamp(speed / uStretchSpeed, 0.0, 1.0);

  vec2 local = vec2(aGlyph.y, 0.0) + aCorner * (uCellEm * 0.5);
  vec2 perp = vec2(-dir.y, dir.x);
  local = dir * (dot(local, dir) * stretch) + perp * dot(local, perp);

  vec3 proj = project(vec3(A.xy + local * em, depth));
  gl_Position = toClip(proj.xy);
  vUv = aGlyph.zw + vec2(aCorner.x * 0.5 + 0.5, 0.5 - aCorner.y * 0.5) * uCellUv;
  vBlurDir = vec2(dir.x, -dir.y);
  vStretch = stretch;
  vAlpha = alpha / sqrt(stretch) * (0.70 + 0.30 * clamp(proj.z, 0.7, 1.3));
  vFlash = B.w;
}
"""
)

WORD_FRAGMENT = r"""#version 300 es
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
    vec2 off = vBlurDir * uCellUv * 0.13 * (vStretch - 1.0);
    a = (a + texture(uAtlas, vUv + off).a + texture(uAtlas, vUv - off).a) * 0.3333;
  }
  a *= vAlpha;
  if (a < 0.004) discard;

  vec3 col = uInk;
  col = mix(col, uReject, clamp(vFlash, 0.0, 1.0));
  col = mix(col, uSwallow, clamp(-vFlash, 0.0, 1.0));
  float hot = 1.0 + 2.4 * abs(vFlash);
  oCol = vec4(col * a * hot * uIntensity, a);
}
"""

POP_VERTEX = (
    r"""#version 300 es
precision highp float;
layout(location = 0) in vec2 aCorner;

"""
    + VIEW
    + r"""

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
  float size = uPopSize * (0.35 + 1.5 * pop.z);
  gl_Position = toClip(pop.xy + aCorner * size);
}
"""
)

POP_FRAGMENT = (
    r"""#version 300 es
precision mediump float;

in vec2 vP;
in float vAge;
in float vKind;

uniform vec3 uSwallow;
uniform vec3 uReject;
uniform float uIntensity;

out vec4 oCol;

"""
    + HASH
    + r"""

void main() {
  float r = length(vP);
  if (r > 1.0) discard;

  float fade = 1.0 - vAge;
  float ring = exp(-pow((r - vAge * 0.85) / 0.17, 2.0));
  float core = exp(-6.0 * r * r) * (1.0 - vAge * 0.6);
  float ang = atan(vP.y, vP.x);
  float spikes = 0.5 + 0.5 * cos(ang * 8.0);
  float a = (ring * (0.5 + 0.7 * spikes) + core * 1.6) * fade * fade;
  if (a < 0.004) discard;

  vec3 col = vKind > 0.0 ? uSwallow : uReject;
  oCol = vec4(col * a * uIntensity, a);
}
"""
)
