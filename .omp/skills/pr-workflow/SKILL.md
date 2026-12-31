---
name: pr-workflow
description: Use before changing Honey project files, creating isolated parallel tasks, verifying integration candidates, landing autonomously on main, or preparing an optional Gitea PR.
disable-model-invocation: true
---

# parallel implementation and guarded delivery

## authority

The user exclusively decides product direction, syntax, semantics, and public behavior or contract changes. Agents choose implementation details within approved product scope without per-change human approval. A product ambiguity stops only the affected work; independent tasks continue.

Agents may land independently reviewed and verified implementation changes within approved scope. Human quality checks and higher-level oversight are retrospective. Passing verification, writing an ADR, or publishing a change never grants authority to make a product decision.

Force pushes, history rewrites, deployment, deletion of unrelated data, and changes to server protections are not authorized by this workflow. Optional PRs do not authorize any of those operations either.

## decisions and records

Read [the ADR convention](../../../docs/adr/README.md) before making a consequential design decision. Product ADRs record the user's actual choices; agents may record consequential internal implementation decisions within delegated scope. Routine fixes restoring agreed behavior, contract-preserving refactors, and implementation of existing decisions need no new ADR. There is no ADR-per-commit requirement.

Record approved product decisions before implementation depends on them. Internal implementation decisions may be recorded before or in the same landing as their implementation. Drafts are editable; accepted entry directories and their attachments are immutable after first accepted landing on local `main`, even before remote publication. Check `recorded` against the actual UTC first-main acceptance date before sealing. Never amend a promoted ADR date. Preserve both local-accepted and remotely published histories.

[ADR 0002](../../../docs/adr/0002/README.md) defines the convention. [ADR 0005](../../../docs/adr/0005/README.md) revises [ADR 0003](../../../docs/adr/0003/README.md) with the complete local-first workflow. [ADR 0004](../../../docs/adr/0004/README.md) remains the admission architecture. Preserve all accepted folders and the legacy ADR unchanged.

## isolated parallel work

Use a separate external jj workspace, task revision, build output, scratch directory, and evidence directory for each concurrent feature or fix. Keep the integration checkout exclusively owned by the landing transaction. Parallel workers may investigate, implement, and perform feature checks concurrently; only integration and publication are serialized.

Inspect source ownership before workspace creation: `jj workspace add` can snapshot its source checkout. Never snapshot another active writer's checkout without authority. Use both `--ignore-working-copy` and `--at-op=@` for passive jj reads; those show stored snapshots, not unsnapshotted files. Inspect live files separately when needed.

Resolve the repository, remote, target, exact base commit, task revision, owned paths, and allowed actions before editing. Record remote freshness explicitly. Do not silently include unrelated integration work. An explicitly based workspace starts a new task revision; do not transfer dirty source edits unless required and attributable.

A shared checkout is permitted for strictly sequential work if one writer owns the whole edit–verify–publish transaction. It is not a shared writable directory for concurrent feature agents.

Stop on unexpected ownership changes, divergent operations, stale workspaces, or conflicts. Preserve work before reconciliation. Do not rewrite another task's revisions or shared ancestors. Use the runtime's selective-commit interface and its documented jj handoff when recording changes; never fall back to raw Git commits for project work.

## verification and independent review

Follow [the workflow guide](../../../docs/workflow.md) and use [the workflow tooling](../../../tooling/workflow.py) for isolated task preparation, exact-candidate evidence, and guarded landing. Its command interface is available with `python3 tooling/workflow.py --help`. Provision each task's owned Python environment with the pinned [runtime requirements](../../../tooling/requirements.txt) before verification. Use [the ADR validator](../../../tooling/adr.py) with explicit base and candidate identities.

Choose a nonempty check plan from trusted base or external policy, not from an unreviewed candidate's attempt to redefine its own checks. Unknown change areas require an explicit plan; broad automatic check-selection is not assumed. Documentation-only changes have their own real checks, not fake compiler-test results. Compiler/bootstrap checks retain the requirements in [AGENTS.md](../../../AGENTS.md).

Finalize the candidate and verify the exact immutable inputs in a private checkout. Record full base/candidate/tree identities, plan identity, command arguments, output, statuses, completion, and relevant toolchain and compiler/library identities. Missing tools, failures, interruptions, timeouts, unexpectedly empty execution, changed inputs, or stale evidence cannot produce a ready result. Retain failure evidence.

