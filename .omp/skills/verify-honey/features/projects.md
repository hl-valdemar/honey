# Standalone projects

Create a standalone project with matching vendored libraries, initialize it again without destroying local work, and build it by explicit path or from a nested working directory.

## Sub-features

- `projects-new`: generate source, configuration, provenance, and vendored libraries outside the checkout.
- `projects-fresh`: build and run the untouched generated application.
- `projects-init`: preserve existing source, configuration, provenance, and local library edits.
- `projects-explicit`: debug-build by explicit project path.
- `projects-ancestor`: release-build from a nested directory using ancestor configuration discovery.

## How to get to it (user POV)

- Run `honey new <project-path>`.
- Run `honey init` inside an existing project.
- Run `honey build <project-path> --debug` or `honey build --release` from the project or a subdirectory; execute `build/app`.

## Driving it with bash

Preconditions:

- Launch/doctor prerequisites hold; the helper's compiler has matching `std/` and `ffi/c/` templates next to its distribution root.
- `$SCRATCH/hello honey` does not exist before `new`.

Run:

```sh
.omp/skills/verify-honey/scripts/verify.py projects
```

- **Create.** From scratch, `C new P` returns `0`; require `source/main.hon`, `build.hon`, `.honey-origin`, `std/mem/mem.hon`, and `ffi/c/stdio.hon` as real files.
- **Fresh application.** `C build P` and `P/build/app` both return `0` before changing the seed.
- **Local work.** Write `main proc() i32 { return 42 }` to `P/source/main.hon` and `# verification local edit` to `P/std/local-edit.hon`; snapshot source, config, provenance, and that edit.
- **Initialize.** `C init` with cwd `P` returns `0` without replacing those files.
- **Explicit entry.** `C build P --debug` returns `0`; `P/build/app` returns `42`.
- **Ancestor entry.** Create `P/nested/working directory`; from there `C build --release` returns `0`; the same `P/build/app` returns `42`.
- **Preservation proof.** Require byte-for-byte equality of the four snapshots after init and builds. Retain `project-build.hon`, `project-origin.txt`, `project-main.hon`, `project-local-edit.hon`, `project-preservation.txt`, and all `project-*` action artifacts. Require `PASS: projects` and retained `cleanup.txt`.

## Gotchas

- `new` locates templates relative to the real executable, not an unrelated cwd. Moving a bare compiler without libraries is an invalid distribution, not a reason to weaken the journey.
- Generated projects intentionally return `0` without printing; the edited application intentionally returns `42`.
- The generated deployment minimum is the host macOS version, not a hardcoded `11.0`; retain `project-build.hon` as evidence.
- Vendored libraries belong to the project. Builds must not refresh them; do not replace this preservation check with a successful build alone.
- This journey does not install or activate the application.
