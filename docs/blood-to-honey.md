# What Honey should take from Blood

The goal is to identify which Blood ideas would make Honey better at building understandable, predictable native programs, without copying Blood wholesale. This source-only comparison covers 51 feature families across the language guides, compiler tooling, and first-party ecosystem. Related syntax forms and library facilities share a card; this is not a catalogue of every standard-library operation.

Blood is pinned to [a1fe5b017e7fcb841b6da89b2d0540547e3160ad][blood]. Honey is the working source inspected against HEAD `66d6556bc6691f82c13f1a1828319f5db2082a55`, not a reconstructed clean checkout. Honey citations are relative to this report; Blood citations pin the inspected revision. The website's checked demonstrations identify an older release, so source-specific claims below use the pinned repository instead.

Examples were not compiled or run. `Existing Honey` means source-grounded syntax and APIs, not that every illustrative declaration already appears in the repository. Fragments can omit imports or setup stated in the surrounding prose. `Proposed Honey` marks unavailable APIs or semantic sketches. Summaries describe documented behavior; `[INFERRED]` marks recommendations. No performance was measured.

**Priorities.** First improve current workflows without changing semantics: focused tests, generator replay, stable diagnostics, explicit IO seams, allocator visibility, and pin/provenance checks. Next pursue narrow library pilots: checked UTF-8 views, explicit arenas, schema parsers, and terminal text safety. Gate ownership, worker safety, SIMD, and C exports on real consumers and engine/ABI acceptance; keep target expansion and general effects out of the bootstrap path. Local adoption requires a retained supporting distribution and stage-1/stage-2 self-hosting acceptance. Public releases must additionally follow the [published two-release bootstrap rollout][bootstrap]; an unpublished local pin does not satisfy that public requirement. Blood itself [documents ownership-checker gaps][security]; this is not a comparison of absolute safety guarantees.

## 01. Packages, namespaces, visibility, and dot-call methods

### Summary

Blood files belong to a package and can change namespace within a file. Qualified paths and prelude names replace imports; a type-owned function with a matching first parameter supports dot calls. `pub`/`priv` control visibility, but unmarked items are currently public and private-by-default remains a planned migration.

### Blood example

```blood
namespace shop.cart
pub struct Line { sku: str, qty: u64 = 1 }
pub fn Line.total(l: Line) -> u64 { l.qty * 3 }
```

### Honey adaptation

Keep imports and qualified functions. A call such as `mem.set` shows exactly which package contributes the operation; a dot lookup through both receiver types and packages would complicate conflict resolution and completion. Use file visibility for private helpers and reserve package boundaries for APIs that users should discover. The same spelling should continue to work in project-vendored copies without relying on an ambient prelude.

Existing Honey:

```hon
import "@std/mem"

@hide:file
clear_bytes proc(bytes []mut u8) void { mem.set(bytes, 0) }
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood language guide][language] defines the namespace and receiver rules; Honey [README, import naming][hread] and [`mem.set`][mem] show the qualified alternative. The current convention makes namespace collisions explicit and does not require extension-method lookup or visibility migration.

## 02. Bindings, records, tuples, defaults, updates, and labelled options

### Summary

Blood mutable bindings, tuples and record defaults cover ordinary aggregates; a spread update fills unspecified fields from an old record and may move them. Call-site labels construct one options record, not independently named parameters.

### Blood example

With the guide's `list` accepting a `Paging` record:

```blood
@derive(Copy) priv struct Paging { priv offset: u64 = 0, priv limit: u64 = 10 }

test "labels fill a struct parameter" {
    assert list("ab", offset: 5) == "ab 5 10"
}
```

### Honey adaptation

Use contextual record literals for options and ordinary copies or deliberate reconstruction for updates. Preserve `::` for fixed bindings and `:=` where values change. Existing default evaluation is per omitted field, so do not import spread semantics that might change ordering, ownership, or whether an expression runs. Keep tuple use for local positional products; use named records for durable options and stable interfaces.

Existing Honey, with defaults on a named options record:

```hon
Paging :: struct {
    offset usize = 0
    limit usize = 10
}
paging :: Paging{ offset = 5 }
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood guide fixtures][bexamples] and [language guide][language] ground the labelled-record and spread distinction. [Honey README][hread], [record and tuple reflection][reflect], and [build configuration][hbuild] already cover the useful workflows without call desugaring.

## 03. Sum types and exhaustive pattern matching

### Summary

Blood enums carry unit or payload variants and its matches must cover the input. Patterns can bind payloads, combine cases, or add read-only guards; coverage is not equivalent to the ability to write any particular pattern syntax.

### Blood example

```blood
pub fn area(s: Shape) -> u64 {
    match s {
        .Circle(r) => 3 * r * r,
        .Rect { w, h } => w * h,
        .Empty => 0,
    }
}
```

### Honey adaptation

Keep tagged unions and payload captures. Use explicit variants without `else` when changes should force consumers to revisit the dispatch. Add nested destructuring only when recurring unpack-and-rematch code warrants a coverage algorithm for nested products; do not make guard truth a prerequisite for useful missing-case diagnostics. A tag decision and a predicate decision can remain separate in existing code.

Existing Honey:

```hon
Reading :: union(enum) { value i16, absent void }

value_or_zero proc(reading Reading) i16 {
    return match reading {
        .value |value|: value,
        .absent: 0,
    }
}
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood tour][tour] and [pattern guide][language] show exhaustive payload cases. Honey's [tagged match fixtures][match] exercise contextual captures; [reflection acceptance][reflect] includes overlap and missing-case diagnostics. Nested patterns would increase checker and lowering scope rather than fill a missing basic feature.

## 04. Generics, traits, and constrained operators

### Summary

Blood infers generic arguments and uses trait bounds, with implicit discardability in ordinary function generics. Equality and ordering use traits; arithmetic operators remain built in.

### Blood example

```blood
pub fn biggest<T: std.Ord + std.Copy>(move a: T, move b: T) -> T {
    match a.cmp(b) { .Less => b, _ => a }
}
```

### Honey adaptation

Keep `$` parameter specialization and accept explicit operation parameters where semantics vary. An ordering callback makes clear whether strings are compared bytewise, normalized, or by a domain key. Report unsupported operand/types at the instantiation site before adding a trait coherence model. Generic algorithms should not silently require new global operator meanings, especially across a vendored package boundary.

Existing Honey:

```hon
pick proc($T type, left, right T, less @proc(a, b T) bool) T {
    return if less(left, right) right else left
}
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood language guide][language] and [tour][tour] distinguish constrained comparison from arithmetic overloading. [`mem.eql` and `mem.set`][mem] use Honey specialization; [callback acceptance][cases05] confirms typed procedure values. A general trait system needs coherence, lookup, and clearer failure diagnostics before it pays for itself.

## 05. Capturing closures and callback restrictions

### Summary

Blood permits capturing closures passed directly into calls, but stored function values cannot capture or carry `needs`/`fails`. Inline callable signatures can express borrow origins and forward compatible failure types.

### Blood example

Canonical brace syntax for the fixture's inline callback, which captures `k`:

```blood
let k = 3u64
let scaled = par_map(items.view_of()) { x => x * k + 1u64 }
```

### Honey adaptation

Keep named callbacks with explicit context for now. If inline capture is eventually needed, limit the initial design to nonescaping calls, with no implicit heap allocation or FFI conversion; the caller must keep captured storage alive, and the checker must verify the callback cannot be retained or returned. Do not equate receiver syntax, an ordinary procedure value, and a C callback pointer.

Existing Honey:

```hon
at_least proc(threshold @u32, value u32) bool { return value >= threshold^ }
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood closure rules][bref] and [parallel-map fixture, captured `k`][tasks] support direct passing. Honey's [`io.Writer` context and callback][io] and [typed callback fixtures][cases05] already support explicit state; enforcing nonescape across wrapper calls is a real semantic task. Foreign retention is separately covered in §38.

## 06. Expression control flow and state-carrying value loops

### Summary

Blood has `if` and `match` expressions and loops that can return a value. A stateful loop binds typed initial state, and its paths terminate with a value break or explicit next state.

### Blood example

```blood
pub fn sum_to(n: u64) -> u64 {
    loop (i: u64 = 0, acc: u64 = 0) {
        if i > n { break acc } else { continue(i + 1, acc + i) }
    }
}
```

### Honey adaptation

Use ordinary loops inside procedures or value blocks and keep loop exits distinct from `yield`. An accumulator is enough for common reductions; use a value block when the result only needs local scope. This preserves current cleanup behavior: a yield snapshots before cleaning the exited scopes, while continue and break still operate on the loop. Reconsider only if multiple carried values repeatedly make valid code harder to read, not because LLVM internally uses merged values.

Existing Honey:

```hon
sum proc(values []u64) u64 {
    total u64 := 0
    for values |value| total += value
    return total
}
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood tour][tour] shows next-state syntax; [Honey README][hread] and [fallible/value cleanup cases][cases03] define the current exit behavior. Adding loop results would require rules for early exits, initialization, and cleanup, not just parsing.

## 07. Borrow checking with inferred origins and no lifetime annotations

### Summary

Blood tracks a view's source places, last uses and conflicts without general lifetime annotations; an optional origin clause constrains provenance. A view of a borrowed input can return, while a view of local storage cannot; the published checker has known gaps.

