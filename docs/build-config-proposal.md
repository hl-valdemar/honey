# build configuration

status: implemented. `build.hon` uses ordinary Honey declarations from the project's matching `@std/build`.

goal: describe Honey artifacts, generated files and checks in ordinary Honey, so CI can detect compiler/highlighter discrepancies without a public step graph.

## API shape

| shape | configuration | execution ownership |
| --- | --- | --- |
| declarative, recommended | one artifact array with typed producers, plus checks and output references | Honey validates dependencies and executes the selected work |
| imperative | a build procedure creates steps and connects dependencies | the configuration author controls the step graph and ordering |

the declarative shape uses one artifact model for executables and custom-command outputs. it gives each artifact one producer and keeps execution out of configuration evaluation.

## declarations

`artifacts` contains both Honey executables and custom-command artifacts. `checks` contains pass/fail commands.

| declaration | element type | fields |
| --- | --- | --- |
| `artifacts` | `build.Artifact` | `name []u8`, `default bool = false`, `producer build.Producer` |
| `checks` | `build.Check` | `name`, `command`, `inputs []build.Ref = &[]` |

`build.Producer` is a tagged union with two alternatives:

| producer | payload | configuration |
| --- | --- | --- |
| `.executable` | `build.Executable` | `source` and the existing executable target and link settings |
| `.command` | `build.Generate` | `command`, `inputs []build.Ref`, `outputs [][]u8` |

`name` and `default` belong to `Artifact`, not its producer. there is no separate `config`, `generators` or `default_target` declaration in this API. existing `config :: build.BuildConfig{ ... }` declarations migrate to an `Artifact` with `default = true` and an `.executable` producer.

artifact names are unique across both producer kinds. check names are unique within `checks`.

at most one artifact may have `default = true`. multiple defaults are a configuration error. no default still permits named builds and checks. plain `honey build` without a default is a configuration error.

`Generate.inputs` and `Generate.outputs` are required and nonempty. outputs are paths relative to the artifact's owned output directory. building a command-produced artifact produces all its declared outputs. checks produce no tracked outputs and run whenever selected.

## commands and references

`build.Command` has `tool build.Tool`, `args []build.Arg = &[]`, `cwd []u8 = "."`, `env []build.Env = &[]` and `timeout_seconds u32 = 300`. `build.Env` has `name` and `value` string fields.

| expression | result | meaning |
| --- | --- | --- |
| `build.file(path)` | `build.Ref` | a project-relative source file |
| `build.tree(path)` | `build.Ref` | a project-relative directory tree |
| `build.artifact(name)` | `build.Ref` | an executable artifact's binary or a command-produced artifact's output directory |
| `build.output(artifact, path)` | `build.Ref` | one declared file from a command-produced artifact |
| `build.external(name)` | `build.Tool` | an executable resolved through `PATH` |
| `build.executable(ref)` | `build.Tool` | an executable file reference or an executable-producing artifact reference |
| `build.arg(text)` | `build.Arg` | one literal argument |
| `build.path(ref)` | `build.Arg` | one absolute path argument, with its dependency retained |
| `build.destination()` | `build.Arg` | the command producer's private output directory |

`Ref` distinguishes source files, source trees, artifacts and individual artifact outputs. `Tool` distinguishes external tools from executable references. `Arg` distinguishes literal text, path references and the generation destination. these are ordinary tagged values, not special language syntax.

Honey infers dependencies from references in `tool`, `args` and `inputs`. array order does not establish dependencies. a path hidden inside literal text establishes none. there is no shell expansion or command-string inspection.

`cwd` is project-relative. file and tree references remain project-relative regardless of `cwd`. output paths cannot be absolute or contain `..`. an artifact cannot reference itself or its own outputs as prerequisites. `destination()` is valid only in a `.command` producer's arguments and does not create a dependency.

children inherit standard streams and the environment. `env` overrides named variables for that child only. a timeout or cancellation terminates the child process group.

## example

these declarations illustrate generation verification and a compiler AST check. they are not the complete highlighter compatibility pipeline.

