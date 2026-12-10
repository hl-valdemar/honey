# build configuration

`build.hon` constructs a graph through ordinary Honey procedures. `honey build` generates required inputs, including C bindings, before compiling their consumers. use a matching compiler and project-local `@std/build`.

## configuration model

export `configure proc(b @mut build.Context) void ! build.Error`. Honey evaluates it within bounded, foreign-call-free execution, validates the graph, then runs the selected work.

`build.executable`, `build.translate_c`, and `build.generate` return typed artifact handles. pass those handles to consumers instead of looking up names. `build.check` defines a pass/fail command. names select CLI targets and binding packages. `default = true` selects plain `honey build`.

the context owns copied definitions. helper procedures, loops, and local variables can construct the graph. references establish dependencies, not statement order. constructors do not compile, execute commands, or inspect the filesystem.

## 1. executable only

```hon
build :: import "@std/build"

configure proc(b @mut build.Context) void ! build.Error {
    _ = try build.executable(b, {
        name = "app",
        default = true,
        source = "source",
    })
}
```

`honey build` builds `app`. `honey build --artifact app` selects it explicitly. retain returned handles only when another definition needs them. otherwise discard them with `_ = try ...`.

## 2. application with C bindings

```hon
build :: import "@std/build"

configure proc(b @mut build.Context) void ! build.Error {
    try build.set_target(b, { macos_deployment_target = "27.0.1" })
    window :: try build.translate_c(b, {
        name = "pine-window",
        headers = &[build.file("source/native/window.h")],
        selection = .all{},
        omit_prefix = &["pw_", "PW_"],
    })
    graphics :: try build.translate_c(b, {
        name = "pine-graphics",
        headers = &[build.file("source/native/graphics.h")],
        selection = .symbols{&["pg_device_create", "pg_device_destroy"]},
        omit_prefix = &["pg_", "PG_"],
    })
    _ = try build.executable(b, {
        name = "app",
        default = true,
        source = "source",
        bindings = &[window, graphics],
        links = &["source/native/window.m", "source/native/metal.m", "-fobjc-arc"],
        frameworks = &["AppKit", "Metal", "QuartzCore"],
    })
}
```

Honey generates both packages before compiling `app`. source imports remain `import "@ffi/pine-window"` and `import "@ffi/pine-graphics"`. translation does not compile or link C implementations.

one invocation has one Darwin arm64 target. `set_target` precedes definitions and applies to translation and compilation. omitted settings use macOS `11.0`. newly initialized projects record the host version explicitly.

Honey assembles one private FFI view for selected bindings. the C importer owns the shared `__c_types` merge and rejects incompatible declarations. handwritten companions and unrelated project packages remain available. conflicting declarations fail rather than silently shadowing each other. generation does not overwrite project `ffi/` or vendored `ffi/c`.

existing standalone binding packages retain their original shared C types. generated packages use the private shared module. equal C tag names in these separate owners do not make their types interchangeable.

## 3. custom generation with a freshness check

```hon
build :: import "@std/build"

configure proc(b @mut build.Context) void ! build.Error {
    grammar :: try build.generate(b, {
        name = "grammar",
        default = true,
        inputs = &[build.tree("tooling/tree-sitter-honey")],
        outputs = &["parser.c"],
        command = {
            tool = build.external("tree-sitter"),
            cwd = "tooling/tree-sitter-honey",
            args = &[build.arg("generate"), build.arg("--output"), build.destination()],
        },
    })
    try build.check(b, {
        name = "parser_current",
        command = {
            tool = build.external("cmp"),
            args = &[
                build.path(build.output(grammar, "parser.c")),
                build.path(build.file("tooling/tree-sitter-honey/src/parser.c")),
            ],
        },
    })
}
```

`honey build` generates the grammar without changing committed files. `honey check parser_current` generates it, then compares `parser.c`. this example checks one output, not the complete highlighter compatibility contract.

## 4. a built tool generates a header for translation

this illustrative tool reads `schema/` and writes C types and constants to `api.h` in its destination directory.

```hon
build :: import "@std/build"

configure proc(b @mut build.Context) void ! build.Error {
    codegen :: try build.executable(b, {
        name = "codegen",
        source = "tooling/codegen",
    })
    headers :: try build.generate(b, {
        name = "headers",
        inputs = &[build.tree("schema")],
        outputs = &["api.h"],
        command = {
            tool = build.tool(codegen),
            args = &[build.path(build.tree("schema")), build.destination()],
        },
    })
    api :: try build.translate_c(b, {
        name = "api",
        headers = &[build.output(headers, "api.h")],
        selection = .all{},
    })
    _ = try build.executable(b, {
        name = "app",
        default = true,
        source = "source",
        bindings = &[api],
    })
}
```

`honey build` builds `codegen`, generates `api.h`, translates it, then compiles `app`. `honey build --artifact headers` stops after header generation.

## definitions and references

