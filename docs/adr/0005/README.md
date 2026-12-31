---
schema: 1
id: "0005"
recorded: "2026-12-31"
revises: "0003"
---

# local-first integration and publication

## context

[ADR 0003](../0003/README.md) separates user product authority from autonomous implementation and delivery. Its remote-focused landing description does not require the accepted integration to appear in local main and the actual default checkout before publication. A successful remote update alone leaves the local integration state ambiguous.

This decision retains isolated parallel work and exact-candidate admission. It makes local acceptance an observable transition before remote publication, with separate bases and recovery facts. [ADR 0002](../0002/README.md) remains the immutable-record convention. [ADR 0004](../0004/README.md) remains the admission execution architecture.

## changes from predecessor

Local main now means the last verified, independently reviewed integration, not a tracking alias for remote main. The default checkout must actually reflect that accepted candidate before any push. Preparation, evidence, review, promotion, and attempts bind one exact integration. Accepted local and published remote ADR histories are both sealed. The public interface uses an immutable integration record rather than a remote-only landing call or caller-selected state directory.

This is a refinement of 0003's authority, isolation, and guarded delivery approach, not a replacement of product policy or admission protections.

## decision

### authority and parallel ownership

The user alone decides product direction, syntax, semantics, public behavior, and public contracts. Agents choose algorithms, internal representations, decomposition, and implementation details within approved scope. They may implement and land after independent review and verification without per-change human signoff. User quality oversight is retrospective. Product ambiguity stops affected work only; independent tasks continue. Verification, an ADR, or publication grants no product authority.

Each concurrent feature owns isolated source, revision, build outputs, scratch paths, and evidence. Investigation, implementation, review, and feature checks may run concurrently. A plain shared checkout remains valid for strictly sequential work with one exclusive owner across editing, verification, and delivery. Parallel feature agents never share writable source or build outputs and never edit the default checkout concurrently.

Serialize only shared integration, default activation, and publication. All participating default writers hand off exclusively through the canonical lock in the physical common Git metadata directory's `honey-workflow/`. Bind the physical default root, real jj repository/workspace, and common Git directory. The lock coordinates participants, not arbitrary editors or other machines. A filesystem check followed by jj is not an atomic filesystem compare-and-swap. Observed late changes stop before snapshot-capable commands.

### preparation and admission

Select explicit finalized feature heads and exact accepted local base `L`. Independently observe expected remote base `R` through the bound publication target. Import only selected exact offers under unique retained refs without snapshotting unowned source; keep provenance and make the heads visible in central passive jj history. Disable observing-import tracking behavior that could advance accepted local main. `main@origin` describes that endpoint's observed state only.

Candidate `C` contains `L`, `R`, and every selected offer. Remove redundant heads and reuse an existing sufficient descendant exactly. Otherwise construct a combined commit outside the default checkout without rewriting shared features. Conflicts preserve tips and candidate state but produce no ready preparation. Zero offers are valid only when actual `R` advances `L`; an empty candidate is not an integration.

The immutable preparation binds repository and target identity, unique transaction, `L`, `R`, selected offers, controls, and full candidate commit/tree/ordered parents. Complete any configured signing before pinning. Every new candidate ID requires exact verification and independent review, even if its features were checked separately.

Choose a nonempty explicit plan from trusted accepted local `L` or external policy. Unknown change areas require a plan rather than assumed check selection. Record policy and implementation authors, exact revisions, plan/tool/input identities, command arguments and working directories, streams, status, completion, and relevant toolchain identities. Compiler checks identify the retained bootstrap and matching libraries when applicable. Documentation-only checks are real documentation checks, not invented compiler results.

Missing commands, failures, timeouts, interruptions, unexpectedly empty execution, changed or dirty inputs, incomplete process cleanup, and stale evidence cannot produce readiness. Retain failures. A fresh independent reviewer assesses the exact candidate and approved scope. Evidence and review bind the preparation digest and exact revisions. Declared identities and editable local files are procedural evidence, not authentication or tamper-proof attestation.

