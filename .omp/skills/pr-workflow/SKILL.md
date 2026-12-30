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

Record approved product decisions before implementation depends on them. Internal implementation decisions may be recorded before or in the same landing as their implementation. Drafts are editable; accepted entry directories and their attachments are append-only and immutable after first publication to `main`.

The convention and authority/delivery decisions are recorded in [ADR 0002](../../../docs/adr/0002/README.md) and [ADR 0003](../../../docs/adr/0003/README.md). [ADR 0004](../../../docs/adr/0004/README.md) records the delegated internal admission architecture and its experimental rationale. Preserve the existing legacy ADR unchanged.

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

A landing transaction owns integration. Construct the exact candidate against current target `main`; require the matching independent review, applicable verification, and ADR checks. No routine per-change human approval is required for implementation within approved scope.

Publish only a fast-forward candidate, with the expected old remote head enforced atomically at publication. A preflight read followed by an ordinary push is insufficient to enforce that condition. Check ancestry independently before using an expected-head lease; the lease is a compare-and-swap condition, not authority to rewrite remote history. Do not force-push or use forced refspecs. Reject unexpected remote movement rather than blindly retrying. Re-integrate and rerun affected checks after the base or candidate changes.

Read back the remote head before reporting successful delivery. Restart/retry handling must derive the result from actual remote state and retained evidence, not blindly repeat publication. A local lock coordinates participating local processes; it does not prevent another machine or an administrator from writing.

## CI and optional PRs

Runner provisioning and server-side CI remain deferred. Keep Actions disabled and required status checks off until a real runner, observed workflow run, and explicit policy update establish working enforcement. Retain the existing workflow file without substituting a passing placeholder job. Local gates are not independent server guarantees.

PRs remain optional for discussion or asynchronous inspection. When requested, use Gitea rather than assuming GitHub's CLI manages this repository. Name the actual forge repository, head, and target. Include why, changes, exact verification results, failures, and gaps. Read back the PR identity and candidate head. A PR does not implicitly start monitoring or grant deployment, merge-bypass, or cleanup authority.

Clean up only owned workspaces and branches within granted authority. Preserve unpublished edits and useful failure evidence. Never force-remove dirty workspaces or perform repository-wide rollback/cleanup.
