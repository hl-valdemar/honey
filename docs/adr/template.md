# decision record template

copy the fenced document into a new entry's `README.md`. replace every placeholder before first accepted landing on local `main`. use that landing's actual UTC date for `recorded`; correct a draft's planned date before landing if necessary. local acceptance seals the record even when remote publication is pending. omit `decided` unless the earlier decision date is known. add either `revises: "<predecessor-id>"` or `supersedes: "<predecessor-id>"` for a follow-up, never both. see the [format reference](README.md).

```markdown
---
schema: 1
id: "<id>"
recorded: "<actual-UTC-local-main-acceptance-date>"
---

# <decision title>

## context

<state the problem, constraints, and facts available to the decision authority.>

## decision

<state the complete adopted choice and its scope. distinguish user product decisions from delegated implementation decisions.>

## rationale

<give the documented reasons and credible alternatives. identify inference and unknown historical reasons rather than inventing intent.>

## consequences

<state obligations, costs, risks, compatibility effects, and implementation gaps.>

## evidence

<record supporting observations and their provenance. link local supporting files relatively. distinguish planned checks from observed results.>
```

for a follow-up, add `## changes from predecessor` with a relative Markdown link to the predecessor and the reason for the change. retain the complete resulting choice in `decision`; this section is not a textual patch.

a draft is not accepted merely because its metadata is complete. after the appropriate authority decides and the entry first lands on `main`, its entire folder is immutable. routine bugs, contract-preserving refactors, and implementation of existing decisions need no new record.
