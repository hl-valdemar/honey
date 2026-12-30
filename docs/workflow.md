# parallel work and autonomous delivery

The goal is to implement approved product behavior concurrently and land exact, independently reviewed and verified candidates without routine human approval gates.

## authority

The owner exclusively decides syntax, semantics, public contracts, and product direction. Agents choose implementation details within that approved scope. Product ambiguities stop affected work only; independent tasks continue. Human implementation-quality oversight is retrospective.

An ADR records a choice, not permission to make one. Follow [the ADR convention](adr/README.md). Routine fixes and contract-preserving refactors need no new record.

## prepare parallel tasks

Use `python3 tooling/workflow.py --help` and each subcommand's `--help` for the precise interface. Run the tooling from a trusted checkout outside the unreviewed candidate.

Identify the exact accepted base and the source checkout's owner. Create one isolated task per concurrent feature:

```sh
python3 tooling/workflow.py workspace --repo "$SOURCE" --base "$BASE" --task-dir "$TASK_A" --name feature-a
python3 tooling/workflow.py workspace --repo "$SOURCE" --base "$BASE" --task-dir "$TASK_B" --name feature-b
```

The workspace command creates a task directory containing `source/`, `scratch/`, `build/`, `evidence/`, and task metadata. Use its `source/` subdirectory as the task repository in later commands. It clones committed objects and creates an owned jj repository without snapshotting the source checkout. Unsnapshotted source edits are not transferred.

ADR validation uses the pinned CommonMark dependencies in `tooling/requirements.txt`. Before editing either task, create its own interpreter from the accepted-base requirements:

```sh
for task in "$TASK_A" "$TASK_B"; do
  python3 -m venv "$task/toolchain"
  "$task/toolchain/bin/python3" -m pip install -r "$task/source/tooling/requirements.txt"
done
```

For the selected task, set `$TASK` to its `source/` repository and `$PYTHON` to its `toolchain/bin/python3`. Use that interpreter for verification, review and landing. Do not mutate another task's or an active shared environment. Include its `site-packages` directory, including startup `.pth` files, and other relevant runtime inputs in the trusted plan's input identities.

If creating a native shared-repository jj workspace manually, obtain source ownership authority first: `jj workspace add` can snapshot that source checkout. Each task owns its source, revision, build output, scratch paths, and evidence. Do not share a writable `build/` directory.

A shared checkout is permitted only with exclusive ownership of the entire sequential edit–verify–publish transaction. Parallel task agents do not edit the integration checkout concurrently.

## define acceptance before implementation

Choose explicit checks and approved product scope before running the candidate. Keep the plan in trusted base policy or an external file, not an unreviewed candidate's replacement for its own rules. A plan includes its schema, policy author, approved scope, and nonempty named checks with command arguments, working directory, timeout, and expected case evidence.

Bind all selected judges before the first check runs: executables, direct interpreter entrypoints, invocation aliases, and known interpreter configuration. This includes direct shebang selection, Python directory judges and required control-plane Git/jj programs. Every check uses the complete protected set and the original identities. An earlier check must not create or replace a later judge and have those new bytes treated as trusted. Writable scratch/build/data directories are not judges merely because they appear in arguments. Other runtime dependencies remain explicit plan inputs.

Physical checkout boundaries use filesystem identity, not path spelling. Case and Unicode aliases on a case-insensitive volume must not turn checkout-local policy into an external judge or place task state inside the source. Keep lookup order for invocation; do not casefold distinct paths on a case-sensitive volume. Native Seatbelt write filters can still conservatively deny case-only siblings; do not weaken the guards to admit those writes.

The code that judges the candidate must come from the trusted base or a pinned external harness. Use `{trusted}/check_docs.py` or an absolute external harness path, and read the subject through `WORKFLOW_CANDIDATE_ROOT`. Judge working directories are relative to the trusted checkout, not the candidate. Select them with the plan's `cwd` field; `env -C`, including through `-S`, is rejected rather than redirecting module lookup. Module-based commands use that same trusted context; the candidate is not an implicit lookup root. Candidate-controlled checker scripts are rejected. A textual `{trusted}` token is not sufficient: its resolved path must remain in the trusted tree, without traversal into candidate-controlled files.

