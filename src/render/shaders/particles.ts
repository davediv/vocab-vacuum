import { HASH, VIEW } from './common';

/**
 * The accretion disc.
 *
 * One fragment pass over a 96x96 RGBA32F pair — position and velocity, MRT so
 * both come out of one draw. 9,216 particles updated in 9,216 fragments, which
 * costs less than a hundredth of a fullscreen pass at 1080p. There is no
 * CPU-side particle loop anywhere in this app.
 *
 * State is stored as an offset from the well rather than as an absolute
 * position, so steering the palm around the screen carries the whole disc with
 * it for free, with nothing to re-anchor and no drift to correct.
 *
 * Orbits are velocity-targeted rather than force-integrated. Integrating
 * gravity honestly at 60 Hz with a softening term small enough to look right
 * makes particles near the centre unstable at exactly the moment they matter;
 * steering each particle toward the circular-orbit velocity for its current
 * radius is unconditionally stable, costs one sqrt, and looks better.
 */
export const SIM_FS = `#version 300 es
precision highp float;

in vec2 vUv;
layout(location = 0) out vec4 oPos;
layout(location = 1) out vec4 oVel;

uniform sampler2D uPos;
uniform sampler2D uVel;
// xy = unit spawn direction, z = spawn radius fraction, w = permanent seed.
// Filled once at init and never touched again.
uniform sampler2D uSpawn;

uniform float uDt;
uniform float uTime;
uniform float uHorizonR;
uniform float uReachR;
uniform float uFistness;
uniform float uActive;
uniform float uSpawnId;

${HASH}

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
    // Respawned on the outer edge of the reach, so the disc always feeds in
    // from where the words are being pulled from.
    float a = seed * 6.2831853 + uTime * 0.21;
    float rad = uReachR * (0.72 + 0.30 * spawn.z);
    vec2 p = vec2(cos(a), sin(a)) * rad;
    // Straight onto its circular-orbit velocity, so a fresh particle joins the
    // disc already turning instead of falling in radially first.
    float v = sqrt(0.55 / max(rad, 0.05));
    oPos = vec4(p, 0.0, 0.55 + 0.45 * hash11(seed * 5.9));
    oVel = vec4(-p.y / rad * v, p.x / rad * v, 0.0, uSpawnId);
    return;
  }

  vec2 nd = P.xy / max(r, 1e-5);
  vec2 tang = vec2(-nd.y, nd.x);

  // Circular-orbit speed for this radius. Keplerian, so the inner disc visibly
  // shears past the outer disc — which is the thing that makes it read as an
  // accretion disc and not as a spinning ring.
  float orbit = sqrt(0.55 / max(r, 0.05));
  // Inflow rises with the fist. This is the analog control reaching the disc:
  // an open palm holds a stable ring, a closing fist drags it into the centre.
  float inflow = (0.10 + 1.15 * uFistness) * (0.55 + 0.45 * hash11(seed * 2.7));

  vec2 target = tang * orbit - nd * inflow;
  V.xy = mix(V.xy, target, 1.0 - exp(-9.0 * uDt));
  P.xy += V.xy * uDt;
  P.w -= uDt * (uActive > 0.5 ? 0.22 : 2.2);

  oPos = vec4(P.xy, 0.0, max(0.0, P.w));
  oVel = vec4(V.xy, 0.0, V.w);
}
`;

/**
 * One instanced quad per particle. Four vertices, one draw call for the whole
 * disc, no CPU loop. The vertex shader reads the solver's output textures
 * directly, so nothing ever comes back to the CPU.
 */
export const DRAW_VS = `#version 300 es
precision highp float;

layout(location = 0) in vec2 aCorner;
layout(location = 1) in vec2 aParticleUv;

uniform sampler2D uPos;
uniform sampler2D uVel;
uniform sampler2D uSpawn;

${VIEW}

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
  // Hotter and brighter the deeper in it is, which is how a real disc reads.
  vHeat = clamp(uHorizonR * 1.6 / max(r, 1e-3), 0.0, 1.0);

  // Drawn as a short streak along its own velocity, which at these orbital
  // speeds is what sells the shear between the inner and outer disc.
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
`;

export const DRAW_FS = `#version 300 es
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
  // Nine thousand additive sprites saturate to white long before any one of
  // them is bright, so per-particle output is scaled well down and it is the
  // *density* near the centre that makes the disc hot. That also leaves the
  // bloom something to do.
  oCol = vec4(col * a * uIntensity * 0.34, a * 0.34);
}
`;
