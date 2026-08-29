"""Direct camera-video upload into a reusable WebGL texture."""

from __future__ import annotations

from typing import Any


class VideoTexture:
    def __init__(self, gl: Any) -> None:
        self._gl = gl
        self.width = 0
        self.height = 0
        texture = gl.createTexture()
        if texture is None:
            msg = "could not create video texture"
            raise RuntimeError(msg)
        try:
            gl.bindTexture(gl.TEXTURE_2D, texture)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
        except Exception:
            gl.deleteTexture(texture)
            raise
        finally:
            gl.bindTexture(gl.TEXTURE_2D, None)
        self.texture = texture

    def upload(self, video: Any) -> None:
        gl = self._gl
        width = int(video.videoWidth)
        height = int(video.videoHeight)
        if width == 0 or height == 0:
            return

        gl.bindTexture(gl.TEXTURE_2D, self.texture)
        if width != self.width or height != self.height:
            gl.texImage2D(
                gl.TEXTURE_2D,
                0,
                gl.RGBA,
                gl.RGBA,
                gl.UNSIGNED_BYTE,
                video,
            )
            self.width = width
            self.height = height
        else:
            gl.texSubImage2D(
                gl.TEXTURE_2D,
                0,
                0,
                0,
                gl.RGBA,
                gl.UNSIGNED_BYTE,
                video,
            )

    @property
    def aspect(self) -> float:
        return self.width / self.height if self.height > 0 else 4.0 / 3.0

    def close(self) -> None:
        if self.texture is None:
            return
        self._gl.deleteTexture(self.texture)
        self.texture = None
        self.width = 0
        self.height = 0
