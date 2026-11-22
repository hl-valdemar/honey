# C binding generation

Translate a local C header into usable Honey bindings, import a hyphenated package name, regenerate without churn, and refuse to overwrite locally edited generated output.

## Sub-features

- `bindings-selected`: select the header's `ANSWER` macro with `--symbol`.
- `bindings-consumer`: import `@ffi/my-lib_2` as `my_lib_2` and run a native consumer.
- `bindings-regenerate`: preserve identical output and recipe across regeneration.
- `bindings-all`: generate supported declarations with `--all` and retain diagnostics.
- `bindings-preserve`: fail explicitly instead of replacing edited generated output.

## How to get to it (user POV)

- Run `honey translate-c <name> --project <project> --header <header> --symbol <name>`.
- Use `--all` instead of `--symbol` for all supported declarations.
- Import the resulting `@ffi/<name>` package and build the application normally.
- Repeat the original generation command to regenerate.

## Driving it with bash

Preconditions:

- Launch/doctor prerequisites hold; `C new P` creates a fresh project.
- Use the checkout's real local `tests/cimport/fixtures/bindings.h`, which defines `ANSWER` as `(6 * 7)` and also includes unsupported declarations for the `--all` journey. No external library install or network access is needed.

Run:

```sh
.omp/skills/verify-honey/scripts/verify.py bindings
```

- **Select.** `C translate-c my-lib_2 --project P --header "$ROOT/tests/cimport/fixtures/bindings.h" --symbol ANSWER` returns `0` and creates `P/ffi/my-lib_2/bindings.hon` and `.honey-cimport` in that package. Save both.
- **Regenerate.** Repeat the exact command. Require byte-identical bindings and recipe, not just status `0`.
- **Consume.** Write this actual user source to `P/source/main.hon`:

  ```hon
  import "@ffi/my-lib_2"
  main proc() i32 { return my_lib_2.ANSWER }
  ```

  `C build P` returns `0`; `P/build/app` returns **42**. A generated file alone is insufficient proof.
- **All declarations.** `C translate-c all_bindings --project P --header "$ROOT/tests/cimport/fixtures/bindings.h" --all` returns `0`; retain stderr as well as `P/ffi/all_bindings/bindings.hon`. Read omission diagnostics even on success.
- **Protect edits.** Append `# verification local edit` to the selected package's generated bindings, snapshot the edited bytes, and repeat the selected-symbol command. Require status `1`, stderr containing `refusing to overwrite`, and unchanged edited bytes.
- **Proof.** Retain `bindings-input.h`, `bindings-selected.hon`, `bindings-recipe.txt`, `bindings-consumer.hon`, `bindings-all.hon`, `bindings-preserved-edit.hon`, all `bindings-*` action records/streams, and result/cleanup evidence. Require `PASS: bindings` after the expected refusal.

## Gotchas

- `--all` and `--symbol` are mutually exclusive. `--all` can succeed while reporting unsupported omissions; an explicit unsupported symbol must fail.
- Hyphens remain in the directory and import path; only the inferred namespace replaces them with underscores.
- `translate-c` does not install or link libraries and creates no C bridges. This consumer uses a constant, so no unprovided foreign function is called.
- Do not regenerate into the checkout's own `ffi/` tree. All writes belong to `P`.
- Edited generated files are expected to be protected. Do not remove the edit to make refusal verification pass.
