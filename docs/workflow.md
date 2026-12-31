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

If the runtime declines a native jj checkout, keep native editing isolated and materialize only the owned change into a separate Git handoff checkout of the accepted base. Use the selective-commit API there, then offer its returned immutable commit to central integration. Do not publish directly from the handoff repository. Do not fabricate a runtime handoff or include other work. Retain rejected candidates and their evidence locally; the accepted ADR files must enter `main` as completed records, not an earlier draft revision.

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

## prepare the exact integration

Select the central default repository explicitly. `$LOCAL_BASE` is its exact last accepted local `main`; `$REMOTE` selects the actual publication target. A task clone's `origin` may only name its source clone.

```sh
"$PYTHON" tooling/workflow.py integrate --repo "$DEFAULT" --base "$LOCAL_BASE" \
	--head "$TASK" "$CANDIDATE" --remote "$REMOTE" --branch main
```

Repeat `--head SOURCE FULL_ID` for each selected finalized feature. Zero heads are allowed only when observed remote `R` genuinely advances local `L`. The tool imports exact offers under retained refs into central jj history without snapshotting the source. It separates local `main` from tracking associations before observing imports. `main@origin` is remote observation, not acceptance.

The candidate contains local `L`, observed remote `R`, and all offers. Redundant heads do not create gratuitous merges. An existing sufficient descendant is reused exactly; otherwise the tool combines outside the default checkout. Conflicts preserve tips and stop without a ready preparation.

The JSON result contains `integration` (absolute prepared record path), `transaction`, `base`, `remote_base`, `candidate`, `tree`, ordered `parents`, canonical `lock`, and transaction `state` paths. Set `$PREPARED` to `integration`. The immutable record binds repository/default identity, target, offers, and exact revisions. Use the returned `lock` path for participating-writer handoff, not a separately chosen directory. It is the physical common Git metadata directory's `honey-workflow/lock`, shared across views. Transaction records live under `honey-workflow/transactions/<transaction>/`. There is no alternate state-directory option.

Explicit `--git-only` supports a genuine plain-Git central default. It combines in owned private storage and later advances clean checked-out main with ordinary fast-forward promotion. It is rejected in jj workspaces. Missing jj never selects this mode implicitly; a linked feature workspace cannot impersonate the central default.

## verify and review the integration

Feature-only verification above is useful but cannot authorize publication. Verify the prepared exact integration with the trusted plan selected from accepted local `L` or external policy:

```sh
"$PYTHON" tooling/workflow.py verify --integration "$PREPARED" \
	--implementation-author "$AUTHOR" --plan "$TRUSTED_PLAN" --evidence "$EVIDENCE"
"$PYTHON" tooling/workflow.py review --evidence "$EVIDENCE" --review "$REVIEW" \
	--reviewer "$REVIEWER" --scope-confirmed
```

Use `--plan-base-path PATH` instead of `--plan FILE` for an accepted-base plan. `--adr-tool FILE` selects an explicit trusted ADR checker where needed. Verifier upgrades also require independently established regression evidence and review with `--verifier-upgrade-reviewed`.

Evidence and review bind the preparation digest and exact candidate, tree, parents, and base. Use the same retained `L`-selected trusted ADR checker against both accepted local `L` and published remote `R` when distinct. Both histories are frozen, including records accepted locally but not yet pushed. Check `recorded` against the actual intended UTC first-main date before preparation. Once promoted, date corrections require an append-only record or authorized resolution, never an amendment.

## land and reconcile

```sh
"$PYTHON" tooling/workflow.py land --integration "$PREPARED" --evidence "$EVIDENCE" --review "$REVIEW"
"$PYTHON" tooling/workflow.py status --integration "$PREPARED"
```

All participating default writers hand off exclusively through the canonical lock from activation through publication. Feature implementation and exact verification/review remain concurrent outside that lock. The lock does not exclude arbitrary editors, administrators, or other machines. Check-then-jj is not an atomic filesystem compare-and-swap.

