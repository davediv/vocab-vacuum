"""Small WebGL/Canvas doubles shared by renderer-boundary tests."""

from __future__ import annotations

from typing import Any


class DebugExtension:
    UNMASKED_RENDERER_WEBGL = 901


class FakeGL:
    VERTEX_SHADER = 1
    FRAGMENT_SHADER = 2
    COMPILE_STATUS = 3
    LINK_STATUS = 4
    RENDERER = 5
    MAX_TEXTURE_SIZE = 6
    TEXTURE_2D = 7
    TEXTURE0 = 100
    NEAREST = 8
    LINEAR = 9
    LINEAR_MIPMAP_LINEAR = 10
    RGBA32F = 11
    RGBA = 12
    FLOAT = 13
    UNSIGNED_BYTE = 14
    TEXTURE_MIN_FILTER = 15
    TEXTURE_MAG_FILTER = 16
    TEXTURE_WRAP_S = 17
    TEXTURE_WRAP_T = 18
    CLAMP_TO_EDGE = 19
    FRAMEBUFFER = 20
    FRAMEBUFFER_COMPLETE = 21
    COLOR_ATTACHMENT0 = 30
    ARRAY_BUFFER = 40
    STATIC_DRAW = 41
    TRIANGLES = 42
    UNPACK_FLIP_Y_WEBGL = 43
    COLOR_ATTACHMENT1 = 31
    BACK = 32
    RGBA16F = 44
    HALF_FLOAT = 45
    DYNAMIC_DRAW = 46
    DEPTH_TEST = 47
    CULL_FACE = 48
    BLEND = 49
    ONE = 50
    ONE_MINUS_SRC_ALPHA = 51
    TRIANGLE_STRIP = 52
    COLOR_BUFFER_BIT = 53

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.compile_ok = True
        self.link_ok = True
        self.framebuffer_status = self.FRAMEBUFFER_COMPLETE
        self.extensions: dict[str, Any] = {
            "EXT_color_buffer_float": object(),
            "EXT_color_buffer_half_float": None,
            "OES_texture_float_linear": object(),
            "WEBGL_debug_renderer_info": DebugExtension(),
        }
        self._next = 0
        self.uniform_lookups: dict[str, int] = {}

    def _handle(self, kind: str) -> str:
        self._next += 1
        return f"{kind}-{self._next}"

    def getExtension(self, name: str) -> Any:
        return self.extensions.get(name)

    def getParameter(self, parameter: int) -> Any:
        if parameter == DebugExtension.UNMASKED_RENDERER_WEBGL:
            return "Fake GPU"
        if parameter == self.MAX_TEXTURE_SIZE:
            return 4096
        return "Fallback GPU"

    def createShader(self, shader_type: int) -> str:
        return self._handle(f"shader-{shader_type}")

    def shaderSource(self, shader: Any, source: str) -> None:
        self.calls.append(("shaderSource", shader, source))

    def compileShader(self, shader: Any) -> None:
        self.calls.append(("compileShader", shader))

    def getShaderParameter(self, _shader: Any, _parameter: int) -> bool:
        return self.compile_ok

    def getShaderInfoLog(self, _shader: Any) -> str:
        return "bad token"

    def deleteShader(self, shader: Any) -> None:
        self.calls.append(("deleteShader", shader))

    def createProgram(self) -> str:
        return self._handle("program")

    def attachShader(self, program: Any, shader: Any) -> None:
        self.calls.append(("attachShader", program, shader))

    def linkProgram(self, program: Any) -> None:
        self.calls.append(("linkProgram", program))

    def getProgramParameter(self, _program: Any, _parameter: int) -> bool:
        return self.link_ok

    def getProgramInfoLog(self, _program: Any) -> str:
        return "link mismatch"

    def deleteProgram(self, program: Any) -> None:
        self.calls.append(("deleteProgram", program))

    def useProgram(self, program: Any) -> None:
        self.calls.append(("useProgram", program))

    def getUniformLocation(self, _program: Any, name: str) -> str:
        self.uniform_lookups[name] = self.uniform_lookups.get(name, 0) + 1
        return f"location-{name}"

    def uniform1i(self, *args: Any) -> None:
        self.calls.append(("uniform1i", *args))

    def uniform1f(self, *args: Any) -> None:
        self.calls.append(("uniform1f", *args))

    def uniform2f(self, *args: Any) -> None:
        self.calls.append(("uniform2f", *args))

    def uniform3f(self, *args: Any) -> None:
        self.calls.append(("uniform3f", *args))

    def uniformMatrix3fv(self, *args: Any) -> None:
        self.calls.append(("uniformMatrix3fv", *args))

    def activeTexture(self, *args: Any) -> None:
        self.calls.append(("activeTexture", *args))

    def createTexture(self) -> str:
        return self._handle("texture")

    def bindTexture(self, *args: Any) -> None:
        self.calls.append(("bindTexture", *args))

    def texImage2D(self, *args: Any) -> None:
        self.calls.append(("texImage2D", *args))

    def texSubImage2D(self, *args: Any) -> None:
        self.calls.append(("texSubImage2D", *args))

    def texParameteri(self, *args: Any) -> None:
        self.calls.append(("texParameteri", *args))

    def pixelStorei(self, *args: Any) -> None:
        self.calls.append(("pixelStorei", *args))

    def generateMipmap(self, *args: Any) -> None:
        self.calls.append(("generateMipmap", *args))

    def createFramebuffer(self) -> str:
        return self._handle("framebuffer")

    def bindFramebuffer(self, *args: Any) -> None:
        self.calls.append(("bindFramebuffer", *args))

    def framebufferTexture2D(self, *args: Any) -> None:
        self.calls.append(("framebufferTexture2D", *args))

    def checkFramebufferStatus(self, _target: int) -> int:
        return self.framebuffer_status

    def createVertexArray(self) -> str:
        return self._handle("vao")

    def createBuffer(self) -> str:
        return self._handle("buffer")

    def bindVertexArray(self, *args: Any) -> None:
        self.calls.append(("bindVertexArray", *args))

    def bindBuffer(self, *args: Any) -> None:
        self.calls.append(("bindBuffer", *args))

    def bufferData(self, *args: Any) -> None:
        self.calls.append(("bufferData", *args))

    def bufferSubData(self, *args: Any) -> None:
        self.calls.append(("bufferSubData", *args))

    def enableVertexAttribArray(self, *args: Any) -> None:
        self.calls.append(("enableVertexAttribArray", *args))

    def vertexAttribPointer(self, *args: Any) -> None:
        self.calls.append(("vertexAttribPointer", *args))

    def vertexAttribDivisor(self, *args: Any) -> None:
        self.calls.append(("vertexAttribDivisor", *args))

    def drawArrays(self, *args: Any) -> None:
        self.calls.append(("drawArrays", *args))

    def drawArraysInstanced(self, *args: Any) -> None:
        self.calls.append(("drawArraysInstanced", *args))

    def disable(self, *args: Any) -> None:
        self.calls.append(("disable", *args))

    def enable(self, *args: Any) -> None:
        self.calls.append(("enable", *args))

    def clearColor(self, *args: Any) -> None:
        self.calls.append(("clearColor", *args))

    def deleteTexture(self, *args: Any) -> None:
        self.calls.append(("deleteTexture", *args))

    def deleteFramebuffer(self, *args: Any) -> None:
        self.calls.append(("deleteFramebuffer", *args))

    def deleteVertexArray(self, *args: Any) -> None:
        self.calls.append(("deleteVertexArray", *args))

    def deleteBuffer(self, *args: Any) -> None:
        self.calls.append(("deleteBuffer", *args))

    def drawBuffers(self, *args: Any) -> None:
        self.calls.append(("drawBuffers", *args))

    def viewport(self, *args: Any) -> None:
        self.calls.append(("viewport", *args))

    def clear(self, *args: Any) -> None:
        self.calls.append(("clear", *args))

    def blendFunc(self, *args: Any) -> None:
        self.calls.append(("blendFunc", *args))

    def uniform4fv(self, *args: Any) -> None:
        self.calls.append(("uniform4fv", *args))

    def finish(self) -> None:
        self.calls.append(("finish",))


class FakeCanvasContext:
    def __init__(self) -> None:
        self.font = ""
        self.textAlign = ""
        self.textBaseline = ""
        self.fillStyle = ""
        self.drawn: list[tuple[str, float, float]] = []

    def clearRect(self, *_args: object) -> None:
        return

    def measureText(self, _character: str) -> Any:
        return type("Metrics", (), {"width": 44.0})()

    def fillText(self, character: str, x: float, y: float) -> None:
        self.drawn.append((character, x, y))


class FakeCanvas:
    def __init__(self, context: Any) -> None:
        self.width = 0
        self.height = 0
        self._context = context

    def getContext(self, _kind: str, _options: object = None) -> Any:
        return self._context


class FakeDocument:
    def __init__(self) -> None:
        self.context = FakeCanvasContext()
        self.canvas = FakeCanvas(self.context)

    def createElement(self, kind: str) -> FakeCanvas:
        assert kind == "canvas"
        return self.canvas