```hon
build :: import "@std/build"

artifacts :: &[
    build.Artifact{
        default = true,
        name = "honey",
        producer = .executable{build.Executable{
            source = "source",
        }},
    },
    build.Artifact{
        name = "parser_oracle",
        producer = .executable{build.Executable{
            source = "tooling/tree-sitter-honey/test/reference/parse.hon",
        }},
    },
    build.Artifact{
        name = "grammar",
        producer = .command{build.Generate{
            inputs = &[
                build.file("tooling/tree-sitter-honey/grammar.js"),
                build.file("tooling/tree-sitter-honey/tree-sitter.json"),
                build.file("tooling/tree-sitter-honey/package.json"),
            ],
            outputs = &[
                "parser.c", "grammar.json", "node-types.json",
                "tree_sitter/parser.h", "tree_sitter/alloc.h", "tree_sitter/array.h",
            ],
            command = build.Command{
                tool = build.external("tree-sitter"),
                cwd = "tooling/tree-sitter-honey",
                args = &[build.arg("generate"), build.arg("--output"), build.destination()],
            },
        }},
    },
]

checks :: &[
    build.Check{
        name = "parser_current",
        command = build.Command{
            tool = build.external("cmp"),
            args = &[
                build.path(build.output("grammar", "parser.c")),
                build.path(build.file("tooling/tree-sitter-honey/src/parser.c")),
            ],
        },
    },
    build.Check{
        name = "parser_oracle",
        command = build.Command{
            tool = build.executable(build.artifact("parser_oracle")),
        },
    },
]
```

`parser_current` generates into a separate directory before comparing files. it never repairs the committed parser in place. a complete freshness check also compares the other declared outputs.

## CLI behavior

all commands discover `build.hon` from the working directory or its ancestors.

| command | selection |
| --- | --- |
| `honey build` | the artifact marked `default = true`, with its prerequisites |
| `honey build --artifact NAME` | any named artifact, with its prerequisites |
| `honey check` | all declared checks and their prerequisites |
| `honey check NAME` | one check and its prerequisites |

`honey test` without a path selects the default executable artifact's source. `honey install` selects the default executable artifact and retains its installation recipe. both require an executable default and report an error if it is absent or command-produced. explicit-path tests remain available. other artifacts and generated assets are not implicitly installed. `honey check` with no declared checks is an error, not a successful empty CI run.

within one invocation, Honey executes each prerequisite once, sequentially. checks always run. no cross-invocation cache, parallel scheduler, plugins or package resolution are included.

successful command-produced artifacts are published at `build/<name>` as managed links to private run directories. references within an invocation use that invocation's paths. completed directories are retained so another invocation cannot invalidate a running consumer's inputs. failed generation leaves the previous publication unchanged and retains its private directory for inspection rather than recursively deleting paths a tool could have replaced.

## validation and failures

configuration evaluation remains pure and blocks foreign execution. Honey validates references, executable reference kinds, duplicate names, multiple defaults, output paths and dependency cycles before starting work. each artifact's producer is exactly one tagged alternative.

artifact names must also remain distinct on the output filesystem, including its case-folding and normalization rules. Honey probes names in an owned temporary directory before executing producers; source files are untouched.

generation uses a private output directory. every declared output must exist before dependents run. additional files remain untracked and cannot be referenced. declared inputs describe dependencies, not an operating-system sandbox. external tools can have undeclared effects, which Honey does not treat as cacheable work.

a failed prerequisite prevents its dependents from running. the invocation stops at the first failure. diagnostics identify the declaration, resolved command, working directory and exit status or signal. configuration and infrastructure errors return `2`; failed checks and builds return `1`; success returns `0`.

unselected command producers add no external-tool requirement to an executable build. selecting a command-produced default runs its tool, just like an explicit named build.

## implementation ownership

| boundary | owner |
| --- | --- |
| public declaration types and reference constructors | [`std/build/build.hon`](../std/build/build.hon) |
| pure evaluation and extraction into owned configuration data | [`source/project/config.hon`](../source/project/config.hon) |
| reference resolution, validation and dependency planning | [`source/project/plan.hon`](../source/project/plan.hon), with one validated plan owned by configuration |
| subprocesses, private output directories and resolved runtime paths | [`source/project/execute.hon`](../source/project/execute.hon), owning one invocation |
| command selection and native artifact compilation | [`source/main.hon`](../source/main.hon) and [`source/native/native.hon`](../source/native/native.hon) |

the executor consumes the validated plan. compilation and linking stay internal. [`process.run_with_options`](../std/process/process.hon) provides shell-free spawning with child working-directory and environment overrides, deadlines and process-group cleanup. command timeouts must be positive.

adopting this API requires explicit configuration migration and a matching compiler and project-vendored `std/build` upgrade. builds never refresh vendored libraries. keep compiler and production dependencies buildable by the retained bootstrap and preserve the required bootstrap rollout policy.

## review decision

artifact identity and default selection are shared across producer kinds. selecting individual outputs as the project default is out of scope.

checks run through explicit `honey check`, including in CI. `honey build` builds only the selected artifact and its prerequisites.