Land passively checks stored default revision, workspace identity/staleness, operation state, live source bytes, executable modes, symlinks, missing files, nonignored untracked files and symlinks, and colocated Git HEAD/index/staged/unmerged state. Dirty, nonempty, conflicted, unrelated, stale, or unsupported sparse state refuses movement. An empty old default whose parent is an older ancestor of `L` may be migrated. Never stash, clean, reset, snapshot, or overwrite unowned work.

Ignored build and tooling artifacts may remain when preflight proves they stay ignored and do not collide with either tracked checkout footprint, including file/directory, symlink, and filesystem aliases. Untracked directories containing only empty subdirectories or safe ignored artifacts may also remain under those noncollision checks; preserve their physical identity. Any nonignored file or symlink introduced there is still unowned source work and blocks movement. Protect local passthrough paths without needlessly traversing or hashing ignored trees. Refuse collisions, ignore-policy exposure, or unproved preservation before movement. A successful jj checkout alone is insufficient: it can leave an ignored collision untouched, then snapshot those bytes on the next command. Never move or delete user artifacts to make the default pass.

Before changing the default, retain exact old revision `D` under a recovery bookmark. Precreate exact empty successor `S` of candidate `C` without a live workspace. Persist promotion intent and recheck the before-state. Use guarded normal jj editing to activate that exact `S`, not a metadata-only checkout or blanket stale update. Read back actual clean `S`, files, tree, index, and expected-old forward local bookmark movement `L` to `C`, including native Git export where needed. Record local promotion only after those observations.

Local `main` and the actual default now reflect the accepted integration before any push. Preserve unrelated workspaces and the original revision. Durable intent, receipt, and attempt records are separate and flushed before their external effects. Resume only exact recognized before/after states using persisted `S`; mixed states stop rather than inventing a replacement successor.

Under the same lock, recheck controls, evidence, review, both ADR histories, candidate, default, main, and target immediately before publication. Require independent fast-forward ancestry from actual remote `R`, an atomic expected-old lease, normal authentication/transport/server checks, and readback. A lease is not permission to rewrite history. Never use a forced refspec or bypass protections.

The target is resolved once for observation, fetch, push, readback, and recovery, including Git URL rewrites. Relative selectors resolve from the bound repository. Named remote transport overrides that cannot be preserved are rejected, not silently discarded. Optional `land` or `status` `--remote SAME_TARGET_SELECTOR` supplies only a relocated selector for the same physical target or unchanged canonical endpoint. It cannot change destination.

Inspect the separate flat `local` and `remote` classifications in `land` and `status` output, not a legacy `status` field. Local state can be `unpromoted`, `promoting`, `promoted`, `changed`, or `unknown`; remote state retains `current`, `integrated`, `missing`, `stale`, or `unknown` as applicable. Output also identifies actual remote `head`, `endpoint`, `ref`, `candidate`, `integration`, `transaction`, and observed `local_main`. `attempt` and `promotion` identify retained records or are null; `returncode` is the actual send outcome or null. `externally_present` is a separate boolean: inclusion observed without a prior local receipt is not retroactive proof of local-first publication. A fresh reviewed local adoption retains that provenance without sending anything. These facts are not interchangeable with successful delivery.

After interruption, reconcile actual state before any send. An unknown attempt blocks another send to the same target/ref while the remote is the old expected head or unobservable. Candidate or proven descendant reconciles without resend. A definite known rejection permits a fresh explicit attempt after full revalidation and unchanged `R`; a nonzero process exit alone is not definite rejection. A different known remote head fences the old expected-head attempt and requires new integration, verification, and review. It does not prove that the old transport never ran.

Preserve accepted local `C` after remote rejection or uncertainty. Base the next integration on `C` and the newly observed remote, never roll local main back to satisfy an old equality. Conflicting sealed ADR histories stop. Retain failed artifacts and refs.

## infrastructure boundaries

PRs remain optional. Actions and mandatory server-side checks remain deferred; do not activate them or weaken existing remote protections as a side effect of this tooling. Local serialization does not prevent administrators or other machines from writing. Actual server enforcement must be established separately.

See [the workflow policy](../.omp/skills/pr-workflow/SKILL.md) and [ADR 0005](adr/0005/README.md) for the adopted authority and delivery decision. This guide describes intended use; report actual checks and unexercised scope for each run.
