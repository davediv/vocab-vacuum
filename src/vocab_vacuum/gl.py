"""Thin WebGL2 resource helpers used by the Python renderer."""

from __future__ import annotations

from array import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .browser import js_object, typed_view


@dataclass(frozen=True)
class GLCapabilities:
    color_float: bool
    color_half_float: bool
    float_linear: bool
    renderer: str
    max_texture_size: int


@dataclass(frozen=True)
class ContextResult:
    gl: Any
    capabilities: GLCapabilities


def create_context(canvas: Any) -> ContextResult:
    options = js_object(
        {
            "alpha": False,
            "depth": False,
            "stencil": False,
            "antialias": False,
            "premultipliedAlpha": False,
            "preserveDrawingBuffer": False,
            "powerPreference": "high-performance",
            "desynchronized": True,
        }
    )
    gl = canvas.getContext("webgl2", options)
    if gl is None:
        msg = "WebGL2 is not available in this browser."
        raise RuntimeError(msg)

    color_float = gl.getExtension("EXT_color_buffer_float") is not None
    color_half_float = color_float or gl.getExtension("EXT_color_buffer_half_float") is not None
    float_linear = gl.getExtension("OES_texture_float_linear") is not None
    debug = gl.getExtension("WEBGL_debug_renderer_info")
    renderer_parameter = debug.UNMASKED_RENDERER_WEBGL if debug is not None else gl.RENDERER
    renderer = str(gl.getParameter(renderer_parameter))

    if not color_half_float:
        msg = "This GPU cannot render to float textures, which the effects need."
        raise RuntimeError(msg)

    return ContextResult(
        gl=gl,
        capabilities=GLCapabilities(
            color_float=color_float,
            color_half_float=color_half_float,
            float_linear=float_linear,
            renderer=renderer,
            max_texture_size=int(gl.getParameter(gl.MAX_TEXTURE_SIZE)),
        ),
    )


def _compile(gl: Any, shader_type: int, source: str, label: str) -> Any:
    shader = gl.createShader(shader_type)
    if shader is None:
        msg = f"could not create shader {label}"
        raise RuntimeError(msg)
    gl.shaderSource(shader, source)
    gl.compileShader(shader)
    if not gl.getShaderParameter(shader, gl.COMPILE_STATUS):
        log = str(gl.getShaderInfoLog(shader) or "")
        gl.deleteShader(shader)
        msg = f"{label} failed to compile:\n{log}\n{_number_lines(source)}"
        raise RuntimeError(msg)
    return shader


def _number_lines(source: str) -> str:
    return "\n".join(f"{index:4} | {line}" for index, line in enumerate(source.split("\n"), 1))


class Program:
    """Linked program with lazy, cached uniform locations."""

    def __init__(self, gl: Any, vertex_source: str, fragment_source: str, label: str) -> None:
        self._gl = gl
        self.label = label
        vertex = _compile(gl, gl.VERTEX_SHADER, vertex_source, f"{label}.vert")
        fragment: Any = None
        handle: Any = None
        try:
            fragment = _compile(gl, gl.FRAGMENT_SHADER, fragment_source, f"{label}.frag")
            handle = gl.createProgram()
            if handle is None:
                msg = f"could not create program {label}"
                raise RuntimeError(msg)
            gl.attachShader(handle, vertex)
            gl.attachShader(handle, fragment)
            gl.linkProgram(handle)
            if not gl.getProgramParameter(handle, gl.LINK_STATUS):
                log = str(gl.getProgramInfoLog(handle) or "")
                gl.deleteProgram(handle)
                handle = None
                msg = f"{label} failed to link:\n{log}"
                raise RuntimeError(msg)
        finally:
            gl.deleteShader(vertex)
            if fragment is not None:
                gl.deleteShader(fragment)
        self.handle = handle
        self._locations: dict[str, Any] = {}
        self._uniform_values: dict[tuple[str, str], object] = {}

    def close(self) -> None:
        if self.handle is None:
            return
        self._gl.deleteProgram(self.handle)
        self.handle = None
        self._locations.clear()
        self._uniform_values.clear()

    def use(self) -> Program:
        self._gl.useProgram(self.handle)
        return self

    def location(self, name: str) -> Any:
        if name not in self._locations:
            self._locations[name] = self._gl.getUniformLocation(self.handle, name)
        return self._locations[name]

    def integer(self, name: str, value: int) -> Program:
        if not self._uniform_changed("integer", name, value):
            return self
        self._gl.uniform1i(self.location(name), value)
        return self

    def scalar(self, name: str, value: float) -> Program:
        if not self._uniform_changed("scalar", name, value):
            return self
        self._gl.uniform1f(self.location(name), value)
        return self

    def vector2(self, name: str, x: float, y: float) -> Program:
        if not self._uniform_changed("vector2", name, (x, y)):
            return self
        self._gl.uniform2f(self.location(name), x, y)
        return self

    def vector3(self, name: str, x: float, y: float, z: float) -> Program:
        if not self._uniform_changed("vector3", name, (x, y, z)):
            return self
        self._gl.uniform3f(self.location(name), x, y, z)
        return self

    def matrix3(self, name: str, value: Any) -> Program:
        self._gl.uniformMatrix3fv(self.location(name), False, value)
        return self

    def texture(self, name: str, unit: int, texture: Any) -> Program:
        gl = self._gl
        gl.activeTexture(gl.TEXTURE0 + unit)
        gl.bindTexture(gl.TEXTURE_2D, texture)
        return self.integer(name, unit)

    def _uniform_changed(self, shape: str, name: str, value: object) -> bool:
        key = (shape, name)
        if self._uniform_values.get(key) == value:
            return False
        self._uniform_values[key] = value
        return True


