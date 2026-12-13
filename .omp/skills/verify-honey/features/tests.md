# Test runner

Run tests from a file, a package directory, or registered test suites selected through ancestor project discovery. Distinguish passing assertions from a failed test run.

## Sub-features

- `tests-file`: select an explicit `.test.hon` file.
- `tests-directory`: discover test files in a directory.
- `tests-configured`: run all registered test suites from a nested project directory, or select `unit` by name in debug and release modes.
- `tests-failure`: report a failed assertion with status `1` and a failing summary.

## How to get to it (user POV)

- Run `honey test <file-or-directory>`.
- Run `honey test` within a project or subdirectory to run all registered test suites, without requiring an executable.
- Run `honey test --check unit --project <project> --debug` or `--release` to select the generated project's `unit` suite.

## Driving it with bash

Preconditions:

- Launch/doctor prerequisites hold; the helper creates a fresh project `P` with `C new P`.
- Its only test file is `P/source/checks.test.hon`; the generated `unit` suite uses `P/source`. This journey uses tiny user-authored tests, not the full compiler suite.

Run:

```sh
.omp/skills/verify-honey/scripts/verify.py tests
```

- **Passing input.** Create the following file and retain it as `passing.test.hon`:

  ```hon
  import "@std/testing"
  answer test { try testing.expect_equal(19 + 23, 42) }
  ```

- **File entry.** `C test P/source/checks.test.hon` returns `0` and stderr contains `1 passed, 0 failed`.
- **Directory entry.** `C test P/source` returns `0` with the same summary.
- **Configured entry.** Create `P/nested`; `C test` from there returns `0` with the same summary. This runs the registered `unit` suite through ancestor config discovery.
- **Named suite and modes.** `C test --check unit --project P --debug` from the checkout and `C test --release --project P --check unit` from `P/nested` both return `0` with the same summary.
- **Failing input.** Replace the file with `import "@std/testing"` followed by `answer test { try testing.expect(false) }`, retain it as `failing.test.hon`, then run `C test P/source/checks.test.hon`. Require status `1` and `0 passed, 1 failed` on stderr.
- **Proof.** Retain both inputs, `tests-file.*`, `tests-directory.*`, `tests-configured.*`, `tests-named-debug.*`, `tests-named-release.*`, and `tests-failure.*`, plus `project-new.*`, the generated config, result, and cleanup evidence. `result.txt` must say `PASS: tests` even though the deliberately failing action returns `1`.

## Gotchas

- A `0 passed, 0 failed` result is not proof of test discovery. This journey requires exactly one actual test in each run.
- Summaries and test labels are on stderr, not stdout.
- Production commands exclude `.test.hon` files. Running the project application does not prove its test command.
- Existing acceptance suites use the fixed checkout `build/honey`; invoking them would not prove the isolated compiler used here.
