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
        name = "app", default = true, version = "1.2.0",
        payload = &[{ source = build.artifact(app), destination = "bin/app" }],
        entrypoint = "bin/app",
    })
    try build.project(b, {
        target = { macos_deployment_target = "15.0" },
        tools = { clang = build.external("clang") },
    })
}
```

sources describe compilation inputs, not executable outputs. lint and tests can use a source without an executable. executable `checks` gate native compilation; registering a check alone does not attach it to builds. lint and test checks do not depend on the production binary. all three check kinds share one namespace.

`project` may appear once, before or after definitions. its target and tools apply to the final graph, including native tests and translation. omitted settings use macOS `11.0` and external `clang`. `tools.sysroot ?build.Ref` selects a directory. new/init records the host deployment minimum and registers the `unit` test suite on source `app`. it does not register installation or lint.

`default = true` on a producer selects plain `build` only. installation has its own independent default and named recipes. several recipes may reuse one executable. a generated build default does not prevent source tests or installation. `--prefix DIR` chooses the installation root, followed by `PREFIX`, then `$HOME/.local`.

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

## payloads with assets

a game can install its executable and assets without launching the game. this fragment uses an existing `game ExecutableRef` and `levels GeneratedRef`:

```hon
payload :: &[
    build.Payload{ source = build.artifact(game), destination = "bin/starfall" },
    build.Payload{ source = build.tree("assets"), destination = "share/starfall/assets", mode = .data },
    build.Payload{ source = build.output(levels, "levels.pak"), destination = "share/starfall/levels.pak", mode = .data },
]
try build.install(b, {
    name = "starfall", default = true, version = "1.2.0",
    payload = payload, entrypoint = "bin/starfall",
})
try build.install(b, {
    name = "starfall-preview", version = "1.2.0-preview",
    payload = payload, entrypoint = "bin/starfall",
})
```

select with `honey install --recipe starfall-preview --prefix "$HOME/Games"`. resolve the distribution executable before locating sibling assets. do not derive asset paths from the caller's working directory or the unresolved launcher. a data-only recipe uses the same payload API without `entrypoint`.

## executable captures and compiler distributions

`BuildCapture { name []u8, executable ExecutableRef }` captures the executable's source, attached checks, tools, native inputs, generated prerequisites, import aliases, and merged private bindings. it does not compile the subject executable. `capture` returns `CaptureRef { identity Identity }`; `capture_ref` makes its directory available to ordinary commands. each selected prerequisite and gate runs once per invocation.

Captures are private invocation-owned directories outside scanned project and build trees. Honey does not publish capture links under `build/`. All consumers share their invocation's live capture owners. Honey removes those directories during invocation cleanup; commands must not retain capture paths for later invocations. Ordinary generated artifact directories keep their existing publication behavior.

`capture.json` is the versioned private handoff to a project-owned driver. version 1 has these required fields:

| field | value |
| --- | --- |
| `version` | integer `1` |
| `name` | subject executable name |
| `root` | frozen project root, including the current project's libraries and merged FFI |
| `source` | frozen source file or directory |
| `discovery_root` | owned discovery root |
| `target` | native target triple, including the deployment minimum |
| `compiler` | resolved native compiler, frozen only when project-built |
| `arguments` | resolved native argument strings, excluding target, LLVM input, and output |
| `cwd` | original invocation working directory, projected into the frozen view when it lies under the project root |

The capture has blank discovery markers. Project tooling writes its frozen build configuration only in owned scratch. A project-built native tool is frozen with the capture. A configured external native tool keeps its resolved external location, even inside the project directory. Its executable-relative siblings and runtime resources remain external assumptions. The self-tool host-Clang fallback remains available.

The driver relocates a capture-owned `cwd` with each materialized view. It uses that directory for retained linking, stage-2 building, and candidate source tests. This preserves relative flags such as `-include native/config.h` when the declared inputs include that header. An invocation cwd outside the project remains an explicit external working-directory assumption. Literal native flags do not declare inputs, and Honey does not parse every flag to discover files. External compiler distributions, literal paths, and system SDK contents are not hermetic inputs.

Honey's root recipe uses `tooling/compiler_distribution.py` with ordinary generation and checks:

```text
python3 tooling/compiler_distribution.py assemble CAPTURE_DIR RETAINED_DISTRIBUTION OUTPUT_DIR MODE
python3 tooling/compiler_distribution.py accept STAGED_DISTRIBUTION CAPTURE_DIR WORKSPACE MODE
```

`MODE` is `--debug` or `--release`. The retained distribution contains `bin/honey`, matching `std/`, and matching `ffi/`. Its executable must resolve inside that distribution. The full acceptance fixture also rejects filesystem identity with the adopting orchestrator and paths into generated build or fixture candidates. It retains a full-distribution fingerprint across the run.

The driver builds stage 1 with the retained compiler and the selected mode's native optimization (`-O0` for debug, `-O2` for release), builds stage 2 in the selected mode, then assembles the distribution. The installation verifier binds live assembly to the same retained distribution it accepted and fingerprinted; a different recipe pin fails before distribution preparation or activation. Staged acceptance runs source tests and standalone `new`. Before activation, it compares the new project's `std/` and `ffi/c/` byte-for-byte with the staged libraries, then builds and runs the smoke application natively and through interpreted `run`. Old-pin compatibility changes only owned scratch copies.

the generator declares `outputs = &["bin/honey"]`. `artifact(distribution)` already denotes the whole generated directory, including undeclared library files. map that directory to `"."`; do not change `Generate.outputs` to express a tree. keep temporary compiler stages and acceptance projects outside the published output.

the full generated-source, external-source, alias, native-input, private-FFI, upgrade, failure, and rollback acceptance fixture runs explicitly against a retained full distribution:

```sh
python3 tests/install/selfhost.py \
    --compiler "$PWD/build/honey" \
    --repository "$PWD" \
    --retained /Users/valdemar/.local/opt/honey/0.0.2-bootstrap-native-optionals.2 \
    --workspace /tmp/honey-selfhost-acceptance \
    --mode release
