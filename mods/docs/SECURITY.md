# Mod safety model

## Trust boundary

**Only install mods you trust.** Mods are native Python plugins in the game
process. The sandbox provides isolated module names, contained asset/data roots,
capability checks, static source guardrails, archive validation, rollback,
rate limits, and crash quarantine. It cannot guarantee containment of a
deliberately malicious Python program, arbitrary native libraries, or code that
already holds a powerful object. For strong adversarial isolation, mods must be
reviewed and run in a separate operating-system process with a narrow RPC API;
that is not provided by this in-process SDK.

The safety-first defaults are intended to prevent accidents, reduce attack
surface, and keep one broken mod from killing the core game—not to make unknown
code safe.

## Permissions

Safe defaults: `registry`, `events`, and `assets`.

Sensitive permissions require both manifest declaration and user approval:

| Permission | Capability |
| --- | --- |
| `filesystem.read` | Scoped text reads from the installed mod root |
| `filesystem.write` | Scoped text writes below `mods/data/<id>/` |
| `network` | Network-related imports in sandbox static checks |
| `subprocess` | Process-related imports in sandbox static checks |
| `system` | OS/interpreter/native dynamic-loading imports |
| `scene` | Direct core scene/player/GUI objects (legacy/advanced) |
| `rendering` | Pyglet imports in sandbox static checks |

Grant permissions only after reviewing source. Revoking a grant affects new
checks; it cannot undo side effects that already happened.

For `sandbox: true`, static checks reject direct `open`, `eval`, `exec`,
`compile`, dynamic import calls, dunder attribute access, and sensitive imports
without the corresponding grant. Use `read_asset` and `write_data` instead.
Legacy mods default to `sandbox: false` for compatibility and must be treated as
trusted code.

## Runtime containment

- Archive members are size/count limited and cannot traverse, use links, use
  encryption/ZIP64, collide case-insensitively, or use reserved device names.
- Every imported module receives a unique namespace and a contained asset root.
- Event listeners have owners and are removed on unload/failure.
- Registration undo actions run in reverse order during unload/rollback.
- Event rate limits reject excess work instead of sleeping the render thread.
- Three event failures quarantine a mod's listeners; lifecycle failures are
  isolated and propagated only to dependents.
- Profiling exposes callback CPU impact in the Mods detail panel.

No rate limiter can preempt an infinite loop already executing on the Python
thread. Review hooks and keep callbacks bounded.
