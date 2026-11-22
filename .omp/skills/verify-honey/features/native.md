# Native builds and LLVM output

Build a standalone executable from Honey source in debug or release mode, or emit LLVM IR and link it explicitly with Clang.

## Sub-features

- `native-file`: compile and run a file in both build modes.
- `native-directory`: compile and run its package directory in both modes.
- `native-ir-file`: emit file IR, link it independently, and run the result.
- `native-ir-directory`: perform the same IR journey from directory input.

## How to get to it (user POV)

- Run `honey build <file-or-directory> -o <executable> --debug` or `--release`.
- Run `honey emit-llvm <file-or-directory>` and save stdout as LLVM text.
- Execute the produced binary directly in a terminal.

## Driving it with bash

Preconditions:

- Launch/doctor prerequisites hold, including a usable native Clang toolchain.
- The helper copies `programs/factorial.hon` to `$SCRATCH/program/main.hon`.

Run:

```sh
.omp/skills/verify-honey/scripts/verify.py native
```

- **File and directory builds.** For `$SCRATCH/program/main.hon` and `$SCRATCH/program`, invoke `C build <entry> -o <scratch-executable> --debug` and then `--release`, with distinct executable paths. Each build returns `0`. Each produced binary returns `120`, with empty stdout/stderr. `file <scratch-executable>` records its native format.
- **File and directory IR.** `C emit-llvm <entry>` returns `0` and writes IR to `native-ir-file.stdout` or `native-ir-directory.stdout` in evidence. Link each with `clang -target arm64-apple-macosx11.0.0 -x ir <saved-stdout> -o <scratch-executable>`, require `0`, then run the result and require `120`.
- **Proof.** Retain `input.hon`, all `native-file-debug-*`, `native-file-release-*`, `native-directory-debug-*`, `native-directory-release-*`, and `native-ir-*` action artifacts. Build status alone is insufficient: each binary must have a corresponding successful run record. Require `PASS: native` and `cleanup.txt` after teardown.

## Gotchas

- Native support is Apple Silicon macOS only. Do not silently substitute Linux, another target, or the interpreter.
- Source builds require `-o`; the mode flag is last. Debug/release select optimization, not safety checks or debugger metadata.
- Factorial's successful execution returns `120`, not `0`, and prints nothing.
- LLVM emission is not proof of a linkable or working executable; retain the independent Clang action and resulting run for both entry points.
