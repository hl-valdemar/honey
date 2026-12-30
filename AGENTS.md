style: before writing or reviewing `.hon` code, read [docs/style.md](docs/style.md).

## workflow routing (required)

- Before changing project files, creating parallel tasks, landing on `main`, or preparing an optional PR, read [the parallel implementation and guarded delivery workflow](.omp/skills/pr-workflow/SKILL.md).
- Before making a consequential product or design decision, read [the ADR convention](docs/adr/README.md). Product decisions belong exclusively to the user; implementation within approved scope does not require per-change human approval. Routine fixes restoring agreed behavior need no ADR.
- For compiler CLI verification, read [verify-honey](.omp/skills/verify-honey/SKILL.md).
- For changes to slice typing, lowering, checks, or pointer/length construction, read [verify-slice-bounds](.omp/skills/verify-slice-bounds/SKILL.md).

## bootstrap compatibility (required)

### local development

- Local development MAY pin an unpublished, retained compiler distribution that already supports every language feature adopted by the compiler and its production dependencies.
- Keep the pinned compiler with its matching `std/` and `ffi/` libraries, and retain the previous known-good distribution alongside it. Builds MUST NOT overwrite the pinned distribution or use a fresh build of the adopting checkout as their only bootstrap.
- Before accepting a local bootstrap change or syntax adoption, MUST verify the retained pin builds stage 1, stage 1 builds stage 2, and stage 2 passes self-hosting acceptance checks.

### public releases

- Each release MUST pin an already-published bootstrap compiler version and retain a known-good bootstrap binary for every supported platform.
- New syntax or semantics MUST follow a two-release rollout:
  1. Implement and release compiler support while keeping the compiler and its production dependencies buildable by the existing pinned bootstrap.
  2. Pin that published supporting release as the bootstrap before adopting the feature in compiler or production-dependency source. Implementation and self-adoption MUST NOT occur in the same release.
- Before publishing a release, MUST verify the pinned bootstrap builds stage 1, stage 1 builds stage 2, and stage 2 passes self-hosting acceptance checks. The bootstrap MUST be the pinned published compiler, rather than a fresh build of the release candidate.