| operation | result | options |
| --- | --- | --- |
| `build.executable(b, options)` | `build.ExecutableRef` | `Executable` with source, bindings, and native link settings |
| `build.translate_c(b, options)` | `build.BindingsRef` | `TranslateC` with headers and declaration selection |
| `build.generate(b, options)` | `build.GeneratedRef` | `Generate` with command, inputs, and outputs |
| `build.check(b, options)` | `void` | `Check` with command and optional inputs |

all definitions require `name []u8`. artifact names are unique across producer kinds. check names are unique within checks. all producers accept `default bool = false`. at most one producer may be the default, including generated files or standalone bindings. checks cannot be defaults.

`Executable.source` is required. `bindings []build.BindingsRef = &[]` identifies generated imports. native fields are `libraries`, `lib_paths`, `includes`, `defines`, `links`, `frameworks`, `rpaths`, and `linkage`. target settings belong to the context.

`TranslateC` requires nonempty `headers []build.Ref` and `selection = .all{}` or `.symbols{&[... ]}` with nonempty symbols. optional fields are `omit_prefix [][]u8 = &[]`, `includes []build.Ref = &[]`, `defines [][]u8 = &[]`, `clang []u8 = "clang"`, and `sysroot []u8 = ""`. header references resolve to files. include references resolve to directories. prefixes are nonempty C identifiers. the first matching prefix is removed. package names cannot be `c` or `__c_types`.

`Generate` requires `command` and nonempty `outputs [][]u8`. `inputs []build.Ref = &[]` may be empty when no explicit source inputs are needed. references in the tool and arguments still establish dependencies. output paths are relative to the private destination, cannot be absolute or contain `..`, and cannot overlap. all declared outputs must exist as files before consumers run.

| reference or argument | meaning |
| --- | --- |
| `build.file(path)` / `build.tree(path)` | a project-relative source file or directory |
| `build.artifact(handle)` | an executable binary or a generated artifact directory |
| `build.output(generated, path)` | one declared file from a command generator |
| `build.tool(executable)` | use a built executable as a command tool |
| `build.external(name)` | resolve an external tool through `PATH` |
| `build.path(ref)` | pass an absolute path and retain its dependency |
| `build.arg(text)` | pass literal text without a dependency |
| `build.destination()` | pass this command generator's private output directory |

`Command` requires `tool`. optional fields are `args []build.Arg = &[]`, `cwd []u8 = "."`, `env []build.Env = &[]`, and `timeout_seconds u32 = 300`. environment entries have `name` and `value`. `Check` requires `command` and accepts `inputs []build.Ref = &[]`.

commands inherit standard streams and environment variables. overrides affect only the child. `cwd` is project-relative. file and tree references remain project-relative regardless of `cwd`. literal arguments have no shell expansion. timeouts must be positive. each command has a supervised private process group. timeout, cancellation, or owner exit triggers group cleanup, including nested commands.

## commands and execution

| command | selected work |
| --- | --- |
| `honey build` | the default artifact and its prerequisites |
| `honey build --artifact NAME` | any named artifact and its prerequisites |
| `honey check [NAME]` | all checks, or one named check, and their prerequisites |
| `honey test` / `honey install` | require an executable default and prepare its binding prerequisites before compilation |

no default still permits named builds and checks. plain `honey build` without a default is an error. `honey check` with no checks is an error.

Honey validates configuration before execution, including handles, defaults, references, cycles, and output collisions. artifact names must also remain distinct under the output filesystem's case-folding and normalization rules. configuration cannot execute foreign functions.

selected nodes run once per invocation, sequentially without a cross-invocation cache. unselected generators require no tools or inputs. a failed producer prevents its consumers from running. explicit-source builds, tests, lint, and LLVM emission prepare dependencies for the most specific matching executable source. the default wins equal-source matches. lint and LLVM emission do not resolve unused native libraries.

command output directories and binding package directories are published at `build/<name>` through managed links. bindings contain `bindings.hon`, regeneration metadata, and handwritten companions. native consumers use the invocation's private FFI view for shared C types. completed run directories are retained so later invocations cannot invalidate existing consumers. failed generation leaves prior published outputs unchanged. inputs describe dependencies, not a sandbox for external tools.

## migration

replace top-level `artifacts`, `checks`, and `translate_c` with `configure`. obsolete declarations report a migration error. the top-level `installation :: build.InstallConfig{...}` and `lint :: build.LintConfig{...}` settings remain unchanged. upgrade the compiler and vendored `std/build` together. builds never refresh vendored libraries.

`honey translate-c` remains an explicit export command that writes project `ffi/`. repeat `--omit-prefix PREFIX` for naming rules instead of adding a second project recipe. use `build.translate_c` for build-owned generation.

retain the pinned compiler with its matching libraries and the previous known-good distribution. local self-adoption requires retained-pin stage 1, stage-1-built stage 2, and self-hosting acceptance. public releases retain the two-release syntax rollout policy.
