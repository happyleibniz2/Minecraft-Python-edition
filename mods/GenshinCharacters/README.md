# Genshin Characters mob mod

An unofficial fan mod that automatically registers every loadable FBX model
copied into `assets/Characters/`, including costume variants: 116 working mob
variants from 96 character directories. Character/costume directories become
spawnable IDs such as `genshin_aether`, `genshin_paimon`, and
`genshin_furina_light`.

All 117 source FBX files are preserved. Xiangling's `New Year's Cheer` FBX is
excluded because the original source file is truncated and Assimp rejects its
block offset; it is the only excluded model.

- Models and all associated assets are local to this mod; the original
  top-level `Characters/` directory is not needed at runtime.
- Loading is lazy: a character is imported only when first spawned.
- Instances of the same variant share one indexed VBO/VertexList and Batch.
- Unit-cube helper meshes are filtered, identical vertices are joined, and
  models are normalized to 1.8 blocks (1.25 for small characters, 1.0 for
  Paimon). The optional per-model scale is constrained to 0.8--1.2.
- Only generated placeholder textures are used by the strict safe renderer.
  `settings.set_fbx_texture_resolution(N)` accepts powers of two from 1 through
  2048; existing renderer instances can apply it with
  `renderer.set_texture_resolution(N)` without rebuilding geometry.

See `ASSET_NOTICE.md` for the third-party asset and affiliation notice.
