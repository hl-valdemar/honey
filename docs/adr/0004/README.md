---
schema: 1
id: "0004"
recorded: "2026-12-31"
---

# isolate admission execution and own process lifetimes

## context

[ADR 0003](../0003/README.md) requires exact-candidate verification, independent admission checks, immutable inputs during checks, and cleanup before readiness. implementation exposed failures that pathname pinning and successful unit counts did not prevent.

a real fixture set `PYTHONPATH=.` and placed `argparse.py` in the candidate. the trusted ADR check imported that file, exited successfully before validating a frozen legacy edit, and produced ready evidence. macOS accepted identical nested sandbox profiles but rejected changed profiles needed by the verifier's own consumer tests. a later exact-candidate run passed its tests but emitted an uncaught process-group cleanup error. a subsequent protected run placed a deliberate nested handler error in the outer launcher's global failure state. these are implementation failures, not permission to weaken the workflow.

## decision

run admission judges from the trusted checkout. pass candidate data through an explicit root rather than making it the implicit judge working directory. isolate the mandatory Python checker's startup imports; accepted-base helper imports come only from the pinned tooling bundle. the external bootstrap checker is standalone. protect the tooling bundle as admission code so helper-only updates require independent regression evidence and review. preserve a selected interpreter's invocation path while recording and validating its resolved identity. apply the same path-binding model to active argument files, configurations, and declared inputs, not only executable files.

keep candidate implementation out of the interpreters that make independent assertions and count cases. use real subprocess CLI outcomes or independent protocol consumers, not candidate imports into trusted reporting. distinguish a verified domain rejection from a crash, usage error or successful operation that did not perform the requested check. retain each worker's streams and progress independently of aggregate completion; missing or interrupted outcomes are not completed coverage.

use process-level write denial for candidate and trusted inputs on the current macOS implementation. a transient, run-owned launcher applies the union of ancestor and child protections outside the child sandbox. it offers no unprotected nested execution and owns no persistent task or delivery state. output descriptors must not write protected inputs.

each command has a live owned session leader until its process group has been stopped and reaped once. each verification run owns its admitted work and required cleanup outcomes, including a completion barrier for nested runs. nested runs inherit input protections, not an undifferentiated global failure bucket. a consumer test may assert a rejected child run without poisoning a completed sibling or parent run. distinguish malformed requests from actual process cleanup failures.

serialize launch admission, registration, and shutdown. handle ordinary termination and nested-client death, including raw subprocesses. verification must not persist ready before required owned cleanup succeeds. an uncatchable top-level process kill is not a graceful cleanup guarantee.

these choices implement the existing workflow contract. they do not change product authority, Honey syntax or semantics, bootstrap policy, compiler target commitments, or server protections.

## rationale

trusted execution context fixes the shared cause of import and interpreter-wrapper bypasses; adding module-name exclusions would leave the same ambient lookup problem. a protected bundle is conservative but does not require guessing each future helper dependency.

bind all selected check inputs before the first check runs. hashing later inputs lazily can trust bytes replaced by earlier candidate execution. protect the complete set for every check.

ancestry that cannot be established remains unknown. a failed ancestry query does not prove that publication failed.

retain the judge's explicit private-home and workflow-path context for its landing recheck. derive those bindings from retained evidence without recording caller environment snapshots. task-relative target configuration belongs to the task checkout; a different launcher directory must not select a different publication remote. resolve the effective Git publication endpoint once and bind all remote phases to it literally, rather than replaying a URL through potentially different read and push rewrites.

use maintained CommonMark and HTML5 parsing. global text stripping confused escaped delimiters and raw HTML attributes with code spans; a partial HTML parser could also credit text inside `textarea` as a hyperlink. parser structure, not angle-bracket matching, determines actual references. pin dependencies and each task's interpreter instead of extending competing lexical approximations. no document code or remote target is executed.

physical path safety follows filesystem identity. lexical spelling cannot establish containment on a case-insensitive volume, while casefolding would merge distinct paths on a case-sensitive one. retain invocation spelling and order separately from physical safety identity. direct interpreter entrypoints and control-plane programs belong to the frozen inputs, not an unspecified descendant closure.

document URL context also belongs in the model. the first active HTML base affects resource, hyperlink and fragment resolution, including main predecessor references. it is not itself a fetched filename; retain the distinction between local repository destinations and external URL context.

a run-owned launcher preserves nested protection without a persistent coordinator. read-only disk images blocked writes in a probe, but add mounting and cleanup machinery to each verification fixture. skipping protection for verifier-upgrade tests would invalidate the property those tests must establish.

Darwin permits a process-group cleanup error even for an owned zombie-only group. a non-reaping wait alone therefore does not establish a safe signal target. a live supervisor preserves group ownership until cleanup and avoids suppressing the error or signaling a possibly unrelated group.

## consequences

trusted check plans must address candidate files explicitly. helper-only tooling changes receive upgrade scrutiny. judges cannot rely on candidate-relative Python module discovery. the launcher and supervisor add lifecycle code that needs real interruption, descendant, and nested-input regressions.

this is a consequential internal architecture choice made within delegated implementation authority. it requires no new product decision or per-change human signoff. it does not make local evidence tamper-proof, prove reviewer honesty, or remove the need for independently reviewed acceptance criteria.

## evidence

[the implementation probes](evidence/probes.md) preserve observed counterexamples and the alternatives tested. the probes establish why the architecture was selected, not that every implementation obligation already passes. the final candidate must still pass the focused consumer cases and exact-candidate gate without cleanup errors.
