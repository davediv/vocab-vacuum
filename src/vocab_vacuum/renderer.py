"""Nine-draw-call WebGL2 renderer driven entirely by Python application state."""

from __future__ import annotations

import math
from array import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from .atlas import CELL_EM, GlyphAtlas
from .browser import js_array, typed_view
from .config import FIELD, FX, RGB
from .filters import Rng
from .gl import (
    ContextResult,
    FullscreenTriangle,
    Program,
    TextureOptions,
    create_context,
    create_framebuffer,
    create_texture,
)
from .shaders import (
    BLOOM_BLUR_FRAGMENT,
    BLOOM_DOWN_FRAGMENT,
    COMPOSITE_FRAGMENT,
    FULLSCREEN_VERTEX,
    LENS_FRAGMENT,
    LENS_VERTEX,
    PARTICLE_DRAW_FRAGMENT,
    PARTICLE_DRAW_VERTEX,
    PARTICLE_SIM_FRAGMENT,
    POP_FRAGMENT,
    POP_VERTEX,
    WORD_FRAGMENT,
    WORD_VERTEX,
)
from .video_texture import VideoTexture
from .view import View

CAMERA_Z = 2.2
OVERSCAN = 1.06
MAX_POPS = 8
PARTICLE_ALPHA_MIN = 0.004


class PopKind(IntEnum):
    SWALLOW = 1
    REJECT = -1


@dataclass
class WellEffects:
    active: bool = False
    x: float = 0.0
    y: float = 0.0
    alpha: float = 0.0
    fistness: float = 0.0
    collapse: float = 0.0
    horizon_radius: float = 0.16
    reach_radius: float = 0.8
    lens_radius: float = 0.2