### Blood example

```blood
fn head_of(s: str) -> view str { s[0..2] }
```

This lends two bytes, not two characters; the source must have that length and a UTF-8 boundary at byte two.

### Honey adaptation

Start by tracking origin of directly returned bounded slices and computed temporary addresses inside ordinary Honey code. Diagnose unambiguous frame escapes first; continue documenting and testing foreign and allocator lifetimes separately. Do not confuse existing temporary storage duration with an inferred lifetime guarantee, nor reject returned parameter views if the caller can keep their storage alive. A later plan must specify opaque procedures, mutable aliases, casts, storage reuse, and how safe and unchecked interfaces compose.

Existing Honey:

```hon
suffix proc(bytes []u8, offset usize) []u8 { return bytes[offset..] }
```

### Verdict and evidence

**Adapt — [INFERRED], staged experiment.** [Blood ownership rules][own], [actual returning-view helper][layers], and [known gaps][security] scope the inspiration. Honey [temporary borrow fixtures][temp] cover frame lifetime and loop-site reuse, while [`mem.split_scalar`/`next`][mem] document input lifetime manually. Precise interprocedural summaries and escape diagnostics are the cost, not a syntax port.

## 08. Read, exclusive-mut, and ownership-transfer call modes

### Summary

Blood reads ordinary parameters by borrow, uses `mut` for exclusive access and `move` for transfer, generally marking the mode at the call site as well. Call alias checks and the receiver convention matter independently of whether storage is writable.

### Blood example

```blood
pub fn bump(mut n: u64) { n += 1 }

test "mutable borrow" {
    let n = 1
    bump(mut n)
    assert n == 2
}
```

### Honey adaptation

Keep readable and writable pointer/slice types explicit. Use a documented ownership-changing operation only where there is an actual resource to give up; do not retrofit every by-value parameter as a read borrow. Mutable pointers mean writable, not exclusive. If exclusivity is introduced later, make it an opt-in checked contract tied to §07, with clear conflicting-argument diagnostics before using it as an optimizer assumption.

Existing Honey:

```hon
increment proc(value @mut u32) void { value^ += 1 }
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood ownership call modes][own] and [tour][tour] establish the contrast; [Honey read-only diagnostics][readonly] and [`mem.set` signature][mem] support the distinction. Exclusive or consuming calls need alias/flow checks beyond a qualifier spelling; a broad source migration is not warranted.

## 09. Linear resources and structural discardability

### Summary

Blood `linear` values must be consumed exactly once on structured paths. A type's discardability depends on its structure, including payloads, and generic consumers must opt in if they accept linear arguments.

### Blood example

The fixture consumes its linear handles after joining workers:

```blood
std.sync.Sink.release(move sink)
let items = std.sync.Channel.into_vec(move ch)
```

### Honey adaptation

Keep typed resource wrappers and close-in-owner-scope patterns. A dedicated analysis could eventually verify noncopyable handles, starting with direct local handles and structured exits; do not advertise a wrapper as linear just because its documentation says “release exactly once.” The semantics must cover copies, fallible initialization, generic containers, partial moves and exit paths, including how traps differ from ordinary returns. Avoid replacing a checked close whose failure matters with unconditional suppression.

Existing Honey, inside an owner who will inspect close errors:

```hon
try fs.close_directory(&directory)
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood ownership][own] and [linear join fixture][linearjoin] establish the obligation. [`fs.Directory` and `close_directory`][fs] explicitly document Honey's convention and invalidation on close, not static linearity. Establish §07 first; automatic consuming drop and structural generic bounds are a much wider change.

## 10. Owned buffers, explicit cloning, and opt-in shared ownership

### Summary

Blood distinguishes owners and views, provides explicit copying and moves, and does not normally use implicit reference counting. `Shared<T>` is a separate linear handle with atomic reference counts rather than default container policy.

### Blood example

With the guide's `Entry` record, cloning a selected name makes the result independent of the borrowed entries:

```blood
fn with_comprehension(entries: [Entry]) -> Vec<str> {
    let names = [entry.name.clone() for entry in entries if entry.ok]
    names
}
```

### Honey adaptation

Keep owned containers allocator-carrying and APIs clear about lifetime, growth invalidation and whether they copy. When a consumer needs duplicates, write a named `clone` with an explicit destination allocator and per-element policy; never treat copying an owner record as a deep clone. Do not introduce a shared buffer by default. A future shared handle needs explicit release and thread/callback invariants (§13/33), and should not smuggle a heap allocation into simple view creation.

Existing Honey, using the caller's allocator:

```hon
items := arraylist.init(u32, allocator)
defer arraylist.deinit(&items)
try arraylist.append(&items, 7)
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood ownership and buffers][own] and [style fixture, explicit clone][bexamples] show the distinction between owners and views. [`ArrayList.init`, `reserve`, and `deinit`][list] confirm retained allocator and documented view invalidation, not enforceable unique ownership. Make ownership audits easier before developing a shared type.

## 11. UTF-8 text, byte views, and string interpolation [TODO]

### Summary

Blood `str` is UTF-8 text; byte slices are views, and bytes-to-text conversion validates or uses an explicitly lossy operation. Interpolation uses `Show` and can build an owned string.

### Blood example

```blood
let bytes = std.bytes.Bytes.new()
bytes.push_byte(0xc3u8)
bytes.push_byte(0xa9u8)
let text = bytes.to_str()?
assert "$text" == "é"
```

### Honey adaptation

Offer a library `Utf8View` with explicit validation at ingress; continue to use bytes for paths, binary data and protocol framing. Make conversion failures local, and distinguish byte ranges from code-point and display-cell operations. Keep formatting writer-directed by default so callers can reuse buffers; an owned string should cost only when the caller requests it. A view wrapper validates contents when constructed but cannot enforce origin or prevent later mutation through an alias on its own.

Proposed Honey, with an imported text package:

```hon
name :: try text.validate_utf8(input)
try text.write(writer, name)
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood guide fixtures][bexamples] and [bytes guide][bytes] ground text construction and borrowing. Honey [`io.Writer` and formatter][io], [`debug.print`][debug], and [`process.Args`][process] already separate byte input from rendering. Avoid implicit Unicode assumptions or owned interpolation allocation.

## 12. Arena regions and allocator policy [TODO]

### Summary

Blood can supply a lexical arena layer for temporary slices. Its intended checker rules prevent those slices from escaping the region, subject to the documented pre-alpha ownership gaps.

### Blood example

```blood
pub fn slice_sum(n: u64) -> u64 {
    provide { std.mem.Arena } {
        let xs = std.slice.new<u64>(n, 2)
        let t = 0
        for x in xs { t += x }
        t
    }
}
```

### Honey adaptation

Make an arena an explicit implementation of `mem.Allocator` with visible scope, backing allocator, and reset/deinit policy. Document which objects may retain it; no region escape guarantee follows from `defer`. Specify resize/free semantics for arena allocations and preserve original allocation on a failed nonzero resize as the allocator contract requires. Keep escaping results on caller-controlled storage rather than silently switching them to the arena.

Proposed Honey, using existing allocation primitives with the proposed arena:

```hon
scratch := arena.init(backing)
defer arena.deinit(&scratch)
buffer :: try mem.alloc(u8, arena.allocator(&scratch), 4096)
mem.set(buffer, 0)
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood tour][tour] and [region rule][own] show lexical use. [`mem.Allocator`, borrowed vtable/context and resize rules][mem] permit a library pilot; static confinement would be follow-on work under §07, not a requirement for shipping a documented allocator.

## 13. Portable/shareable data and worker safety

### Summary

Blood separates values transferable as worker outcomes or messages from values shareable through worker views. Fork capture rules, service declarations and special synchronized types constrain what workers can access; a portable owned value is not necessarily a permitted direct fork capture.

### Blood example

```blood
priv fn conc_add(x: u64, y: u64) -> u64 needs { std.tasks.Tasks } {
    let (a, b) = all { x * 2, y + 3 }
    a + b
}
```

### Honey adaptation

Keep the first worker-facing data surface narrow: fixed value messages without pointers, borrowed slices, allocator state, or C handles. Reflect on value types for diagnostics but do not claim metadata alone enforces transfer or thread safety; raw pointers, callbacks and globals remain escape routes. Design separate checked notions of transfer versus aliasable shared access only when §31 has a native execution and ownership model to enforce.

Existing Honey, shape of a candidate worker message:

```hon
Job :: struct {
    first usize
    count usize
}
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood concurrency example and capture rules][conc-example], [concurrency guide][bconc], and [structural trait rules][bref] support the distinction. Honey [`TypeInfo` and `RecordInfo`][meta], plus the borrowed [`Allocator` context][mem], illustrate why a structural library check is not sufficient. Pair soundness work with real scoped-worker needs, not blanket annotations.

## 14. Typed service requirements and compile-time provision

### Summary

Blood functions name required services in a `needs` row; lexical `provide` resolves implementations, often at an entry or test, without implying that provider state is initialized at compile time. Services need not be host effects and different tests can wire different providers.

### Blood example

```blood
test "clock" {
    provide { std.sys.Clock.Fixed } { assert std.sys.Clock.now() == 0 }
}
```

### Honey adaptation

