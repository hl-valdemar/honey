---
name: verify-slice-bounds
description: Exhaustively check bounded Honey slice construction against the real interpreter and debug/release native code. Use when changing slice typing/lowering, slice_check IR handling, either engine's bounds checks, or slice pointer/length construction.
---

# verify slice bounds

## promise and harm

**Property:** for the inputs below, `base[start..end]` succeeds exactly when `start <= end <= base.len`; success preserves the start pointer and reports length `end - start`, including an empty slice one past the end.

**Harm:** accepting an excessive end or reversed range can create a slice outside its storage and permit out-of-bounds memory access.

This is bounded exhaustive execution of production code, **not a mathematical proof or an unbounded formal verification claim**. No available source verifier used by this project supports Honey. Python enumerates actual Honey programs; it does not reimplement either engine's bounds-check algorithm. TLA+ would model a hand translation of a sequential arithmetic check rather than verify this implementation, so it is not the right tool here.

## run

From the checkout root on Apple Silicon macOS, with a working Honey distribution (executable **and matching libraries**) on `PATH`, or `build/honey`, Clang/macOS SDK, and `uv`:

```sh
uv run --no-project --no-config --python 3.12.12 .omp/skills/verify-slice-bounds/scripts/check.py
```

Python is pinned to CPython **3.12.12**, with no third-party packages; `uv` obtains that interpreter if absent. Tested toolchain: uv 0.12.19 and Apple Clang 21.0.0 (clang-2100.3.34.2). Honey has no version command: the runner records the bootstrap SHA-256, covered-source hashes, built compiler SHA-256, and Clang version. These are development checks, not pinned-published-bootstrap release acceptance.

The command builds the current checkout once into a disposable distribution, compiles one probe dispatcher in each native mode, and runs all inputs in all three engines. It never substitutes the installed compiler for the checkout compiler under test. Do not edit source or libraries concurrently with a run.

Results survive in the printed `build/verification/slice-bounds/run-*` directory:

- `run.json`: input domain, root, scratch, Python, bootstrap identity, and covered-source hashes.
- `native.hon` and `inputs/case-*.hon`: exact generated consumer programs.
- `actions.jsonl`: literal commands, cwd, statuses, stdout, and stderr, including compiler builds.
- `counterexample.json` on the first discrepancy: engine, base family, length, indices, source, and actual result.
- `result.txt`: pass count/time or failure. Temporary compiler/executables are removed even on failure; `cleanup.txt` additionally records successful completion's cleanup.

A pass must say **1,620 inputs; 4,860 engine checks**. A build error, timeout, process crash, different diagnostic, or missing tool is a failure, never a skipped pass. Status **42** with empty output means a successful probe; status **43** means wrong pointer or length. Invalid inputs must return **1**, print no stdout, and report `slice bounds are invalid` on stderr. Another trap is not equivalent: reversed ranges must be rejected before subtraction or pointer construction fails.

## bounds and assumptions

All combinations, without sampling:

- Base families: `[N]u8` array, `[]u8` slice, pointer to `[N]u8`, string.
- `N` in `0..4` inclusive; known contents use the first `N` bytes of `QRST`.
- Each of `start` and `end` independently in `{0, 1, 2, 3, 4, 5, 9223372036854775807, 9223372036854775808, 18446744073709551615}`.
- Runtime procedure parameters carry the bounds, rather than compile-time-only slice expressions. Native parameters come from argv; interpreter parameters come from a generated parameterless entry.
- Each input runs in the interpreter, native debug, and native release. Python's integer comparison supplies an independent accept/reject oracle; successful views are also checked for pointer and length preservation.
- Ordinary readable `u8` storage; Darwin arm64 has 64-bit `usize`. The original view and argv parsing must themselves work.

Not covered: other lengths/indices, element types or strides, zero-sized elements, mutability, element contents after slicing, sentinel validation, shorthand/default indices, indexing, `memcopy!`, forged/dangling pointers, unbounded many-pointers (which have no length to enforce), allocation failure, other targets, compiler bootstrap correctness, or all programs. Shared `slice_check` callers outside ordinary slice construction are **not** verified merely because they share the instruction.

## coverage and synchronization

Last confirmed production-code sync commit: **`d732319d4cc3d85d9b1ea3ccc384ba117c7cd52c`**.

| File | Covered code and relationship |
| --- | --- |
| `source/sema/check/check.hon` | `sequence_type`, `infer_slice`: recognizes the four base families and demands `usize` indices. |
| `source/lower/lower.hon` | `slice_parts`, `lower_slice`: obtains the logical bound, emits `.slice_check`, then offsets the pointer and subtracts the indices. Only the ordinary, explicit-index, non-sentinel path is covered. |
| `source/ir/ir.hon` | `Op.slice_check` and `emit`: guard is a non-value instruction retained in the instruction stream. |
| `source/interpreter/interpreter.hon` | `execute`, `.slice_check` dispatch: rejects `start > end` and, when present, `end > extra`. |
| `source/llvm/instructions.hon` | `emit_instruction`, `.slice_check` dispatch: unsigned comparisons plus `check_failure` before pointer/length construction. |

