# Mods manager

Choose **Mods** on the main menu. The left list is scrollable and shows name,
version, author, description, enabled/status text, and a toggle for every mod.
Select an entry to inspect:

- full metadata and documentation path/URL
- dependency tree and missing/cyclic states
- declared conflicts and duplicate-id warnings
- requested sensitive permissions (click a permission to grant/revoke it)
- callback count and moving-average/max CPU time
- load failures and quarantine state

Disabling a loaded mod unloads its loaded dependents first and rolls back their
listeners/registrations. Enabling a lazy mod records its state but does not load
it until **Load now** is selected. `auto_unload` mods are removed after the idle
timeout; eager mods are never idle-unloaded.

State is stored in `mods/mod_manager.json`; isolated mod data belongs under
`mods/data/<id>/`. Do not edit either while the game is writing them.

A successful unload can still report deferred extracted-file cleanup on Windows
if a mod leaked an open file. The loader retries cleanup and never treats that
cleanup issue as a core-game crash.
