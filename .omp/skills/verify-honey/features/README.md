# Honey verification map

Read this index before driving Honey. These are public CLI journeys, not a list of compiler implementation modules. Every helper invocation builds an isolated compiler, doctors it, runs the selected journey, saves evidence, and removes scratch.

## Baseline preconditions

- Run from the checkout root on Apple Silicon macOS with Python 3, Clang/macOS SDK, and a working `honey` distribution on `PATH` or `build/honey`.
- Launch and doctor follow [SKILL.md](../SKILL.md). No auth, port, database, or network seed is required.
- Scratch starts empty. Execution/native copy `programs/factorial.hon`; the other journeys use `honey new` to create a complete standalone project before adding local user inputs.
- All compiler outputs and vendored edits are disposable. Evidence lives separately in `build/verification/honey/<feature>-<unique suffix>/`.
- Concurrent invocations have independent state; never double-drive one scratch directory or mutate shared checkout inputs during proof.

## Driving conventions

- Use the executable helper through `bash`. Do not use `python3 -O`: it disables assertions.
- `C` below denotes the helper-built `$SCRATCH/dist/build/honey`; `P` denotes `$SCRATCH/hello honey`; file paths with spaces are individual argv elements. The exact expanded commands/cwd are retained in action JSON.
- Commands listed under each journey are implemented by that journey's helper invocation. They are not requests to execute literal `C` or `P` commands in a shell.
- Require every listed entry point when reporting a whole feature as verified. A narrower task may report only its actual sub-feature IDs.
- Missing prerequisites are failures with retained evidence, not passing skips. Add the observed reason to the matching `Gotchas` instead of weakening the journey.

## Proof and reporting

- Capture argv, cwd, stdout, stderr, and exit status; empty output is still evidence.
- Check resulting executables and generated/preserved files, not just compiler status.
- `result.txt` and `cleanup.txt` must survive; scratch must not. No installed project, compiler launcher, or repository ref may change.
- These five seed journeys are runnable recipes, not claims that all five have been executed. The skill handoff reports the actual proof run.

## Features

- [Interpreter execution](execution.md): file and package-directory entry points, returned status, silent output.
- [Native builds and LLVM output](native.md): file/directory builds in both modes and independently linked IR.
- [Standalone projects](projects.md): `new`, non-destructive `init`, explicit builds, ancestor discovery, vendored-file preservation.
- [Test runner](tests.md): file and directory inputs, registered suites with ancestor project discovery, named suite selection in both modes, passing and failing assertions.
- [C binding generation](bindings.md): selected symbols, `--all`, hyphenated imports, deterministic regeneration, edited-output refusal.

Installation/rollback and the full language/stdlib acceptance matrix are additional documented surfaces in the root README, not covered by this seed map. Do not infer verification of them from these journeys. Installation can activate binaries and needs its own disposable-prefix journey before being driven.
