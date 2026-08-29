from __future__ import annotations

import math
from collections.abc import Iterator
from typing import Any

import pytest

from tests.webgl_fakes import FakeCanvas, FakeDocument, FakeGL
from vocab_vacuum.config import FIELD, FX
from vocab_vacuum.gl import ContextResult, GLCapabilities
from vocab_vacuum.renderer import MAX_POPS, OVERSCAN, PopKind, Renderer


class LocalView:
    def __init__(self, data: Any) -> None:
        self.data = data
        self.released = False

    def __enter__(self) -> Any:
        return self.data

    def __exit__(self, *_args: object) -> None:
        self.release()

    def release(self) -> None:
        self.released = True


def local_array(values: object) -> list[Any]:
    assert isinstance(values, list)
    return values.copy()


@pytest.fixture
def renderer_bundle() -> Iterator[tuple[Renderer, FakeGL, FakeCanvas]]:
    gl = FakeGL()
    canvas = FakeCanvas(gl)
    context = ContextResult(
        gl=gl,
        capabilities=GLCapabilities(
            color_float=True,
            color_half_float=True,
            float_linear=True,
            renderer="Fake GPU",
            max_texture_size=4096,
        ),
    )
    renderer = Renderer(
        canvas,
        context=context,
        document=FakeDocument(),
        view_factory=LocalView,
        array_converter=local_array,
    )
    renderer.resize(1080, 1920)
    gl.calls.clear()
    yield renderer, gl, canvas
    renderer.close()


