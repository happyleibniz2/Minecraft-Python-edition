# Minecraft Transit Railway and its five add-ons

## Build your first line

1. Press **K** in a world to open the railway builder. **Tab** changes category;
   **[ / ]** changes provider, **wheel** or **Up/Down** browses, **/** searches
   names and IDs. Press **Enter** to accept a search and **Enter** again to
   select an entry. Facilities go into your inventory; this is a builder kit.
2. Take station platforms, a **Rail connector**, and a **Dispatch dashboard**.
   Place two platforms. Aim at one and press **F2** to name it. Joban buffer
   stops and Russian first-car markers can serve as intermediate waypoints.
3. Right-click two endpoints with the connector to lay a straight bidirectional
   track. Chain links up to 256 blocks apiece for longer lines, bends and grades.
   The Rails tab selects the profile used for new links; **−** and **=** set the
   speed limit for new links (25–160 km/h, default 60). Sneak on the second
   click to disconnect that link and withdraw services using it.
4. Choose a car in Vehicles (try searching `1992` under London Underground
   Trains). With the dashboard, right-click your start and end platforms. The
   service takes the shortest connected path and reverses at the terminals. It
   accelerates and brakes using the car's motion properties (80 km/h, 1.1 m/s²
   acceleration and 1.2 m/s² service braking unless the catalog overrides them),
   looks ahead to stop at platforms and respect lower track limits, and waits ten
   seconds at platforms. Sneak-use the dashboard at a platform to withdraw its
   nearest service. Mining a node cleans up affected links/routes.
5. Right-click a boarding platform **empty-handed** while the doors are at least
   half open—but while they are still opening—to ride. Doors begin opening one
   second into the stop and take 3.2 seconds to move; closing starts at
   `max(dwell/2, dwell−4.2 s)`, which is 5.8 seconds into a ten-second dwell.
   **B** leaves through open doors or requests the next opening. Right-click a PIDS for an arrival estimate.
   Aim at the Joban departure timer for the remaining dwell (`m:ss`): the
   display stays blank before arrival or without a platform within five blocks.
   Use a driver or guard key from the builder on the Joban operator button for
   a 40-tick redstone pulse. Basic, advanced and guard keys last an hour; the
   creative driver key does not expire. The button does not stop trains.
   The native ticket system is separate: a Moscow machine issues a local
   ticket, and a Russian or Tianjin gate consumes one to open temporarily.
6. Choose artwork in Signs, then empty-hand-click a sign block to mount it.
   Choose a model in Objects, then click a supporting block with the **Station
   scenery brush**. Click again with the same model to remove it. Mining the
   support removes the attachment. Scenery is decorative; functional facilities
   are separate placeable blocks.

## Version compatibility

The upstream archives don't form a single supported Fabric installation. The
table gives constraints from the actual `fabric.mod.json` files. Every native
Python add-on declares `mtr` as a dependency and uses its local registry and
network. They can be enabled independently; disabling the core unloads its
dependents. A service whose vehicle provider is disabled waits until it returns.

| Source (author; declared license) | Upstream Minecraft / MTR | Native integration |
| --- | --- | --- |
| Minecraft Transit Railway 4.1.0-beta.2 (Jonathan Ho; MIT) | 1.21.4 / base | Track graph, station/waypoint tools, single-car shuttles, boarding, arrival times, persistence, MTR 4 assets |
| Joban Client Mod 2.3.0 (AmberFrost; MIT) | ~1.20.4 / `>=4.0.5 <4.1` | Railway Vision PIDS, departure countdown, buffer stop, keyed redstone pulse, circular tunnel and station objects |
| MTR London Underground Addon 2.2.4 (t1NbLu3; MIT) | 1.20.4 / `>=4.0.0 <4.1` | 12 legacy liveries translated to named MTR 4 cars, 192 custom signs, 10 track profiles, Tube platforms and scenery |
| MTR London Underground Trains 1.0.4-hotfix (ExtremeMakerX; CC BY 4.0) | 1.20.4 / `*` | 34 assembled car variants including 1992 Stock, BR 482 and improved 1995/96 Stock |
| MTR Russian Metro Addon 4.0.0-2.0.0 (WerySkok; LGPL-3.0) | 1.20.4 / `>=4.0.0 <4.1` | Moscow ticket vending/validation, Metro emblem, stop marker and station models. Source ticket-machine design credit: Anastasiya Trusheva. |
| Tianjin Metro 1.1.3 (ZiYueCommentary; MIT) | 1.20.4 / `*`; also requires `filters >=1.0.0` | Tianjin platforms, passenger displays, transfer gates, signs and scenery. Python facilities use native interactions rather than Fabric Filters. |

## Assets and scope

The bundled catalog has **468 distinct vehicle IDs** (the source lists
`minecart` twice), **13 rail profiles**, **327 signs** and **528 decorative
models**. These counts include liveries and car configurations. Vehicles,
tracks and scenery share the indexed renderer used by FBX mobs. Models are
assembled on demand from their real geometry: Blockbench 4/5 outliners,
rotated cuboids, MTR named sections and flipped positions, OBJ polygons and
material maps. Door panels follow the source model's animation type
(`STANDARD`, `PLUG_SLOW`, `BOUNCY_*`, `MLR`, `R179`, `R211`, …) and timed
visibility windows; rigid parts are baked once and posed per frame.
The CPU loader also supports the game's Assimp FBX mesh format, including
in-memory pack assets. Absent materials use the shared renderer's placeholder;
for example, upstream boats refer to vanilla textures not in the supplied mod.

See the [upstream method audit](upstream-audit.md) for what was compared against bytecode.
This is a local railway simulation: each service is one car; boats, planes
and cable cars use the same path simulation. Java signals/interlocking,
multi-car consists, server timetables, rail-blocking, dynamic destination textures,
animated multipart facility states, and scripted displays aren't emulated.
Grade and curvature speed caps and the bogie-based car pose are local
approximations rather than a byte-for-byte port of the Java integrator.
Static station scenery uses one supported appearance per upstream blockstate.

Each native mod includes a self-contained `assets.zip` with its original
version, authors, license and contacts in `source.json`. Names/artwork belong
to the credited projects. `python tools/import_transit_assets.py` rebuilds the
bundles from local supplied JARs or extracted sources (Pillow required). It selects visual data,
flattens model inheritance, strips embedded editor data, and downsizes large
texture atlases to at most 512 pixels on their longest edge. Runtime does not
depend on `mods_origin/` and does not run Java, JS, or sound files.

## Adding a pack

In a [resource pack](../../resourcepacks/README.md), for example:

```json
{"vehicles":[{"id":"my_city_car","name":"City trial car","transportMode":"TRAIN",
  "models":[{"modelResource":"city:models/car.obj","textureResource":"city:textures/car.png"}]}]}
```

Save that as `assets/mtr/mtr_custom_resources.json`. Add the OBJ and PNG under
`assets/city/`. OBJ/FBX vehicle dimensions default to blocks (`unitsPerBlock`
can override this); Blockbench units are pixels at 16 per block. Standard MTR
`modelPropertiesResource` and `positionDefinitionsResource` can assemble a
`.bbmodel`. Old `custom_trains` require a resolvable `base_train_type`; unknown
families are reported rather than silently substituted. Pack catalogs merge
by stable IDs, later packs win, and a texture-only pack needs no MTR catalog.

## Tests

`python tests/strict_headless.py` runs the no-window, no-audio suite, including
a construction/boarding/save replay, missing-provider and reload checks, real
indexed car/track/scenery imports, and folder/ZIP precedence. Visual verification
in that suite stops at the CPU mesh and draw-placement boundary.

For GPU acceptance testing on a desktop, run `python -m tests.verify_added_content`.
It uses an invisible Pyglet window, places/mines the registered blocks via
player input, exercises tools and inventory, runs a passenger round trip, and
checks framebuffer pixels for each vehicle (open and closed), rail, sign and
scenery model. Add `--allow-visible` to permit a visible fallback if the
invisible context fails. Results and the train screenshot go in `test_output/`.
Use `python bench.py --chunks --samples 384` in the same environment as your
launcher to measure the selected worker backend separately from world insertion.
