from __future__ import annotations

from array import array

import pytest

import vocab_vacuum.gl as gl_module
from tests.webgl_fakes import FakeCanvas, FakeGL
from vocab_vacuum.gl import (
    FullscreenTriangle,
    Program,
    TextureOptions,
    create_context,
    create_framebuffer,
    create_texture,
)


class LocalView:
    def __init__(self, data: array[float]) -> None:
        self.data = data

    def __enter__(self) -> array[float]:
        return self.data

    def __exit__(self, *_args: object) -> None:
        return


def test_context_reports_capabilities(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGL()
    monkeypatch.setattr(gl_module, "js_object", lambda values: values)

    result = create_context(FakeCanvas(fake))

    assert result.gl is fake
    assert result.capabilities.color_float
    assert result.capabilities.color_half_float
    assert result.capabilities.float_linear
    assert result.capabilities.renderer == "Fake GPU"
    assert result.capabilities.max_texture_size == 4096


def test_context_rejects_missing_float_render_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGL()
    fake.extensions["EXT_color_buffer_float"] = None
    fake.extensions["EXT_color_buffer_half_float"] = None
    monkeypatch.setattr(gl_module, "js_object", lambda values: values)

    with pytest.raises(RuntimeError, match="float textures"):
        create_context(FakeCanvas(fake))


def test_shader_compile_error_includes_numbered_source() -> None:
    fake = FakeGL()
    fake.compile_ok = False

    with pytest.raises(RuntimeError, match=r"2 \| second"):
        Program(fake, "first\nsecond", "fragment", "broken")

    assert len([call for call in fake.calls if call[0] == "deleteShader"]) == 1


def test_program_caches_locations_and_sets_all_uniform_shapes() -> None:
    fake = FakeGL()
    program = Program(fake, "vertex", "fragment", "ok")
    matrix = object()

    returned = (
        program.use()
        .integer("uValue", 2)
        .scalar("uValue", 0.5)
        .vector2("uPair", 1.0, 2.0)
        .vector3("uTriple", 1.0, 2.0, 3.0)
        .matrix3("uMatrix", matrix)
        .texture("uTexture", 3, "texture")
    )

    assert returned is program
    assert fake.uniform_lookups["uValue"] == 1
    assert ("activeTexture", fake.TEXTURE0 + 3) in fake.calls

    program.close()
    program.close()
    assert len([call for call in fake.calls if call[0] == "deleteProgram"]) == 1


def test_program_skips_unchanged_uniform_values() -> None:
    fake = FakeGL()
    program = Program(fake, "vertex", "fragment", "cached")

    for _ in range(2):
        program.integer("uCount", 2)
        program.scalar("uAlpha", 0.5)
        program.vector2("uPoint", 1.0, 2.0)
        program.vector3("uColor", 0.1, 0.2, 0.3)
        program.texture("uImage", 3, "texture")

    program.integer("uCount", 3)
    program.scalar("uAlpha", 0.6)
    program.vector2("uPoint", 2.0, 3.0)
    program.vector3("uColor", 0.2, 0.3, 0.4)

    assert len([call for call in fake.calls if call[0] == "uniform1i"]) == 3
    assert len([call for call in fake.calls if call[0] == "uniform1f"]) == 2
    assert len([call for call in fake.calls if call[0] == "uniform2f"]) == 2
    assert len([call for call in fake.calls if call[0] == "uniform3f"]) == 2
    assert len([call for call in fake.calls if call[0] == "bindTexture"]) == 2


def test_texture_uses_defaults_and_unbinds() -> None:
    fake = FakeGL()

    texture = create_texture(fake, 64, 2)

    assert texture.startswith("texture-")
    assert any(call[:4] == ("texImage2D", fake.TEXTURE_2D, 0, fake.RGBA32F) for call in fake.calls)
    assert fake.calls[-1] == ("bindTexture", fake.TEXTURE_2D, None)


def test_texture_accepts_explicit_storage_options() -> None:
    fake = FakeGL()
    create_texture(
        fake,
        4,
        8,
        TextureOptions(filter=fake.LINEAR, internal_format=99, format=98, type=97, data="pixels"),
    )

    image_call = next(call for call in fake.calls if call[0] == "texImage2D")
    assert image_call[3] == 99
    assert image_call[-3:] == (98, 97, "pixels")


def test_framebuffer_attaches_each_texture() -> None:
    fake = FakeGL()

    create_framebuffer(fake, ["first", "second"])

    attachments = [call for call in fake.calls if call[0] == "framebufferTexture2D"]
    assert attachments[0][2] == fake.COLOR_ATTACHMENT0
    assert attachments[1][2] == fake.COLOR_ATTACHMENT0 + 1


def test_incomplete_framebuffer_raises_hex_status() -> None:
    fake = FakeGL()
    fake.framebuffer_status = 0x8CD6

    with pytest.raises(RuntimeError, match="0x8cd6"):
        create_framebuffer(fake, ["texture"])

    assert len([call for call in fake.calls if call[0] == "deleteFramebuffer"]) == 1
    assert fake.calls[-1] == ("bindFramebuffer", fake.FRAMEBUFFER, None)


def test_fullscreen_triangle_uploads_once_and_draws(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGL()
    monkeypatch.setattr(gl_module, "typed_view", LocalView)

    triangle = FullscreenTriangle(fake)
    triangle.draw()

    uploads = [call for call in fake.calls if call[0] == "bufferData"]
    assert len(uploads) == 1
    assert fake.calls[-1] == ("drawArrays", fake.TRIANGLES, 0, 3)

    triangle.close()
    triangle.close()
    assert len([call for call in fake.calls if call[0] == "deleteVertexArray"]) == 1
    assert len([call for call in fake.calls if call[0] == "deleteBuffer"]) == 1