The mandatory ADR checker uses an isolated Python startup context. The accepted-base checker can import helpers only from its pinned tooling directory; an external bootstrap checker is standalone and gains no mutable evidence-directory import path. Inherited Python startup settings are removed, and `env` cannot reintroduce `PYTHON*` or `__PYVENV_LAUNCHER__` assignments. Candidate `PYTHONPATH`, startup hooks, or working-directory files must not replace its dependencies. Judges receive a private home and sanitized Python startup environment. The tooling bundle is protected admission code, including helper-only changes; such changes require independent upgrade regression evidence and review. Additional protected policy paths can be declared in the trusted plan.

The mandatory ADR recheck at landing uses the same retained private home and documented workflow paths as verification. Those explicit bindings are derived from retained evidence, not from a snapshot of the caller's environment. Other relevant runtime inputs remain part of the trusted plan.

Preserve a selected virtualenv interpreter's absolute invocation path while fingerprinting its resolved binary and validating the binding. Resolving the launch path to the base interpreter would silently select a different Python environment. System `env` indirections bind the actual primary executable through their effective lookup context. Active executable, argument-file, configuration, and declared-input identities also retain and protect their symlink bindings; hashing only the resolved object would miss alias replacement. Split-string expansions require explicit arguments. This is not a hermetic closure of arbitrary descendant processes or libraries; declare other relevant toolchain inputs in the trusted plan.

Use real, narrowly scoped checks. A successful command that ran no expected cases must not appear verified. Documentation-only changes use explicit documentation checks rather than fake compiler results. Compiler, matching libraries, toolchain inputs, and bootstrap acceptance remain subject to [AGENTS.md](../AGENTS.md).

Changes to verifier or plan policy require independent regression criteria. Do not let a candidate weaken its own admission checks. An external trusted ADR validator can bootstrap initial adoption; its identity must be recorded and independently reviewed.

## verify and review a candidate

Finalize a task-owned candidate through the runtime's selective-commit interface. Do not use raw Git commits to record project changes. Keep the candidate outside live working-copy revisions when publishing.

If the runtime declines a native jj checkout, keep native editing isolated and materialize only the owned change into a separate Git handoff checkout of the accepted base. Use the selective-commit API there, then verify and publish its returned immutable commit from that repository. Do not fabricate a runtime handoff or include other work. Retain rejected candidates and their evidence locally; the accepted ADR files must enter `main` as completed records, not an earlier draft revision.

Verification uses a private checkout and records exact candidate, base, tree, implementation author, trusted plan/tool identities, commands, outputs, statuses, and completion. The implementation author is distinct from the plan's policy author. For an already finalized candidate:

```sh
"$PYTHON" tooling/workflow.py verify --repo "$TASK" --base "$BASE" --candidate "$CANDIDATE" --implementation-author "$AUTHOR" --plan "$TRUSTED_PLAN" --evidence "$EVIDENCE"
```

Retain evidence on failure. Missing tools, failing commands, timeout, interruption, unexpectedly empty checks, stale or changed inputs must not produce a ready result.

Checks must not temporarily alter tracked inputs and restore them to hide what was tested. On the supported macOS environment, the verifier uses process-level write denial for the resolved candidate and trusted trees, including their Git metadata. Generated outputs belong in the supplied scratch and build directories. Verification fails closed when the required write protection is unavailable; a clean status after execution alone is not equivalent protection.

macOS permits reuse of an identical inherited sandbox profile but rejects a changed nested profile. A run-owned transient launcher lets nested verifier checks receive the union of ancestor and new input protections from outside the child sandbox. It never offers unprotected execution, maintains no persistent task state, and must terminate its owned processes when the run finishes or is interrupted. This permits testing the verifier itself without exempting its acceptance tests from input protection.

