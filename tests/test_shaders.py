from __future__ import annotations

import pytest

from vocab_vacuum import shaders

PROGRAMS = (
    shaders.FULLSCREEN_VERTEX,
    shaders.PARTICLE_SIM_FRAGMENT,
    shaders.PARTICLE_DRAW_VERTEX,
    shaders.PARTICLE_DRAW_FRAGMENT,
    shaders.LENS_VERTEX,
    shaders.LENS_FRAGMENT,
    shaders.WORD_VERTEX,
    shaders.WORD_FRAGMENT,
    shaders.POP_VERTEX,
    shaders.POP_FRAGMENT,
    shaders.BLOOM_DOWN_FRAGMENT,
    shaders.BLOOM_BLUR_FRAGMENT,
    shaders.COMPOSITE_FRAGMENT,
)


@pytest.mark.parametrize("source", PROGRAMS)
def test_shader_is_complete_glsl_300_source(source: str) -> None:
    assert source.startswith("#version 300 es")
    assert "void main()" in source
    assert "${" not in source


def test_particle_solver_has_two_mrt_outputs_and_no_cpu_dependency() -> None:
    source = shaders.PARTICLE_SIM_FRAGMENT

    assert "layout(location = 0) out vec4 oPos" in source
    assert "layout(location = 1) out vec4 oVel" in source
    assert "uSpawnId" in source


def test_lens_warps_the_video_in_the_camera_pass() -> None:
    source = shaders.LENS_FRAGMENT

    assert "texture(uVideo, uvFromWorld(sampleAt))" in source
    assert "uLensR" in source
    assert "uHorizonR" in source


def test_word_shader_reads_shared_slot_state_and_signed_flash() -> None:
    assert "texelFetch(uState, ivec2(slot, 0), 0)" in shaders.WORD_VERTEX
    assert "texelFetch(uState, ivec2(slot, 1), 0)" in shaders.WORD_VERTEX
    assert "clamp(vFlash" in shaders.WORD_FRAGMENT
    assert "clamp(-vFlash" in shaders.WORD_FRAGMENT


def test_composite_contains_bloom_tonemapping_aberration_and_grain() -> None:
    source = shaders.COMPOSITE_FRAGMENT

    for feature in ("uBloom", "toneMap", "uAberration", "hash21", "uVignette"):
        assert feature in source