Check the actual enclosing names when moving code; dispatch branches, not whole files, define the coverage. When a covered function or its contracts change after the sync commit, inspect the change before trusting a pass. Use `git diff d732319d4cc3d85d9b1ea3ccc384ba117c7cd52c -- source/sema/check/check.hon source/lower/lower.hon source/ir/ir.hon source/interpreter/interpreter.hon source/llvm/instructions.hon` as a review aid, not as a proof of synchronization.

**Move the sync commit forward only after confirming that the generator, oracle, domain, and coverage still describe the code at the new commit, and rerunning the command.** Keep uncovered callers explicitly excluded. If the intended language contract changes, explain that change first, then update the oracle/generator and repeat mutation proof; never weaken rejection to any nonzero status to hide a finding. For changes that missed this check, use `/maintain-formal-verification-skill`.

## interpreting a failure

Read `counterexample.json`, the saved Honey input, and the corresponding action before changing anything. A code-level example is: create an empty array, request `[0..1]`, observe a successful view instead of `slice bounds are invalid`. This is a real bounds failure even when no element is dereferenced.

A rejected valid input, a successfully created invalid view, or the wrong pointer/length is a finding. Preserve it and report it without modifying product code. If the input is not well-typed, distribution discovery uses the wrong libraries, or the generated source no longer expresses the documented operation, that is a harness mismatch: fix the generator/setup, not the property. Reproduce with the exact saved source and the same freshly built compiler; do not replace it with a stale binary. Do not assume a pass proves excluded cases.

## mutation proof after changing this check

Use a disposable **copy of real production source**, never edit the working product tree just to prove sensitivity:

```sh
scratch=$(mktemp -d /tmp/honey-slice-mutation.XXXXXX)
cp -R source "$scratch/source"
cp build.hon "$scratch/build.hon"
ln -s "$PWD/std" "$scratch/std"
ln -s "$PWD/ffi" "$scratch/ffi"
printf '%s\n' "$scratch"
```

`build.hon` is required: `loader.project_root` uses it to locate `@std` and `@ffi`. Missing it causes a build/setup failure, not a detected mutation.

In that copy of `source/interpreter/interpreter.hon`, remove only the `.slice_check` branch's `end > extra` rejection. Run the same checker with `--root "$scratch"`. It must fail on `array`, length `0`, `start = 0`, `end = 1`: the interpreter produces a view instead of the required bounds diagnostic. This changes actual Honey source, rebuilds it, and exercises its public CLI; no model or expected outcome is mutated.

Also prove the other inequality: on a fresh copy, replace `.slice_check`'s `start > end` rejection with `continue` so the instruction fails to reject a reversed range. The checker must fail on an invalid reversed range with an incorrect result/diagnostic. Do not call a compiler build failure a detected semantic mutation.

Repeat with fresh copies for these parts of the property:

- Native upper bound: in `source/llvm/instructions.hon`, change the `.slice_check` comparison of `end` against `bound` from `icmp ugt` to `icmp ult`. The native probe must accept invalid `[0..1]` on an empty array and be rejected by the runner.
- Start pointer: in `source/lower/lower.hon`, change the final `lower_slice` pointer offset's `right = start` to `right = end`. The empty `[0..0]` view of a one-element array must fail the pointer check with status 43.
- Length: in the next instruction of `lower_slice`, change `.subtract` to `.add`. The one-past-end empty `[1..1]` view of a one-element array must fail the length check with status 43.

The native dispatcher reads only checker-generated decimal argv, after checking argc, with raw argv pointers and libc `strtoull`. This intentionally avoids Honey slice checks inside argument parsing: a mutation must reach the probe, not merely break the checker's parser. Do not expose this dispatcher as a general user-facing parser.

Remove only the printed scratch directories after their processes finish; retain their action/counterexample records if needed by copying their `build/verification/slice-bounds` results into the checkout's `build/verification` first. Run the normal command again on unmodified production source and require the original result. All five mutations must be seen to fail at the described consumer operation before claiming this sensitivity. It cannot automatically establish completeness of future input generators.

## recorded proof

On 2026-11-24, the unmodified production baseline passed in 58.1 seconds. All five real-source mutations above were then observed to fail at the stated slice operation, not at argument parsing or compilation. Exact mutant sources (`mutant.hon`), generated consumers, action logs, and counterexamples are retained under `build/verification/slice-mutation-proof/final/`. Those local evidence files are build artifacts, not required inputs to future checks. The disposable mutated source trees were removed; production sources were never edited.

After dropping the mutations, the normal command passed again: **1,620 inputs, 4,860 engine checks, 59.3 seconds**, with no product findings in this scope. Final baseline evidence: `build/verification/slice-bounds/run-pli3spx7/`.
