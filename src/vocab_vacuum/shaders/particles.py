"""GPU accretion-disc simulation and instanced particle drawing."""

from .common import HASH, VIEW

PARTICLE_SIM_FRAGMENT = (
    r"""#version 300 es
precision highp float;

in vec2 vUv;
layout(location = 0) out vec4 oPos;
layout(location = 1) out vec4 oVel;

uniform sampler2D uPos;
uniform sampler2D uVel;
uniform sampler2D uSpawn;

uniform float uDt;
uniform float uTime;
uniform float uHorizonR;
uniform float uReachR;
uniform float uFistness;
uniform float uActive;
uniform float uSpawnId;

"""
    + HASH
    + r"""

void main() {
  vec4 spawn = texture(uSpawn, vUv);
  vec4 P = texture(uPos, vUv);
  vec4 V = texture(uVel, vUv);
  float seed = spawn.w;

  float r = length(P.xy);
  bool reseed = abs(V.w - uSpawnId) > 0.5
             || P.w <= 0.0
             || r < max(uHorizonR * 0.55, 0.02)
             || r > uReachR * 1.35;

  if (reseed) {
    float a = seed * 6.2831853 + uTime * 0.21;
    float rad = uReachR * (0.72 + 0.30 * spawn.z);
    vec2 p = vec2(cos(a), sin(a)) * rad;
    float v = sqrt(0.55 / max(rad, 0.05));
    oPos = vec4(p, 0.0, 0.55 + 0.45 * hash11(seed * 5.9));
    oVel = vec4(-p.y / rad * v, p.x / rad * v, 0.0, uSpawnId);
    return;
  }

  vec2 nd = P.xy / max(r, 1e-5);
  vec2 tang = vec2(-nd.y, nd.x);
  float orbit = sqrt(0.55 / max(r, 0.05));
  float inflow = (0.10 + 1.15 * uFistness) * (0.55 + 0.45 * hash11(seed * 2.7));

  vec2 target = tang * orbit - nd * inflow;
  V.xy = mix(V.xy, target, 1.0 - exp(-9.0 * uDt));
  P.xy += V.xy * uDt;
  P.w -= uDt * (uActive > 0.5 ? 0.22 : 2.2);

  oPos = vec4(P.xy, 0.0, max(0.0, P.w));
  oVel = vec4(V.xy, 0.0, V.w);
}
"""
)

PARTICLE_DRAW_VERTEX = (
    r"""#version 300 es
precision highp float;

layout(location = 0) in vec2 aCorner;
layout(location = 1) in vec2 aParticleUv;

uniform sampler2D uPos;
uniform sampler2D uVel;
uniform sampler2D uSpawn;

"""
    + VIEW
    + r"""

uniform vec2 uWell;
uniform float uSize;
uniform float uAlpha;
uniform float uHorizonR;

out vec2 vCorner;
out float vLife;
out float vHeat;

void main() {
  vec4 P = texture(uPos, aParticleUv);
  float seed = texture(uSpawn, aParticleUv).w;
  vec2 V = texture(uVel, aParticleUv).xy;

  vLife = clamp(P.w, 0.0, 1.0);
  float r = length(P.xy);
  vHeat = clamp(uHorizonR * 1.6 / max(r, 1e-3), 0.0, 1.0);

  float speed = length(V);
  vec2 dir = speed > 1e-4 ? V / speed : vec2(1.0, 0.0);
  vec2 perp = vec2(-dir.y, dir.x);
  float stretch = 1.0 + min(2.6, speed * 0.55);
  float size = uSize * (0.45 + 0.9 * seed) * (0.5 + 0.5 * vLife);
  vec2 offset = dir * (aCorner.x * size * stretch) + perp * (aCorner.y * size);

  vCorner = aCorner;
  gl_Position = toClip(uWell + P.xy + offset);
  vLife *= uAlpha;
}
"""
)

PARTICLE_DRAW_FRAGMENT = r"""#version 300 es
precision mediump float;

in vec2 vCorner;
in float vLife;
in float vHeat;

uniform vec3 uCool;
uniform vec3 uHot;
uniform float uIntensity;

out vec4 oCol;

void main() {
  float a = exp(-3.6 * dot(vCorner, vCorner)) * vLife * vLife;
  if (a < 0.004) discard;
  vec3 col = mix(uCool, uHot, vHeat * vHeat);
  oCol = vec4(col * a * uIntensity * 0.34, a * 0.34);
}
"""
