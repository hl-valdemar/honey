# Honey

Honey is a statically typed language with compile-time execution, an interpreter and a self-hosted compiler. native builds emit LLVM IR and use Clang to produce standalone executables.

**native platform: Apple Silicon macOS only.** Clang must be on `PATH`. foreign C calls require native execution; the interpreter cannot execute them.

## build the compiler

from this checkout, using a Honey compiler that supports source/check build configuration:

```sh
honey build --release
./build/honey run programs/factorial.hon
echo $?  # 120
```

the example exits with status `120`, without printing. keep the bootstrap executable and its matching `std/` and `ffi/c/` libraries; a compiler binary alone is not a complete distribution.

Honey was originally bootstrapped with [Bro](../brolang), which implements the same language. older Bro compilers cannot build the current checkout. public compiler releases must follow the [two-release bootstrap policy](AGENTS.md#bootstrap-compatibility-required).

the local bootstrap is the retained `0.0.2-bootstrap-native-optionals.2` distribution pinned in `build.hon`, including its matching libraries. it supports nullable tagged-union defaults and payload captures in assignment matches used by the build API. keep it and the previous known-good compiler when installing newer compilers; the active launcher is not the bootstrap pin. local development pins may be unpublished; public releases still require the published-bootstrap rollout.

when upgrading from an older compiler, bootstrap through an isolated project instead of asking it to evaluate the new configuration:

```sh
(
    set -eu
    snapshot=$(mktemp -d)
    trap 'rm -rf "$snapshot"' EXIT
    cp -R source std ffi "$snapshot/"
    : > "$snapshot/build.hon"
    mkdir "$snapshot/build"
    "$HOME/.local/opt/honey/0.0.2-bootstrap-native-optionals.2/bin/honey" build "$snapshot/source" -o "$snapshot/build/honey-stage1"
    "$snapshot/build/honey-stage1" build --artifact honey --release
)
```

## try the language

[programs/factorial.hon](programs/factorial.hon):

```hon
factorial proc(n int) int {
    if (n <= 1) return 1
    return n * factorial(n - 1)
}

main proc() i32 {
    return i32(factorial(5))
}
```

```sh
./build/honey build programs/factorial.hon -o build/factorial --release
./build/factorial
echo $?  # 120
./build/honey emit-llvm programs/factorial.hon
```

`main` returns `i32` as the program exit status, or `void` for success; neither implicitly prints. either result may be fallible, with an uncaught error returning status `1`. both `honey run` and native builds accept parameterless entries or `main proc(init process.Init) i32` from `@std/process`. pass interpreter arguments with `honey run <file-or-directory> [arguments...]`. system IO through `@std/io` still requires native execution.

`init.args` is a `process.Args` alias for `[][;0]u8`. use `init.args.len`, `init.args[index]`, or iterate directly. index zero is the executable name in native programs or the source path passed to `honey run`; argument strings are borrowed until `main` returns. the former `.values` wrapper is no longer supported.

Honey supports generics, compile-time type construction, records, tagged unions, optionals, explicit error channels, scoped cleanup, arrays, slices and pointers. `::` declares an immutable binding; `:=` declares a mutable binding. unused locals, parameters and captures are errors; use `_` for intentional discards.

struct fields can share a type and default expression: `rows, cols usize = 0` declares two independent fields in source order. each omitted field evaluates its default separately; an explicit initializer overrides only that field.

`&value` borrows existing storage without copying. for computed values, such as `&Point{ x = 40 }` or `&(i + 1)`, it creates unnamed readonly storage owned by the current procedure invocation. the storage survives nested blocks, but not the owning frame's return. repeated execution of one site reuses its storage and evaluates the value again. direct module-initializer borrows instead use module-owned storage; called procedures still own their own frame storage. contextual `&[...]` slice construction keeps its element-mutability rules.

`yield [value]` exits the nearest value block, match arm or catch handler, even from nested statement blocks and loops. its result follows `return` typing and inference. bare `yield` produces `void`; nonvoid results require a compatible value on every completing path. yielded values are copied before exited scopes run cleanup. `break` and `continue` remain loop-only, and loops do not produce values.

`name: construct` labels a value block, `if`/`match` expression, or loop. `yield :name [value]` exits the named value construct; `break :name` and `continue :name` target named loops. match arms and catch handlers accept labeled blocks. targets must enclose the exit, have the right kind, and have unique names among enclosing labels. named yields use the target's result type and preserve copy-before-cleanup behavior; bypassed inner blocks need no result. cleanup cannot transfer control to a target outside itself.

`orelse` and `catch` accept an expression or a single statement without braces, such as `value orelse return null` or `operation() catch |err| return err`. fallbacks run only for null or error results. statements keep the same control-transfer targets as braced fallback bodies.

compiler diagnostics show source excerpts and underline the affected span. passing read-only storage to a writable pointer labels the storage requirement; when an immutable binding causes it, a named note underlines that declaration and conditionally suggests `:=`. read-only pointer contents and unrelated type mismatches do not receive that suggestion. dynamic runtime traps retain compact location-based reporting.

unaliased imports infer their namespace from the resolved package directory's final component, replacing hyphens with underscores: `import "@ffi/pine-window"` declares `pine_window`. paths keep their original spelling. other characters that cannot form an identifier require an explicit alias, such as `window :: import "@ffi/pine.window"`. inferred namespaces use the normal duplicate-name diagnostics; explicit aliases are unchanged.

see the [examples](programs/) and [style guide](docs/style.md). the [Bro project](../brolang) contains the language grammar and further documentation; Honey's implemented subset may differ.

## install

```sh
./build/honey install
export PATH="$HOME/.local/bin:$PATH"
```

installation defaults to `~/.local` and release mode. Honey's installation recipe builds two compiler generations, runs compiler tests and validates a standalone project before activating the new compiler. failed validation leaves the active installation unchanged; older bundles are retained.

```sh
honey install --rollback honey
# if the active compiler is broken:
~/.local/opt/honey/previous install --rollback honey
```

set `PREFIX` to choose another installation root and `BOOTSTRAP` to override the input compiler for Honey's self-hosted installation. neither installation nor rollback edits shell configuration.

## create a project

```sh
honey new hello-honey
honey build hello-honey --release
hello-honey/build/app
```

use `honey init` to initialize the current directory. both commands preserve existing files and vendor matching `std/` and `ffi/c/` libraries beside `source/`. those copies belong to the project: edit them locally, preserve compiler-required contracts and upgrade them explicitly. `.honey-origin` records provenance; builds never refresh vendored code.

`build.hon` registers sources, outputs, and optional checks:

```hon
import "@std/build"

configure proc(b @mut build.Context) void ! build.Error {
    try build.project(b, { target = { macos_deployment_target = "27.0.1" } })
    src :: try build.source(b, { name = "app", root = build.tree("source") })
    _ = try build.test_suite(b, { name = "unit", source = src })
    _ = try build.executable(b, {
        name = "app",
        default = true,
        source = src,
    })
}
```

new projects record the host's current macOS version as their deployment minimum. lower it explicitly if needed, while respecting native dependencies' requirements. omitted deployment settings default to `11.0`.

from the project directory or a subdirectory:

```sh
honey build            # debug build: build/app
honey build --release  # optimized build
honey build --artifact other # build another named artifact
honey check            # run declared checks and their prerequisites
honey test             # all registered test suites
honey test --check unit # one named test suite
honey install          # requires an explicitly registered installation recipe
honey install --rollback app
```

`--debug` disables optimization; `--release` enables it. neither disables runtime safety checks or adds source-level debugger metadata. source-file builds require `-o`. configured commands accept `--project DIR` and either mode flag.

`build.source` returns a `SourceRef` shared by executables, lint, and test suites. producer and check registrations return typed handles. pass handles to consumers rather than looking up names. producer `default = true` selects only plain `honey build`; installation has an independent default. lint and tests need no executable. new/init registers `unit` tests, but no lint or installation.

references in tools, arguments, inputs, and binding lists establish dependencies. Honey validates the graph before executing commands, builds shared prerequisites once per invocation, and runs checks explicitly. command arguments are passed without a shell. child working directories, environment overrides, and timeouts do not alter the parent. generation publishes successful outputs at `build/<name>` without rewriting source files. completed run directories remain available to concurrent invocations. no cross-invocation cache is used. see [build configuration](docs/build-graph-proposal.md) for the API and examples.

replace old `config`, `artifacts`, `checks`, `translate_c`, `lint`, and `installation` declarations with registrations inside `configure`. move target settings into `build.project` and source/native settings into `build.source`. upgrade the compiler and project-local `std/build` together. builds never upgrade vendored libraries automatically.

`run --source NAME` and `emit-llvm --source NAME` prepare a configured source without compiling its executable. named run arguments follow `--`. standalone `run`, `build`, `emit-llvm`, and `test` accept a file or package directory without borrowing source settings or matching source prefixes. a file selects only that file; a directory loads its source files together. production commands exclude test files and test-only imports. imports have file-local namespaces: `import "@std/io"` makes `io` available, while `helpers :: import "../helpers"` assigns an explicit alias. `@` paths start at the project root.

## lint

```sh
honey lint                  # all registered lint checks
honey lint --check style    # one named lint check
honey lint source           # lint an explicit package or file
honey lint source --nonfatal # report violations without failing for lint alone
```

the first rule, `redundant_capture_parens`, reports optional outer parentheses on single-line `if` and `while` value captures with one body statement, including a one-statement braced body. it also checks optional `if` expressions. keep parentheses required by the grammar, such as bitwise OR before a capture. multiline forms and non-capture guards are unchanged. lint does not rewrite files or run the program.

register lint and attach it explicitly to an executable inside `configure`:

```hon
src :: try build.source(b, { name = "app", root = build.tree("source") })
style :: try build.lint(b, { name = "style", source = src, violations = .report })
app :: try build.executable(b, {
    name = "app", source = src, default = true, checks = &[style],
})
try build.install(b, { executable = app, default = true, version = "1.0.0" })
```

checks gate native compilation before replacing the output. lint checks only the root package, not imports or build tools. registering lint alone does not enable it for builds. `violations = .report` retains findings without failing; `.fail` is the default. `--nonfatal` overrides only selected lint findings, not prerequisite gates. syntax, compilation, and infrastructure failures remain fatal. standalone path lint uses default rules and does not borrow registered policy.

## native libraries and C bindings

configure native dependencies in `build.Source.native` using `libraries`, `lib_paths`, `includes`, `defines`, `inputs`, `flags`, `frameworks`, and `rpaths`. paths are project-relative unless absolute. `linkage = .static` or `.shared` selects dependency libraries, not the executable's output kind. use `build.file` for native inputs and `build.tree` for include/library directories. literal flags never establish dependencies. see [Source](std/build/build.hon) for the complete configuration interface.

for example, with Homebrew raylib installed:

```sh
honey translate-c raylib --project hello-raylib \
    --header /opt/homebrew/opt/raylib/include/raylib.h --all
```

import the result with `import "@ffi/raylib"`. add `libraries = &["raylib"]` and `lib_paths = &[build.tree("/opt/homebrew/opt/raylib/lib")]` to source native settings to link it. the deployment minimum must also satisfy the installed raylib library.

`translate-c` uses Clang and the project's configured target. repeat `--header` for additional headers, or replace `--all` with repeated `--symbol <name>` options for a strict selection. `-I`, `-D`, `--sysroot` and `--target` control preprocessing and targeting.

binding package names accept letters, digits, underscores and hyphens, starting with a letter, underscore or hyphen; `c` and `__c_types` are reserved. for example, `honey translate-c pine-window ...` writes `ffi/pine-window/`, imported as `import "@ffi/pine-window"` with implicit namespace `pine_window`.

`--all` reports and omits unsupported declarations while retaining usable bindings; read its diagnostics even when it succeeds. an unsupported explicit `--symbol` fails without installing partial bindings. generation creates no C bridges and does not install or link libraries.

bindings live under `ffi/<name>/`, with shared nominal types under `ffi/__c_types/`. regeneration records its inputs and refuses to overwrite modified generated files or unrelated outputs. keep handwritten helpers separate. C declarations do not establish ownership, callback lifetime or threading contracts; those remain the caller's responsibility.

generated bindings translate standard exact-width integer typedefs directly (`uint32_t` becomes `u32`), retaining meaningful library typedefs. function parameter names are preserved, escaping Honey keywords and using `_` for unnamed parameters. external parameter names are documentary and may match type names. type aliases precede constants and functions; ordinary C integers retain target-dependent `c_int`/`c_uint` spellings.

to generate project bindings during `honey build`, define the translation and pass its handle to the source:

```hon
configure proc(b @mut build.Context) void ! build.Error {
    ns :: try build.translate_c(b, {
        name = "ns",
        headers = &[build.file("native/ns.h")],
        selection = .all{},
        omit_prefix = &["ns_", "NS_"],
    })
    src :: try build.source(b, {
        name = "app", root = build.tree("source"), bindings = &[ns],
    })
    _ = try build.executable(b, { name = "app", default = true, source = src })
}
```

Honey generates the selected bindings in private build directories before compiling consumers. shared C types have one importer-owned merge. handwritten companions remain available, and project `ffi/` is unchanged. named binding builds use `honey build --artifact ns`. the standalone `translate-c` command remains an explicit export operation. repeat `--omit-prefix PREFIX` there for naming rules.

prefix omission removes the first matching exact, case-sensitive leading prefix, in list order, from package-level declarations and type references, not fields or parameters. an empty list leaves names unchanged. `--symbol` and `.symbols` select original C names. prefixes must be nonempty C identifiers. invalid resulting identifiers and collisions fail before replacing output, even with all-declaration selection. function aliases retain the original linker symbol without C bridges. the resolved prefix list is recorded in regeneration metadata.

## editor syntax highlighting

the Tree-sitter grammar and its tests live in [tooling/tree-sitter-honey](tooling/tree-sitter-honey). syntax changes should update the compiler and grammar together. compiler builds do not require Tree-sitter or Node.

with `tree-sitter-cli` 0.26.5, Node and Python 3 installed, run:

```sh
cd tooling/tree-sitter-honey
npm test
npm run verify:reference
```

`npm run verify:reference -- --compiler` also compiles and runs the focused compiler AST assertions.

the repository's native build configuration declares the compiler, parser oracle, grammar generator and compatibility checks. from the checkout root, run:

```sh
./build/honey check
./build/honey check --check compatibility
```

Honey builds the compiler and grammar artifacts, then supplies their paths to the compatibility verifier. the verifier checks generated parser files and headers without rewriting them, checks the Zed query, and runs exact literal captures, corpus tests and shared compiler AST assertions. ordinary `honey build` builds only the compiler and does not require Tree-sitter or Node.

`npm run verify:ci -- --bootstrap /path/to/retained-honey/bin/honey` remains a standalone bootstrap gate. it copies config-free stage-1 inputs, builds stage 2 against the actual artifact configuration and retains evidence. `npm run test:checks -- --compiler /path/to/current/build/honey` checks rejection of stale parser output, divergent editor queries, wrong numeric captures, missing `yield` syntax and unrecognized oracle input in a disposable copy. the repaired copy must pass. use `--bootstrap /path/to/retained-honey/bin/honey` instead when the fault controls should also build a fresh compiler.

the [Gitea workflow](.gitea/workflows/compatibility.yml) runs on pushes and pull requests. provision an isolated Apple Silicon macOS runner with the label `honey-darwin-arm64:host`, Clang/macOS SDK, Node/npm, Python 3 and the pinned Tree-sitter CLI. set the repository Actions variable `HONEY_BOOTSTRAP` to its retained compiler executable with matching `std/` and `ffi/`. never use a personal workstation or credential-bearing host for untrusted pull requests. use a disposable macOS environment with a read-only bootstrap distribution. enabling Actions, registering the runner and making `compatibility` a required status check are administrator steps.

these checks cover the maintained sources, selected embedded programs, shared oracle examples, asserted parse structures and highlight captures. they do not prove grammar equivalence or pixel appearance in an editor. malformed-input recovery limitations remain reported rather than enforced. the editor's grammar revision remains an explicit update.

the Zed adapter lives in `tooling/tree-sitter-honey/editors/zed`. select that directory with **Install Dev Extension** in Zed. its manifest pins a grammar revision in the Honey repository; update the pin after grammar changes.

## development workflow

product decisions, including syntax and semantics, belong exclusively to the project owner. agents may implement approved behavior and land independently reviewed, verified work autonomously; quality oversight is retrospective. optional PRs are not routine delivery gates.

parallel tasks use isolated source checkouts, jj revisions, build outputs, scratch paths, and evidence. an exclusively owned sequential checkout is also allowed. serialized integration imports finalized feature heads into central jj history, verifies and independently reviews the exact combined candidate, then advances local `main` and the actual default checkout before pushing that same commit. local `main` records accepted integration; `main@origin` records observed remote state. see the [workflow guide](docs/workflow.md), [workflow policy](.omp/skills/pr-workflow/SKILL.md), [local-first decision](docs/adr/0005/README.md), and `python3 tooling/workflow.py --help`.

the [ADR convention](docs/adr/README.md) records consequential decisions and rationale in immutable entry folders. routine bug fixes restoring agreed behavior and refactors preserving contracts do not need new ADRs. product decisions must be made before implementation depends on them; internal implementation decisions can be recorded by agents within delegated scope.

## tests and compiler development

```sh
./build/honey test                  # compiler and stdlib unit tests
./build/honey test tests/native     # native executable acceptance
./build/honey test tests/self_host  # two-generation production rebuild
```

other acceptance suites are in [tests/](tests/): C ABI, binding generation, projects, installation and the test framework. self-hosting checks rebuild production sources without Bro and exercise the second-generation compiler.

shared language behavior belongs in differential acceptance: each feature or semantic bug fix should add or extend a case using `support.check_text` or `support.check`. these run the same source through the interpreter and debug and release native builds, comparing exit status, stdout and stderr byte-for-byte. expected status and optional output/diagnostic assertions also catch engines agreeing on a wrong result.

| shared behavior | differential coverage |
| --- | --- |
| integer widths, limits, arithmetic, bitwise operations, shifts and casts | `tests/native/cases_01.test.hon`, `cases_07.test.hon`, `cases_08.test.hon` |
| floating-point arithmetic, rounding, comparisons and conversions | `tests/native/cases_07.test.hon`, `cases_08.test.hon`, `numeric_parity.test.hon`, `tests/abi/conformance.test.hon` |
| branches, loops, evaluation order, returns, `defer` and `errdefer` | `tests/native/cases_01.test.hon`, `cases_02.test.hon`, `cases_06.test.hon` |
| records, arrays, unions, optionals, errors, aliases and distinct types | `tests/native/cases_01.test.hon` through `cases_08.test.hon` |
| pointers, slices, callbacks, aliasing, copies and memory builtins | `tests/native/cases_05.test.hon` through `cases_07.test.hon`, `runtime_parity.test.hon` |
| generics, compile-time evaluation, generated types and reflection | `tests/native/cases_01.test.hon` through `cases_07.test.hon`, `reflection.hon` |
| packages, globals and interpreter-compatible stdlib operations | `tests/native/packages.hon`, `libraries.hon`, `import_names.test.hon` |
| entry statuses, source diagnostics and defined runtime traps | `tests/native/entry.test.hon`, `unused_locals.test.hon`, `cases_01.test.hon` through `cases_08.test.hon` |

run both `./build/honey test tests/native` and `./build/honey test tests/abi` for this coverage. `process.Init` argument access works in both engines; foreign calls, including system IO, remain native-only. interpreter execution limits are implementation bounds, not shared language behavior. this is regression coverage, not a proof of equivalence for every possible program.

write tests in `.test.hon` files using `name test { ... }` and `@std/testing` assertions such as `try testing.expect_equal(expected, actual)`. each test runs in a separate native child process, so a trap does not prevent later tests from running. `test import "@package"` explicitly includes another package's tests.

current boundaries:

- native code and C aggregate calling conventions target Darwin arm64 only; unsupported C layouts are diagnosed rather than guessed.
- compile-time execution is bounded and cannot call foreign functions. project configuration uses the same restricted evaluator, not shell hooks.
- builds support executable and custom-command artifacts with inferred dependencies and explicit checks. execution is sequential and uncached. package resolution and a public step graph remain out of scope; installation includes only the selected recipe's executable, not generated assets or native runtime libraries.
- recoverable source errors can still produce output or execute unaffected code. source diagnostics or runtime traps override the program's exit status with `1`; usage or infrastructure failures return `2`. otherwise `run` forwards the program status, while successful compiler/test commands return `0`.

see [TODO.md](TODO.md) for planned work.