class Renderer:
    """Own every GPU resource and execute the fixed render graph."""

    def __init__(
        self,
        canvas: Any,
        *,
        context: ContextResult | None = None,
        document: Any = None,
        view_factory: Callable[[Any], Any] = typed_view,
        array_converter: Callable[[object], Any] = js_array,
    ) -> None:
        self._canvas = canvas
        result = context or create_context(canvas)
        self.gl = result.gl
        self.capabilities = result.capabilities
        self._closed = False
        self._buffer_views: list[Any] = []
        try:
            self._initialize(document, view_factory, array_converter)
        except Exception:
            self.close()
            raise

    def _initialize(
        self,
        document: Any,
        view_factory: Callable[[Any], Any],
        array_converter: Callable[[object], Any],
    ) -> None:
        self.view = View()
        self.video = VideoTexture(self.gl)
        self.atlas = GlyphAtlas(self.gl, document)
        self.well = WellEffects()

        self.intensity = 1.0
        self.mirror = True
        self.draw_calls = 0
        self.particles_drawn = 0
        self.glyphs_drawn = 0
        self.low_power = False

        self.state_width = FIELD.max_words
        self.state_height = 2
        self.word_state = array("f", [0.0]) * (self.state_width * self.state_height * 4)
        self.glyphs = array("f", [0.0]) * (FIELD.max_words * FIELD.max_glyphs * 4)
        self.glyph_count = 0

        self._view_factory = view_factory
        self._word_state_data = self._keep_view(self.word_state)
        self._glyph_data = self._keep_view(self.glyphs)
        self._matrix_data = self._keep_view(self.view.matrix)

        self._triangle = FullscreenTriangle(self.gl, view_factory)
        self._particle_texture_size = FX.particle_tex
        self._max_particles = self._particle_texture_size * self._particle_texture_size

        self._build_programs()
        self._build_static_resources(array_converter)
        self._init_render_state()

        self.gl.disable(self.gl.DEPTH_TEST)
        self.gl.disable(self.gl.CULL_FACE)
        self.gl.clearColor(0.043, 0.059, 0.102, 1.0)

    def _build_programs(self) -> None:
        """Compile and link every program in the fixed render graph."""

        self._particle_sim = Program(
            self.gl,
            FULLSCREEN_VERTEX,
            PARTICLE_SIM_FRAGMENT,
            "accretion-sim",
        )
        self._particle_draw = Program(
            self.gl,
            PARTICLE_DRAW_VERTEX,
            PARTICLE_DRAW_FRAGMENT,
            "accretion-draw",
        )
        self._lens = Program(self.gl, LENS_VERTEX, LENS_FRAGMENT, "lens")
        self._words = Program(self.gl, WORD_VERTEX, WORD_FRAGMENT, "words")
        self._pop_program = Program(self.gl, POP_VERTEX, POP_FRAGMENT, "pops")
        self._bloom_down = Program(
            self.gl,
            FULLSCREEN_VERTEX,
            BLOOM_DOWN_FRAGMENT,
            "bloom-down",
        )
        self._bloom_blur = Program(
            self.gl,
            FULLSCREEN_VERTEX,
            BLOOM_BLUR_FRAGMENT,
            "bloom-blur",
        )
        self._composite_program = Program(
            self.gl,
            FULLSCREEN_VERTEX,
            COMPOSITE_FRAGMENT,
            "composite",
        )

    def _build_static_resources(self, array_converter: Callable[[object], Any]) -> None:
        """Allocate resources whose size does not depend on the viewport."""

        self._corner_buffer = self._build_corner_buffer()
        self._quad_vertex_array = self._build_quad_vertex_array(self._corner_buffer)
        self._particle_vertex_array, self._particle_uv_buffer = self._build_particle_vertex_array(
            self._corner_buffer
        )
        self._glyph_vertex_array, self._glyph_buffer = self._build_glyph_vertex_array(
            self._corner_buffer
        )
        self._spawn_texture = self._build_spawn_texture()
        self._state_texture = create_texture(
            self.gl,
            self.state_width,
            self.state_height,
            TextureOptions(
                internal_format=self.gl.RGBA32F,
                type=self.gl.FLOAT,
                filter=self.gl.NEAREST,
            ),
        )
        self._position_textures: list[Any] = []
        self._velocity_textures: list[Any] = []
        self._simulation_framebuffers: list[Any] = []
        self._build_particle_state()

        self._simulation_targets = array_converter(
            [self.gl.COLOR_ATTACHMENT0, self.gl.COLOR_ATTACHMENT1]
        )
        self._screen_target = array_converter([self.gl.BACK])

        for instance in range(FIELD.max_words * FIELD.max_glyphs):
            self.glyphs[instance * 4] = -1.0

    def _init_render_state(self) -> None:
        """Initialize mutable event and viewport state."""

        self._pops = array("f", [0.0]) * (MAX_POPS * 4)
        self._pops_data = self._keep_view(self._pops)
        self._pop_cursor = 0
        self._pops_live = 0

        self._ping_pong = 0
        self._spawn_id = 1.0
        self._scene_texture: Any = None
        self._scene_framebuffer: Any = None
        self._bloom_textures: list[Any] = []
        self._bloom_framebuffers: list[Any] = []
        self._buffer_width = 1
        self._buffer_height = 1
        self._bloom_width = 1
        self._bloom_height = 1
        self._aspect = 16.0 / 9.0
        self._cover_x = 1.0
        self._cover_y = 1.0
        self._time = 0.0

        self.flash_r, self.flash_g, self.flash_b = RGB.yellow

    def _keep_view(self, buffer: array[Any]) -> Any:
        view = self._view_factory(buffer)
        self._buffer_views.append(view)
        return view.data

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for view in self._buffer_views:
            view.release()
        self._buffer_views.clear()

        for name in (
            "_particle_sim",
            "_particle_draw",
            "_lens",
            "_words",
            "_pop_program",
            "_bloom_down",
            "_bloom_blur",
            "_composite_program",
        ):
            program = getattr(self, name, None)
            if program is not None:
                program.close()

        for component_name in ("_triangle", "video", "atlas"):
            component = getattr(self, component_name, None)
            if component is not None:
                component.close()

        self._delete_list("deleteFramebuffer", "_simulation_framebuffers")
        self._delete_one("deleteFramebuffer", "_scene_framebuffer")
        self._delete_list("deleteFramebuffer", "_bloom_framebuffers")
        self._delete_one("deleteTexture", "_spawn_texture")
        self._delete_one("deleteTexture", "_state_texture")
        self._delete_list("deleteTexture", "_position_textures")
        self._delete_list("deleteTexture", "_velocity_textures")
        self._delete_one("deleteTexture", "_scene_texture")
        self._delete_list("deleteTexture", "_bloom_textures")
        for name in ("_quad_vertex_array", "_particle_vertex_array", "_glyph_vertex_array"):
            self._delete_one("deleteVertexArray", name)
        for name in ("_corner_buffer", "_particle_uv_buffer", "_glyph_buffer"):
            self._delete_one("deleteBuffer", name)

    def _delete_one(self, method: str, attribute: str) -> None:
        resource = getattr(self, attribute, None)
        if resource is None:
            return
        getattr(self.gl, method)(resource)
        setattr(self, attribute, None)

    def _delete_list(self, method: str, attribute: str) -> None:
        resources = getattr(self, attribute, None)
        if resources is None:
            return
        delete = getattr(self.gl, method)
        for resource in resources:
            delete(resource)
        resources.clear()

    def _build_corner_buffer(self) -> Any:
        gl = self.gl
        buffer = gl.createBuffer()
        if buffer is None:
            msg = "could not create corner buffer"
            raise RuntimeError(msg)
        try:
            gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
            corners = array("f", (-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0))
            with self._view_factory(corners) as data:
                gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW)
        except Exception:
            gl.deleteBuffer(buffer)
            raise
        return buffer

    def _build_quad_vertex_array(self, corner_buffer: Any) -> Any:
        gl = self.gl
        vertex_array = gl.createVertexArray()
        if vertex_array is None:
            msg = "could not create quad vertex array"
            raise RuntimeError(msg)
        try:
            gl.bindVertexArray(vertex_array)
            gl.bindBuffer(gl.ARRAY_BUFFER, corner_buffer)
            gl.enableVertexAttribArray(0)
            gl.vertexAttribPointer(0, 2, gl.FLOAT, False, 0, 0)
        except Exception:
            gl.deleteVertexArray(vertex_array)
            raise
        finally:
            gl.bindVertexArray(None)
        return vertex_array

    def _build_particle_vertex_array(self, corner_buffer: Any) -> tuple[Any, Any]:
        gl = self.gl
        coordinates = array("f", [0.0]) * (self._max_particles * 2)
        inverse = 1.0 / self._particle_texture_size
        for index in range(self._max_particles):
            coordinates[index * 2] = (index % self._particle_texture_size + 0.5) * inverse
            coordinates[index * 2 + 1] = (
                math.floor(index / self._particle_texture_size) + 0.5
            ) * inverse

        vertex_array = gl.createVertexArray()
        uv_buffer = gl.createBuffer()
        if vertex_array is None or uv_buffer is None:
            if vertex_array is not None:
                gl.deleteVertexArray(vertex_array)
            if uv_buffer is not None:
                gl.deleteBuffer(uv_buffer)
            msg = "could not create particle vertex array"
            raise RuntimeError(msg)
        try:
            gl.bindVertexArray(vertex_array)
            gl.bindBuffer(gl.ARRAY_BUFFER, corner_buffer)
            gl.enableVertexAttribArray(0)
            gl.vertexAttribPointer(0, 2, gl.FLOAT, False, 0, 0)
            gl.bindBuffer(gl.ARRAY_BUFFER, uv_buffer)
            with self._view_factory(coordinates) as data:
                gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW)
            gl.enableVertexAttribArray(1)
            gl.vertexAttribPointer(1, 2, gl.FLOAT, False, 0, 0)
            gl.vertexAttribDivisor(1, 1)
        except Exception:
            gl.deleteVertexArray(vertex_array)
            gl.deleteBuffer(uv_buffer)
            raise
        finally:
            gl.bindVertexArray(None)
        return vertex_array, uv_buffer

    def _build_glyph_vertex_array(self, corner_buffer: Any) -> tuple[Any, Any]:
        gl = self.gl
        vertex_array = gl.createVertexArray()
        buffer = gl.createBuffer()
        if vertex_array is None or buffer is None:
            if vertex_array is not None:
                gl.deleteVertexArray(vertex_array)
            if buffer is not None:
                gl.deleteBuffer(buffer)
            msg = "could not create glyph vertex array"
            raise RuntimeError(msg)
        try:
            gl.bindVertexArray(vertex_array)
            gl.bindBuffer(gl.ARRAY_BUFFER, corner_buffer)
            gl.enableVertexAttribArray(0)
            gl.vertexAttribPointer(0, 2, gl.FLOAT, False, 0, 0)
            gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
            gl.bufferData(
                gl.ARRAY_BUFFER,
                len(self.glyphs) * self.glyphs.itemsize,
                gl.DYNAMIC_DRAW,
            )
            gl.enableVertexAttribArray(1)
            gl.vertexAttribPointer(1, 4, gl.FLOAT, False, 0, 0)
            gl.vertexAttribDivisor(1, 1)
        except Exception:
            gl.deleteVertexArray(vertex_array)
            gl.deleteBuffer(buffer)
            raise
        finally:
            gl.bindVertexArray(None)
        return vertex_array, buffer

    def _build_spawn_texture(self) -> Any:
        data = array("f", [0.0]) * (self._max_particles * 4)
        rng = Rng(0x1234_5678)
        for index in range(self._max_particles):
            angle = rng.next() * math.tau
            data[index * 4] = math.cos(angle)
            data[index * 4 + 1] = math.sin(angle)
            data[index * 4 + 2] = math.sqrt(rng.next())
            data[index * 4 + 3] = rng.next()
        with self._view_factory(data) as pixels:
            return create_texture(
                self.gl,
                self._particle_texture_size,
                self._particle_texture_size,
                TextureOptions(
                    internal_format=self.gl.RGBA32F,
                    format=self.gl.RGBA,
                    type=self.gl.FLOAT,
                    data=pixels,
                ),
            )

    def _build_particle_state(self) -> None:
        gl = self.gl
        internal_format = gl.RGBA32F if self.capabilities.color_float else gl.RGBA16F
        data_type = gl.FLOAT if self.capabilities.color_float else gl.HALF_FLOAT
        for _ in range(2):
            position: Any = None
            velocity: Any = None
            try:
                position = create_texture(
                    gl,
                    self._particle_texture_size,
                    self._particle_texture_size,
                    TextureOptions(internal_format=internal_format, type=data_type),
                )
                velocity = create_texture(
                    gl,
                    self._particle_texture_size,
                    self._particle_texture_size,
                    TextureOptions(internal_format=internal_format, type=data_type),
                )
                framebuffer = create_framebuffer(gl, [position, velocity])
            except Exception:
                if position is not None:
                    gl.deleteTexture(position)
                if velocity is not None:
                    gl.deleteTexture(velocity)
                raise
            self._position_textures.append(position)
            self._velocity_textures.append(velocity)
            self._simulation_framebuffers.append(framebuffer)

    def resize(self, width: float, height: float) -> None:
        gl = self.gl
        pixel_width = max(1, math.floor(width))
        pixel_height = max(1, math.floor(height))
        if pixel_width == self._buffer_width and pixel_height == self._buffer_height:
            return

        self._canvas.width = pixel_width
        self._canvas.height = pixel_height
        self._buffer_width = pixel_width
        self._buffer_height = pixel_height
        self._aspect = pixel_width / pixel_height

        divisor = FX.bloom_divisor_low if self.low_power else FX.bloom_divisor
        self._bloom_width = max(1, math.floor(pixel_width / divisor))
        self._bloom_height = max(1, math.floor(pixel_height / divisor))

        if self._scene_texture is not None:
            gl.deleteTexture(self._scene_texture)
        if self._scene_framebuffer is not None:
            gl.deleteFramebuffer(self._scene_framebuffer)
        for texture in self._bloom_textures:
            gl.deleteTexture(texture)
        for framebuffer in self._bloom_framebuffers:
            gl.deleteFramebuffer(framebuffer)
        self._bloom_textures.clear()
        self._bloom_framebuffers.clear()

        self._scene_texture = create_texture(
            gl,
            pixel_width,
            pixel_height,
            TextureOptions(
                internal_format=gl.RGBA16F,
                type=gl.HALF_FLOAT,
                filter=gl.LINEAR,
            ),
        )
        self._scene_framebuffer = create_framebuffer(gl, [self._scene_texture])

        for _ in range(2):
            texture = create_texture(
                gl,
                self._bloom_width,
                self._bloom_height,
                TextureOptions(
                    internal_format=gl.RGBA16F,
                    type=gl.HALF_FLOAT,
                    filter=gl.LINEAR,
                ),
            )
            self._bloom_textures.append(texture)
            self._bloom_framebuffers.append(create_framebuffer(gl, [texture]))

    def set_low_power(self, enabled: bool) -> None:
        if enabled == self.low_power:
            return
        self.low_power = enabled
        self._buffer_width = 0

    def warmup(self) -> None:
        """Draw every program once so deferred driver compilation stays hidden."""

        saved_alpha = self.well.alpha
        saved_active = self.well.active
        saved_count = self.glyph_count

        self.well.active = True
        self.well.alpha = 0.02
        self.well.collapse = 0.02
        self.word_state[0] = 0.0
        self.word_state[1] = 0.0
        self.word_state[2] = 0.1
        self.word_state[3] = 0.1
        second_row = self.state_width * 4
        self.word_state[second_row] = 0.02
        self.word_state[second_row + 1] = 0.09
        self.word_state[second_row + 2] = 0.0
        self.word_state[second_row + 3] = 0.5
        self.glyphs[0] = 0.0
        self.glyphs[1] = 0.0
        self.glyphs[2] = 0.0
        self.glyphs[3] = 0.0
        self.glyph_count = 1
        self.upload_glyphs()
        self.pop(0.0, 0.0, PopKind.SWALLOW)

        self.frame(1.0 / 60.0, 0.0)
        self.frame(1.0 / 60.0, 1.0 / 60.0)

        for index in range(len(self._pops)):
            self._pops[index] = 0.0
        self._pops_live = 0
        for index in range(len(self.word_state)):
            self.word_state[index] = 0.0
        self.glyphs[0] = -1.0
        self.glyph_count = saved_count
        self.upload_glyphs()
        self.well.alpha = saved_alpha
        self.well.active = saved_active
        self.well.collapse = 0.0
        self.gl.finish()

    def set_video_aspect(self, video_aspect: float) -> None:
        if video_aspect > self._aspect:
            self._cover_x = self._aspect / video_aspect
            self._cover_y = 1.0
        else:
            self._cover_x = 1.0
            self._cover_y = video_aspect / self._aspect

    def world_x_from_video(self, coordinate: float) -> float:
        sign = 1.0 if self.mirror else -1.0
        return sign * (2.0 * (coordinate - 0.5) / self._cover_x) * self._aspect * OVERSCAN

    def world_y_from_video(self, coordinate: float) -> float:
        return 2.0 * (0.5 - coordinate) / self._cover_y * OVERSCAN

    @property
    def world_per_video_y(self) -> float:
        return 2.0 / self._cover_y * OVERSCAN

    @property
    def screen_aspect(self) -> float:
        return self._aspect

    @property
    def word_scale(self) -> float:
        return max(0.8, min(1.0, 0.66 + 0.34 * (self._aspect / 0.75)))

    def respawn_disc(self) -> None:
        self._spawn_id = self._spawn_id % 500.0 + 1.0

    def pop(self, x: float, y: float, kind: PopKind) -> None:
        offset = self._pop_cursor * 4
        self._pops[offset] = x
        self._pops[offset + 1] = y
        self._pops[offset + 2] = 0.0
        self._pops[offset + 3] = kind
        self._pop_cursor = (self._pop_cursor + 1) % MAX_POPS
        self._pops_live = min(MAX_POPS, self._pops_live + 1)

    def upload_glyphs(self) -> None:
        gl = self.gl
        gl.bindBuffer(gl.ARRAY_BUFFER, self._glyph_buffer)
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, self._glyph_data)
        gl.bindBuffer(gl.ARRAY_BUFFER, None)

    def frame(self, dt_seconds: float, now_seconds: float) -> None:
        gl = self.gl
        self._time = now_seconds
        self.draw_calls = 0
        self.view.update(dt_seconds)
        self._age_pops(dt_seconds)
        self._upload_state()
        if self.well.alpha >= PARTICLE_ALPHA_MIN:
            self._simulate(dt_seconds)

        gl.bindFramebuffer(gl.FRAMEBUFFER, self._scene_framebuffer)
        gl.viewport(0, 0, self._buffer_width, self._buffer_height)
        gl.clear(gl.COLOR_BUFFER_BIT)
        self._draw_lens()

        gl.enable(gl.BLEND)
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
        self._draw_words()
        gl.blendFunc(gl.ONE, gl.ONE)
        self._draw_particles()
        self._draw_pops()
        gl.disable(gl.BLEND)

        self._bloom()
        self._composite()

    def _age_pops(self, dt_seconds: float) -> None:
        if self._pops_live == 0:
            return
        step = dt_seconds / FX.pop_life
        live = 0
        for index in range(MAX_POPS):
            offset = index * 4
            if self._pops[offset + 3] == 0.0:
                continue
            age = self._pops[offset + 2] + step
            if age >= 1.0:
                self._pops[offset + 3] = 0.0
                continue
            self._pops[offset + 2] = age
            live += 1
        self._pops_live = live

    def _upload_state(self) -> None:
        gl = self.gl
        gl.bindTexture(gl.TEXTURE_2D, self._state_texture)
        gl.texSubImage2D(
            gl.TEXTURE_2D,
            0,
            0,
            0,
            self.state_width,
            self.state_height,
            gl.RGBA,
            gl.FLOAT,
            self._word_state_data,
        )
        gl.bindTexture(gl.TEXTURE_2D, None)

    def _simulate(self, dt_seconds: float) -> None:
        gl = self.gl
        source = self._ping_pong
        destination = source ^ 1

        gl.bindFramebuffer(gl.FRAMEBUFFER, self._simulation_framebuffers[destination])
        gl.drawBuffers(self._simulation_targets)
        gl.viewport(0, 0, self._particle_texture_size, self._particle_texture_size)
        gl.disable(gl.BLEND)

        (
            self._particle_sim.use()
            .texture("uPos", 0, self._position_textures[source])
            .texture("uVel", 1, self._velocity_textures[source])
            .texture("uSpawn", 2, self._spawn_texture)
            .scalar("uDt", min(1.0 / 30.0, dt_seconds))
            .scalar("uTime", self._time)
            .scalar("uHorizonR", self.well.horizon_radius)
            .scalar("uReachR", self.well.reach_radius)
            .scalar("uFistness", self.well.fistness)
            .scalar("uActive", 1.0 if self.well.active else 0.0)
            .scalar("uSpawnId", self._spawn_id)
        )
        self._triangle.draw()
        self.draw_calls += 1

        gl.bindFramebuffer(gl.FRAMEBUFFER, None)
        gl.drawBuffers(self._screen_target)
        self._ping_pong = destination

    def _draw_lens(self) -> None:
        gl = self.gl
        gl.disable(gl.BLEND)
        (
            self._lens.use()
            .texture("uVideo", 0, self.video.texture)
            .matrix3("uView", self._matrix_data)
            .scalar("uAspect", self._aspect)
            .scalar("uCamZ", CAMERA_Z)
            .vector2("uCoverScale", self._cover_x, self._cover_y)
            .scalar("uOverscan", OVERSCAN)
            .scalar("uMirror", 1.0 if self.mirror else -1.0)
            .scalar("uDim", 0.88)
            .vector2("uWell", self.well.x, self.well.y)
            .scalar("uWellAlpha", self.well.alpha)
            .scalar("uLensR", self.well.lens_radius)
            .scalar("uHorizonR", self.well.horizon_radius)
            .scalar("uReachR", self.well.reach_radius)
            .scalar("uCollapse", self.well.collapse)
            .scalar("uIntensity", self.intensity)
            .vector3("uRingColor", *RGB.yellow)
        )
        gl.bindVertexArray(self._quad_vertex_array)
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
        self.draw_calls += 1

    def _draw_words(self) -> None:
        gl = self.gl
        if self.glyph_count <= 0:
            self.glyphs_drawn = 0
            return
        self.glyphs_drawn = self.glyph_count
        (
            self._words.use()
            .texture("uState", 0, self._state_texture)
            .texture("uAtlas", 1, self.atlas.texture)
            .matrix3("uView", self._matrix_data)
            .scalar("uAspect", self._aspect)
            .scalar("uCamZ", CAMERA_Z)
            .scalar("uCellUv", self.atlas.cell_uv)
            .scalar("uCellEm", CELL_EM)
            .scalar("uWordScale", self.word_scale)
            .scalar("uStretchSpeed", FIELD.stretch_speed)
            .scalar("uStretchMax", FIELD.stretch_max)
            .vector3("uInk", *RGB.text)
            .vector3("uReject", *RGB.magenta)
            .vector3("uSwallow", *RGB.yellow)
            .scalar("uIntensity", self.intensity)
        )
        gl.bindVertexArray(self._glyph_vertex_array)
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, self.glyph_count)
        self.draw_calls += 1

    def _draw_particles(self) -> None:
        gl = self.gl
        if self.well.alpha < PARTICLE_ALPHA_MIN:
            self.particles_drawn = 0
            return
        count = self._max_particles >> 1 if self.low_power else self._max_particles
        self.particles_drawn = count
        (
            self._particle_draw.use()
            .texture("uPos", 0, self._position_textures[self._ping_pong])
            .texture("uVel", 1, self._velocity_textures[self._ping_pong])
            .texture("uSpawn", 2, self._spawn_texture)
            .matrix3("uView", self._matrix_data)
            .scalar("uAspect", self._aspect)
            .scalar("uCamZ", CAMERA_Z)
            .vector2("uWell", self.well.x, self.well.y)
            .scalar("uSize", 0.0055)
            .scalar("uAlpha", self.well.alpha)
            .scalar("uHorizonR", self.well.horizon_radius)
            .vector3("uCool", *RGB.green)
            .vector3("uHot", *RGB.yellow)
            .scalar("uIntensity", self.intensity)
        )
        gl.bindVertexArray(self._particle_vertex_array)
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count)
        self.draw_calls += 1

    def _draw_pops(self) -> None:
        if self._pops_live == 0:
            return
        gl = self.gl
        (
            self._pop_program.use()
            .matrix3("uView", self._matrix_data)
            .scalar("uAspect", self._aspect)
            .scalar("uCamZ", CAMERA_Z)
            .scalar("uPopSize", 0.19)
            .vector3("uSwallow", *RGB.yellow)
            .vector3("uReject", *RGB.magenta)
            .scalar("uIntensity", self.intensity)
        )
        gl.uniform4fv(self._pop_program.location("uPops"), self._pops_data)
        gl.bindVertexArray(self._quad_vertex_array)
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, MAX_POPS)
        self.draw_calls += 1

    def _bloom(self) -> None:
        gl = self.gl
        gl.disable(gl.BLEND)
        gl.viewport(0, 0, self._bloom_width, self._bloom_height)

        gl.bindFramebuffer(gl.FRAMEBUFFER, self._bloom_framebuffers[0])
        (
            self._bloom_down.use()
            .texture("uScene", 0, self._scene_texture)
            .vector2("uTexel", 1.0 / self._buffer_width, 1.0 / self._buffer_height)
            .scalar("uThreshold", 0.78)
            .scalar("uKnee", 0.32)
        )
        self._triangle.draw()
        self.draw_calls += 1

        gl.bindFramebuffer(gl.FRAMEBUFFER, self._bloom_framebuffers[1])
        (
            self._bloom_blur.use()
            .texture("uSrc", 0, self._bloom_textures[0])
            .vector2("uDir", 1.0 / self._bloom_width, 0.0)
        )
        self._triangle.draw()
        self.draw_calls += 1

        gl.bindFramebuffer(gl.FRAMEBUFFER, self._bloom_framebuffers[0])
        (
            self._bloom_blur.use()
            .texture("uSrc", 0, self._bloom_textures[1])
            .vector2("uDir", 0.0, 1.0 / self._bloom_height)
        )
        self._triangle.draw()
        self.draw_calls += 1

    def _composite(self) -> None:
        gl = self.gl
        gl.bindFramebuffer(gl.FRAMEBUFFER, None)
        gl.viewport(0, 0, self._buffer_width, self._buffer_height)
        (
            self._composite_program.use()
            .texture("uScene", 0, self._scene_texture)
            .texture("uBloom", 1, self._bloom_textures[0])
            .scalar("uBloomAmount", (0.85 if self.low_power else 1.1) * self.intensity)
            .scalar("uAberration", self.view.aberration * 0.02)
            .scalar("uTime", self._time)
            .scalar("uVignette", 0.5)
            .scalar("uFlash", self.view.flash * 0.3)
            .vector3("uFlashColor", self.flash_r, self.flash_g, self.flash_b)
        )
        self._triangle.draw()
        self.draw_calls += 1

    def set_flash_color(self, color: Sequence[float]) -> None:
        self.flash_r = color[0]
        self.flash_g = color[1]
        self.flash_b = color[2]