Retain ADR 0004's trusted execution boundary: run judges from pinned trusted code with explicit candidate data paths, isolated Python startup, protected helper inputs, and preserved interpreter invocation bindings. Bind all selected inputs before any check. Candidate implementation must not execute inside independent assertion/counting interpreters. Maintain process-level input write denial, the transient nested launcher, owned live process-group supervisors, per-run completion barriers, and required cleanup before readiness. Nested expected rejections do not poison unrelated completed runs. Uncatchable top-level termination is not graceful cleanup.

Candidates cannot weaken their own plan, judge, or ADR checks to authorize admission. Verifier and helper changes require independent regression evidence and review. Use the same retained `L`-selected trusted ADR checker against both accepted `L` and published `R` when distinct, during verification and every landing recheck. Preserve all frozen folders and legacy 0001 unchanged; reject competing successors and ID collisions. Routine restoration, contract-preserving refactoring, and implementation of existing decisions need no new ADR.

Check `recorded` against the actual UTC date of first accepted local-main landing before preparation. Local promotion seals the entire ADR folder even before remote publication. Never amend its date after promotion. Later errors require a new append-only record or authorized resolution, not fabricated historical intent. Do not change the ADR schema or validator contract.

### local acceptance before publication

Passively inspect stored default revision `D`, workspace identity/staleness, operation state, non-following live source manifest, and colocated Git HEAD/index/unmerged/staged state. Include bytes, executable modes, symlinks, tracked missing files, and nonignored untracked files and symlinks. Refuse dirty, nonempty, conflicted, unrelated, stale, or unsupported sparse state. An empty `D` based on an older ancestor of `L` may be migrated. Preserve other workspaces and all unrelated work; never normalize, stash, clean, reset, or snapshot unowned state.

Protect local passthrough state separately from tracked source. Permit ignored artifacts only when their effective ignoring is retained and neither tracked checkout footprint can collide with them, including file/directory, symlink, and filesystem aliases. Untracked directories containing only empty subdirectories or safe ignored artifacts may remain under the same noncollision checks; preserve their physical identity. Any nonignored file or symlink appearing there still blocks movement. Refuse collisions, ignore-policy exposure, or unproved preservation before movement. Do not copy, move, remove, or needlessly traverse and hash ignored trees to make a checkout look clean.

Retain exact `D` under a recovery bookmark. Precreate exact empty successor `S` of `C` without a live workspace. Persist promotion intent binding `D`, `S`, recovery identity, evidence, and review. Recheck the before-state, then activate `S` with guarded normal jj editing. Never substitute metadata-only checkout or blanket stale-workspace repair. Read back actual `S`, clean files/tree/index, and atomically expected-old forward local bookmark movement from `L` to `C`, including required native Git export/readback. Write a local receipt only after these actual observations.

Durably flush files and parent directories before external effects. Keep immutable preparation, promotion intent/receipt, and publication attempts separate. Retain failed artifacts and refs. Resume only exact recognized before/after states using persisted `S`; mixed states block another promotion rather than inventing successors or silently repairing state.

### publication and recovery

Under the same land lock, revalidate controls, evidence, review, both ADR histories, local main, actual default, candidate, and target immediately before push. Local accepted `L` and expected remote `R` remain distinct. Resolve the effective target once for observation, fetch, push, readback, and recovery, preserving normal authentication and transport/server checks. Reject unsupported named-remote overrides rather than silently discarding their behavior.

Publish exact `C` only after local acceptance. Independently establish fast-forward ancestry from actual `R` and enforce an atomic expected-old lease. A lease is not authority to rewrite history. Never use a forced refspec, bypass protections, or blindly retry. Read back remote state before reporting publication.

Expose local and remote facts separately. Remote inclusion without a prior local receipt is externally present, never backdated local-first delivery. Unknown ancestry remains unknown. Preserve accepted local `C` after remote rejection or uncertain transport.

An unknown send blocks every new send to the same target/ref while the remote is the old expected head or unobservable. Candidate or proven descendant reconciles without resend. A definite known rejection allows a fresh explicit attempt only after full revalidation and unchanged `R`; a nonzero process exit alone is not definite rejection. A different known remote head fences the old expected-head attempt for a newly prepared, verified, and reviewed integration without claiming the old transport never ran. Integrate from accepted local `C` and actual observed remote state; never roll local main back merely to satisfy an old equality. Conflicting sealed ADR histories stop.