def test_resize_and_coordinate_mapping_match_cover_fit(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, _gl, canvas = renderer_bundle

    assert (canvas.width, canvas.height) == (1080, 1920)
    assert renderer.screen_aspect == pytest.approx(1080 / 1920)
    assert renderer.word_scale == pytest.approx(0.915)

    renderer.set_video_aspect(16 / 9)
    expected_cover_x = renderer.screen_aspect / (16 / 9)
    expected_x = 0.5 / expected_cover_x * renderer.screen_aspect * OVERSCAN
    assert renderer.world_x_from_video(0.75) == pytest.approx(expected_x)
    assert renderer.world_y_from_video(0.25) == pytest.approx(0.5 * OVERSCAN)
    assert renderer.world_per_video_y == pytest.approx(2 * OVERSCAN)

    renderer.mirror = False
    assert renderer.world_x_from_video(0.75) == pytest.approx(-expected_x)


def test_low_power_rebuilds_smaller_bloom_targets(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, gl, _canvas = renderer_bundle

    renderer.set_low_power(True)
    renderer.resize(1080, 1920)

    assert renderer.low_power
    assert renderer._bloom_width == 1080 // FX.bloom_divisor_low
    assert renderer._bloom_height == 1920 // FX.bloom_divisor_low
    assert len([call for call in gl.calls if call[0] == "deleteTexture"]) == 3
    assert len([call for call in gl.calls if call[0] == "deleteFramebuffer"]) == 3


def test_empty_frame_runs_only_unconditional_passes(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, gl, _canvas = renderer_bundle
    simulation_source = renderer._ping_pong

    renderer.frame(1 / 60, 2.0)

    assert renderer.draw_calls == 5
    assert renderer._ping_pong == simulation_source
    assert renderer.glyphs_drawn == 0
    assert renderer.particles_drawn == 0
    assert len([call for call in gl.calls if call[0] == "drawArrays"]) == 5
    assert not [call for call in gl.calls if call[0] == "drawArraysInstanced"]


def test_live_frame_runs_all_nine_passes_and_low_power_halves_particles(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, gl, _canvas = renderer_bundle
    renderer.well.active = True
    renderer.well.alpha = 0.8
    renderer.glyph_count = 7
    renderer.pop(0.1, -0.2, PopKind.REJECT)

    renderer.frame(1 / 60, 3.0)

    assert renderer.draw_calls == 9
    assert renderer.glyphs_drawn == 7
    assert renderer.particles_drawn == FX.particle_tex**2
    instance_counts = [call[-1] for call in gl.calls if call[0] == "drawArraysInstanced"]
    assert instance_counts == [7, FX.particle_tex**2, MAX_POPS]

    renderer.set_low_power(True)
    renderer.resize(1080, 1920)
    renderer.frame(1 / 60, 4.0)
    assert renderer.particles_drawn == FX.particle_tex**2 // 2


def test_pop_ring_expires_events_and_wraps_oldest_slot(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, _gl, _canvas = renderer_bundle

    for index in range(MAX_POPS + 2):
        renderer.pop(float(index), 0.0, PopKind.SWALLOW)

    assert renderer._pops_live == MAX_POPS
    assert renderer._pop_cursor == 2
    assert renderer._pops[0] == MAX_POPS
    assert renderer._pops[4] == MAX_POPS + 1

    renderer.frame(FX.pop_life, 0.0)
    assert renderer._pops_live == 0
    assert all(renderer._pops[index * 4 + 3] == 0.0 for index in range(MAX_POPS))


def test_warmup_executes_every_shader_and_restores_visible_state(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, gl, _canvas = renderer_bundle
    renderer.well.active = False
    renderer.well.alpha = 0.7
    renderer.glyph_count = 4

    renderer.warmup()

    assert renderer.well.active is False
    assert renderer.well.alpha == pytest.approx(0.7)
    assert renderer.well.collapse == 0.0
    assert renderer.glyph_count == 4
    assert renderer.glyphs[0] == -1.0
    assert not any(renderer.word_state)
    assert ("finish",) in gl.calls


def test_events_upload_buffers_and_release_persistent_views(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, gl, _canvas = renderer_bundle
    views = list(renderer._buffer_views)

    renderer.glyphs[0] = 12.0
    renderer.upload_glyphs()
    renderer.set_flash_color((0.2, 0.3, 0.4))
    for _ in range(500):
        renderer.respawn_disc()

    assert any(call[0] == "bufferSubData" and call[-1] is renderer.glyphs for call in gl.calls)
    assert (renderer.flash_r, renderer.flash_g, renderer.flash_b) == pytest.approx((0.2, 0.3, 0.4))
    assert math.isclose(renderer._spawn_id, 1.0)
    assert len(views) == 4
    assert not any(view.released for view in views)

    renderer.close()
    assert all(view.released for view in views)
    assert renderer._buffer_views == []


def test_close_deletes_every_owned_webgl_resource_once(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, gl, _canvas = renderer_bundle

    renderer.close()
    renderer.close()

    assert len([call for call in gl.calls if call[0] == "deleteProgram"]) == 8
    assert len([call for call in gl.calls if call[0] == "deleteTexture"]) == 11
    assert len([call for call in gl.calls if call[0] == "deleteFramebuffer"]) == 5
    assert len([call for call in gl.calls if call[0] == "deleteVertexArray"]) == 4
    assert len([call for call in gl.calls if call[0] == "deleteBuffer"]) == 4


def test_constructor_failure_releases_resources_created_before_shader_error() -> None:
    gl = FakeGL()
    gl.link_ok = False
    canvas = FakeCanvas(gl)
    context = ContextResult(
        gl=gl,
        capabilities=GLCapabilities(
            color_float=True,
            color_half_float=True,
            float_linear=True,
            renderer="Fake GPU",
            max_texture_size=4096,
        ),
    )

    with pytest.raises(RuntimeError, match="failed to link"):
        Renderer(
            canvas,
            context=context,
            document=FakeDocument(),
            view_factory=LocalView,
            array_converter=local_array,
        )

    assert len([call for call in gl.calls if call[0] == "deleteProgram"]) == 1
    assert len([call for call in gl.calls if call[0] == "deleteTexture"]) == 2
    assert len([call for call in gl.calls if call[0] == "deleteVertexArray"]) == 1
    assert len([call for call in gl.calls if call[0] == "deleteBuffer"]) == 1


def test_renderer_preallocates_fixed_word_and_glyph_buffers(
    renderer_bundle: tuple[Renderer, FakeGL, FakeCanvas],
) -> None:
    renderer, _gl, _canvas = renderer_bundle

    assert len(renderer.word_state) == FIELD.max_words * 2 * 4
    assert len(renderer.glyphs) == FIELD.max_words * FIELD.max_glyphs * 4
    assert all(
        renderer.glyphs[index * 4] == -1.0 for index in range(FIELD.max_words * FIELD.max_glyphs)
    )