Each child process group has one cleanup owner. A live supervisor retains the session identity until the command group is stopped, then is reaped once. Each verification run, including a nested run, owns its admitted work and completion barrier. Explicitly closed nested failures return to their caller; abandoned failures propagate to the parent. A consumer test can assert a rejected nested run and still complete a successful sibling without sharing their failure state.

Shutdown closes launch admission, cancels and joins admitted work, and covers raw Git subprocesses as well as sandboxed checks. Required owned cleanup must succeed before verification records `ready`. Malformed client requests are rejected separately from cleanup failure. Ordinary termination must perform cleanup; uncatchable termination of the top-level process is not a graceful shutdown guarantee. [ADR 0004](adr/0004/README.md) records the architecture and the experiments that ruled out weaker alternatives.

A fresh reviewer inspects the exact candidate against the acceptance criteria and approved product scope. Record a review only after that inspection, using the review command's documented interface. The independent reviewer must not be the declared implementation author; the plan's policy author is not assumed to be the builder. Recording an identifier is not authentication or proof that a review actually happened; the caller owns truthful provenance.

Local evidence and review records are procedural gates, not tamper-proof attestations. A passing result says which properties were checked, not that every possible defect is absent.

## land and reconcile

```sh
"$PYTHON" tooling/workflow.py land --repo "$TASK" --evidence "$EVIDENCE" --review "$REVIEW" --remote "$REMOTE" --branch main --state-dir "$INTEGRATION_STATE"
"$PYTHON" tooling/workflow.py status --repo "$TASK" --evidence "$EVIDENCE" --remote "$REMOTE" --branch main
```

All participating landers use the same owned integration-state directory, separate from task checkouts. Its lock serializes publication, not feature implementation. Landing requires the exact matching review and successful verification, valid ADR history, approved scope, and a candidate incorporating current `main`.

Set `$REMOTE` to the actual published integration remote. An isolated task's `origin` may point to a local source clone rather than the production server. Relative local remotes are interpreted against the task checkout, not the directory from which the workflow command was launched. Resolve Git's effective publication endpoint once, including configured URL rewrites, then use that exact endpoint for advertisement, fetch, publication, readback, status and recovery. Reapplying push-only rewrites must not separate where the command checks from where it publishes. Normal authentication and global transport settings remain in force. Selected named remotes with `uploadpack`, `receivepack`, `proxy`, `proxyAuthMethod`, `vcs`, `serverOption` or `mirror` overrides are rejected before publication; the literal binding must not silently discard configured behavior.

The publication operation must enforce the expected old head atomically. An expected-head lease is a compare-and-swap condition, not authorization to rewrite history: candidate ancestry must independently establish a fast-forward before any update. Never force-push, use a forced refspec, weaken server protection, or blindly retry unexpected remote movement.

If another feature lands first, integrate it into the next candidate and rerun affected checks and review against the new identity. Old feature evidence alone does not establish combined behavior.

Read back the remote outcome. After interruption or uncertain publication, inspect status and actual remote state before retrying. Do not report a local success record as proof of publication, or publish a second time merely because the first process lost its acknowledgement. A renamed local repository remains the same target. Two resolved local targets are compared by their shared repository-directory object, not by overlapping locator strings; possible locator matches are fallback evidence only while selection is unavailable.

If an observed head or its ancestry cannot be established, the result is `unknown`, not proof of non-integration. Preserve the attempt for reconciliation rather than treating an unavailable object as a definitive rejection.

## infrastructure boundaries

PRs remain optional. Actions and mandatory server-side checks remain deferred; do not activate them or weaken existing remote protections as a side effect of this tooling. Local serialization does not prevent administrators or other machines from writing. Actual server enforcement must be established separately.

See [the workflow policy](../.omp/skills/pr-workflow/SKILL.md) and [ADR 0003](adr/0003/README.md) for the adopted authority and delivery decision. This guide describes intended use; report actual checks and unexercised scope for each run.
