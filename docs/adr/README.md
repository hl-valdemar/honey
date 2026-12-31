# architecture decision records

an ADR records an actual consequential product or design decision and its rationale. it is not a task report or a record of every commit.

## when to record a decision

ask whether the change introduces or revises intended product behavior, a design contract, or an architectural constraint. restoring agreed behavior needs no ADR. neither do routine bug fixes, contract-preserving refactors, implementation of an existing decision, or investigations without a chosen direction. difficulty and diff size do not determine the answer.

a fix that resolves unspecified semantics or changes a contract needs a record of that decision. the user exclusively decides product behavior, including syntax, semantics, and public contracts. agents may decide consequential internal implementation details within delegated scope without human approval. writing an ADR grants no additional authority.

## layout and metadata

new entries use `docs/adr/<id>/README.md`, with optional supporting files inside the same folder. IDs are decimal strings padded to at least four digits. they are permanent, unique, and never reused after publication. gaps are allowed. serialized integration allocates final IDs and resolves draft collisions.

use the [template](template.md). schema 1 permits only these frontmatter keys:

| key | meaning |
| --- | --- |
| `schema` | required integer `1`. |
| `id` | required quoted decimal string matching the folder name exactly. |
| `recorded` | required valid `YYYY-MM-DD` UTC calendar date of first accepted landing on local `main`. |
| `decided` | optional valid date of the decision, only when known. |
| `revises` | optional quoted predecessor ID, for a refinement retaining the overall approach. |
| `supersedes` | optional quoted predecessor ID, for a complete replacement. |

use at most one predecessor field. quote dates in frontmatter. omit unknown decision dates rather than reconstructing them. check draft dates against actual UTC before first accepted landing on local `main`. local acceptance seals the record even when remote publication is pending. never amend a promoted record's date; resolve later corrections append-only. a draft date does not prove acceptance occurred.

put the title in one Markdown H1. include `context`, `decision`, `rationale`, `consequences`, and `evidence` sections. follow-ups also include `changes from predecessor` and a relative Markdown link to the predecessor. every follow-up restates the complete resulting decision, including retained requirements. readers must not need to apply textual amendments.

the predecessor reference must be an actual hyperlink in the main document. an unused reference definition, an image source, or a link only in an attachment does not satisfy it. destinations in Markdown links, images and reference definitions are validated regardless. HTML validation covers `href`, `src`, XLink `href`, responsive-image `srcset`/`imagesrcset`, video `poster` and object `data` in their supported element contexts; resource URLs do not become predecessor hyperlinks.

Markdown structure follows CommonMark after removing the validated main file's metadata; HTML text and reference contexts follow HTML5. the first active HTML `base` with `href` supplies document URL context for relative resources, hyperlinks and fragments; foreign and inert examples do not. a base is context, not a fetched resource, and does not waive repository-boundary or filesystem-URL rules. supporting Markdown is parsed as written, without guessing at frontmatter. leave a blank line before reference definitions that follow paragraphs. duplicate definitions and explicit unresolved references are rejected; code examples and HTML text content are not live links. validation does not execute scripts, fetch remote targets, or impose a CSS/layout policy.

## acceptance and history

drafts remain editable. acceptance requires the appropriate authority's decision and first landing on `main`. the user decides product choices. agents may accept implementation choices within delegated scope and land after independent review and verification. implementation-quality oversight by the user is retrospective, not per-change signoff.

after acceptance, the entire entry folder is immutable. do not edit, remove, rename, replace, add attachments, change file modes or types, or introduce symlinks. even an editorial correction requires a new entry that restates the decision. harmless typos may remain. withdrawing an approach is a new decision, not a deletion.

histories are linear. a follow-up names an accepted predecessor, or an earlier entry in the same explicitly ordered landing. it must target the current end of its history. each entry has at most one successor across both relation types. missing targets, self-reference, cycles, and competing successors are invalid. if another successor lands first, reconsider the draft against that new current decision.

current state follows predecessor links, not numeric order, dates, or mutable status fields. the entry without a successor is current for its history. any catalog is a rebuildable view outside immutable folders. overlapping independent entries require review of their scope or a predecessor relation.

## evidence and checks

state the decision and enough rationale in the main document. attachments supply supporting detail, not the only statement of the choice. preserve relevant observations and provenance. distinguish documented reasons, present-day inference, unknown history, intended guarantees, and observed results. review attachments for secrets and redistribution restrictions before publication.

use relative links for local documents. new links must resolve inside the repository. accepted links are not repaired in place when mutable source paths move. cite source revisions where the historical source identity matters.

`tooling/adr.py` is the structural validator. it compares explicit accepted-base and candidate commit identities. integration uses the same trusted local-base checker against both accepted local and published remote bases when distinct, preserving both frozen histories. its intended checks cover frozen content, metadata, required sections, predecessor relationships, and new local links. `tooling/test_adr.py` contains its focused regression cases. those checks must be demonstrated before enforcement. validation does not decide whether a change warrants an ADR, whether `revises` is the right classification, whether rationale is truthful, or whether implementation conforms. those are review responsibilities. a local validator is not tamper-proof server enforcement.

## existing records

- [0001: error-tolerant compilation](0001-error-tolerant-compilation.md) remains unchanged as a frozen legacy exception. identity `0001` is reserved. do not invent its metadata or missing historical rationale.
- [0002: append-only ADR convention](0002/README.md) defines the new format.
- [0003: authority, parallel work, and autonomous delivery](0003/README.md) defines workflow authority and landing requirements.
- [0004: admission execution and process lifetimes](0004/README.md) records the internal architecture selected from implementation experiments.
- [0005: local-first integration and publication](0005/README.md) revises 0003 and states the complete current authority and delivery decision. 0004 remains independently applicable.