Use existing typed IO seams first; take a `Reader` rather than a whole host when reading is the only dependency. At composition roots pass concrete operations and context. If indirection is proven undesirable for a hot pure path, specialize an explicit dependency with a compile-time parameter rather than implementing effect-row inference. Keep provider lifetime and native availability visible; compile-time evaluation still cannot call C.

Existing Honey:

```hon
read_bytes proc(input io.Reader, buffer []mut u8) usize ! io.ReadError {
    return try io.read(input, buffer)
}
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood effects guide][effects] shows `needs`/`provide` and root wiring. Honey [`Io`, `Reader`, and `read`][io] are already typed injection seams; [README boundaries][hread] explain compile-time execution. Service rows would require effect propagation, signature changes and a clear relationship to ordinary callbacks.

## 15. Stateful layers, bundles, and service wrapping

### Summary

Blood providers can initialize state, register cleanup and bundle multiple dependencies. Provision orders distinct dependencies and layers same-service wrappers from the base outward, with the last wrapper nearest the call.

### Blood example

With `Counter` and `Disk` services defined:

```blood
layer Base: Counter needs { Disk } {
    let b: u64 = 4
    fn get() -> u64 { b - Disk.read() }
}
```

### Honey adaptation

Build fallible wrappers explicitly in ownership order and pair acquisitions with cleanup. A wrapper carries its inner `Writer` and local state rather than relying on lexical rebinding. A bundle can be an ordinary record assembled by the root and narrowed when passed on. This makes construction failure and teardown order ordinary Honey control flow, at the cost of a little root-level wiring. Borrowed wrapper state must outlive the wrapper, regardless of record construction mechanics.

Proposed Honey, the adapter's state record:

```hon
CountedWriter :: struct {
    inner io.Writer
    written @mut usize
}
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood layer fixtures][layers] and [effects guide][effects] ground state and ordering. Honey [`io.Writer`][io] lends itself to explicit wrappers and [`ArrayList.deinit`][list] illustrates retained-resource cleanup. Avoid automatic dependency sorting or implicit unwind rules until ordinary composition shows an actual load-bearing gap.

## 16. Host capability grants and explicit unsafe/FFI authority

### Summary

Blood manifests bound host provision and attach dependency grants, with separate allowances for native symbols and callbacks. Workspace packages must opt into their own `caps`, caller-provided services have exceptions, and granted C retains process privileges. Arbitrary raw-pointer creation/dereference requires `std.Unsafe`, unavailable to fetched Blood source even with `allow_ffi`.

### Blood example

```blood
Package {
    name: "app"
    deps: [Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }]
    grants: [Grant { via: ["http", "schedule"], caps: [.Clock] }]
}
```

### Honey adaptation

Keep project-local native linkage explicit and document which boundary owns direct C calls; use narrow injected interfaces for ordinary work. An auditable native dependency inventory could record selected libraries and symbol sets, but label it review policy, not a verified capability sandbox. Enforcement for untrusted code requires isolation outside the Honey/C process. Passing an `Io` object is an injection seam, not a proof of absent effects: filesystem metadata can bypass it today.

Existing Honey, inside the source configuration registration:

```hon
src :: try build.source(b, {
    name = "app", root = build.tree("source"),
    native = { libraries = &["raylib"] },
})
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood manifest caveats][bpkg], [FFI grants][bffi], and [security policy][security] constrain the claim. Honey [native input policy][bgraph] and [`fs.read_file` versus `kind`][fs] show why dependency declarations and IO injection aren't containment. Avoid semantic grant checking without a language-wide authority model.

## 17. Typed failures, Result/Option, propagation, and recovery

### Summary

Blood declares error types in `fails` rows; `?` propagates typed failure and handles compatible Result or Option contexts. `try` and `catch` support reification or patterned recovery, while `??` supplies a fallback.

### Blood example

```blood
@derive(Copy, Show) struct TooBig { n: u64 }

fn checked(n: u64) -> u64 fails { TooBig } {
    if n > 100 { fail TooBig { n } } else { n }
}
```

### Honey adaptation

Keep `Value ! Error`, `try`, `catch` and nullable values. Use composed error types at boundaries where the distinction is useful, not a global open failure row. Do not conflate an absent value with a failed acquisition; explicitly decide which cases to recover at the caller. Prefer source-local messages for unhandled failures to alternative propagation punctuation.

Existing Honey:

```hon
PercentError :: enum { too_large }

checked_percent proc(value u32) u32 ! PercentError {
    if value > 100 return .too_large
    return value
}
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood failure semantics][effects] and [guide fixture][bexamples] establish typed failure and recovery. Honey [`io.ReadAllError` and `read_all`][io] compose types and propagate today; [falls through and snapshots tests][cases03] check return/cleanup interactions. An additional `Result` surface is only useful where a first-class stored sum has a demonstrated need.

## 18. defer/errdefer and failure-aware cleanup

### Summary

Blood unwinds deferred actions in reverse on structured exits; `errdefer` runs only on failure and cannot fail. An ordinary deferred action can propagate a failure on a normal exit, but an existing failure wins; traps skip defers.

### Blood example

```blood
fn write_line(path: str, line: str) needs { std.sys.Fs } fails { std.sys.IoError } {
    let fd: std.os.Fd = std.sys.Fs.open(path, std.sys.OpenHow.Truncate)?
    defer std.sys.Fs.close_quiet(move fd)
    std.sys.Fs.write_all(fd, line)?
}
```

### Honey adaptation

Keep the existing cleanup scopes and make a fallible flush/close part of normal control flow when failure is observable; use `errdefer` to clean up ownership that has not transferred. This avoids implicit conversion of a snapshotted success into an error during an unrelated cleanup action, and makes precedence explicit. Resource documentation should distinguish invariant traps, recoverable failures and OS teardown; ordinary scoped cleanup is not crash recovery.

Existing Honey, inside a fallible owning producer:

```hon
bytes := arraylist.init(u8, allocator)
errdefer arraylist.deinit(&bytes)
try arraylist.append(&bytes, 10)
return bytes
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood effects cleanup clauses][effects] ground the override rules. Honey [`io.read_all`][io] demonstrates cleanup until ownership transfers and [native cases][cases03] cover fallible snapshots and cleanup order. Preserve existing exit semantics rather than importing deferred failure precedence.

## 19. Refinement types and runtime checked construction [TODO]

### Summary

A Blood refinement constrains a base type with a predicate. The constructor traps if it fails, `check` returns an optional value, and the checker can discharge some obvious literal or path-refined cases.

### Blood example

```blood
type Percent = u64 where self <= 100

fn as_percent(n: u64) -> Option<Percent> { Percent.check(n) }
```

### Honey adaptation

Use checked smart constructors for domain values. A `distinct` type is good for accidental mixing but its explicit underlying conversion is not sealed, so document which ingress routines validate and do not claim all inhabitants obey the predicate. Add a sealed type boundary only if real callers routinely bypass a meaningful invariant. Allocation-independent validation can remain in pure Honey and run identically at compile time where the inputs are known.

Existing Honey:

```hon
Percent :: distinct u32

check_percent proc(value u32) ?Percent {
    if value > 100 return null
    return Percent(value)
}
```

Proposed Honey syntax (design sketch, not implemented):

```hon
Percent :: distinct u32 <= 100

as_percent proc(value u32) ?Percent {
    return check!(Percent(value))
}
```

Here, `check!(Percent(value))` returns an optional as in Blood, whereas a bare `Percent(value)` traps if the invariant is broken.

### Verdict and evidence

**Adapt — [INFERRED].** [Blood refinement reference][bref] defines construction and limited inference; Honey [distinct reflection and explicit conversions][reflect] already give identity. Solver, opaque construction and invariant-preserving mutation are distinct costs; don't bundle them into a general predicate feature.

## 20. Preconditions and postconditions

### Summary

Blood free functions can run pure, total entry/exit conditions that blame caller or callee at runtime. Postconditions apply to successful return, not typed failure; some conditions inform bounds work but do not verify arbitrary code.

### Blood example

A live precondition on an internal primitive:

```blood
priv fn hot_check(ok: bool) requires ok {}
```

### Honey adaptation

Keep external-input validation fallible and document preconditions on internal low-level APIs. Use assertions for internal impossibilities, with an actionable diagnostic where a caller can fix its misuse; validate meaningful postconditions in tests. Do not add a compiler assumption just because a comment states a law. If entry diagnostics repeatedly need caller context, improve assertion location support along the lines of the test package instead of changing every procedure signature.

Existing Honey:

```hon
nonzero_count proc(count usize) usize {
    debug.assert(count > 0)
    return count
}
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood contract reference][bref], [internal `hot_check`][hotimpl] and [checker fixtures for saved-result `ensures`][requires] distinguish runtime traps and limited static rejection. Honey [`debug.assert`][debug] and [`testing.expect` location][testing] provide simple existing mechanisms. General contracts would need exact evaluation, blame provenance, trap and optimization semantics across engines.

## 21. Compile-time evaluation and user-defined code generation

### Summary

Blood evaluates constants and derive expansions in its compiler VM; derives can emit implementation/declaration code. Compile-time execution and an open declaration-generation interface are separate capabilities.

### Blood example

The fixture defines `qd_weigh_gen` using `std.meta` and quotation; this is its registration and a consumer:

