# Single-player world checkpoints

Press **F6** to quick-save, including from an open inventory or the pause menu. The game also takes a checkpoint about every **60 seconds** in an active world. It waits briefly for a partly published terrain chunk to finish, or finishes that chunk before capturing. It does not wait for unstarted terrain jobs. Save-and-quit and closing the window wait for the **latest** state, including edits made during an earlier autosave. If saving fails, the world stays open. Fix the reported problem (for example, free disk space), then retry.

Each world folder contains `world.dat` (current), `world.dat.bak` (previous successful checkpoint, once available) and `world.json` (world-list metadata). The writer compresses and verifies a temporary file before atomically replacing the current save. The backup is an independent file. If the primary is truncated, corrupt or missing and the backup is readable, the game loads the backup and tells you. It does not silently downgrade an unsupported newer-version save. To copy a world, copy its folder after a successful save-and-quit.

## What survives a reload

* Live terrain including mined blocks, generated chunk boundaries, water sources and flow, pending water/block updates, redstone state, and mod-owned block data.
* The original respawn point separately from the player's logout position, rotation, health, camera, spectator state, motion, and accumulated fall distance. Reopening after death respawns the player without duplicating dropped loot.
* Inventory stacks, metadata, tool wear, the carried cursor stack, and crafting inputs. A 3×3 table is temporary: after loading, its real inputs return to your inventory; overflow is retained until space opens. The recipe preview never becomes an extra item.
* **27-slot chests** (eight oak planks at a crafting table). Right-click to open, or **E/Esc** to close. Chest contents stay with that block and drop when it breaks. A full dropped-item pool no longer discards chest/death overflow.
* Dropped stacks with position, motion, pickup delay and metadata; native cows, sheep, sparrows and zombies with position and health, including wool color and sheared state. Mods retain their own entity and world-save hooks.
* The day count, time and weather. Temporary visual effects such as particles are not saved.

## Responsiveness

New worlds enter play once a safe spawn and nearby meshes are ready (64 initial generation chunks instead of more than 220). Resuming a checkpoint can use the already-generated player chunk. Walking into unpublished terrain waits for collision data instead of treating it as empty space. Fast falls still use collision substeps; ordinary walking uses fewer redundant checks. Jump taps can be buffered for 120 ms before landing, with an 80 ms grace period just after stepping off a ledge. Losing focus pauses single-player; **Esc** resumes. Menus are capped at 60 FPS and unfocused frames at 15 FPS. Switching worlds on the same graphics context reuses block and item textures.

Version 5 stores section-local block palettes. Unchanged sections reuse immutable snapshots; compression, disk flushes, replacement and file reads run on a single I/O worker. The loading screen installs decoded sections in batches. `read_world()` still supports tooling that needs a full position dictionary; the launcher requests compact sections instead.

| Median measurement, seed 7331, 118,267 blocks | Before | After |
| --- | ---: | ---: |
| Primary checkpoint size | 1,703,294 bytes | about 29,600 bytes |
| Synchronous save, including durable write | 83.23 ms | 20.34 ms |
| Autosave capture on game thread (unchanged terrain) | — | 0.42 ms |
| Walking physics per tick | 0.1653 ms | 0.0341 ms |
| Read file into full dictionary (tooling) | 44.37 ms | 62.95 ms |
| Read compact sections for launcher, before world insertion | — | 2.89 ms |

These are local fixture timings, not FPS or worst-case guarantees. `python tools/bench_checkpoints.py` repeats the measurements in temporary storage. `python tests/strict_headless.py` exercises fault recovery and item conservation without a window. `python -m tests.verify_world_session` drives the real launcher in an invisible window, including a simulated full-disk failure, retry, reload, and saving on window close. No existing save folder is used by those replays.

A separate migration check read the existing version-3 `Current_world` and wrote a version-5 copy **in a temporary directory**. All 605,693 block entries, fluid records, generated chunks, nonempty block states, player position and real inventory slots matched. The primary file went from 9,888,798 to 111,189 bytes; the original file's SHA-256 was unchanged.
