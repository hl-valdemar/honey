---
name: verify-honey
description: Build and drive Honey's compiler CLI on Apple Silicon macOS; use to verify interpreter execution, native builds and LLVM output, project creation, test commands, or C binding generation with retained terminal evidence.
---

# verify Honey

Invoke with `/skill:verify-honey` or read `skill://verify-honey`. Read [the feature index](features/README.md) first, then the relevant journey. Work from the checkout root.

Honey's primary surface is a short-lived CLI, not a server or TUI. Secondary surfaces are generated native executables, LLVM text, vendored project files, and C bindings. There is no browser, port, auth, database, migration, or remote seed service. Do not start a browser for this skill.

## Launch

Requirements: Apple Silicon macOS (`Darwin arm64`), Clang with a usable macOS SDK on `PATH`, Python 3, and an existing working Honey distribution. Prefer `honey` on `PATH`; otherwise the helper uses `build/honey`. A binary without its matching libraries is not a complete bootstrap distribution. If neither works, report the exact build failure; do not download or install a compiler silently.

Run the executable helper through `bash` (allow 300 seconds per compiler action and a tool deadline long enough for the whole journey):

```sh
.omp/skills/verify-honey/scripts/verify.py execution
```

The helper performs launch, doctor, the selected journey, evidence capture, and cleanup in one invocation. Other journey names are `native`, `projects`, `tests`, and `bindings`; their exact invocations are in the map. Each invocation builds two compiler generations from current source, not an old `build/honey`:

```sh
"$BOOTSTRAP" build "$SCRATCH/bootstrap-input/source" -o "$SCRATCH/dist/build/honey-stage1"
"$SCRATCH/dist/build/honey-stage1" build --project "$ROOT" --artifact honey -o "$SCRATCH/dist/build/honey" --release
```

These variables describe helper-owned paths, not required environment configuration: `ROOT` is derived from the script location, `BOOTSTRAP` is the resolved compiler, and `SCRATCH` is a fresh `tempfile.mkdtemp(prefix="honey-verify-")` directory. Stage 1 uses copied `source/`, `std/` and `ffi/` with an empty project-root marker, so the retained compiler never evaluates the new artifact configuration. Stage 1 builds stage 2 against the actual checkout configuration. The distribution links its matching copied libraries for template discovery. Project journeys seed complete projects with copied libraries. No existing project or installation is modified.

Ready is the line `READY: isolated checkout compiler and matching templates`, after a successful source build, executable/hash/usage/template checks, and `clang --version`. A journey is usable only if its actual drive also succeeds: do not mistake readiness for feature proof. Successful completion prints `PASS: <feature>` and `CLEAN: ...`.

No service remains running. `finally` removes scratch on success and failure, including failures while printing startup paths or writing `run.json`. Timeout or keyboard interruption kills only the current action's process group and waits for it before cleanup. Do not force-kill the helper: that bypasses its cleanup.

This is local development verification, **not** release acceptance. This skill neither establishes a bootstrap pin nor replaces the required pinned-bootstrap stage-1/stage-2/self-hosting release checks. The install bootstrap is configured in `build.hon`; it is separate from this helper's compiler discovery.

## Doctor

Run doctor first whenever a command looks off; the helper does so before every drive. Honey has no `--version` or `doctor` command. Its read-only probe is the freshly built executable with no arguments: require status `2` and stderr containing `usage: honey run <file-or-directory>`. Compare its SHA-256 with `compiler.sha256`, require executable permission and these distribution files: `std/build/build.hon`, `std/mem/mem.hon`, `ffi/c/stdio.hon`. Clang must resolve on `PATH`.

The helper saves this as `doctor.json`, `doctor.stdout`, `doctor.stderr`, `doctor-clang.*`, and `compiler.sha256`. Read those artifacts and `launch-build.stderr` before changing commands or retrying. After cleanup there is intentionally no instance to doctor; start a fresh journey rather than driving a missing compiler or an unrelated installed one. A failed build must be repaired or reported, not bypassed with a stale binary.

