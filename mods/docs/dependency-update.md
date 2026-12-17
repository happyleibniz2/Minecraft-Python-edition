# Dependency update: controls, integrations and source evidence

The ten JARs in this update are represented in the **Mods** menu. Libraries load before their dependents and unloading a library also unloads its dependents. These are native integrations: the game does not need Java to run them. The original JARs target different Minecraft versions (including C2ME for 26.2 and several mods for 26.4); this test is of the Python game, not a Fabric installation.

## Playing

* **Biomes O' Plenty:** explore newly generated overworld terrain. Examples for seed **7331**: lavender field at **X −512, Z −384**, redwood forest at **−512, −288**, and volcanic plains at **−448, −384**. Existing saved blocks are not regenerated. Blocks keep their IDs when a provider is disabled and the world is re-saved. The supplied BOP JAR provides local artwork if present; without it the same IDs use native fallback textures.
* **Inventory Profiles Next:** in the inventory or crafting table, **Ctrl+S** sorts backpack storage, **Ctrl+L** locks/unlocks the hovered player slot (gold marker). **Ctrl+Shift+1/2/3** saves a hotbar layout, **Ctrl+1/2/3** equips it from the stacks actually available. Empty profile slots are wildcards. When the selected stack runs out during play, a matching backpack stack refills it. Locks apply to IPN operations, not manual clicks. Layouts and locks are per world.
* **LambDynamicLights:** enable **Shaders** and **Dynamic Lighting**, hold a torch, or drop a glowing item. Light follows the source; a water-sensitive torch stops emitting when submerged. The Original and Anime terrain shaders support it. An external Iris terrain program must implement its own lighting.
* **Distant Horizons:** **F8** toggles the distant terrain layer. The world surface is drawn out to roughly **512 blocks**, with coarser geometry farther away. Distant tiles are visual; they do not spawn mobs, generate playable chunks, or enter world saves.
* **C2ME:** automatic. Launch normally with `start.py` to use the process-pool path. Gameplay terrain streaming can prefetch three queued volumes ahead. Unsafe-to-spawn entrypoints keep the existing in-process fallback. No throughput multiplier is claimed.

## What is backed by the supplied code

