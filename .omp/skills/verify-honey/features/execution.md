# Interpreter execution

Run a Honey source file or package directory directly and receive the program's returned status without a native executable or implicit printing.

## Sub-features

- `execution-file`: interpret a single source file.
- `execution-directory`: load the same source as a package directory.
- `execution-status`: forward `main`'s `i32` result; do not invent stdout.
- `execution-arguments`: inject `process.Init` with zero-terminated arguments, including empty strings, Unicode and option-like values.

## How to get to it (user POV)

- Run `honey run programs/factorial.hon` from the checkout.
- Run `honey run <package-directory>` for a directory of production sources.
- Run `honey run --project <project> --source app -- <arguments...>` for a registered source.

## Driving it with bash

Preconditions:

- Launch/doctor prerequisites in the index hold.
- The helper copies the existing `programs/factorial.hon` to `$SCRATCH/program/main.hon`; that package contains no other source files.
- the argument fixture uses `honey new` to seed a separate project with matching `std/` and `ffi/` libraries.

Run:

```sh
.omp/skills/verify-honey/scripts/verify.py execution
```

- **File entry.** `C run "$SCRATCH/program/main.hon"` returns **120**, with empty stdout and stderr.
- **Directory entry.** `C run "$SCRATCH/program"` returns the same status and empty streams.
- **Arguments.** file and directory inputs receive their source path as argument zero. the fixture checks spaces, an empty argument, Unicode, `--release` and every trailing NUL, then returns **23**. without extra arguments it returns **80**.
- **Named arguments and modes.** `execution-named-debug.*` and `execution-named-release.*` drive `--project`, `--source app`, and arguments after `--`. both must return **23** with empty streams. mode flags affect compiled prerequisites, not interpreter semantics.
- **Proof.** Retain `input.hon`, `execution-file.*`, and `execution-directory.*`. Both JSON records must show observed status `120`; both pairs of stream files must be empty. Require `PASS: execution` in `result.txt` and surviving `cleanup.txt` after scratch removal.

## Gotchas

- Status `120` is intentional, not a shell failure to suppress. The example does not print `120`.
- File input selects only that file; directory input loads the package. Proof of one does not cover the other.
- `process.Init` entries receive arguments with `run <file-or-directory> [arguments...]`; argument zero is the source path. named-source arguments follow `--`. foreign C calls, including system IO, still require native execution.
- Source diagnostics/traps override program status with `1`; usage/infrastructure failures return `2`. Preserve stderr when either appears.
