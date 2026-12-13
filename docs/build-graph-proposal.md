# build configuration

`build.hon` exports `configure proc(b @mut build.Context) void ! build.Error`. Honey evaluates ordinary Honey procedures without foreign calls, validates the graph, then executes only selected work. use matching compiler and project-local `@std/build` versions.

## sources, checks, and installation

```hon
import "@std/build"

configure proc(b @mut build.Context) void ! build.Error {
    src :: try build.source(b, { name = "app", root = build.tree("source") })
    style :: try build.lint(b, { name = "style", source = src, violations = .fail })
    _ = try build.test_suite(b, { name = "unit", source = src })
    app :: try build.executable(b, {
        name = "app", default = true, source = src, checks = &[style],
    })
    try build.install(b, {
        executable = app, default = true, version = "1.2.0", bootstrap = .native{},
    })
    try build.project(b, {
        target = { macos_deployment_target = "15.0" },
        tools = { clang = build.external("clang") },
    })
}
```

sources describe compilation inputs, not executable outputs. lint and tests can use a source without an executable. executable `checks` gate native compilation; registering a check alone does not attach it to builds. lint and test checks do not depend on the production binary. all three check kinds share one namespace.

`project` may appear once, before or after definitions. its target and tools apply to the final graph, including native tests and translation. omitted settings use macOS `11.0` and external `clang`. `tools.sysroot ?build.Ref` selects a directory. new/init records the host deployment minimum and registers the `unit` test suite on source `app`. it does not register installation or lint.

`default = true` on a producer selects plain `build` only. installation has its own independent default and permits one recipe per executable. a generated build default does not prevent source tests or installation. bootstrap is `.native{}` or `.self_hosted{Tool}`. `PREFIX` chooses the installation root; `BOOTSTRAP` overrides a self-hosted compiler.

## generated headers and native inputs

```hon
import "@std/build"

configure proc(b @mut build.Context) void ! build.Error {
    tool_src :: try build.source(b, { name = "codegen", root = build.tree("tooling/codegen") })
    codegen :: try build.executable(b, { name = "codegen", source = tool_src })
    headers :: try build.generate(b, {
        name = "headers", inputs = &[build.tree("schema")], outputs = &["api.h"],
        command = {
            tool = build.tool(codegen),
            args = &[build.path(build.tree("schema")), build.destination()],
        },
    })
    api :: try build.translate_c(b, {
        name = "api", headers = &[build.output(headers, "api.h")], selection = .all{},
    })
    src :: try build.source(b, {
        name = "app", root = build.tree("source"), bindings = &[api],
        native = {
            includes = &[build.artifact(headers)],
            inputs = &[build.file("native/api.c")],
            flags = &["-fobjc-arc"], frameworks = &["AppKit"],
        },
    })
    _ = try build.executable(b, { name = "app", default = true, source = src })
    _ = try build.check(b, {
        name = "header_current",
        command = {
            tool = build.external("cmp"),
            args = &[build.path(build.output(headers, "api.h")), build.path(build.file("native/api.h"))],
        },
    })
}
```

references order the tool build, generation, translation, and consumer compilation. application lint is not inherited by the tool. `build --artifact headers` stops after generation. `check --check header_current` runs generation and comparison without compiling the application.

bindings use a private FFI view with one importer-owned shared `__c_types` merge. handwritten companions and unrelated packages remain available. conflicting declarations fail. build-owned translation never rewrites project `ffi/`. standalone exported packages keep their own shared C types; matching tag names do not make separately owned types interchangeable.

## definitions

| operation | result | required fields |
| --- | --- | --- |
| `project` | `void` | optional shared `target` and `tools` |
| `source` | `SourceRef` | `name`, `root Ref` |
| `executable` | `ExecutableRef` | `name`, `source SourceRef` |
| `translate_c` | `BindingsRef` | `name`, `headers []Ref`, `selection` |
| `generate` | `GeneratedRef` | `name`, `command`, `outputs` |
| `lint` | `CheckRef` | `name`, `source SourceRef` |
| `test_suite` | `CheckRef` | `name`, `source SourceRef` |
| `check` | `CheckRef` | `name`, `command` |
| `install` | `void` | `executable ExecutableRef` |

all operations are qualified with `build.` and take the context first. context-owned definitions copy retained text and slices. source, artifact, and check names have separate namespaces. artifact names are unique across producer kinds and must remain distinct under output filesystem case-folding and normalization. handles must belong to this context and have the expected kind.

`Source.bindings []BindingsRef` and all optional slices default empty. `Source.native` holds `libraries`, `lib_paths []Ref`, `includes []Ref`, `defines`, `inputs []Ref`, `flags`, `frameworks`, `rpaths`, and `linkage = .automatic`. native inputs are files; include and library paths are directories. flags are literal arguments and never establish dependencies. `.static` and `.shared` select dependency libraries, not executable output kinds.