| Archive | Evidence read | Native implementation and scope |
| --- | --- | --- |
| Fabric API | `EventFactory`, `ArrayBackedEvent.register`, lifecycle and registry modules | `mods/fabric_api` maps client events, content registration and world providers onto the game's owner-tracked registries. It is not a loader for Java mods or a port of every Fabric API module. |
| Fabric Language Kotlin | `KotlinAdapter.create` splits `Class::member`; the older `KotlinLanguageAdapter.createInstance` distinguishes singleton and class creation. IPN and libIPN use named client entrypoints. | `mods/fabric_language_kotlin` resolves explicitly bound Python equivalents; libIPN and IPN use it for their native entrypoints. Kotlin bytecode, reflection and coroutines are not executed. |
| GlitchCore | `EventManager.addListener/fire`: ordered, exact-event-class listeners; cancellation stops dispatch. `BiomesOPlentyFabric.onInitialize` is a GlitchCore entrypoint. | Typed event dispatcher with cancellation and automatic listener removal. BOP registers world generation through it. No NeoForge networking or general Java config syncing. |
| TerraBlender | `Regions.register/remove`, `Region`, `InitialLayer` and `TerraBlenderConfig.load`: independent weighted regions, with default overworld weight 10. | Per-scene weighted region registry with a deterministic native region map; registration changes invalidate sampled biomes. The exact upstream noise-layer stack and non-overworld dimensions aren't emulated. |
| Biomes O' Plenty | `ModBiomes`, `GenerationConfig`, `BOPOverworldBiomeBuilder` and the secondary and rare builders; JAR `worldgen/biome` JSON. | Imports 68 biome definitions and 22 climate tables. Overworld generation uses middle, plateau, beach and rare mappings, upstream temperature/humidity bins, variant fallback and region weights **10:8:2**. Grass/water colors use the biome data. Trees, surface replacements and decoration density are local approximations; the 68 records are not a claim that every biome, block or feature is generated. `tools/import_biome_rules.py` reproduces the data. |
| libIPN | Kotlin client entrypoint, slot accessors and keybinding classes in `org.anti_ad.mc.common` / `.alias`. | Maps container IDs to backing player slots and decodes modified shortcuts; shared with IPN. No Kotlin widget toolkit. |
| Inventory Profiles Next | `LockSlotsHandler`, `ProfileSwitchHandler.applyProfile`, `AutoRefillHandler`, `MutableItemStack` and sorting settings. | Sort/merge, slot protection, refill and three saved hotbar layouts. Stack metadata and detached tool wear travel with the item. These shortcuts and profile format are native; no upstream rule-language parser, armor profiles or server click automation. |
| C2ME | `SchedulingManager.getPriority` and Chebyshev-distance calculation in the embedded base module. | Distance-prioritized, bounded prefetch on the existing chunk executor. Queued work is reused and stale work is cancelled or discarded. Only the owning world publishes volumes. Java mixins, serializers and native math patches are not installed. |
| Distant Horizons | `DhSectionPos.getDetailLevelWidthInBlocks` and `LodQuadTree.calcExpectedDetailLevel` use powers of two and distance-dependent detail. | Incrementally builds a surface quadtree from the same world seed and draws it in both render styles. No distant multiplayer protocol, SQLite column cache, or detailed representation of distant player edits. |
| LambDynamicLights | `ItemLightSources.getLuminance`, `SpatialLookupEntry.lightAtPos`, `DynamicLightingEngine.getDynamicLightLevel`, and packaged item rules. | Computes the strongest light with the upstream **15 levels per 7.75 blocks** falloff. Uploads at most eight nearby held/dropped sources to shaders. No permanent block lights, remeshing, or saved light sources. Specialized particle/entity behaviors are outside this subset. |

Fabric and Kotlin cover the facilities used by these native clients. This snapshot does not contain every dependency ever declared by older Java mods; for example it does not supply Tianjin's Filters JAR. Existing independently implemented Python ports remain available without those Java runtimes.

## Reproduce the checks

```powershell
$env:PYTHONPATH = "$pwd\.test_deps;$pwd"
python -B tools/check_mod_sources.py
python -B tests/strict_headless.py
python -B tests/run_all.py
python -B -m tests.verify_added_content
```

The strict tests exercise the real mod manager, region dependency unload during partial chunk publication, inventory operations and save/load, prefetch reuse/cancellation, moving light falloff and LOD without any device. The GL replay checks pixel changes for a held and submerged torch and for horizon geometry with the near plane set beyond 120 blocks. See `test_output/added_content_gl.json`. Full unittest discovery also includes third-party Genshin FBX asset tests; this checkout contains the installation instructions but no `mods/GenshinCharacters/assets/Characters/` models.

| Recorded run | Result |
| --- | --- |
| Recovery verifier | 209 archive hashes checked; all 19,718 class entries mapped. |
| Strict zero-window suite | 146 passed, 1 optional reference-JAR test skipped (the earlier YSM JAR is absent). |
| Invisible OpenGL replay | All eight stages passed with 32 mods loaded and audio disabled. The distant-terrain-only draw changed 43,546 pixels beyond 120 blocks. On the lighting fixture, mean brightness rose from 0.21 to 94.75 with a held torch and returned to 0.21 when submerged. |
| Full unittest discovery | 340 total: 314 passed, 24 skipped, 1 failure, 1 error. The two non-passing tests are `FBXRendererHeadlessTests.test_mod_discovers_self_contained_character_assets` (0 of 117 model files present) and `test_load_placeholder_render_frame_and_verify_geometry` (Aether FBX missing). |
