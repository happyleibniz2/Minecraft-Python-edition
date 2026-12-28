# Minecraft Python Edition
<img width="1518" height="633" alt="image" src="https://github.com/user-attachments/assets/ffbcd271-5f2a-4176-b17f-d795d6011783" />

![Python](https://img.shields.io/badge/python-%233670A0.svg?style=for-the-badge&logo=python&logoColor=ffdd54)
![NumPy](https://img.shields.io/badge/numpy-%23013243.svg?style=for-the-badge&logo=numpy&logoColor=white)
![OpenGL](https://img.shields.io/badge/opengl-%235586A4.svg?style=for-the-badge&logo=opengl&logoColor=white) 
### Minecraft Python Edition is a Minecraft-inspired voxel game written in Python, using Pyglet, PyOpenGL, and NumPy. The project focuses on experimenting with voxel rendering, procedural terrain generation, game physics, entities, and Minecraft-style gameplay systems.

## ✨Features
- Modern animated procedural UI and an installed-mods manager
- Forge-style startup/mod-loading progress and a two-theme world selector
- Custom lamp, sparrow, water bottle, glass bottle, and book-and-quill content
- Engine-native Birds Boids, Naturalist, Envelope, and ProjecT MACH adaptations
- Documented mod SDK, templates, permissions, lazy loading, profiling, and crash quarantine
- NumPy chunk mesh compilation, consolidated VBOs, frustum/occlusion culling, and texture batching
- Adaptive spatial entity indexing, far-mob sleeping, idle physics fast paths,
  cached mob geometry, staggered/vectorized AI, and prioritized block updates
- Asynchronous 16×16×16 sky/block lighting with iterative propagation
- Fixed particle/item/vector pools and loading-aware manual GC control
- Dirty chunk loading

- zombie mob

- cow mob

- sheep mob

- simple zombie ai

- Better water texture

- Better grass texture

- Water physics (sort of)

- Fast terrain generation

- Player mining

- Spectator mode(sort of)

- tnt explosion


## 📸In game screenshots
<img width="1274" height="754" alt="屏幕截图 2026-08-26 075310" src="https://github.com/user-attachments/assets/161883b2-27c2-4fb7-a7f4-bc6a62de4260" />
<img width="1271" height="760" alt="屏幕截图 2026-08-26 075317" src="https://github.com/user-attachments/assets/78d54698-4012-43ab-be1e-e27055eb6f0d" />

### Pre Classic 0.48

<img width="1265" height="754" alt="屏幕截图 2026-08-28 233745" src="https://github.com/user-attachments/assets/fa05e708-d431-4c6c-b606-9b2d4af8ae3f" />
<img width="1264" height="751" alt="屏幕截图 2026-08-28 233627" src="https://github.com/user-attachments/assets/c4d50b3d-7c31-411c-95c0-48b45c18db4b" />
<img width="1268" height="743" alt="屏幕截图 2026-08-28 233757" src="https://github.com/user-attachments/assets/8c5ce4cb-9ace-45b5-8353-0079556be80f" />
<img width="1265" height="744" alt="屏幕截图 2026-08-28 233722" src="https://github.com/user-attachments/assets/a47b5cc4-0488-43b0-ab16-b7b0f77ef92c" />
<img width="1278" height="748" alt="屏幕截图 2026-08-28 233641" src="https://github.com/user-attachments/assets/26b4244f-e480-4553-bca3-ba6ad8ee2968" />

### pre Classic 0.67

<img width="1271" height="755" alt="屏幕截图 2026-08-30 050545" src="https://github.com/user-attachments/assets/0e086401-ed97-4d50-be79-7f2cae2c61e3" />
<img width="1267" height="751" alt="屏幕截图 2026-08-30 050552" src="https://github.com/user-attachments/assets/09338636-22b5-41b9-9896-74825c4e9567" />



## ⚙️ Technical Details

### Rendering
- OpenGL-based 3D rendering with NumPy-compiled, interleaved chunk VBOs
- Textured voxel blocks grouped across chunks by texture state
- First-person and third-person cameras
- Frustum/camera handling and conservative section visibility graphs
- Independent propagated sky/block light computed asynchronously by section

### Modding and interface
- Metadata-only mod discovery and a scrollable Mods menu with dependency/conflict details
- Capability permissions, sandbox guardrails, event budgets, profiling, and crash isolation
- Item metadata, custom item-use/flight/HUD hooks, and versioned per-mod world state
- Declarative content API: 37 schema-validated element kinds (biomes, enchantments,
  recipes, dimensions, tools, advancements, ...) plus custom `/commands`, all rolled
  back with the mod and queryable across mods
- Eased menu transitions, animated controls, and pooled hover/click particles
- Mod API reference and examples in `mods/docs/` and `mods/sdk/`

### Bundled `mods_origin` adaptations
Press **K** in a world to build, dispatch and ride a [Minecraft Transit Railway
line](mods/docs/transit.md). All five transit add-ons use the native MTR mod.
Place local block/item textures and transit packs in [resourcepacks/](resourcepacks/README.md).

The [client mod guide](mods/docs/client-mods.md) covers the new HUD, zoom,
inventory, connected glass, terrain shader packs, character animation, 3D skins
and silent sound-physics captions, plus the EntityCulling/FerriteCore decisions.

Press **Y** to choose an animated **Yes Steve Model** avatar, or open your inventory
and press **/** to search **Just Enough Items**. See the [model-pack and recipe guide](mods/docs/ysm-jei.md).

The [dependency update guide](mods/docs/dependency-update.md) covers Biomes O' Plenty regions,
inventory profiles, held-item lighting, distant terrain, and C2ME streaming.

These Python implementations run directly in the game; no Java/Fabric runtime is
used. They are gameplay adaptations rather than claims of full Java parity:
- [Birds Boids](mods/birds_boids/README.md): 3D flocking, altitude steering,
  forest spawning, animated birds, and feather drops.
- [Naturalist](mods/naturalist/README.md): all 47 wildlife species with shared
  ground/flight/aquatic behavior, natural spawning, loot, capture/release, and saves.
- [Envelope](mods/envelope/README.md): letters, packages, address tags,
  mailboxes, safe timed pigeon delivery/returns, and inbox persistence.
- [ProjecT MACH](mods/projectmach/README.md): collision-substepped powered
  flight, staged thrust/OVERDRIVE, fuel/heat, milestones, and a native HUD.

### World
- Procedurally generated terrain
- Chunk-based world
- Multiple biomes
- Block placement and destruction

### Entities
- Custom mob system
- Zombie entity
- Basic zombie AI
- Entity collision

### Physics
- Player movement
- Gravity
- Jumping
- Sneaking
- Sprinting
- Water interaction

## 📈 Development Progress

- [x] Basic voxel rendering
- [x] Terrain generation
- [x] Block interaction
- [x] Inventory
- [x] Crafting
- [x] Water
- [x] TNT
- [x] Zombie
- [x] Basic mob AI
- [x] Spectator mode
- [x] grass blending 
- [ ] Third-person camera
- [ ] Improved chunk loading
- [ ] More entities
- [ ] Improved physics
- [ ] More world generation



## 🧱Blocks
```
Grass
Dirt
Stone
Bedrock
Sand
Sandstone
Gravel
Coal Ore
Iron Ore
Gold Ore
Redstone Ore
Diamond Ore
Emerald Ore
Oak Log
Oak Leaves
Birch Log (from debug inventory)
Taiga Leaves (mentioned in alpha textures)
Tall Grass (mentioned in alpha textures)
Sapling (drops from leaves)
Cactus (generated in deserts)
Cobblestone (drops from stone)
Oak Planks (crafted from logs)
Crafting Table (crafted from planks)
TNT (from debug inventory, can explode using Oak Log)
Ancient Debris (from debug inventory)
Debug Block (placeholder)
Clouds (rendered in the sky)
Water (fluid, but placed as a block)
Lamp (custom emissive block)
```
## 🧟Mobs
- Zombie, cow, sheep, and sparrow
- Flocking Birds Boids bird, Envelope pigeon, and 47 Naturalist wildlife species
- 116 Genshin character/costume mob variants from 96 character directories,
  provided as the unofficial `GenshinCharacters` mod. All 117 source FBX files
  and 1,080 PNGs are copied into the mod; one corrupt Xiangling costume FBX is
  preserved but not registered. See `mods/GenshinCharacters/ASSET_NOTICE.md`.
- FBX mobs use shared indexed Pyglet VertexList/Batch geometry, lazy Assimp
  loading, voxel-height normalization, and generated placeholder textures.
  Configure their texture size with `settings.set_fbx_texture_resolution(N)`
  (powers of two from 1 through 2048).

## 🎮Keyboard Controls (24 Keys)
### Movement & Actions
W	Move forward

S	Move backward

A	Strafe left

D	Strafe right

Space	Jump / Fly up (spectator) / Double-tap to toggle flight (creative)

LShift	Sneak (prevents falling off edges) / Fly down (spectator & creative flight)

LCtrl	Sprint (run faster)

In **creative** mode, double-tap **Space** to take off and fly; **Space** climbs
and **LShift** descends, and landing never causes fall damage. Leaving creative
or dying always cancels flight. Health slowly regenerates when you are out of
combat (four times faster on **Peaceful**).
### Inventory & UI
E	Open/Close inventory

1 – 9	Select hotbar slot (1–9)

Esc	Pause game / Open game menu

F6	Save the current single-player world. It also autosaves every minute and on exit.
### Debug & Tools
F3	Toggle debug HUD (shows coordinates, biome, FPS, etc.)

F4	Toggle third person — quickly show your character and the surroundings (a built-in model is used until a Yes Steve Model pack is installed)

F5	Cycle camera view (1st person → 3rd person → etc.)

T	Open command input (type /clear or /exit)

P	Toggle spectator mode (free flight, no clipping)

L	Debug: Fill inventory with random blocks (grass, stone, TNT, etc.)

F11	Toggle fullscreen mode

### Mouse Controls (5 Interactions)

Left Click (hold)	Break / mine blocks

Right Click	Place blocks / Open crafting table / Interact

Scroll Up	Cycle to previous hotbar slot

Scroll Down	Cycle to next hotbar slot

Mouse Movement	Look around (camera rotation)

## 🖥️ Performance

Performance depends heavily on render distance, terrain complexity,
visible blocks, entities, and hardware.

The project is actively being optimized, with a focus on:

- Chunk loading
- Terrain generation
- OpenGL rendering
- Block rendering
- Entity rendering
- Frame-rate consistency

The automated headless suite renders 100 frames per renderer and asserts an
average frame time below 33 ms.

### Terrain generation: 1 ms target

The unit here is one **4×384×4 terrain chunk** (6,144 block IDs). On the test
machine the warmed Numba worker averaged **0.61 ms**, with **0.85 ms p95** over
288 distinct origins on three seeds. First use includes JIT compilation; later
processes can reuse its disk cache. Without Numba the same worlds use the NumPy
generator. The fixtures compare whole chunk volumes, including decoration at
chunk borders, with their pre-optimization bytes.

Install `requirements.txt` to enable the accelerated worker on supported CPython
versions. To measure it on your machine, without creating a window or playing audio:

```bash
python bench.py --chunks --backend numba --check-ms 1
python -m unittest tests.test_terrain_replay
```

The benchmark times complete worker volumes and reports startup separately.
During gameplay the main thread also polls the worker, installs blocks and
queues lighting under a **soft 1 ms budget** per streaming call. The replay
exercises this separately: the player runs and jumps across chunk boundaries,
places and mines a block, meshes terrain up to the GPU upload, and saves and
reloads a partially published chunk. It uses no display or audio backend.

## 🎨 Interface

The GUI is implemented with native pyglet 2.x batches, sprites, labels, and
shapes; it does not use a pygame-style drawing layer. Three styles are
available and can be switched at runtime without restarting the game:

| Style | Description |
| --- | --- |
| `original` | Default look matching the original game assets |
| `dark` | Dark neutral panels and subdued text |
| `contrast` | High-contrast panels and bright borders |

Singleplayer opens a save-slot world selector. Use **Settings → UI Settings →
World Menu** to switch between the default **Minecraft** style and the animated
**Modern** style; the choice is saved in `gui/options.json`.

Chests now store 27 stacks each. Craft one from eight oak planks at a table and
right-click to open it. See [world saves and recovery](docs/world-checkpoints.md)
for what survives quitting, how automatic backups work, and gameplay performance measurements.

## 🚀 Installation

### Requirements

* Python 3.8–3.12 recommended (This game is developed in Python 3.12)
* Windows 10+ (the headless tests use an invisible WGL context)
* OpenGL-compatible graphics hardware

Install the required Python packages:

```bash
pip install -r requirements.txt
```

Or install them manually:

```bash
pip install "PyOpenGL>=3.1.7,<4" pyglet==2.1.19 "numpy>=1.22" "cryptography>=41"
```

### Running the Game

Clone the repository:

```bash
git clone https://github.com/happyleibniz2/Minecraft-Python-edition.git
cd Minecraft-Python-edition
```

Then start the game:

```bash
python start.py
```

Set `MINECRAFT_HEADLESS=1` to run the game logic with an invisible window and
no audio initialization (useful for automation and CI).

Do not use the included `run.bat` on Windows.

## 🧪 Automated Tests

Install the test dependencies:

```bash
pip install -r requirements-test.txt
```

Run the suite with pytest:

```bash
python -m pytest tests/ -v
```

Or run the standalone runner, which writes all output to
`test_output/test_log.txt`:

```bash
python tests/run_all.py
```

For the stricter engine-overhaul suite (no Pyglet window, no display-backed GL
context, no audio, and no external image initialization), run:

```bash
python tests/strict_headless.py
```

This covers the mod manager/SDK safety rules, all four bundled mod adaptations,
47 wildlife factories, boid/flight/mail physics, exact metadata round trips,
procedural UI/animations, NumPy mesh/visibility logic, adaptive spatial/AI/block
schedulers, asynchronous lighting, memory pools, and GC policy.

The headless tests never create a visible window and never initialize audio.
They cover GUI smoke/screenshots/style switching, widget and modal state,
shader compile/link/GL-error checks, generated-world terrain and lighting,
gameplay mechanics, and 100-frame performance. Screenshots and logs are saved
under `test_output/`.

The FBX-specific harness is stricter: it creates no Pyglet window at all, keeps
`pyglet.options['headless'] = True`, blocks external image loads, renders one
frame with a generated 4x4 placeholder, and prints vertex/index counts and
local/world bounding boxes:

```bash
python tests/fbx_harness.py
python -m unittest tests.test_fbx_renderer_headless -v
```

---

## 📜 License

This project is licensed under the **MIT License**.

See the [`LICENSE`](LICENSE) file for the full license text.

Minecraft is a trademark of Mojang Studios. This project is an independent, fan-made Minecraft-inspired project and is not affiliated with or endorsed by Mojang Studios or Microsoft.