```

The workspace must be empty. This command is separate from the fast `tests/install` suite because it performs real compiler generations. Both positive installations use the full retained pin. A separate negative upgrade supplies matching libraries and an existing executable that rejects retained LLVM emission after capture. Its marker proves that rejection ran; unchanged current and previous releases prove failure preservation. That rejecting tool does not establish selfhost acceptance.

## definitions

[build API](../std/build/build.hon) defines the operations; [configuration types](../std/build/internal/internal.hon) define their fields and defaults.

source, artifact, and check names have separate namespaces. artifact names must remain distinct under output filesystem case-folding and normalization.

native inputs are files; include and library paths are directories. flags are literal arguments and never establish dependencies. `.static` and `.shared` select dependency libraries, not executable output kinds.

translation prefixes are nonempty C identifiers; the first matching prefix is removed. package names cannot be `c` or `__c_types`.

`Generate.outputs` is nonempty. output paths are relative to the private destination, cannot be absolute or contain `..`, and cannot overlap. every declared output must exist as a file before consumers run. `inputs []Ref` may be empty; tool and argument references still establish dependencies.

`Lint.rules.redundant_capture_parens` defaults true. `violations = .fail` fails findings; `.report` renders the same findings without failing. lint checks root-package syntax, not semantic types, and excludes imports. syntax, compiler, and infrastructure failures are never downgraded. the same findings policy applies to direct checks and executable gates.

`Install.name` selects a recipe independently of its producers. `Install.version` defaults to `"0.0.0-dev"`. `payload []Payload` places files or trees under a private distribution root. each placement has `source Ref`, `destination []u8`, and `mode PayloadMode = .preserve_execute`. destinations must be relative, non-overlapping, and distinct under filesystem case-folding and normalization. `"."` places an entire tree at the distribution root and excludes other placements. symlinks, special files, and escaping paths are rejected.

`.preserve_execute` preserves ordinary file execute bits. `.data` removes file execute bits but keeps directory search permissions. `.executable` sets file execute bits. ownership and special permission bits are not preserved. `entrypoint ?[]u8` exposes one executable through `PREFIX/bin/NAME`. omit it for data-only recipes. the entrypoint path, or its absence, cannot change between releases of the same slot.

`validate []InstallCheck` runs after copying to the final versioned path, before activation. an installation check has `tool Tool`, `args []InstallArg = &[]`, `env []Env = &[]`, and `timeout_seconds u32 = 300`. arguments are `.text{text}`, `.path{ref}`, `.candidate_path{relative}`, `.workspace{}`, or `.mode{}`. checks run in fresh scratch working directories, not the project. a driver can invoke a candidate executable passed as an argument. there is no candidate-tool type or post-install hook. producers and checks are trusted commands, not sandboxes.

installation defaults to release and never launches an application unless a declared check does so. `.mode{}` and `build.mode()` pass `--debug` or `--release` to commands. build, staging, validation, and post-check payload-integrity failures preserve current and previous releases. unmanaged ancestors, state, and launchers are never replaced.

New installers hold both a descriptor lock and a legacy-compatible `.install-lock` presence lock for the entire operation. Old mkdir-based installers therefore receive `EEXIST`, including when the presence lock is a symlink. A later new installer recovers recognized abandoned ownership under the descriptor lock. Legacy or unknown lock entries remain refused; Honey does not remove arbitrary lock files.

`PREFIX/opt/NAME/active/current` is the stable data locator. The launcher follows `active/current/ENTRYPOINT`. Readers that need a consistent current/previous pair must resolve `active` once and use that immutable record. One selector replacement gives atomic visibility for those readers, not general crash recovery or power-loss durability. Honey prepares the first launcher before selecting a first current release, stages launcher replacements on the bin filesystem, and rechecks candidate entrypoint access after validators. Recognized interrupted owned state is reconciled on the next operation; legacy direct launchers and previous pointers migrate without deleting their distributions.

`install --rollback NAME --prefix DIR` swaps current and previous without loading project configuration or running candidate code. no garbage collection, elevation, service registration, or package-manager integration occurs.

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
| `mode()` | effective `--debug` or `--release` command argument |
| `capture(b, { name, executable })` | lazy capture of an executable description and prerequisites, not its compiled binary |
| `capture_ref(capture)` | directory reference to an invocation-owned capture |

commands inherit streams and environment. overrides and working directories affect only the child. literal arguments have no shell expansion. referenced paths resolve from the project, regardless of command working directory. supervised process groups are cleaned up on timeout, cancellation, or owner exit.

## selection and execution

| command | selected work |
| --- | --- |
| `build [--artifact NAME]` | named producer, otherwise build default |
| `check [--check NAME]` | named check, otherwise all registered checks |
| `lint [--check NAME]` / `test [--check NAME]` | named check of that kind, otherwise all of that kind |
| `run --source NAME` / `emit-llvm --source NAME` | named source and compilation inputs, not its executable |
| `install [--recipe NAME] [--prefix DIR]` | named installation recipe, otherwise installation default |
| `install --rollback NAME [--prefix DIR]` | project-free exchange of current and previous |

all configured commands accept `--project DIR` and `--debug` / `--release`. native work defaults to debug except installation. for lint, interpreted run, and LLVM emission, mode affects compiled prerequisites only. LLVM emission remains pre-optimization. `run` stays interpreted and gains no native FFI support. pass named-run arguments after `--`.

standalone positional file/directory forms remain available. they do not match configured source prefixes or borrow source bindings, native settings, lint rules, or executable gates. project target and tools still apply. `lint --nonfatal` overrides only selected lint findings, never unrelated prerequisites.

no default still permits named producer and check selection. missing selections or empty check registries are errors. Honey validates defaults, handles, references, cycles, and output collisions before effects. each selected node runs once per invocation; unselected definitions require no tools or inputs. native builds and tests additionally prepare source native inputs, include/library directories, and shared compiler dependencies. lint, run, and emission prepare source roots and bindings without unused native link inputs.

successful generation publishes managed links at `build/<name>`; failed generation preserves earlier publications. completed private run directories remain available to concurrent consumers. there is no cross-invocation cache. input declarations establish dependencies, not a sandbox for external commands.

## migration

replace old top-level `config`, `artifacts`, `checks`, `translate_c`, `lint`, and `installation` settings with registrations inside `configure`. replace `set_target` with `project`; move executable source paths, bindings, and native fields into `source`. use `native.inputs` for files and `native.flags` for literal compiler arguments. replace automatic lint settings with explicit lint checks and executable gates. register installation with an explicit name, payload, and optional entrypoint. replace `install --artifact` with `install --recipe`; `build --artifact` is unchanged. compiler generation and acceptance belong in project-owned commands, not `Bootstrap` or an installation mode. obsolete configurations report migration errors; there are no compatibility aliases.

`honey translate-c` remains the explicit project-`ffi/` export operation and shares project tool/target defaults unless overridden. use `build.translate_c` for private build-owned bindings. upgrade the compiler and vendored `std/build` together; builds never refresh vendored libraries.

retain the pinned compiler with matching libraries and the previous known-good distribution. local self-adoption requires retained-pin stage 1, stage-1-built stage 2, and self-hosting acceptance. public releases retain the two-release syntax rollout policy.
