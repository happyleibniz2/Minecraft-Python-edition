"""Fast FBX loading through the project's Assimp DLL and ``ctypes``.

This is the shared engine version of ``mods/Paimon/fbx_loader.py`` and
``mods/Vesna/fbx_loader.py``. It corrects their omitted ``mColors`` field,
reads real faces/material indices, releases imports on every path, and enables
Assimp's indexed-mesh and vertex-cache optimizations.
"""

import ctypes
import os
from pathlib import Path

import numpy as np

_DLL = None
DLL_PATH = Path(__file__).resolve().parents[2] / "assimp-vc143-mt.dll"

# aiProcess_JoinIdenticalVertices | aiProcess_Triangulate |
# aiProcess_RemoveComponent | aiProcess_GenSmoothNormals |
# aiProcess_ImproveCacheLocality | aiProcess_OptimizeMeshes
DEFAULT_FLAGS = 0x000002 | 0x000008 | 0x000010 | 0x000040 | 0x000800 | 0x200000


class Vec3(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float), ("z", ctypes.c_float)]


Vec3P = ctypes.POINTER(Vec3)


class Face(ctypes.Structure):
    _fields_ = [
        ("mNumIndices", ctypes.c_uint),
        ("_pad", ctypes.c_uint),
        ("mIndices", ctypes.POINTER(ctypes.c_uint)),
    ]


class Mesh(ctypes.Structure):
    _fields_ = [
        ("mPrimitiveTypes", ctypes.c_uint),
        ("mNumVertices", ctypes.c_uint),
        ("mNumFaces", ctypes.c_uint),
        ("_pad0", ctypes.c_uint),
        ("mVertices", Vec3P),
        ("mNormals", Vec3P),
        ("mTangents", Vec3P),
        ("mBitangents", Vec3P),
        ("mTextureCoords", Vec3P * 8),
        # The original mod loaders omitted these eight pointers. Every field
        # after them (faces, bones and material index) was therefore misaligned.
        ("mColors", ctypes.c_void_p * 8),
        ("mNumUVComponents", ctypes.c_uint * 8),
        ("mFaces", ctypes.POINTER(Face)),
        ("mNumBones", ctypes.c_uint),
        ("_pad1", ctypes.c_uint),
        ("mBones", ctypes.c_void_p),
        ("mMaterialIndex", ctypes.c_uint),
    ]


class Scene(ctypes.Structure):
    _fields_ = [
        ("mFlags", ctypes.c_uint), ("_p0", ctypes.c_uint),
        ("mRootNode", ctypes.c_void_p),
        ("mNumMeshes", ctypes.c_uint), ("_p1", ctypes.c_uint),
        ("mMeshes", ctypes.POINTER(ctypes.POINTER(Mesh))),
        ("mNumMaterials", ctypes.c_uint), ("_p2", ctypes.c_uint),
        ("mMaterials", ctypes.c_void_p),
    ]


def _get_dll():
    global _DLL
    if _DLL is None:
        if not DLL_PATH.is_file():
            raise FileNotFoundError(f"Assimp DLL not found: {DLL_PATH}")
        dll = ctypes.CDLL(str(DLL_PATH))
        dll.aiImportFile.restype = ctypes.POINTER(Scene)
        dll.aiImportFile.argtypes = [ctypes.c_char_p, ctypes.c_uint]
        dll.aiImportFileFromMemory.restype = ctypes.POINTER(Scene)
        dll.aiImportFileFromMemory.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_char_p]
        dll.aiReleaseImport.restype = None
        dll.aiReleaseImport.argtypes = [ctypes.POINTER(Scene)]
        dll.aiGetErrorString.restype = ctypes.c_char_p
        dll.aiGetErrorString.argtypes = []
        _DLL = dll
    return _DLL


def _vectors(pointer, count, columns=3):
    """Copy Assimp vectors before their owning scene is released."""
    values = np.ctypeslib.as_array(pointer, (count,))
    result = np.column_stack([values[axis] for axis in ("x", "y", "z")[:columns]])
    return np.ascontiguousarray(result, dtype=np.float32)


def _face_indices(mesh, vertex_count):
    if not mesh.mFaces:
        if mesh.mNumFaces and vertex_count != mesh.mNumFaces * 3:
            raise RuntimeError(
                "Indexed Assimp mesh has no accessible face array; use DEFAULT_FLAGS"
            )
        count = vertex_count - vertex_count % 3
        return np.arange(count, dtype=np.uint32)

    # Triangulation is requested at import.  The fan fallback keeps this safe
    # for callers that override flags and for the occasional polygonal face.
    values = []
    extend = values.extend
    for face_index in range(mesh.mNumFaces):
        face = mesh.mFaces[face_index]
        count = int(face.mNumIndices)
        if count < 3 or not face.mIndices:
            continue
        if count == 3:
            extend((face.mIndices[0], face.mIndices[1], face.mIndices[2]))
            continue
        first = int(face.mIndices[0])
        for index in range(1, count - 1):
            extend((first, face.mIndices[index], face.mIndices[index + 1]))
    indices = np.asarray(values, dtype=np.uint32)
    if indices.size and int(indices.max()) >= vertex_count:
        raise RuntimeError("Assimp returned an out-of-range FBX face index")
    return indices


def load_fbx(path, flags=DEFAULT_FLAGS):
    """Return mesh dictionaries with float32 vertices/normals/UVs and indices.

    No image or texture files are opened.  NumPy arrays own their data, so the
    returned dictionaries remain valid after Assimp releases the scene.
    """
    dll = _get_dll()
    filename = os.path.abspath(os.fspath(path))
    scene_pointer = dll.aiImportFile(os.fsencode(filename), int(flags))
    return _copy_scene(dll, scene_pointer, filename)


def load_fbx_bytes(data, flags=DEFAULT_FLAGS):
    """Import an FBX asset from a pack without extracting it or loading textures."""
    dll = _get_dll()
    scene_pointer = dll.aiImportFileFromMemory(data,len(data),int(flags),b'fbx')
    return _copy_scene(dll, scene_pointer, 'packed FBX')


def _copy_scene(dll, scene_pointer, filename):
    if not scene_pointer:
        error = dll.aiGetErrorString()
        detail = error.decode("utf-8", errors="replace") if error else "unknown error"
        raise RuntimeError(f"Assimp could not import {filename}: {detail}")

    try:
        scene = scene_pointer.contents
        meshes = []
        for index in range(scene.mNumMeshes):
            mesh = scene.mMeshes[index].contents
            vertex_count = int(mesh.mNumVertices)
            if vertex_count <= 0 or not mesh.mVertices:
                continue
            vertices = _vectors(mesh.mVertices, vertex_count)
            normals = _vectors(mesh.mNormals, vertex_count) if mesh.mNormals else None
            uvs = (
                _vectors(mesh.mTextureCoords[0], vertex_count, columns=2)
                if mesh.mTextureCoords[0] else None
            )
            meshes.append({
                "vertices": vertices,
                "normals": normals,
                "uvs": uvs,
                "indices": _face_indices(mesh, vertex_count),
                "indexed": bool(mesh.mFaces),
                "num_vertices": vertex_count,
                "num_faces": int(mesh.mNumFaces),
                "material_index": int(mesh.mMaterialIndex),
            })
        return meshes
    finally:
        dll.aiReleaseImport(scene_pointer)
