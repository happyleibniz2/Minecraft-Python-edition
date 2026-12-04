"""NumPy chunk mesh compilation into consolidated interleaved vertex arrays."""

from dataclasses import dataclass


FLOATS_PER_VERTEX = 12  # position.xyz, color.rgba, texture.uv/block/sky, sway
POSITION_OFFSET = 0
COLOR_OFFSET = 3
TEXCOORD_OFFSET = 7
SWAY_OFFSET = 11
GL_QUADS = 0x0007


@dataclass(frozen=True)
class CompiledRange:
    mode: int
    group: object
    first: int
    count: int
    sway_location: object = None


@dataclass(frozen=True)
class CompiledMesh:
    vertices: object
    ranges: tuple

    @property
    def vertex_count(self):
        return int(self.vertices.shape[0])


class NumpyMeshCompiler:
    """Compile equal-state quad builders with one array per render pass.

    Input builders retain the legacy RenderChunk dictionary shape. Output uses
    float32 rows and coalesces adjacent ranges that share texture/mode/sway state.
    """

    @staticmethod
    def _generic_location(fmt):
        if fmt is None:
            return None
        base = fmt.split("/", 1)[0]
        location, _separator, _rest = base.partition("g")
        return int(location) if location.isdigit() else None

    @classmethod
    def compile(cls, builders):
        import numpy as np

        grouped = {}
        ordered = sorted(
            builders.values(),
            key=lambda builder: (
                id(builder["batch"]), id(builder["texture"]),
                builder["tex_format"], builder["color_format"],
                builder["sway_format"] or "",
            ),
        )
        for builder in ordered:
            vertex_count = len(builder["vertices"]) // 3
            if not vertex_count:
                continue
            grouped.setdefault(builder["batch"], []).append((builder, vertex_count))

        compiled = {}
        for batch, entries in grouped.items():
            total = sum(count for _builder, count in entries)
            vertices = np.zeros((total, FLOATS_PER_VERTEX), dtype=np.float32)
            vertices[:, COLOR_OFFSET + 3] = 1.0
            vertices[:, TEXCOORD_OFFSET + 3] = 1.0  # default full sky
            ranges = []
            first = 0
            for builder, count in entries:
                end = first + count
                vertices[first:end, POSITION_OFFSET:POSITION_OFFSET + 3] = np.asarray(
                    builder["vertices"], dtype=np.float32,
                ).reshape(count, 3)

                color_size = int(builder["color_format"][1])
                colors = np.asarray(builder["colors"], dtype=np.float32).reshape(
                    count, color_size,
                )
                vertices[first:end, COLOR_OFFSET:COLOR_OFFSET + color_size] = colors

                tex_size = int(builder["tex_format"][1])
                texcoords = np.asarray(builder["tex_coords"], dtype=np.float32).reshape(
                    count, tex_size,
                )
                vertices[first:end, TEXCOORD_OFFSET:TEXCOORD_OFFSET + tex_size] = texcoords

                sway_location = cls._generic_location(builder["sway_format"])
                if sway_location is not None:
                    vertices[first:end, SWAY_OFFSET] = np.asarray(
                        builder["sway"], dtype=np.float32,
                    )

                if ranges:
                    previous = ranges[-1]
                    if (previous.group is builder["texture"]
                            and previous.sway_location == sway_location
                            and previous.first + previous.count == first):
                        ranges[-1] = CompiledRange(
                            previous.mode, previous.group, previous.first,
                            previous.count + count, sway_location,
                        )
                    else:
                        ranges.append(CompiledRange(
                            GL_QUADS, builder["texture"], first, count, sway_location,
                        ))
                else:
                    ranges.append(CompiledRange(
                        GL_QUADS, builder["texture"], first, count, sway_location,
                    ))
                first = end
            compiled[batch] = CompiledMesh(vertices, tuple(ranges))
        return compiled


def compile_chunk_builders(builders):
    return NumpyMeshCompiler.compile(builders)


__all__ = [
    "COLOR_OFFSET", "CompiledMesh", "CompiledRange", "FLOATS_PER_VERTEX",
    "NumpyMeshCompiler", "POSITION_OFFSET", "SWAY_OFFSET", "TEXCOORD_OFFSET",
    "compile_chunk_builders",
]