```blood
@deriver(qd_weigh_gen) pub trait QdWeigh { fn weigh(v: Self) -> u64; }
@derive(QdWeigh, Copy) pub struct QdParcel { first: u64, second: u64 }
```

### Honey adaptation

Prefer ordinary compile-time procedures and reflection for types or tables. If declaration generation is needed, pilot it as an explicit build artifact with declared inputs; inspect emitted output rather than introducing arbitrary compiler extension code. Keep build-time host processes separate from the bounded, C-free evaluator and distinguish generated modules from in-language types. Improve provenance at the reflecting caller before expanding the language surface.

Existing Honey, with `@std/meta` imported:

```hon
Key :: enum { first, second }
Values :: alias meta.EnumFieldStruct(Key, i16, 0)
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood compiler workflow][bwork] and [quoted user deriver fixture][deriver] ground VM expansion. Honey [`EnumFieldStruct`, `typeinfo!`, `inline for`, and `struct_type!`][meta] plus [reflected field fixtures][reflect] show the in-language option; [`build.generate` usage][hbuild] shows an external seam. Open derivers require hygiene, scoping, diagnostics, and cache invalidation rules that a helper need not define.

## 22. Derived equality, ordering, hashing, display, and defaults [TODO]

### Summary

Blood derives generate these operations; equality and ordering dispatch through traits, and derived enum ordering compares tags first. Display and defaulting are chosen behaviors, with an enum default requiring one explicitly marked variant. Clone is built in and structural rather than user-derived.

### Blood example

```blood
@derive(Copy, std.Eq)
pub struct Pair { left: u64, right: u64 }
```

### Honey adaptation

Use explicit structural helpers for repetitive record equality and named domain operations where ordering, hashes or display are part of a public contract. Reuse field defaults rather than deriving a second default model. Do not compare padding bytes or automatically turn field order into a persisted hash. Exclude sensitive fields from display deliberately, and make unsupported leaf semantics fail during specialization instead of choosing a fallback.

Proposed Honey, deliberately named helper rather than implicit operator dispatch:

```hon
same_point proc(left, right Point) bool {
    return records.equal_fields(Point, left, right)
}
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood derive reference][bref], [enum-default refusal tests][defaults], and [tour][tour] establish these policies. Honey [runtime field reflection][cases04] and [`testing.expect_equal`][testing] are existing seams; start with well-defined scalar and record cases, not a generic trait/codegen system or public hashing commitment.

## 23. Derived JSON and binary serialization

### Summary

Blood can derive `std.Json` and `bind.Pack` from declarations. JSON keys/omissions and canonical binary encoding are explicit schema behaviors, not a dump of an in-memory layout.

### Blood example

```blood
@derive(std.Json)
pub struct Marked {
    name: str,
    @std.Json(omit_empty: true)
    note: str,
}
```

### Honey adaptation

Start with vendored codecs and explicit schemas for externally persisted formats. A useful reflection layer matches named fields to codecs, but the schema must retain stable names, version policy, error offsets and bounded allocations. Keep text and binary encodings separate: fixed endianness and representation rules should not follow from native struct shape. Use an explicit caller allocator when decoded values are retained, and document who owns them.

Proposed Honey, using a local JSON package:

```hon
User :: struct { name []u8 }

user :: try json.decode(User, allocator, input, user_schema)
```

### Verdict and evidence

**Adapt — [INFERRED].** [Pinned JSON derive tests][json] show omission; [Blood bytes guide][bytes] and [FFI guide][bffi] distinguish `bind.Pack` encoding. Honey [`FieldInfo`/`RecordInfo`][meta] and [`io.Reader`/bounded `read_all`][io] fit explicit codecs. Stable wire evolution is more expensive than walking fields.

## 24. Derived command-line interfaces [TODO]

### Summary

Blood derives a CLI from fields and metadata, supplying flags, positionals, defaults and usage. Its byte-aware parsing has specific opt-in raw-argument slots, relevant on systems with non-UTF-8 paths.

### Blood example

```blood
@derive(cli.Command)
pub struct Greet {
    @cli.Command(short: "n", help: "How many times to greet", default: "1")
    count: u64,
    @cli.Command(positional: true, help: "Who to greet")
    names: Vec<str>,
}
```

### Honey adaptation

Create a small explicit option schema with an owning/borrowing contract and shared parse/help rendering. Keep argument bytes borrowed until parsed; validate human-readable text separately from paths. Use a regular destination struct with defaults and preserve an explicit `--` boundary, duplicate-handling policy, overflow errors, and unknown-option diagnostics. Large completion or subcommand infrastructure can wait for more than one CLI client.

Proposed Honey, with the project CLI package and its schema:

```hon
Greet :: struct { count u64 = 1 }

opts :: try cli.parse(Greet, allocator, init.args[1..], greet_schema)
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood CLI example][bcli] and [raw-argv reference][bref] substantiate the workflow. Honey [`process.Init.args`/`Args`][process] are already borrowed sentinel byte slices; [`build` examples][hbuild] demonstrate contextual defaults. A library gives most of the benefit without making compiler attributes responsible for application parsing policy.

## 25. Derived HTTP APIs and clients

### Summary

Blood derives HTTP adapters from operations on annotated services, including route mappings and generated clients. Typed query/body decoding and error mapping are transport boundaries, not an automatic authorization model.

### Blood example

```blood
@derive(http.Api)
pub service ApiHello {
    @http.get(path: "/health", public: true)
    fn health() -> str
}
```

### Honey adaptation

Keep route declarations and request/response codecs explicit in a vendored HTTP adapter; share only the stable endpoint schema between server and client. A native service can consume existing writer/reader abstractions around a vetted transport. Start by showing that equivalent encoders, response variants and tests do not drift, before considering code generation over service declarations that Honey does not have. Treat authorization defaults, size bounds and error redaction as deliberate API policy.

Proposed Honey, with an adapter library:

```hon
health_route :: http.Route{ method = .get, path = "/health", handler = health }
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood HTTP derive tests][http] include generated `Http.App` and `Http.Client`. Honey [`io.Reader`/`Writer`][io] and [project native dependencies][bgraph] can host a library; adopting a derive would otherwise depend on §14, §21, §23 and a transport policy, all larger than the current need.

## 26. Derived structure-of-arrays storage [TODO]

### Summary

Blood `std.SoA` derives a column per field, supplying typed row operations and column views. The benefit is the data layout, not a universal improvement over an array of records.

### Blood example

```blood
@derive(Copy, Eq, std.SoA)
priv struct Particle {
    x: f32,
    y: f32,
    vx: f32,
}
```

### Honey adaptation

Write a focused caller-owned column type for one measured workload. One length invariant and a reserve-before-publish operation make cross-column failures tractable; avoid leaving one visible field longer than another after allocation failure. Row-heavy consumers can keep arrays of records. Reserve-before-publish preserves logical lengths, not view validity: one successful column reserve may move storage before another fails. Do not generate numerous accessors before demonstrating reuse. An eventual type generator should preserve explicit allocation and rollback.

Existing Honey, local fixed-size columns without heap allocation:

