"""Pyglet Shader/Batch renderer for Assimp FBX meshes.

Geometry is loaded lazily, normalized to voxel scale, indexed, and shared by
all instances of the same character.  The safe renderer deliberately uses a
procedural placeholder texture only: no external image/texture is read.
"""

import ctypes
import math
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyglet

pyglet.options["shadow_window"] = False
pyglet.options["audio"] = ("silent",)

from OpenGL.GL import GL_MODELVIEW_MATRIX, GL_PROJECTION_MATRIX, glGetFloatv
from pyglet.gl import (
    GL_CURRENT_PROGRAM,
    GL_FALSE,
    GL_FLOAT,
    GL_LINEAR,
    GL_NEAREST,
    GL_REPEAT,
    GL_TEXTURE_2D,
    GL_TEXTURE_MAG_FILTER,
    GL_TEXTURE_MIN_FILTER,
    GL_TEXTURE_WRAP_S,
    GL_TEXTURE_WRAP_T,
    GL_TRIANGLES,
    GLfloat,
    GLint,
    glBindTexture,
    glGetIntegerv,
    glGetUniformLocation,
    glTexParameteri,
    glUniformMatrix4fv,
    glUseProgram,
)
from pyglet.graphics import Batch, TextureGroup
from pyglet.graphics.shader import Shader, ShaderProgram

from game.renderer.static_models import load_mesh_file


VERTEX_SHADER = """
#version 330 core
in vec3 position;
in vec3 normals;
in vec2 tex_coords;

uniform mat4 model;
uniform mat4 view;
uniform mat4 projection;

out vec3 vertex_normal;
out vec2 vertex_uv;

void main()
{
    gl_Position = projection * view * model * vec4(position, 1.0);
    vertex_normal = normalize(mat3(model) * normals);
    vertex_uv = tex_coords;
}
"""

FRAGMENT_SHADER = """
#version 330 core
uniform sampler2D diffuse_texture;

in vec3 vertex_normal;
in vec2 vertex_uv;
out vec4 frag_color;

void main()
{
    vec4 texel = texture(diffuse_texture, vertex_uv);
    if (texel.a < 0.05) discard;
    vec3 light_direction = normalize(vec3(0.35, 0.85, 0.30));
    float diffuse = abs(dot(normalize(vertex_normal), light_direction));
    float illumination = 0.68 + 0.32 * diffuse;
    frag_color = vec4(texel.rgb * illumination, texel.a);
}
"""


@dataclass
class FBXAsset:
    """One static GPU mesh shared by any number of placed mob instances."""

    path: str
    batch: Batch
    vertex_list: object
    vertex_count: int
    source_vertex_count: int
    index_count: int
    bounding_box: tuple
    normalization_scale: float
    mesh_count: int
    skipped_helper_meshes: int

    @property
    def triangle_count(self):
        return self.index_count // 3

    def world_bounds(self, position=(0.0, 0.0, 0.0)):
        x, y, z = position
        bounds = self.bounding_box
        return (
            bounds[0] + x, bounds[1] + y, bounds[2] + z,
            bounds[3] + x, bounds[4] + y, bounds[5] + z,
        )


@lru_cache(maxsize=4)
def _load_fbx_cached(filename):
    """Bound CPU memory while retaining the most recently spawned models."""
    return load_mesh_file(filename)


def _is_unit_helper(vertices):
    """Filter Assimp's unit-cube collision/bone helper meshes."""
    minimum = vertices.min(axis=0)
    maximum = vertices.max(axis=0)
    return bool(
        np.all(np.abs(minimum + 0.5) <= 0.0001)
        and np.all(np.abs(maximum - 0.5) <= 0.0001)
    )