### interface and infrastructure boundaries

The [workflow guide](../../workflow.md) defines invocation examples. The interface is `workspace`, `integrate --repo DEFAULT --base L --head SOURCE FULL_ID --remote SELECTOR`, integration-bound `verify`, evidence-bound `review`, and `land` or `status --integration PREPARED`. Repeat heads for selected features. Feature-only verification remains available but cannot publish. There is no remote-only landing form, public phase API, daemon, alternate state directory, or fabricated local receipt.

Optional land/status remote selection only relocates the same pinned physical target or unchanged canonical endpoint. It cannot change destination. Explicit `integrate --git-only` supports genuine plain-Git central defaults with private combination and ordinary clean checked-out-main fast-forward promotion, without synthetic empty commits or jj calls. Reject it in jj workspaces. Unavailable jj is a failure, not implicit fallback. Central depot ownership is explicit operator authority, not a credential attestation.

PRs remain optional for discussion and asynchronous inspection. Server CI remains deferred until a real runner, observed workflow run, and explicit policy change establish enforcement. Retain the existing workflow without placeholder success; do not activate CI or weaken existing server requirements. No compiler behavior, bootstrap pin, release compatibility obligation, credentials, or server configuration changes are adopted.

## rationale

Private feature ownership removes most concurrent writes before serialization. One canonical shared lock then protects actual integration invariants without restricting independent feature work. Local main and the default checkout make accepted integration visible before a remote side effect. Separate remote observation avoids confusing a fetch with acceptance.

Exact preparation binds what was combined to what was checked. Durable exact successor and before/after records permit honest reconciliation without guessing checkout identity. Refusal preserves unowned edits where a local procedural lock cannot provide OS exclusion. Expected-old publication and readback address remote races without authorizing forced history changes.

Sealing both ADR histories preserves design auditability from first delivery, including local-only acceptance. Full follow-up records let readers understand current choices without assembling amendments.

## consequences

Feature readiness is not integration readiness. Changed combinations or bases require new exact checks and review. Local acceptance may precede remote delivery for an extended period; that is retained verified work, not a reason to reset main. Mixed default states require explicit reconciliation.

Local records cannot prove reviewer honesty, user authorization, or resistance to an owner rewriting evidence. Server enforcement remains separate. These requirements add bounded state and recovery obligations, not a new coordination service or routine human gate.

## evidence

The user approved correcting delivery order to central history, exact integration admission, local main/default acceptance, then publication while preserving parallel features and exclusive user product authority. The selected implementation contract uses one immutable preparation plus integration-bound evidence/review and durable promotion/attempt records.

An owned prototype on jj 0.40.0 and Git 2.54.0 (Apple Git-157), grounded in Honey `8a69e3f48d98854bd6fd683afceb042e647f1e1b`, exercised native and colocated repositories. It covered a precreated empty successor, normal default editing, recovery preservation, and a real receive observing local main, successor parent, and file content before receipt. It also showed that metadata-only checkout leaves live files unchanged and tracked remote imports can advance local main without moving the default. These observations establish installed mechanics only, not implementation acceptance. Actual acceptance still requires exact-candidate consumer checks, local-remote failure cases, and independent artifact review.

Further owned native/colocated probes preserved noncolliding ignored binary, executable, cache, and symlink data through checkout and the next writable jj command. A tracked-path collision or removal of the effective ignore rule initially preserved the same bytes but caused the next command to snapshot them. A preparation attempt against the real default also found an empty untracked tooling directory. Extended owned probes preserved empty-directory inode and mode through checkout and the next writable command without snapshotting data. These results distinguish safe passthrough state from source work that must block movement. No project data was moved or deleted by those probes.

No earlier decision date is established, so `decided` is omitted. The draft `recorded` value matches the observed UTC date and must be checked at actual first-main acceptance. This record reports no implementation check results or external publication.