## Drive

Use `bash` to invoke `scripts/verify.py` as shown above, without Python `-O` (assertions are the behavior checks). No PTY is needed: Honey takes argv and reports through exit status, stdout, and stderr. Each subprocess has a 300-second deadline and its own process group.

Drive the public commands and resulting executables, not compiler internals. The helper implements each mapped entry point, records literal argv and cwd, and checks the feature's observable result. `execution` deliberately expects status **120**, with empty stdout/stderr, for both file and directory input. Nonzero program status is not automatically a compiler failure. Compiler/source failures return `1`; usage/infrastructure failures return `2`.

The existing acceptance harness is `tests/support/support.hon`: `support.check`/`support.check_text` compare interpreter, native debug, and native release behavior. Its compiler path is fixed to the checkout's `build/honey`; do not use those suites against the isolated helper build or claim they cover it. Use this skill's direct CLI recipes for isolated user-path proof. Broader suites are a separate requested task.

## Evidence

Evidence survives under **`build/verification/honey/<feature>-<unique suffix>/`**, printed before launch. Do not place evidence inside scratch. Each action has:

- `<label>.json`: literal argv, cwd, expected status, and observed status on completion;
- `<label>.stdout` and `<label>.stderr`: byte-preserving streams, including empty streams;
- `run.json`: feature, checkout root, disposable path, and host platform;
- `compiler.sha256`: the exact build driven; `launch-build.*` identifies its bootstrap command;
- copied user inputs and generated outputs as named in the feature map;
- `result.txt`: `PASS` or the failure reason; `cleanup.txt`: removed scratch path and surviving evidence path.

Proof includes the action and outcome, not merely a success line. Native journeys run the produced executables and retain `file` output and LLVM text; project journeys check generated files and preservation; binding journeys compile and run a real generated-binding consumer. Missing requirements fail the journey. Record the reason in that feature's `Gotchas`; do not weaken an expected result or report another entry point as equivalent proof.

After the helper exits, use `run.json` to check that scratch is absent and that `result.txt`, `cleanup.txt`, command JSON, and stream files remain. On failure inspect artifacts before retrying; every attempt gets its own evidence directory. The seed map is not a blanket verification claim: report only the journeys and entry points actually driven.

These recipes use only local files, Clang, and the compiler. They do not run `install`, modify shell configuration, move jj/git refs, open browsers, send network requests, or perform remote writes. There is no dry-run whose safety needs to be assumed. New journeys involving external systems require separate authorization and observed side-effect checks.

## Cleanup

The helper removes only its own fresh scratch directory; the checkout, installed compiler, and evidence remain. Concurrent helper runs are supported: each has separate scratch, compiler output, projects, process groups, and evidence. They share read-only checkout inputs; do not edit source or vendored libraries during a run and claim a stable snapshot. Never overlap drives of one scratch project.

For an interrupted run that could not execute `finally`, read its `run.json` and action records first. Stop only the specific process/group started by that run, wait for termination, then remove only the recorded `honey-verify-...` scratch directory. Never kill by executable name, delete `build/verification`, or clean a different run's directory. `cleanup.txt` is only written after scratch removal succeeds.

## Helpers

[`scripts/verify.py`](scripts/verify.py) is executable and uses only Python's standard library. Its single positional argument chooses a mapped journey; `--help` lists the five names. It builds once per invocation, captures evidence, runs doctor, drives that feature, and cleans up even when a check fails. The feature files below give the commands and expectations without requiring the reader to reverse-engineer the helper.

Check startup-failure cleanup without building Honey:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s .omp/skills/verify-honey/scripts -p test_verify.py -v
```

This regression forces a real `run.json` filesystem error and requires scratch removal while retaining the evidence and failure/cleanup records.

To keep these recipes and the map current as Honey changes, use `/skill:maintain-verification-skill`.
