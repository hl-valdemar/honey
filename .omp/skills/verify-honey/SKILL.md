---
name: verify-honey
description: Build and drive Honey's compiler CLI on Apple Silicon macOS; use to verify interpreter execution, native builds and LLVM output, project creation, test commands, or C binding generation with retained terminal evidence.
---

# Verify Honey

Read [the feature index](features/README.md), then the relevant journey. Invoke the helper through `bash`:

```sh
.omp/skills/verify-honey/scripts/verify.py execution
```

Allow a tool deadline long enough for the whole journey, including both compiler generations. Honey is a short-lived CLI, not a server or TUI. Do not start a browser.

## Bootstrap and scope

You need Python 3, Clang with a usable macOS SDK on `PATH`, and a working Honey distribution with matching libraries. Do not download or install a compiler silently. Report a bootstrap failure rather than bypassing it with a stale compiler.

This is local development verification, not release acceptance. It neither establishes a bootstrap pin nor replaces pinned-bootstrap stage-1/stage-2/self-hosting release checks. The install bootstrap in `build.hon` is separate from helper discovery.

Use the public commands and resulting executables, not compiler internals. Existing acceptance suites in `tests/support/support.hon` use the checkout's fixed `build/honey`, not this isolated compiler. Broader suites are a separate requested task.

## Interpret and inspect

Readiness is not feature proof. Report only the journeys and entry points actually driven. Nonzero program status is not automatically a compiler failure. Honey has no `--version` or `doctor` command. See the relevant journey for interpretation.

The helper prints the evidence directory under `build/verification/honey/`. On failure, inspect `run.json`, `doctor.*`, `doctor-clang.*`, `compiler.sha256`, and `launch-build.stderr` before changing commands or retrying. After cleanup, start a fresh journey rather than driving a missing compiler or an unrelated installed one.

Proof includes the action and outcome, not merely a success line. Do not weaken an expected result or substitute another entry point. Report missing requirements with the failed command and retained evidence.

## Operational safeguards

Do not force-kill the helper: that bypasses cleanup. Do not edit source or vendored libraries during a run and claim a stable snapshot. Never overlap drives of one scratch project.

For an interruption that bypassed `finally`, read `run.json` and the action records first. Stop only that run's specific process/group and wait for termination. Remove only its recorded `honey-verify-...` scratch directory. Never kill by executable name, delete `build/verification`, or clean another run's directory.

These journeys do not authorize installation, shell changes, repository-ref changes, browsers, network requests, or remote writes. New journeys involving external systems require separate authorization and observed side-effect checks.

## Helper maintenance

Run the helper's scoped regressions without building Honey:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s .omp/skills/verify-honey/scripts -p test_verify.py -v
```

To update the recipes and map as Honey changes, use `/skill:maintain-verification-skill`.