```hon
Particles :: struct {
    x [32]mut f32
    y [32]mut f32
    vx [32]mut f32
}
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood SoA test declarations][soa] and [reference][bref] show generated operations. Honey [`ArrayList.reserve`][list] and [`struct_type!` generation][meta] offer building blocks. The data-layout decision requires measurements; generation alone solves neither allocation-failure atomicity nor memory movement cost.

## 27. Integrated tests, assertions, and test metadata

### Summary

Blood integrates test declarations, assertions, metadata for filtering and skipping, and target/timeout annotations. Selected runs can be scoped by name, tags and inputs, with engine distinctions for special tests.

### Blood example

```blood
@tag("slow")
@timeout(ms: 500)
test "greets" { assert greet("blood") == "hello, blood" }
```

### Honey adaptation

Improve selection and machine-readable outcomes before adding many attributes. Use stable test identity and make an explicitly requested test-name filter matching nothing an error; expose skip reason, timeout, trap and infrastructure failures separately. That is a proposed filter policy: Honey currently reports success for a successfully loaded suite containing no tests. Keep Honey's source-located assertions and test-process isolation. Metadata should solve a demonstrated need, not make running a test depend on more implicit fixtures.

Existing Honey, with `@std/testing` imported:

```hon
empty_slice_length test {
    bytes []u8 :: &[]
    try testing.expect_equal(usize(0), bytes.len)
}
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood testing guide][btest] defines metadata and filters. Honey [`testing.expect_equal`/`SourceLocation`][testing], [`build.test_suite` registration][hbuild], and [native.test_file's process and empty-suite handling][hnative] establish the current behavior. Make targeted iteration better without changing test syntax first.

## 28. Property generation, shrinking, replay, and differential checks [TODO]

### Summary

Blood tapes make generated inputs reproducible and shrink failed properties or disagreements between implementations. Shrinking is failure-identity-locked and heuristic, not globally minimal. In-process replay options differ from runner replay tokens, which need a compatible seeded test root and engine.

### Blood example

```blood
test "zigzag" {
    verify.property(seed: 494, trials: 200) { mut t =>
        let bits = t.draw<u64>()
        zigzag_decode(zigzag_encode(bits)) == bits
    }
}
```

### Honey adaptation

Build a library for seeded structured choices with a stable/versioned replay token and shrink only choices that still exercise the failing predicate. Preserve minimized examples as ordinary regressions; use existing engine differential checks on the handful of relevant generated cases rather than recompiling every trial. Compare to an independent oracle or check an external invariant to guard against both implementations being wrong in the same way.

Proposed Honey, with a test generator and an explicit predicate:

```hon
round_trip test {
    try property.check(494, 200, encode_decode_matches)
}
```

### Verdict and evidence

**Adopt — [INFERRED], as tooling/library.** [Blood testing][btest] and [verify API and verdicts][verify] ground replay and shrinking. Honey [`support.check_text`][support] and [README differential matrix][hread] give the execution oracle. Keep token versioning and nondeterminism explicit; defer automatic generation for arbitrary reflected types.

## 29. Finite-state model checking, liveness, and conformance

### Summary

Blood's verify package explores a user-defined transition system, with `Proved`, `Bounded`, `Sampled`, `Violated`, and `Unknown` verdicts. Liveness proofs require a complete exact graph and stated fairness; folded exploration cannot prove liveness. Exact-only conformance replays modeled transitions from fresh resets, not unconstrained implementation behavior.

### Blood example

Within the model fixture, `m` is a `CommitModel`:

```blood
let found = verify.spec<CommitModel, CommitState, CommitAct>(m)
    .try_explore(.{ name: "commit" })
```

`try_explore` returns a verdict to inspect; calling it alone does not assert that the model passed.

### Honey adaptation

Pilot a tiny external/library explorer for a finite protocol such as installation activation or a request state machine. Model a pure transition, enumerate finite actions, retain shortest witness traces, and explicitly report whether exploration exhausted its bounds. Compare independent concrete transitions against the model; liveness needs a fairness/progress assumption and cycle semantics, not just a successful bounded run.

Existing Honey, a small transition suitable for a later explicit model:

```hon
InstallState :: enum { staged, verified, active }
activate proc(state InstallState) ?InstallState {
    return if state == .verified InstallState.active else null
}
```

### Verdict and evidence

**Defer — [INFERRED], pending a concrete protocol.** [Blood commit model fixture][model] and [verify driver/limitations][verify] give the accurate scope. Honey [installation recovery fixtures][install] offer concrete operations to model. Do not design a proof DSL or advertise full correctness before one independently checked model has paid for itself.

## 30. Deterministic task simulation and fault injection

### Summary

Blood's VM deterministic provider uses fibers and virtual sleeps; native deterministic forks run inline and simulated time stays at zero. Native `PoolTasks` uses OS threads, while simulated host layers expose replayable faults. Fault and schedule replay remain relative to that host model and engine.

### Blood example

Inside the simulation services provided by the fault-injection fixture:

```blood
std.sim.Env.set_net_faults(std.sim.NetFaults {
    short_io: true,
    eagain_one_in: 3,
    base_delay_ns: 5_000_000,
    max_jitter_ns: 10_000_000,
})
```

### Honey adaptation

Script a narrow failure seam first, such as a reader returning a short read and then a typed error. Separate simulated time and queue order from real native execution; drive the model from a trace or seed, and retain representative real-backend tests. Existing filesystem operations that access C directly must not be said to run on a fake host merely because the data path uses injected IO. A scheduler simulator depends on §31's clear task semantics, not vice versa.

Existing Honey, callback body shape for an injected reader:

```hon
fail_read proc(_ ?@mut anyopaque, _ io.Handle, _ []mut u8) usize ! io.ReadError {
    return .read_failed
}
```

### Verdict and evidence

**Adapt — [INFERRED], at IO seams first.** [Blood network-fault tests][simfaults], [simulated-host tests][simhost], and [scheduler limitations][bconc] distinguish runtime behavior. Honey [`io.Reader`][io] supports injection, while [`fs.read_file` documentation][fs] acknowledges host metadata. Full host virtualization is not the first step.

## 31. Scoped tasks, fork/join, and bounded concurrency

### Summary

Blood scopes join their children on exit; forks return linear handles and bounded scopes limit active work. A separate bounded operation accepts runtime limits, while the scope limit syntax takes a literal.

### Blood example

Reduced from the test in `std.tasks`; `heap_word` is the fixture's fallible worker:

```blood
provide { Tasks = Tasks.Deterministic } {
    let result = scope(max_concurrency = 2) {
        let task = fork { heap_word(1u64, false)? }
        Task.join(move task)
    }
    assert result.is_ok()
}
```

### Honey adaptation

Start with native, scoped worker ownership for a demonstrated workload. Bound queued tasks as well as running workers, define task-result ownership, and join on every structured exit, including failure. Make unsupported capture explicit: avoid raw caller state unless its lifetime and access policy are checked. Interpreter-only tests may drive a sequential scheduler model but must not be represented as executing OS threads or exhibiting native order.

Proposed Honey, with explicit scheduler and allocator:

```hon
scope := tasks.scope_init(allocator, pool, 2)
defer tasks.join_all(&scope)
try tasks.submit(&scope, job)
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood task tests][tasks] and [scopes guide][bconc] ground joins and limits. Honey [`process.run_with_options`][process] has process cleanup but is not a task runtime; [native callback/ABI fixtures][abi] do not check thread safety. Define ownership and worker safety (§07–09 and §13) before a public scoped API claims those guarantees.

## 32. all/race/race_ok, timeouts, and joined cancellation

### Summary

Blood `all` cancels siblings on failure; `race` accepts the first value or failure, and `race_ok` waits for success. If every arm fails, `race_ok` chooses the first error in source order. Timeout requests cancellation and joins, but some waits, including semaphore/latch/barrier operations and VM `wait_any`, are not awakened by cancellation.

### Blood example

With `ArmError` and deterministic `Tasks` provided:

```blood
let winner: u64 = race_ok {
    { fail ArmError { code: 1 } },
    41,
}
```

### Honey adaptation

Retain explicit synchronous deadlines where supported. Once §31 exists, build combinators in the library over a task scope, document stable error selection, and require cancellable waits to observe a shared token. A timeout is not permission to detach outstanding work or free its state; cancellation plus join can exceed a nominal deadline when work cannot be interrupted. Keep process termination, cooperative thread cancellation and VM schedule simulation distinct.

Existing Honey, for a separate process and explicit cleanup policy:

```hon
status :: try process.run_with_options(allocator, arguments, {
    timeout_seconds = 2,
    process_group = true,
})
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood concurrency example][conc-example] documents `race_ok` error ordering; [guide][bconc] lists wakeup/provider exceptions. Honey [`process.Options` and timeout/reaping][process] provide a related but distinct existing primitive. Joined cancellation depends on scoped work and cooperative/supervised blocking semantics.

## 33. Channels, mutexes, atomics, and explicit sharing

### Summary

Blood provides synchronized queues, locks, memory-ordered atomics and explicit atomic reference counting. Channel close and destruction are distinct; a failed nonblocking send can return ownership of its payload.

### Blood example

```blood
let ch = std.sync.Channel.new<u64>(3u64)
assert ch.try_send(10u64).is_ok()
std.sync.Channel.close(ch)
std.sync.Channel.release(move ch)
```

### Honey adaptation

Do not present a mutable pointer or a vendored native wrapper as universal thread safety. When native task support needs synchronization, prefer a bounded closeable queue with documented transfer-on-success, a stateful failure carrying the item back, and defined join/close order. Add memory-ordering primitives only with clear target semantics and stress plus controlled-schedule tests; keep shared ownership explicitly opt-in (§10/13).

Proposed Honey, shape of a queue operation's result:

```hon
SendOutcome :: union(enum) {
    accepted void
    full Job
    closed Job
}
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood channel tests][channel] and [concurrency guide][bconc] ground queue semantics and atomics. Honey [`ArrayList` allocator/views][list] and [read-only mutation diagnostics][readonly] are not atomicity or lifetime controls. Prioritize a correct scoped worker need before proliferating synchronization APIs.

## 34. Parallel maps and disjoint mutable chunk processing

### Summary

Blood ordered parallel maps and dynamically scheduled work are separate operations. The mutable-chunk API hands each callback a disjoint slice and specifies behavior for empty or trailing chunks and invalid sizes.

### Blood example

Inside the fixture's task provider, `det_s` is a mutable view of the destination:

```blood
par_for_chunks_mut<u64>(mut det_s, 5u64, |idx: u64, mut ch: [u64]| -> () {
    for j: u64 in 0u64..ch.len { ch[j] = idx * 100u64 + j + 1u64 }
})
```

### Honey adaptation

Keep a scalar slice operation and separate partitioning from execution. If a native scheduler lands, validate chunk bounds once, prove interval nonoverlap by construction, prohibit callbacks from escaping a view or touching unrelated aliases, and keep output order for map consumers. Document error policy and cover empty input, zero chunk size, tails and zero-sized values. Parallelism is not automatically worthwhile for small or memory-bound loops.

Existing Honey, the scalar kernel baseline:

```hon
clear_chunk proc(chunk []mut u32) void { mem.set(chunk, 0) }
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood task tests][tasks] cover parallel map and disjoint chunk cases; [guide][bconc] states scheduling guarantees. Honey [`mem.set`][mem] and [slice bound fixtures][cases03] cover sequential work and bounds but do not enforce alias separation. Measure a real kernel after §13 and §31 before changing APIs.

