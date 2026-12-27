# TODO

- [ ] diagnose unknown builtins by name: `divfloor!(cursor, num_rows)` with `usize` operands currently reports "operator requires compatible operand types" instead of an unknown-builtin error (`source/sema/check/check.hon`, `infer_builtin`).
- [ ] add a `mod!()` intrinsic for mathematical modulo, distinct from `rem!()` for negative operands.
- [ ] improve how developers interact with Honey's interpreter and native compiler, emphasizing clarity, predictable behavior, and actionable diagnostics.

## design boundaries

- direct C interop should support a small raylib game in a sibling project, using the project-vendored standard library without bridge code.
- build configuration should describe artifacts, not manually wire a public step graph. plugins and package resolution remain out of scope.
- preserve project-vendored library control and the [bootstrap rollout policy](AGENTS.md#bootstrap-compatibility-required).

see [README.md](README.md) for implemented features, compiler boundaries, and verification commands.
