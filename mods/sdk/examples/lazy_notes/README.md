# Lazy Notes example

Copy this directory to `mods/lazy_notes`. Enable it in **Mods**, grant
`filesystem.write`, then choose **Load now**. Its only write is contained under
`mods/data/lazy_notes/`. The example demonstrates optional permissions and lazy
activation using `api.require()` and a normal `PermissionError` check.