`TranslateC.selection` is `.all{}` or `.symbols{&[... ]}` with nonempty symbols. optional `includes []Ref`, `defines`, and `omit_prefix` default empty. prefixes are nonempty C identifiers; the first matching prefix is removed. package names cannot be `c` or `__c_types`. compiler and sysroot settings belong to `Project.tools`, not individual translations.

`Generate.outputs` is nonempty. output paths are relative to the private destination, cannot be absolute or contain `..`, and cannot overlap. every declared output must exist as a file before consumers run. `inputs []Ref` may be empty; tool and argument references still establish dependencies.

`Lint.rules.redundant_capture_parens` defaults true. `violations = .fail` fails findings; `.report` renders the same findings without failing. lint checks root-package syntax, not semantic types, and excludes imports. syntax, compiler, and infrastructure failures are never downgraded. the same findings policy applies to direct checks and executable gates.

`Install.version` defaults to `"0.0.0-dev"`. each recipe derives its selection name from its executable. install defaults to release mode. native installation does not run the application. self-hosted installation validates the staged compiler before activation; failed upgrades preserve the active and previous installations. `install --rollback NAME` needs no project configuration.

## references and commands

| helper | meaning |
| --- | --- |
| `file(path)` / `tree(path)` | absolute or project-relative file or directory |
| `artifact(handle)` | executable binary or generated artifact directory |
| `output(generated, path)` | one declared generated file |
| `tool(executable)` | built executable as command tool |
| `external(name)` | external tool resolved through `PATH` |
| `path(ref)` | absolute command argument retaining its dependency |
| `arg(text)` | literal argument with no dependency |
| `destination()` | generator's private output directory |

`Command` requires `tool`; optional fields are `args []Arg`, `cwd = "."`, `env []Env`, and positive `timeout_seconds = 300`. environment entries have `name` and `value`. `Check` accepts additional `inputs []Ref`. commands inherit streams and environment. overrides and working directories affect only the child. literal arguments have no shell expansion. referenced paths resolve from the project, regardless of command working directory. supervised process groups are cleaned up on timeout, cancellation, or owner exit.

## selection and execution

| command | selected work |
| --- | --- |
| `build [--artifact NAME]` | named producer, otherwise build default |
| `check [--check NAME]` | named check, otherwise all registered checks |
| `lint [--check NAME]` / `test [--check NAME]` | named check of that kind, otherwise all of that kind |
| `run --source NAME` / `emit-llvm --source NAME` | named source and compilation inputs, not its executable |
| `install [--artifact NAME]` | named executable's recipe, otherwise installation default |

all configured commands accept `--project DIR` and `--debug` / `--release`. native work defaults to debug except installation. for lint, interpreted run, and LLVM emission, mode affects compiled prerequisites only. LLVM emission remains pre-optimization. `run` stays interpreted and gains no native FFI support. pass named-run arguments after `--`.

standalone positional file/directory forms remain available. they do not match configured source prefixes or borrow source bindings, native settings, lint rules, or executable gates. project target and tools still apply. `lint --nonfatal` overrides only selected lint findings, never unrelated prerequisites.

no default still permits named producer and check selection. missing selections or empty check registries are errors. Honey validates defaults, handles, references, cycles, and output collisions before effects. each selected node runs once per invocation; unselected definitions require no tools or inputs. native builds and tests additionally prepare source native inputs, include/library directories, and shared compiler dependencies. lint, run, and emission prepare source roots and bindings without unused native link inputs.

successful generation publishes managed links at `build/<name>`; failed generation preserves earlier publications. completed private run directories remain available to concurrent consumers. there is no cross-invocation cache. input declarations establish dependencies, not a sandbox for external commands.

## migration

replace old top-level `config`, `artifacts`, `checks`, `translate_c`, `lint`, and `installation` settings with registrations inside `configure`. replace `set_target` with `project`; move executable source paths, bindings, and native fields into `source`. use `native.inputs` for files and `native.flags` for literal compiler arguments. replace automatic lint settings with explicit lint checks and executable gates. register installation independently. obsolete configurations report migration errors; there are no compatibility aliases.

`honey translate-c` remains the explicit project-`ffi/` export operation and shares project tool/target defaults unless overridden. use `build.translate_c` for private build-owned bindings. upgrade the compiler and vendored `std/build` together; builds never refresh vendored libraries.

retain the pinned compiler with matching libraries and the previous known-good distribution. local self-adoption requires retained-pin stage 1, stage-1-built stage 2, and self-hosting acceptance. public releases retain the two-release syntax rollout policy.