## 35. Checked arithmetic, explicit wrapping/casts, and floating-point rules

### Summary

Blood arithmetic traps by default on integer overflow; explicit wrapping operations or a per-function policy can change selected operations. Integer casts keep/truncate bits, float-to-int casts truncate and saturate including NaN handling, and ordinary multiply-plus is not fused.

### Blood example

```blood
pub fn bench_sum(mut b: std.perf.Bencher) -> u64 {
    let acc: u64 = 0u64
    while b.step() { acc = acc.wrapping_add(1u64) }
    acc
}
```

### Honey adaptation

Keep checked defaults across debug/release and interpreter boundaries; do not adopt Blood cast semantics accidentally. Add a narrowly named operation for wrapping when algorithms need it, and specify shift width, signed division overflow, rounding, saturation or trap behavior individually. Test multiply-plus versus explicit fused operations independently. Do not let a global optimization mode silently turn checked semantics into unchecked arithmetic.

Existing Honey:

```hon
checked_add proc(left, right u32) u32 { return left + right }
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood numeric rules][bref] and [performance guide][bperf] distinguish wrapping and conversions. Honey [native integer overflow cases][cases08] and [float conversion/precision parity][numeric] pin regression cases. A different cast policy or contraction behavior is semantic breakage, not a style change.

## 36. Safe SIMD, bounds proofs, and retained runtime checks [TODO]

### Summary

Blood has slice-based SIMD load/store operations and a verifier that can eliminate checks when it discharges their conditions. Unsupported or unproved accesses still need checks; tests cover both boundary and engine parity behavior.

### Blood example

With a byte slice of at least sixteen elements:

```blood
let lanes = std.simd.u8x16.load_slice(bytes, 0)
```

### Honey adaptation

Keep the scalar checked baseline and first measure whether LLVM vectorizes the actual kernel. If explicit SIMD is warranted, start with safe operations over a bounded slice and an ARM64 lowering, specifying lane count, byte order, tail and alignment behavior explicitly. Unknown bounds retain runtime checks in both optimization modes; a scalar implementation must agree on lane values and errors. Avoid a general-purpose prover until local simplification leaves a demonstrated bottleneck.

Existing Honey:

```hon
sum_bytes proc(bytes []u8) u64 {
    total u64 := 0
    for bytes |byte| total += u64(byte)
    return total
}
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood SIMD fixtures][simd] and [BIR verifier scope][prove] provide real evidence. Honey [bound and subview tests][cases03], [numeric trap tests][cases07], and [native debug/release guarantees][hread] set a stronger starting requirement than a new vector type alone.

## 37. Explicit representation, alignment, and ABI layout

### Summary

Blood has explicit native C/transparent/integer representation options and alignment requests. Calling convention and layout eligibility are target-specific, and ABI derivation can expose the selected layout to C.

### Blood example

```blood
@repr(C) @derive(abi.C, Copy)
pub struct Quad {
    rect: simd<f32, 4>
    color: u32
}
```

### Honey adaptation

Keep ordinary records distinct from `c_struct` and keep ABI decisions in the FFI package or ABI lowering. Add an explicit alignment control only for a real allocator, ABI or layout need, with a precise power-of-two and representation contract; an allocator's alignment parameter does not alter a record type's ABI. Assert size/offset and calls against Clang fixtures rather than estimating them from field sizes. Do not use C representation as a binary wire format.

Existing Honey:

```hon
Color :: c_struct { r u8, g u8, b u8, a u8 }
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood FFI guide][bffi] and [alignment examples][soa] ground the design. Honey [C fixture declarations][abi], [ABI lowering][habi], and [`size/align` allocator use][mem] show the existing boundary. Broader representation work needs per-target layout and calling convention acceptance first.

## 38. C/Objective-C imports, pointer boundaries, and callback lifetimes

### Summary

Blood imports C with external services and supplies special pointer and scalar-out conventions; it has Objective-C selector and block facilities. Callback capture, retention and potential off-thread invocation have direction-specific restrictions; C can outlive a pointer's source use.

### Blood example

With the guide's FFI manifest prerequisites:

```blood
extern service S {
    fn op(p: u32) -> u32 = "c_symbol"
}
```

### Honey adaptation

Continue Clang-generated imports and keep unsafe semantics at handwritten companion boundaries. Specify the C API's retention and threading contract before passing pointers or callbacks; an ABI-compatible function signature alone cannot establish lifetime. Prefer synchronous callbacks or an explicit userdata and unregister protocol; defer language-managed Objective-C blocks until Cocoa consumers need them and native bridge/release behavior is testable.

Existing Honey, declarations from the C ABI fixture:

```hon
Color :: c_struct { r u8, g u8, b u8, a u8 }
abi_callback_color c_func(callback *c_func(value Color) Color) c_int
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood FFI guide][bffi] spells out native imports, Objective-C blocks and retained addresses. Honey [binding generator][translate], [ABI callback fixtures][abi] and [README selective generation and callback caveats][hread] cover the current scope. Do not make bindings “safe” via annotations without modeling foreign lifetime and threads.

## 39. C exports, generated headers, and library artifacts

### Summary

Blood exports restricted C-ABI functions, supports static and shared library artifacts on selected targets, and generates headers and runtime trap interfaces. Export rules are narrower than ordinary function signatures and differ at ABI boundaries.

### Blood example

From the C host example, build the library and header together:

```sh
blood build words --release --emit staticlib --emit-header words.h -o libwords.a
```

### Honey adaptation

Start from a real native embedder and support a narrow static C library boundary first: scalar arguments, explicit C records where supported, clear application-owned buffers, and checked symbol names. Generate its header from the same ABI declaration and prove linkage with a small C caller. Decide how traps or failures are mapped rather than allowing them to cross C silently. Do not confuse native dependency `linkage` with an output artifact kind.

Proposed Honey, illustrating a restricted export rather than a current attribute:

```hon
@export:c
pixel_count proc(width, height u32) u64 { return u64(width) * u64(height) }
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood exports and artifacts][bffi] and the [pinned C host example][chost] ground both header and trap surface. Honey [build artifact selection][bgraph], [C aggregate fixture][abi], and [ABI lowering][habi] cover relevant infrastructure, not public library exports. A stable ABI includes symbol visibility, ownership, trap policy and consumer tests in addition to an attribute.

## 40. State-aware hot reload

### Summary

Blood can pair reload images with a compatible native host and carries metadata about retained state. State handles and type/layout checks help reject incompatible generations; they do not supply automatic domain-state migration.

### Blood example

```sh
blood build app.tick --dev --emit dylib --state-type app.State -o tick.dylib
```

### Honey adaptation

Prefer explicit serializable state and restarting the small native app while iterating. If frame-loop productivity later warrants hot reload, put state and allocation in the host, quiesce callbacks/tasks before rebinding, and reject layout or protocol mismatches unless the app provides a checked migration. Header/ABI tooling (§39) needs to precede a dynamic-module lifecycle, and a hot-reload boundary should not export internal compiler layout as a permanent format.

Existing Honey, explicit domain state suitable for a restart adapter:

```hon
State :: struct {
    frame u64 = 0
    paused bool = false
}
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood FFI builds][bffi], [same-version host requirement][targets], and [`std.hot` state tests][hot] ground the mechanism. Honey [executable artifact graph][bgraph] and [native interop scope][htodo] support a restart-first workflow. Loader, compatibility metadata and quiescence make this substantially more than faster linking.

## 41. Native target portability and WebAssembly

### Summary

Blood exposes target profiles with different outputs, sysroot requirements, and support levels. WebAssembly `PoolTasks` runs inline with width one and restricted host services. A blocking channel receive that depends on a later task can hang there even inside a timeout.

### Blood example

```sh
blood build app.main --target wasm32-wasip1 -o app.wasm
```

### Honey adaptation

Make the Darwin level and target boundaries legible, and preserve host-independent portions of the core. Port only once an actual consumer and CI coverage justify one more target; start by separating target data layout, C ABI, runtime IO and system libraries rather than broadening a CLI flag. Wasm introduces pointer width, different host imports, and scheduling differences; it is not merely another Clang triple.

Existing Honey, inside the build configuration:

```hon
try build.project(b, {
    target = { macos_deployment_target = "11.0" },
})
```

### Verdict and evidence

**Defer — [INFERRED].** [Blood target status matrix][targets] and [Wasm guide][bffi] distinguish tested and cross-only capabilities. Honey [macOS project configuration][hbuild], [README boundaries][hread] and [Darwin ABI code][habi] define today's scope. Keep one supported native platform reliable before accepting a new runtime and bootstrap matrix.

## 42. Incremental semantic caching and affected-test selection

### Summary

Blood retains workspace/store data and can select tests reaching changed definitions or nearby callers. Store reuse and affected-test selection are separate: cached outputs still need invalidation and a selector still needs a conservative dependency map.

### Blood example

```sh
blood test --list std.bytes.next_line
```

### Honey adaptation