@dataclass(frozen=True)
class TextureOptions:
    filter: int | None = None
    internal_format: int | None = None
    format: int | None = None
    type: int | None = None
    data: Any = None


def create_texture(
    gl: Any,
    width: int,
    height: int,
    options: TextureOptions | None = None,
) -> Any:
    opts = options or TextureOptions()
    texture = gl.createTexture()
    if texture is None:
        msg = "could not create texture"
        raise RuntimeError(msg)
    try:
        texture_filter = opts.filter if opts.filter is not None else gl.NEAREST
        gl.bindTexture(gl.TEXTURE_2D, texture)
        gl.texImage2D(
            gl.TEXTURE_2D,
            0,
            opts.internal_format if opts.internal_format is not None else gl.RGBA32F,
            width,
            height,
            0,
            opts.format if opts.format is not None else gl.RGBA,
            opts.type if opts.type is not None else gl.FLOAT,
            opts.data,
        )
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, texture_filter)
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, texture_filter)
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
    except Exception:
        gl.deleteTexture(texture)
        raise
    finally:
        gl.bindTexture(gl.TEXTURE_2D, None)
    return texture


def create_framebuffer(gl: Any, attachments: Sequence[Any]) -> Any:
    framebuffer = gl.createFramebuffer()
    if framebuffer is None:
        msg = "could not create framebuffer"
        raise RuntimeError(msg)
    try:
        gl.bindFramebuffer(gl.FRAMEBUFFER, framebuffer)
        for index, texture in enumerate(attachments):
            gl.framebufferTexture2D(
                gl.FRAMEBUFFER,
                gl.COLOR_ATTACHMENT0 + index,
                gl.TEXTURE_2D,
                texture,
                0,
            )
        status = gl.checkFramebufferStatus(gl.FRAMEBUFFER)
        if status != gl.FRAMEBUFFER_COMPLETE:
            msg = f"framebuffer incomplete: 0x{int(status):x}"
            raise RuntimeError(msg)
    except Exception:
        gl.deleteFramebuffer(framebuffer)
        raise
    finally:
        gl.bindFramebuffer(gl.FRAMEBUFFER, None)
    return framebuffer


class FullscreenTriangle:
    def __init__(self, gl: Any, view_factory: Callable[[Any], Any] | None = None) -> None:
        self._gl = gl
        make_view = view_factory or typed_view
        vertex_array = gl.createVertexArray()
        buffer = gl.createBuffer()
        try:
            if vertex_array is None or buffer is None:
                msg = "could not create fullscreen triangle"
                raise RuntimeError(msg)
            gl.bindVertexArray(vertex_array)
            gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
            vertices = array("f", (-1.0, -1.0, 3.0, -1.0, -1.0, 3.0))
            with make_view(vertices) as data:
                gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW)
            gl.enableVertexAttribArray(0)
            gl.vertexAttribPointer(0, 2, gl.FLOAT, False, 0, 0)
        except Exception:
            if vertex_array is not None:
                gl.deleteVertexArray(vertex_array)
            if buffer is not None:
                gl.deleteBuffer(buffer)
            raise
        finally:
            gl.bindVertexArray(None)
        self._vertex_array = vertex_array
        self._buffer = buffer

    def draw(self) -> None:
        self._gl.bindVertexArray(self._vertex_array)
        self._gl.drawArrays(self._gl.TRIANGLES, 0, 3)

    def close(self) -> None:
        if self._vertex_array is not None:
            self._gl.deleteVertexArray(self._vertex_array)
            self._vertex_array = None
        if self._buffer is not None:
            self._gl.deleteBuffer(self._buffer)
            self._buffer = None