Obtain independent review bound to the same candidate and base. The reviewer checks approved product scope as well as implementation quality. Local review/evidence files are procedural records, not tamper-proof attestations. Verifier changes require independently established regression criteria; a candidate cannot earn publication merely by weakening its own verifier or plan.

Do not edit source or libraries while a verification run relies on them. Feature checks against an old base remain useful evidence, but do not prove the combined integration candidate after another feature lands.

## autonomous landing

Prepare an immutable integration with `integrate --repo DEFAULT --base L --head SOURCE FULL_ID --remote SELECTOR`. Repeat `--head` for explicitly selected finalized features. The candidate must include accepted local `L`, observed remote `R`, and every selected head. Reuse an existing sufficient descendant; otherwise combine outside the default checkout. Conflicts preserve work and stop readiness.

Use `verify --integration PREPARED`, then `review --evidence DIR --review FILE --reviewer NAME --scope-confirmed`. Feature-only verification cannot authorize publication. Evidence and independent review bind the preparation, exact candidate/tree/ordered parents, accepted local base, and trusted controls. Run the same accepted-local-base ADR judge against both local and remote accepted histories when distinct.

Use `land --integration PREPARED --evidence DIR --review FILE`. Under the canonical `honey-workflow/lock` in the physical common Git metadata directory, land rechecks ownership, evidence, review, histories, target, local main, and default state. Use the preparation output's actual `lock` path for writer handoff; `state` names its retained transaction directory. Participating writers hand off exclusively through that lock from activation through publication. It is not OS exclusion against arbitrary editors, and check-then-jj is not an atomic filesystem compare-and-swap.

Before any push, preserve the exact old default revision under a recovery bookmark, persist the exact precreated empty successor of the candidate, and advance the actual default checkout with guarded normal jj editing. Refuse dirty, staged, nonignored untracked files or symlinks, nonempty, stale, conflicted, unrelated, or unsupported default state rather than snapshotting or resetting it. Preserve ignored local artifacts only when preflight proves they remain ignored and cannot collide with either tracked checkout footprint, including filesystem aliases. Untracked directories containing only empty subdirectories or safe ignored artifacts may remain under those noncollision checks with their physical identity preserved; nonignored payloads still block movement. Refuse collisions, ignore-policy exposure, or unproved preservation before movement; never move or delete user artifacts to make a check pass. Read back the clean successor, tracked files, protected local passthrough paths, index, and accepted local `main` before recording promotion. Never substitute a metadata-only checkout or fabricated receipt. Preserve other workspaces.

Local `main` is accepted integration; observed `main@origin` is not acceptance. Revalidate under the same lock immediately before publication. Require independent fast-forward ancestry, an atomic expected-old remote-head lease, normal authentication and server checks, and remote readback. Do not force-push, rewrite history, or automatically retry.

Use `status --integration PREPARED` to reconcile actual local and remote facts. Retain intent, receipt, attempts, refs, and failed evidence. Resume only exact recognized before/after states using the persisted successor. Unknown sends block another send to the same target/ref while the remote is old or unobservable. Candidate or proven descendant reconciles without resend. A definite rejection permits a fresh explicit attempt only after revalidation. Changed remote state requires new integration and exact checks/review; preserve accepted local work, never roll it back to remote.

Optional `land` and `status` `--remote` accepts only an explicit relocated selector for the same pinned physical target, not a new destination. There is no caller-selected state directory or remote-only landing form. Explicit `integrate --git-only` supports genuine plain-Git defaults with ordinary clean checked-out-main fast-forward promotion; reject it in jj workspaces. Missing jj is not a Git fallback.

## CI and optional PRs

Runner provisioning and server-side CI remain deferred. Keep Actions disabled and required status checks off until a real runner, observed workflow run, and explicit policy update establish working enforcement. Retain the existing workflow file without substituting a passing placeholder job. Local gates are not independent server guarantees.

PRs remain optional for discussion or asynchronous inspection. When requested, use Gitea rather than assuming GitHub's CLI manages this repository. Name the actual forge repository, head, and target. Include why, changes, exact verification results, failures, and gaps. Read back the PR identity and candidate head. A PR does not implicitly start monitoring or grant deployment, merge-bypass, or cleanup authority.

Clean up only owned workspaces and branches within granted authority. Preserve unpublished edits and useful failure evidence. Never force-remove dirty workspaces or perform repository-wide rollback/cleanup.