Start with affected-check selection using already declared graph and package dependencies, emitting the reason a gate was selected. Keep full-suite behavior explicit, and fall back conservatively for unknown/dynamic inputs such as external tools or generated C. Introduce persistent cache keys separately only after tracking compiler identity, relevant flags, referenced inputs, native tools and environment. Shipping neither a hidden hit nor a missed test is more important than a broad first cache.

Existing Honey, explicit source/check registration:

```hon
src :: try build.source(b, { name = "app", root = build.tree("source") })
_ = try build.test_suite(b, { name = "unit", source = src })
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood compiler workflow/cache][bwork] and [test selection][btest] support the distinction. Honey [graph rules, prerequisites and no cross-invocation cache][bgraph] and [configuration][hbuild] expose coarse edges. The [dependency diagnostic fixture][provenance] retains original locations through imports, not a test-reachability graph. Prefer coarse conservative selection until precise edges pay for themselves.

## 43. Package/workspace management, lockfiles, and dependency policy

### Summary

Blood manages packages/workspaces and locks fetched contents from official, path or Git sources. Manifests separate production from test dependencies and express grants without requiring a central registry.

### Blood example

```blood
Workspace { members: ["app", "pkg/*"] }
```

### Honey adaptation

Preserve vendored library control and explicit local imports. A read-only inventory can record origin/revision of vendored library bundles and verify what was intentionally changed, with project-specific libraries still in source control. Do not resolve a versions graph or fetch implicitly from build. This gives offline reproducibility and reviewable diffs without conflict between a resolver's record of inputs and edited vendored source.

Existing Honey, project-root and neighboring vendored paths:

```hon
import "@std/io"
helpers :: import "../helpers"
```

### Verdict and evidence

**Reject — [INFERRED], for package resolution.** [Blood packages guide][bpkg] documents source and lock behavior. Honey [design boundaries][htodo] explicitly leave resolution out of scope; [README new/init and imports][hread] already record origin and prevent silent updates. Maintain provenance and review rather than copying the resolver.

## 44. Compiler version pinning, offline operation, and upgrades

### Summary

Blood project manifests can pin a compiler; its dispatcher controls switching and optional downloads, while offline/frozen modes refuse specific operations. Lockfile upgrades and source rewrites are explicit steps separate from setting a launcher version.

### Blood example

```sh
blood toolchain list
blood pkg fetch --offline
```

### Honey adaptation

Improve preflight diagnostics for an explicit local compiler/distribution pin plus matching vendored libraries. Keep commands offline by default; installation should not rewrite a project pin or auto-fetch. Add a non-mutating compatibility report showing the executable version, library provenance and stage acceptance requirements. Treat the active launcher as a convenience, not the bootstrap identity. Retain the previous bundle for rollback and keep adoption of new features gated by the two-release policy.

Existing Honey, build recipe fragment with `distribution` assembled and validated by project-owned compiler tooling against a retained distribution:

```hon
try build.install(b, {
    name = "honey", default = true, version = "0.0.2",
    payload = &[{ source = build.artifact(distribution), destination = "." }],
    entrypoint = "bin/honey",
    validate = acceptance,
})
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood toolchain rules][bpkg] and [upgrade guide][upgrade] distinguish pins, installed tools and locks. Honey [pinned recipe][hbuild], [retained libraries/rollback][hread], and [bootstrap policy][bootstrap] already establish the separation. Target better diagnostics, not mandatory compiler fetching or automatic rewrites.

## 45. Native graphical UI and message-driven state

### Summary

Blood UI supports view construction, messages that update state, and commands for effects; desktop, iOS and web backends have distinct entry paths. Its UI test support separates host behavior from draw/update logic.

### Blood example

```blood
@derive(Copy, Eq) pub enum Msg { Flip }
@derive(Copy) pub struct Prefs { checked: bool = false }
fn on(mut s: Prefs, move msg: Msg, mut _cmds: ui.Cmds<Msg>) {
    match move msg { Msg.Flip => s.checked = !s.checked }
}
```

### Honey adaptation

Adopt the message/reducer design as an application pattern for the raylib goal, not a first-party cross-platform widget compiler. Keep draw and host calls at a native boundary, input translated to messages, and update functions checkable without a window. Store native resources in host-owned state with explicit cleanup; do not make rendering implicitly allocate or depend on a global service. Start with one example before extracting a generic framework.

Existing Honey:

```hon
Message :: enum { toggle }
Prefs :: struct { checked bool = false }

update proc(prefs @mut Prefs, message Message) void {
    match message {
        .toggle: prefs.checked = !prefs.checked
    }
}
```

### Verdict and evidence

**Adopt — [INFERRED], as program architecture.** [Blood UI app example][bui] grounds draw/message/state separation. Honey [raylib goal][htodo] and [Clang binding/native-link workflow][hread] give the host seam; [testing helpers][testing] can exercise pure state updates. Platform UI ports and widgets are separate investments.

## 46. Terminal UI and untrusted terminal text

### Summary

Blood distinguishes terminal cell rendering from trusted control sequences and offers a dedicated untrusted text path. Its sanitizer tests cover decoded controls, directionality and escape sequences instead of assuming UTF-8 is safe to print verbatim.

### Blood example

Inside a TUI view builder, the external input uses the untrusted rendering path:

```blood
v.text_untrusted(external_text)
```

### Honey adaptation

Start with a small writer for untrusted terminal text and reuse it for tool output before committing to a retained-mode terminal UI. Invalid UTF-8 and Unicode controls need explicit policy, separate from terminal width and grapheme measurement. No untrusted bytes should become terminal control sequences even if streamed in split chunks. Keep trusted formatting APIs distinct, test the encoded output bytes, and accept a writer rather than writing to a hidden global terminal.

Proposed Honey:

```hon
try terminal.write_untrusted(writer, display_name)
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood UI guide][bui] and [sanitizer tests][term] establish separate rendering and safety paths. Honey [`io.Writer` and `write_all`][io] and [`debug.print`][debug] provide a concrete output boundary; raw byte arguments in [`process.Args`][process] illustrate real ingress. Terminal text protection pays off independently of a TUI framework.

## 47. Profiling, allocation/copy visibility, benchmarks, and budgets

### Summary

Blood offers profiling and benchmark commands, allocation/copy counters, and function budgets with runtime or compile-time enforcement. Native builds also expose LTO and PGO; PGO requires profile generation, merging with a matching host `llvm-profdata`, and a later profile-use build. Counters, budgets, and optimization options are not evidence of a speedup.

### Blood example

```blood
pub fn bench_sum(mut b: std.perf.Bencher) -> u64 {
    let acc: u64 = 0u64
    while b.step() { acc = acc.wrapping_add(1u64) }
    acc
}
```

### Honey adaptation

Use allocator wrappers for auditable allocation counts and add narrow benchmark/reporting artifacts around real kernels. Distinguish application allocations from those behind C and count copies only where instrumentation actually observes them. Record input, engine, compiler and machine, and report counts separately from unstable timings. Keep budget assertions in a specific warmed test or harness, not a global language feature that changes inlining or hides work.

Proposed Honey, explicit wrapped allocator at the call site:

```hon
metrics := perf.counting_allocator(backing)
items := arraylist.init(u8, perf.allocator(&metrics))
defer arraylist.deinit(&items)
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood profiling/budget guide][bperf] grounds functionality and overhead cautions. Honey [`AllocatorVTable`][mem], [`ArrayList.reserve`][list], and [build artifact examples][hbuild] suit opt-in measurements. Do not infer universal copy counts or headline speed from source reads.

## 48. Editor/debugging tooling, typed holes, and source introspection

### Summary

Blood exposes definition/caller queries and derive expansion; it also has typed holes and optional native source symbol output. Parsing/highlighting, semantic queries and debug metadata serve different use cases.

### Blood example

A numbered hole from the resolver fixture, deliberately incomplete:

```blood
fn numbered() -> u8 { ?1: u8 }
```

### Honey adaptation

Prioritize a read-only semantic query endpoint with source ranges, inferred types, definitions and useful dependency/provenance links. Make it consumable by editors independent of parsing/highlighting. Surface errors for incomplete source where possible, but don't add typed-hole syntax before ordinary completion and error ranges work. Add debug metadata as another native build concern, distinct from optimization and language semantics.

Existing Honey, with a type a tooling query should explain:

```hon
area proc(width, height u32) u64 { return u64(width) * u64(height) }
```

### Verdict and evidence

**Adapt — [INFERRED].** [Blood workflow queries and `--symbols`][bwork] and [numbered/named-hole resolver tests][holes] establish features. Honey [Tree-sitter/Zed and debugger metadata limits][hread] and [provenance fixture][provenance] establish the starting point. Do not claim syntax highlighting is semantic navigation or that optimization mode already emits debug metadata.

## 49. Broad first-party data, networking, and database libraries

### Summary

Blood's first-party packages cover data formats, network protocols and database interfaces, alongside smaller parser and utility libraries. The catalog is not a shared maturity/security guarantee or a reason to roll a dedicated system stack.

### Blood example

From the first-party CSV package's incremental reader example:

```blood
let opts = csv.Options.rfc4180()
let cur = csv.Cursor.new(csv.bom_len(data), 1)
let rec = csv.OwnedRecord.new()
```

### Honey adaptation

