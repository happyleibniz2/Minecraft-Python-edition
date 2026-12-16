# ProjecT MACH — single-player Python adaptation

An eager, self-contained adaptation of `mods_origin/ProjecT-MACH-1.21.1-fabric-1.1.10-hotfix` for this Python edition. It adds a **Mach Drive Unit** (`mach_drive`) and a powered, collision-aware flight controller. This is an unofficial adaptation, not the Fabric mod and not a multiplayer implementation.

## Getting airborne

Craft the registered `mach_drive` with one ancient debris, two diamond ore and one lamp in the 2×2 crafting grid, then put it in a hotbar slot and **right-click/use it**. Using it again unequips the drive. The item is not consumed. While equipped, the flight controller replaces vanilla player movement for that tick; unequipping restores walking, jumping and gravity. The item uses the original `mach_drive.png` texture when running with a GUI.

The drive starts with 1000 fuel. With the drive equipped, **right-click/use coal or coal ore** to consume one and restore 250 fuel (coal ore support keeps refuelling available with this engine's current ore drops). Fuel is not consumed when the tank is already full. An empty tank cuts propulsion until refuelled.

## Controls

Controls poll `scene.host.keys_down`, so these are actual `pyglet.window.key` values, not characters or a separate input system. Mouse look is applied by the normal player controller **before** this mod's `player_movement` event.

| Input | Action |
| --- | --- |
| Mouse | Aim the three-dimensional flight velocity |
| **W** | Spool up forward throttle; release for a gradual throttle reduction/coast |
| **S** | Brake, rapidly reduce throttle, or abort an active OVERDRIVE burn |
| **Space** | Add upward vertical thrust |
| **Left Shift** | Add downward vertical thrust |
| **R** | Select the next stage (edge-triggered; release before pressing again) |
| **F** | Select the previous stage (edge-triggered) |
| **Left Ctrl** | In MAX, with W and at least 65% throttle, charge OVERDRIVE |
| Use Mach Drive | Equip or unequip |
| Use coal while equipped | Refuel |

The selected stages are:

| Stage | Maximum forward speed | Behaviour |
| --- | ---: | --- |
| **CRUISE** | 60 m/s | Efficient general flight |
| **PUSH** | 150 m/s | Faster acceleration, more heat and fuel use |
| **MAX** | 343 m/s | Mach 1 at full throttle; enables OVERDRIVE charging |
| **OVERDRIVE** | 500 m/s hard cap | A charged, up-to-six-second high-output burn |

OVERDRIVE takes 2.5 seconds of uninterrupted qualifying charge. Once ignited it continues even if Left Ctrl is released; **S aborts it**. Completing or aborting a burn causes a short burnout and a seven-second OVERDRIVE cooldown. Ordinary selected-stage flight can resume after burnout if fuel and temperature permit. Charging interruptions bleed charge away.

Heat rises with demand and stage output and always dissipates through cooling; coasting, braking and unpowered operation cool faster. At 100 heat, propulsion cuts out into a two-second burnout and eight-second cooldown. Heat lockout clears only after cooling to 35 heat and finishing cooldown. Empty-fuel and overheat cutoffs never apply thrust. Fuel and heat bars, charge/burnout/cooldown status, current speed, mileage and milestone count appear in the simple text/rectangle HUD.

## Units, collisions and progress

- Internal velocity and displayed `m/s` are metres per second.
- `km/h = m/s * 3.6` exactly.
- **Mach 1 = 343 m/s**; the HUD uses that value explicitly.
- Frame `dt` is clamped to 50 ms and total velocity to 500 m/s.
- Movement is divided into collision substeps no longer than 0.40 m (up to 96 per tick). Every target goes through `player.collide`; the mod never assigns a distant teleport target. Blocked axes lose their velocity.
- Flight time, actual collision-resolved mileage, top speed and milestones are tracked. Milestones include first flight, PUSH, MAX, breaking the sound barrier, OVERDRIVE, and 1/10/100 km mileage.

`world_save(scene)` returns a versioned JSON-safe dictionary. `world_load(scene, data)` validates and clamps restored values, and `world_reset(scene)` clears equipment, progress and transient input. State belongs to the current single player rather than a process-global scene.

## Headless and testing

The physics, item-use, save/load/reset and HUD functions are pure Python around the supplied scene/player/renderer objects. No game object is constructed at import time. Strict headless loading subscribes events but **does not register the item**, so it performs no image decoding. The HUD uses only the existing renderer's `text` and `rect` methods and no external assets. There are no audio calls, windows, shaders, particle effects or GL requirements in the runtime.

## Attribution and license

Original mod: **ProjecT MACH 1.1.10-hotfix**, by the **ProjecT MACH authors**, for Minecraft 1.21.1/Fabric. Original source used for this adaptation is the local directory `mods_origin/ProjecT-MACH-1.21.1-fabric-1.1.10-hotfix`, including its `fabric.mod.json` metadata.

The original is licensed **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)**. This adaptation and the copied item texture are distributed under the same license:

- License: <https://creativecommons.org/licenses/by-nc-sa/4.0/>
- Legal code: <https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode>

`assets/mach_drive.png` is copied byte-for-byte from the original `assets/projectmach/textures/item/mach_drive.png`; it is not a replacement drawing. Attribution does not imply endorsement by the original authors. NonCommercial and ShareAlike conditions apply to this adaptation and its derivatives.

## Limitations

This is a compact Python reinterpretation, not a port of the original Java mixins. It omits multiplayer synchronization, elytra/armor rendering and accessory integration, sonic-boom and contrail effects, custom HUD shaders/fonts, audio, camera/flyby modes, autopilot, control-panel/onboarding UI, upgrades, original recipes and advancement integration. Physics, fuel/heat balance, stage speeds and keyboard bindings are adaptation-specific rather than exact Java values. Only keyboard controls are documented; touch/gamepad input and original configurable keybinds are not implemented. The host must provide the `item_used`, ordered `player_movement`, world lifecycle and `render_hud` events described above. The original Java recipe is not installed; the compact engine-native recipe above is used instead.
