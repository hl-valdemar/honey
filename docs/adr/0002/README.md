---
schema: 1
id: "0002"
recorded: "2026-12-31"
---

# append-only architecture decision records

## context

Honey needs explicit records of consequential decisions and their rationale. code, revision history, and scattered conversations do not reliably preserve intent. the approved workflow reports choose decision records as the first increment of workflow priority one, before the tooling that enforces their structure.

Honey already has a [flat legacy record](../0001-error-tolerant-compilation.md). it lacks the proposed metadata and rationale sections. migration cannot recover reasons that were never recorded.

## decision

record actual consequential product or design choices, not tasks. a new or revised intended behavior, design contract, or architectural constraint warrants an ADR. routine bug fixes restoring agreed behavior, contract-preserving refactors, implementation of existing choices, and investigations without a chosen direction do not. there is no ADR-per-commit requirement.

new entries occupy `docs/adr/<id>/` with a mandatory `README.md` and optional collocated supporting files. IDs are unique decimal strings padded to at least four digits, permanent after publication, and never reused. gaps are allowed. serialized integration allocates final IDs and resolves draft collisions.

schema 1 frontmatter requires integer `schema: 1`, a quoted `id` matching the folder, and `recorded`. `recorded` is the actual UTC date of first accepted landing, not an inferred historical decision date. optional `decided` records a known decision date. valid dates use `YYYY-MM-DD`. optional quoted `revises` or `supersedes` names one predecessor. no other metadata keys are allowed. the title belongs in the Markdown H1, not metadata.

main documents contain context, the complete decision, rationale, consequences, and evidence. follow-ups also explain changes and link to their predecessor. `revises` refines the same approach; `supersedes` replaces it entirely. both restate the complete resulting decision, including retained requirements. neither is a textual amendment.

histories are linear. an entry has at most one predecessor and one accepted successor across both relation types. the predecessor must be accepted or earlier in the same explicitly ordered landing. follow-ups target the current end, not an older ancestor. reject missing targets, self-reference, cycles, and competing successors. derive current state from those links. do not maintain mutable status fields or infer replacement from IDs or dates.

drafts remain editable. acceptance requires the appropriate authority's choice and first landing on `main`. the user exclusively decides product behavior and public contracts. agents may decide and record consequential internal implementation choices within delegated scope, without per-change human approval. writing or landing a record grants no product authority.

freeze the entire accepted folder, including attachments. reject edits, removals, renames, additions, replacements, mode changes, and file-type changes. do not use symlinks. substantive and editorial corrections use new records; harmless typos can remain. preserve legacy identity `0001` and its existing file unchanged as an explicit exception to the new layout.

keep supporting evidence local when appropriate and permitted. summarize decision-critical observations and provenance in the main document. distinguish facts, inference, unknown historical reasons, intended guarantees, and observed implementation results. review attachments for sensitive material and redistribution restrictions before immutable publication.

mechanical validation compares explicit accepted-base and candidate identities, checks the frozen ledger, validates new metadata and predecessor relationships, and resolves new local links inside the repository. review decides whether a record is warranted, whether scopes overlap, and whether the semantic classification and rationale are sound. no semantic ADR-per-change gate is adopted.

## rationale

the fixed main filename makes links predictable. minimal metadata avoids a second mutable registry. explicit predecessor links express evolution without editing history. full restatements cost repetition but let readers understand the current choice without assembling amendments.

linear histories avoid unresolved overlapping amendments and multi-parent consolidation rules. whole-folder immutability preserves the evidence considered with the choice. retaining the legacy record avoids an unauthorized migration and invented historical metadata.

requiring records for every bug or commit would document activity rather than decisions. structural checks can enforce the ledger contract, but cannot determine whether a product decision was actually authorized.

## consequences

accepted spelling errors and stale source links cannot be repaired in place. later corrections require another record when worthwhile. concurrent drafts may need new IDs and reconsideration after another successor lands.

local validation is procedural protection, not tamper-proof storage or proof of implementation conformity. the validator and its accepted and rejected examples must be demonstrated before mandatory enforcement. the [format reference](../README.md) and [template](../template.md) remain editable guidance outside frozen entry folders.

## evidence

the user approved the direction recorded in `honey-adr-format-proposal.md` and `honey-workflow-report.md`, supplied as task artifacts. the format proposal specifies the folder layout, minimal metadata, immutable publication boundary, linear histories, complete follow-ups, and unchanged legacy treatment. the workflow report makes these records priority one's first increment and rejects an ADR for every task.

this entry preserves those approved choices and their stated reasons. it does not adopt every recommendation in the research report. no earlier decision date is established here, so `decided` is omitted. `recorded` names the first accepted publication date, not the preparation date. a draft value is proposed and must be checked against actual UTC at first landing; it does not prove publication occurred.

`tooling/adr.py` and `tooling/test_adr.py` are the intended validator and regression files. this entry states their required behavior, not a claim that their checks have passed. the evidence artifacts are provenance names, not repository attachments or durable links; the adopted decision and reasons are restated above.
