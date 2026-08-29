"""One startup-baked glyph atlas and fixed-region word layout."""

from __future__ import annotations

from array import array
from collections.abc import MutableSequence
from typing import Any

from .browser import javascript

DISPLAY_FONT = (
    "'Archivo Narrow', 'Roboto Condensed', 'Avenir Next Condensed', "
    "'Helvetica Neue Condensed', 'Arial Narrow', sans-serif-condensed, "
    "Impact, system-ui, sans-serif"
)

GRID = 8
CELL = 128
TEXTURE_SIZE = GRID * CELL
FONT_PIXELS = 88
BASELINE = 96
CHARSET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-'.,!?&/()"
TRACKING_EM = -0.02
SPACE_EM = 0.26
CELL_EM = CELL / FONT_PIXELS
ASCII_A = ord("A")
ASCII_Z = ord("Z")
ASCII_ZERO = ord("0")
ASCII_NINE = ord("9")
DIGIT_SLOT = 26


class GlyphAtlas:
    def __init__(self, gl: Any, document: Any = None) -> None:
        browser_document = document if document is not None else javascript().document
        canvas = browser_document.createElement("canvas")
        canvas.width = TEXTURE_SIZE
        canvas.height = TEXTURE_SIZE
        context = canvas.getContext("2d")
        if context is None:
            msg = "could not rasterise the glyph atlas"
            raise RuntimeError(msg)

        context.clearRect(0, 0, TEXTURE_SIZE, TEXTURE_SIZE)
        context.font = f"800 {FONT_PIXELS}px {DISPLAY_FONT}"
        context.textAlign = "center"
        context.textBaseline = "alphabetic"
        context.fillStyle = "#fff"

        self._advance = array("f", [0.0]) * len(CHARSET)
        self._index: dict[str, int] = {}
        for index, character in enumerate(CHARSET):
            self._index[character] = index
            self._advance[index] = float(context.measureText(character).width) / FONT_PIXELS
            column = index % GRID
            row = index // GRID
            context.fillText(
                character,
                column * CELL + CELL / 2,
                row * CELL + BASELINE,
            )

        texture = gl.createTexture()
        if texture is None:
            msg = "could not create the glyph atlas texture"
            raise RuntimeError(msg)
        try:
            gl.bindTexture(gl.TEXTURE_2D, texture)
            gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, False)
            gl.texImage2D(
                gl.TEXTURE_2D,
                0,
                gl.RGBA,
                gl.RGBA,
                gl.UNSIGNED_BYTE,
                canvas,
            )
            gl.generateMipmap(gl.TEXTURE_2D)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
        except Exception:
            gl.deleteTexture(texture)
            raise
        finally:
            gl.bindTexture(gl.TEXTURE_2D, None)
        self._gl = gl
        self.texture = texture

    def close(self) -> None:
        if self.texture is None:
            return
        self._gl.deleteTexture(self.texture)
        self.texture = None

    @property
    def cell_uv(self) -> float:
        return 1.0 / GRID

    def measure(self, word: str) -> float:
        width = 0.0
        for character in word:
            slot = self._slot_for(ord(character))
            width += (SPACE_EM if slot < 0 else self._advance[slot]) + TRACKING_EM
        return max(0.0, width - TRACKING_EM)

    def layout(
        self,
        output: MutableSequence[float],
        start: int,
        limit: int,
        slot: int,
        word: str,
    ) -> int:
        text = word.upper()
        pen = -self.measure(text) / 2.0
        written = 0

        for character in text:
            if written >= limit:
                break
            atlas_slot = self._slot_for(ord(character))
            if atlas_slot < 0:
                pen += SPACE_EM + TRACKING_EM
                continue
            advance = self._advance[atlas_slot]
            offset = (start + written) * 4
            output[offset] = float(slot)
            output[offset + 1] = pen + advance / 2.0
            output[offset + 2] = (atlas_slot % GRID) / GRID
            output[offset + 3] = (atlas_slot // GRID) / GRID
            pen += advance + TRACKING_EM
            written += 1
        return written

    def _slot_for(self, code: int) -> int:
        if ASCII_A <= code <= ASCII_Z:
            return code - ASCII_A
        if ASCII_ZERO <= code <= ASCII_NINE:
            return DIGIT_SLOT + code - ASCII_ZERO
        return self._index.get(chr(code), -1)