def prepare_fbx_meshes(meshes, target_height=1.8, scale=1.0):
    """Merge/filter meshes and return normalized, interop-ready NumPy arrays.

    The model is centred on X/Z, its feet are placed at Y=0, and its height is
    ``target_height``.  ``scale`` is intentionally constrained to 0.8--1.2 so
    human models remain close to Minecraft's voxel proportions.
    """
    if not meshes:
        raise ValueError("FBX contains no vertex meshes")
    target_height = float(target_height)
    if not math.isfinite(target_height) or target_height <= 0:
        raise ValueError("target_height must be a positive finite number")
    scale = max(0.8, min(1.2, float(scale)))

    source_vertex_count = sum(int(mesh["num_vertices"]) for mesh in meshes)
    visible = []
    skipped = 0
    for mesh in meshes:
        vertices = np.asarray(mesh["vertices"], dtype=np.float32)
        if vertices.size and _is_unit_helper(vertices):
            skipped += 1
        else:
            visible.append(mesh)
    if not visible:  # Never reject a legitimately cube-only custom model.
        visible = list(meshes)
        skipped = 0

    selected = []
    minimum = np.full(3, np.inf, dtype=np.float32)
    maximum = np.full(3, -np.inf, dtype=np.float32)
    for mesh in visible:
        vertices = np.ascontiguousarray(mesh["vertices"], dtype=np.float32)
        count = len(vertices)
        if count == 0:
            continue
        indices = np.asarray(mesh.get("indices", ()), dtype=np.uint32).reshape(-1)
        if indices.size == 0:
            continue
        normals = mesh.get("normals")
        if normals is None:
            normals = np.tile(np.array((0.0, 1.0, 0.0), dtype=np.float32), (count, 1))
        else:
            normals = np.ascontiguousarray(normals, dtype=np.float32)
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = np.divide(
            normals, lengths, out=np.zeros_like(normals), where=lengths > 1e-12
        )
        uvs = mesh.get("uvs")
        if uvs is None:
            uvs = np.zeros((count, 2), dtype=np.float32)
        else:
            uvs = np.ascontiguousarray(uvs, dtype=np.float32)

        if not mesh.get("indexed", False):
            # Compatibility fallback for loaders that expose triangle soup.
            # Normal imports are already compacted by Assimp and skip this sort.
            attributes = np.concatenate((vertices, normals, uvs), axis=1)
            unique, inverse = np.unique(attributes, axis=0, return_inverse=True)
            inverse = inverse.reshape(-1).astype(np.uint32, copy=False)
            vertices = np.ascontiguousarray(unique[:, :3], dtype=np.float32)
            normals = np.ascontiguousarray(unique[:, 3:6], dtype=np.float32)
            uvs = np.ascontiguousarray(unique[:, 6:8], dtype=np.float32)
            indices = np.ascontiguousarray(inverse[indices], dtype=np.uint32)
        selected.append((vertices, normals, uvs, indices))
        minimum = np.minimum(minimum, vertices.min(axis=0))
        maximum = np.maximum(maximum, vertices.max(axis=0))

    if not selected:
        raise ValueError("FBX contains no indexed triangle geometry")
    raw_height = float(maximum[1] - minimum[1])
    if not math.isfinite(raw_height) or raw_height <= 1e-8:
        raise ValueError("FBX model has no usable vertical extent")
    normalization_scale = target_height / raw_height * scale
    centre = (minimum + maximum) * 0.5

    positions_out = []
    normals_out = []
    uvs_out = []
    indices_out = []
    offset = 0
    for vertices, normals, uvs, indices in selected:
        vertices = vertices.copy()
        vertices[:, 0] -= centre[0]
        vertices[:, 1] -= minimum[1]
        vertices[:, 2] -= centre[2]
        vertices *= normalization_scale
        positions_out.append(vertices)
        normals_out.append(normals)
        uvs_out.append(uvs)
        indices_out.append(indices + offset)
        offset += len(vertices)

    positions = np.ascontiguousarray(np.concatenate(positions_out), dtype=np.float32)
    bounds_min = positions.min(axis=0)
    bounds_max = positions.max(axis=0)
    return {
        "positions": positions,
        "normals": np.ascontiguousarray(np.concatenate(normals_out), dtype=np.float32),
        "uvs": np.ascontiguousarray(np.concatenate(uvs_out), dtype=np.float32),
        "indices": np.ascontiguousarray(np.concatenate(indices_out), dtype=np.uint32),
        "bounding_box": tuple(float(value) for value in (*bounds_min, *bounds_max)),
        "source_vertex_count": source_vertex_count,
        "normalization_scale": float(normalization_scale),
        "mesh_count": len(selected),
        "skipped_helper_meshes": skipped,
    }


