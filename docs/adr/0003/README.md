---
schema: 1
id: "0003"
recorded: "2026-12-31"
---

# authority, parallel work, and autonomous delivery

## context

Honey is a single-contributor project. a mandatory PR does not inherently produce independent review when the same person is the only human decision-maker. the approved workflow direction separates product authority from implementation and landing authority.

the previous repository workflow requires PR-based integration and human approval. runner provisioning and server-side CI are deferred. local evidence remains procedural enforcement. the approved change replaces routine human landing gates without weakening review, bootstrap obligations, or server protections.

## decision

the user exclusively decides product behavior, including syntax, semantics, and public contracts. agents choose algorithms, internal representations, decomposition, and other implementation details within approved scope. they may implement and land that work autonomously after independent review and verification, without per-change human signoff. user quality oversight is retrospective. verification never grants product authority. unresolved product choices stop only affected work; independent tasks continue.

parallel implementation is the default. each task owns an isolated source tree, jj revision, scratch space, build outputs, and evidence. feature investigation, implementation, review, and checks may proceed concurrently. a shared checkout is allowed only for a strictly sequential transaction with one exclusive owner across editing, verification, and publication. no concurrent feature writers share that checkout or its writable outputs.

serialize integration and publication to `main`. start with one candidate per integration, not batches. construct the candidate against the exact current integration target. a verified feature result from an older base is insufficient. when another task lands first, incorporate it into a new integration candidate and renew affected review and verification against that exact identity.

pin a finalized immutable candidate before verification. use a private checkout and a nonempty explicit trusted check plan. record full base, candidate, and tree identities; plan identity; command arguments and working directories; output, status, and completion; and relevant toolchain identities. compiler checks also identify the retained bootstrap distribution and matching libraries when applicable. documentation-only plans are valid and need no fake compiler results.

missing commands, required checks, failed checks, timeouts, interruptions, unexpectedly zero cases, changed or dirty inputs, and stale evidence must not produce readiness. preserve failed evidence. require independent review tied to the exact candidate and accepted base. reviewers assess conformance to the approved scope, not grant new product authority.

a candidate must not weaken its own acceptance plan or ADR validation to authorize landing. trusted accepted-base or outside-candidate tooling owns those checks. changes to the verifier require independent regression evidence and review criteria. local editable evidence is procedural enforcement, not a tamper-proof attestation.

one landing transaction owns integration. it confirms the candidate incorporates the exact current target, review and verification identities match, required checks pass, and the [ADR contract](../0002/README.md) holds. publication must be non-force and fast-forward, with an atomic expected-old remote-head condition enforced at publication. reject unexpected remote movement even when the candidate could otherwise fast-forward. do not blindly retry, rewrite history, bypass protections, or force-push. read back the remote head before reporting successful delivery.

locks coordinate only owned local state. restart and status derive from actual repository, evidence, and remote state rather than a separate mutable coordinator's claim. a local lock does not exclude other machines or administrators.

PRs remain optional for discussion and asynchronous inspection. keep server-side CI deferred until a real runner and observed workflow run support an explicit policy change. do not disable or weaken existing server requirements to land. this decision changes no compiler behavior, bootstrap pin, release compatibility obligation, or server configuration.

## rationale

isolating task inputs and outputs removes most concurrent writer conflicts before serialization. only integration needs one shared publication order. allowing an exclusively owned sequential transaction avoids unnecessary workspace machinery when no concurrent writer exists.

exact-candidate evidence establishes what was checked; a feature head does not establish the behavior of a later combined result. the expected-old gate closes the race between an earlier remote observation and publication. remote readback prevents reporting a local action as confirmed delivery.

a fresh independent reviewer supplies a separate judgment without requiring duplicate builders and reviewers for every small change. optional PRs preserve useful discussion without treating ceremony as independence. retrospective human oversight leaves implementation agents able to proceed within the user's product choices.

the approved report prefers a small local evidence collector and guarded landing tool over a new orchestration service. trusted checks outside candidate control prevent self-authorization by weakening acceptance requirements. stronger independent enforcement needs server permissions and required checks, not stronger claims about local files.

## consequences

parallel feature readiness does not imply integration readiness. after a target change, work may need renewed integration, checks, and review. serialized landing limits concurrent publication while implementation remains parallel.

agents must retain failure evidence and report unexercised scope. local checks cannot prove product authorization, reviewer independence, or resistance to an owner rewriting evidence. review records must identify approved scope and reviewer confirmation without claiming machine-proved authority.

server protections can block a requested landing path. that is a constraint to report, not permission to bypass it. bootstrap safety remains required whenever relevant, even when unrelated documentation checks do not exercise it.

## evidence

the user approved the authority and delivery choices recorded in `honey-workflow-report.md`, supplied as a task artifact. that report explicitly chooses exclusive user product authority, autonomous implementation and landing after independent review and verification, retrospective oversight, optional PRs, isolated parallel work, and serialized expected-head publication. `honey-adr-format-proposal.md` carries the same authority boundary into decision records.

the reports state why the single-contributor context does not justify a mandatory PR or routine human signoff. they do not establish measured speedups, defect rates, live Gitea settings, or passing implementation checks. this entry claims none of those results and does not adopt the source post's throughput or bisection claims.

`tooling/workflow.py` and `tooling/test_workflow.py` are the intended delivery tool and focused regression files. the requirements above are intended guarantees, not evidence that the implementation already enforces them. priority one must demonstrate actual isolated jj operations and bounded local-remote landing failure cases before enforcement. no external publication is reported here.

no earlier decision date is established here, so `decided` is omitted. `recorded` names the first accepted publication date, not the preparation date. a draft value is proposed and must be checked against actual UTC at first landing; it does not prove publication occurred. the task-artifact names identify provenance; the complete adopted decision and its reasons are preserved in this record.
