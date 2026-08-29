from __future__ import annotations

from array import array

import pytest

from tests.webgl_fakes import FakeDocument, FakeGL
from vocab_vacuum.atlas import CELL_EM, CHARSET, GlyphAtlas
from vocab_vacuum.video_texture import VideoTexture


class FakeVideo:
    def __init__(self, width: int, height: int) -> None:
        self.videoWidth = width
        self.videoHeight = height


def test_atlas_bakes_every_character_into_one_mipmapped_texture() -> None:
    gl = FakeGL()
    document = FakeDocument()

    atlas = GlyphAtlas(gl, document)

    assert atlas.texture.startswith("texture-")
    assert len(document.context.drawn) == len(CHARSET)
    assert any(call[0] == "generateMipmap" for call in gl.calls)
    assert pytest.approx(128 / 88) == CELL_EM

    atlas.close()
    atlas.close()
    assert len([call for call in gl.calls if call[0] == "deleteTexture"]) == 1


def test_atlas_measures_tracking_and_unknown_characters_as_spaces() -> None:
    atlas = GlyphAtlas(FakeGL(), FakeDocument())

    assert atlas.measure("AB") == pytest.approx(0.98, abs=1e-6)
    assert atlas.measure("A A") > atlas.measure("AA")


def test_atlas_layout_writes_four_values_per_drawn_glyph() -> None:
    atlas = GlyphAtlas(FakeGL(), FakeDocument())
    output = array("f", [-9.0]) * 40

    written = atlas.layout(output, start=2, limit=3, slot=7, word="A BCD")

    assert written == 3
    assert output[8] == 7.0
    assert output[10] == 0.0
    assert output[12] == 7.0
    assert output[16] == 7.0
    assert output[20] == -9.0


def test_video_texture_skips_empty_frames() -> None:
    gl = FakeGL()
    texture = VideoTexture(gl)
    baseline = len(gl.calls)

    texture.upload(FakeVideo(0, 0))

    assert len(gl.calls) == baseline


def test_video_texture_allocates_once_then_reuses_storage() -> None:
    gl = FakeGL()
    texture = VideoTexture(gl)
    video = FakeVideo(640, 480)

    texture.upload(video)
    texture.upload(video)

    assert len([call for call in gl.calls if call[0] == "texImage2D"]) == 1
    assert len([call for call in gl.calls if call[0] == "texSubImage2D"]) == 1
    assert texture.aspect == pytest.approx(4 / 3)


def test_video_texture_reallocates_when_camera_dimensions_change() -> None:
    gl = FakeGL()
    texture = VideoTexture(gl)
    video = FakeVideo(640, 480)
    texture.upload(video)
    video.videoWidth = 1280

    texture.upload(video)

    assert len([call for call in gl.calls if call[0] == "texImage2D"]) == 2

    texture.close()
    texture.close()
    assert len([call for call in gl.calls if call[0] == "deleteTexture"]) == 1