def _placeholder_image(resolution):
    """Build a neutral checker entirely in memory; no decoder/file access."""
    resolution = int(resolution)
    tile = max(1, resolution // 4)
    axis = np.arange(resolution, dtype=np.int64) // tile
    checker = (axis[:, None] + axis[None, :]) & 1
    pixels = np.empty((resolution, resolution, 4), dtype=np.uint8)
    pixels[..., :3] = 238
    pixels[..., 3] = 255
    pixels[checker == 1, :3] = 198
    return pyglet.image.ImageData(
        resolution, resolution, "RGBA", pixels.tobytes(), pitch=resolution * 4
    )


class FBXRenderer:
    """Own a shader, placeholder texture, and lazily cached character batches."""

    def __init__(self, texture_resolution=None):
        if texture_resolution is None:
            import settings
            texture_resolution = settings.FBX_TEXTURE_RESOLUTION
        self.texture_resolution = int(texture_resolution)
        if self.texture_resolution <= 0:
            raise ValueError("texture_resolution must be positive")
        self.program = ShaderProgram(
            Shader(VERTEX_SHADER, "vertex"),
            Shader(FRAGMENT_SHADER, "fragment"),
        )
        self._locations = {
            name: glGetUniformLocation(self.program.id, name.encode("ascii"))
            for name in ("model", "view", "projection")
        }
        self._model_matrix = (GLfloat * 16)()
        self._view_matrix = (GLfloat * 16)()
        self._projection_matrix = (GLfloat * 16)()
        self._assets = {}
        self._placeholder = None
        self.texture = None
        self.texture_group = None
        self.set_texture_resolution(self.texture_resolution)

    def set_texture_resolution(self, resolution):
        """Recreate the shared procedural texture without rebuilding geometry."""
        resolution = int(resolution)
        if resolution <= 0:
            raise ValueError("texture resolution must be positive")
        image = _placeholder_image(resolution)
        texture = image.get_texture()
        glBindTexture(GL_TEXTURE_2D, texture.id)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT)
        old_texture = self.texture
        self._placeholder = image
        self.texture = texture
        self.texture_resolution = resolution
        if self.texture_group is None:
            self.texture_group = TextureGroup(texture)
        else:
            # Existing batches retain this group, so changes take effect on the
            # next draw without reallocating any VertexList or VBO.
            self.texture_group.texture = texture
        if old_texture is not None:
            old_texture.delete()

    def load(self, path, target_height=1.8, scale=1.0):
        """Load/cache a model and return its shared static :class:`FBXAsset`."""
        filename = str(Path(path).resolve())
        key = (filename, float(target_height), float(scale))
        cached = self._assets.get(key)
        if cached is not None:
            return cached
        data = prepare_fbx_meshes(
            _load_fbx_cached(filename), target_height=target_height, scale=scale
        )
        count = len(data["positions"])
        indices = data["indices"]
        if len(indices) % 3:
            raise ValueError("FBX triangle index count is not divisible by three")
        batch = Batch()
        vertex_list = self.program.vertex_list_indexed(
            count,
            GL_TRIANGLES,
            indices,
            batch=batch,
            group=self.texture_group,
            position=("f", data["positions"].reshape(-1)),
            normals=("f", data["normals"].reshape(-1)),
            tex_coords=("f", data["uvs"].reshape(-1)),
        )
        asset = FBXAsset(
            path=filename,
            batch=batch,
            vertex_list=vertex_list,
            vertex_count=count,
            source_vertex_count=data["source_vertex_count"],
            index_count=len(indices),
            bounding_box=data["bounding_box"],
            normalization_scale=data["normalization_scale"],
            mesh_count=data["mesh_count"],
            skipped_helper_meshes=data["skipped_helper_meshes"],
        )
        self._assets[key] = asset
        return asset

    def draw_at(self, asset, x, y, z, yaw=0.0, scale=1.0):
        """Place a cached asset at ``(x, y, z)`` and draw it in one batch call.

        ``yaw`` is in degrees.  The current legacy camera matrices are copied
        into Pyglet's shader so this coexists with the game's voxel renderer.
        """
        if not isinstance(asset, FBXAsset):
            asset = self.load(asset)
        with self.placements() as draw:
            draw(asset.batch, x,y,z, yaw, scale)

    def static_batch(self, parts):
        """Upload authored, metre-scale geometry using the same shader as FBX mobs."""
        batch, lists = Batch(), []
        try:
            for mesh, group in parts:
                lists.append(self.program.vertex_list_indexed(len(mesh.vertices), GL_TRIANGLES,
                    mesh.indices, batch=batch, group=group or self.texture_group,
                    position=('f',mesh.vertices.ravel()), normals=('f',mesh.normals.ravel()),
                    tex_coords=('f',mesh.uvs.ravel())))
        except Exception:
            for v in lists: v.delete()
            raise
        return batch, lists

    @contextmanager
    def placements(self):
        """Share camera uniforms across a pass of instanced static placements."""
        glGetFloatv(GL_MODELVIEW_MATRIX, self._view_matrix)
        glGetFloatv(GL_PROJECTION_MATRIX, self._projection_matrix)
        previous = GLint()
        glGetIntegerv(GL_CURRENT_PROGRAM, ctypes.byref(previous))
        self.program.use()
        try:
            for name, values in (("view", self._view_matrix), ("projection", self._projection_matrix)):
                if self._locations[name] >= 0:
                    glUniformMatrix4fv(self._locations[name], 1, GL_FALSE, values)
            yield self._place
        finally:
            glUseProgram(previous.value)

    def _place(self, batch, x,y,z, yaw=0., scale=1., pitch=0., stretch=1., roll=0., offset=None):
        angle = math.radians(float(yaw))
        cosine = math.cos(angle) * float(scale)
        sine = math.sin(angle) * float(scale)
        size = float(scale)
        model = self._model_matrix
        cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
        model[:] = (
            cosine, 0.0, -sine, 0.0,
            -sine*sp, size*cp, -cosine*sp, 0.0,
            sine*cp*stretch, size*sp*stretch, cosine*cp*stretch, 0.0,
            float(x), float(y), float(z), 1.0,
        )
        if roll:
            cr,sr=math.cos(math.radians(roll)),math.sin(math.radians(roll))
            for i in range(3):
                right,up=model[i],model[4+i]
                model[i]=cr*right+sr*up; model[4+i]=cr*up-sr*right
        if offset is not None:
            # Door motion is in the car frame, including on grades, curves
            # and the return trip. Transform the offset with the same basis.
            dx,dy,dz=offset
            for i in range(3): model[12+i]+=dx*model[i]+dy*model[4+i]+dz*model[8+i]
        glUniformMatrix4fv(self._locations['model'], 1, GL_FALSE, model)
        batch.draw()

    def close(self):
        """Delete GPU resources while their creating context is current."""
        for asset in self._assets.values():
            asset.vertex_list.delete()
        self._assets.clear()
        if self.texture is not None:
            self.texture.delete()
            self.texture = None
        self._placeholder = None
        self.texture_group = None
        delete_program = getattr(self.program, "delete", None)
        if delete_program is not None:
            delete_program()
