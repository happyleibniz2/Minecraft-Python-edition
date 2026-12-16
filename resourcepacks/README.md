# Resource packs

Put a pack directory or `.zip` here and restart the game. `pack.mcmeta` must
be at its root, beside `assets/` (no extra wrapper folder inside a ZIP).
The engine reads assets directly; packs don't run code and aren't extracted.

For example, `MyPack/assets/minecraft/textures/block/stone.png` replaces the
stone block and its inventory icon. `MyPack/pack.mcmeta` could contain:

```json
{"pack":{"pack_format":34,"description":"My station pack"}}
```

By default all valid packs are enabled in filename order, with the **last
pack winning**. To select/order packs explicitly, create `enabled.json` here:

```json
["Common textures", "My railway.zip"]
```

Supported content includes PNGs for existing block/item textures and MTR rail,
vehicle, sign and scenery assets. Use `assets/mtr/mtr_custom_resources.json`
to add MTR content or override an ID. Resource IDs such as
`metro:models/car.obj` refer to `assets/metro/models/car.obj`. The pack-format
number isn't a promise of general Java Edition feature compatibility. Shader
packs still belong in `shaderpacks/`; Python mods still belong in `mods/`.
See the [transit guide](../mods/docs/transit.md) for a rolling-stock example.