Keep a compact standard library; use vendored format helpers where several real consumers share them, and integrate mature native libraries behind narrow bindings for larger subsystems. Source and version provenance, error mapping and threading/ownership policy belong in the adapter. Keep protocol stacks, databases and crypto out of compiler/bootstrap dependencies. Treat unaudited crypto/TLS claims only as a supply-chain risk; nothing here evaluates their strength.

Existing Honey, native dependency wiring for a project-local adapter:

```hon
src :: try build.source(b, {
    name = "app", root = build.tree("source"),
    native = { libraries = &["sqlite3"] },
})
```

### Verdict and evidence

**Reject — [INFERRED], for breadth as a goal.** [Blood first-party catalog][catalog], [CSV example][csv] and [security caveats][security] define the comparison. Honey [`std/fs` ownership and IO][fs], [Clang integration][hread] and [native interop scope][htodo] support a focused ecosystem. Build the first shared primitives deliberately, not a compatibility checklist.

## 50. Collection comprehensions and iterator protocols

### Summary

Blood comprehensions express filtered collection construction, including explicit cloning when the result must own borrowed data. `for` walks built-in sequences and `std.Iter`; map-key and set-item views avoid the clones performed by owning entry collections.

### Blood example

From the checked guide fixtures, where `Entry` has `name: str` and `ok: bool`:

```blood
fn with_comprehension(entries: [Entry]) -> Vec<str> {
    let names = [entry.name.clone() for entry in entries if entry.ok]
    names
}
```

### Honey adaptation

Keep explicit loops for allocating transformations so the allocator, element-copy policy, failure cleanup, and traversal are visible. Reuse borrowed cursors such as `mem.SplitIterator` and `zip.Iterator` for lazy traversal. Neither an iterator nor a comprehension should imply ownership or a second pass. Add syntax only if repeated real transformations remain harder to read after useful library operations exist.

Existing Honey, an allocating filter whose caller releases the returned list:

```hon
positive_copy proc(
    allocator mem.Allocator,
    source []i16,
) arraylist.ArrayList(i16) ! mem.AllocError {
    result := arraylist.init(i16, allocator)
    errdefer arraylist.deinit(&result)
    for source |value| {
        if value > 0 try arraylist.append(&result, value)
    }
    return result
}
```

### Verdict and evidence

**Keep existing — [INFERRED].** [Blood checked comprehension][bexamples] and [iteration guide][language] show the ownership and iteration distinctions. Honey [`ArrayList`][list], [`mem.split_scalar`/`next`][mem], and [`zip.Iterator`][hzip] cover explicit construction and lazy borrowed traversal. Comprehension syntax adds allocation/error policy without solving borrowed-storage lifetime; a library iterator needs only its actual lifetime contract.

## 51. Source migrations and lint autofixes

### Summary

Blood ships migration notes, API diffs, and explicit source-rewrite passes alongside lint fixes. Rewrite preview, apply, toolchain updates, and lockfile updates are separate actions with documented checks and platform limits.

### Blood example

Both commands preview changes rather than applying them:

```sh
blood rewrite --pass leading-dot
blood lint --fix --dry-run
```

### Honey adaptation

Adapt explicit, reviewable migration tooling when a real source change needs it. A plan should show edits to project-owned source and vendored libraries separately, preserve local changes, and validate the changed program before publication. Keep the tool outside ordinary builds and never silently rewrite source during loading. Do not introduce a generic rewrite framework before a concrete migration supplies its input and acceptance cases.

Proposed Honey, a project migration tool with an explicit preview result:

```hon
plan := try migration.preview(allocator, project, rules)
defer migration.deinit(&plan)
try migration.write_diff(output, &plan)
```

### Verdict and evidence

**Adapt tooling; defer a general rewrite framework — [INFERRED].** [Blood upgrade and rewrite guide][upgrade] specifies the preview/apply boundaries and current rewrite restrictions. Honey [lint documentation][hread] says lint does not rewrite, and [bootstrap policy][bootstrap] requires support before production self-adoption. A migration tool is useful only with precise edit scope, failure atomicity, and source/engine acceptance; it must not bypass the two-release rollout.

## Arena synthesis and verification

Two candidates independently produced complete reports against the same initial 49-feature inventory and source contract. Both the parent comparison and the independent reviewer selected Candidate 2 for its shorter cards, concrete library/tooling steps, and clearer dependencies. The runners were `openai-codex/gpt-6.1-sol:high` and `openai-codex/gpt-6.2-sol:high`; the reviewer was `openai-codex/gpt-6.2-sol:high`. All are OpenAI models, so the review is same-vendor, not vendor-diverse corroboration. No candidate dropped out.

The synthesis uses Candidate 1's smaller options-record, test-metadata, fault-injection, SIMD-load, and untrusted-text examples. It retains Candidate 2's custom-deriver registration, concrete conformance-model call, process-timeout example, and staged escape-diagnostic recommendation. Candidate 1's unmarked enum `Default` example was rejected: the pinned Blood deriver requires an explicitly marked default variant. Both candidates converged on explicit allocator/IO seams, source-only evidence limits, and no package-resolver parity.

Both rationales identified missing comprehension/iterator and migration-tooling coverage, now cards 50–51. Corrections also distinguish empty Honey suites from proposed unmatched-filter errors, logical SoA lengths from surviving views, contracts from proofs, and native authority from confinement.

Verification uses source review plus a deterministic document check for ordered cards, subsection shape, summary sentence limits, labeled examples, local link targets, and pinned Blood source paths. That check does not compile examples, establish language soundness, test scheduler behavior, or measure performance. No compiler, bootstrap, self-hosting, or runtime acceptance checks were run for this report. The temporary arena artifacts and document-check script are retained at `/tmp/arena-blood-honey/` for this session; the report itself does not depend on them.

## Source references

[blood]: https://github.com/anomalyco/blood/tree/a1fe5b017e7fcb841b6da89b2d0540547e3160ad
[language]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/language.md
[bref]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/skills/blood/references/language.md
[bexamples]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/examples_tests.blood
[tour]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/skills/blood/examples/tour.blood
[own]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/ownership.md
[effects]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/effects.md
[bytes]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/bytes.md
[security]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/.github/SECURITY.md
[layers]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/compiler/eval/vm_native_layer_tests.blood
[requires]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/compiler/check/requires_tests.blood
[bpkg]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/packages.md
[bffi]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/ffi.md
[btest]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/testing.md
[bwork]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/compiler-workflow.md
[bconc]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/concurrency.md
[conc-example]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/skills/blood/examples/concurrency.blood
[tasks]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/tasks_tests.blood
[channel]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/sync/channel_tests.blood
[simhost]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/pkg/verify/sim_host_tests.blood
[verify]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/pkg/verify/README.md
[model]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/pkg/verify/model_tests.blood
[json]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/compiler/std_tests/json_derive_tests.blood
[bcli]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/skills/blood/examples/cli/main.blood
[http]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/pkg/http/derive_api_tests.blood
[soa]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/soa_tests.blood
[bperf]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/perf.md
[simd]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/simd_tests.blood
[prove]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/compiler/prove/README.md
[hot]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/hot_tests.blood
[targets]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/targets.md
[upgrade]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/upgrading.md
[bui]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/docs/guide/ui.md
[term]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/pkg/terminal/sanitize_tests.blood
[catalog]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/pkg/README.md
[csv]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/pkg/csv/README.md
[linearjoin]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/tasks_linear_join_tests.blood
[hotimpl]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/hot.blood
[deriver]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/compiler/check/quote_derive_tests.blood
[chost]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/examples/c-host/README.md
[holes]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/compiler/resolve/numbered_hole_tests.blood
[bootstrap]: ../AGENTS.md#bootstrap-compatibility-required
[hread]: ../README.md
[htodo]: ../TODO.md#design-boundaries
[hbuild]: ../build.hon
[bgraph]: ../docs/build-graph-proposal.md
[mem]: ../std/mem/mem.hon
[list]: ../std/arraylist/arraylist.hon
[meta]: ../std/meta/meta.hon
[testing]: ../std/testing/testing.hon
[debug]: ../std/debug/debug.hon
[io]: ../std/io/io.hon
[fs]: ../std/fs/fs.hon
[process]: ../std/process/process.hon
[support]: ../tests/support/support.hon
[install]: ../tests/install/install.test.hon
[reflect]: ../tests/native/reflection.hon
[match]: ../tests/native/tagged_match.test.hon
[readonly]: ../tests/native/readonly_elements.test.hon
[temp]: ../tests/native/temporary_borrows.test.hon
[provenance]: ../tests/native/provenance.hon
[cases03]: ../tests/native/cases_03.test.hon
[cases04]: ../tests/native/cases_04.test.hon
[cases05]: ../tests/native/cases_05.test.hon
[cases07]: ../tests/native/cases_07.test.hon
[cases08]: ../tests/native/cases_08.test.hon
[numeric]: ../tests/native/numeric_parity.test.hon
[abi]: ../tests/abi/fixtures/calls.hon
[habi]: ../source/llvm/abi.hon
[translate]: ../source/translate_c/translate_c.hon
[hnative]: ../source/native/native.hon
[hzip]: ../std/zip/zip.hon
[simfaults]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/std/sim/env_tests.blood
[defaults]: https://github.com/anomalyco/blood/blob/a1fe5b017e7fcb841b6da89b2d0540547e3160ad/compiler/std_tests/meta_default_tests.blood
