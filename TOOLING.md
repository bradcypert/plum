# Tooling

From the directory you created in the [tutorial](TUTORIAL.md), run these
commands to check your project, run its tests, and format its source.

```sh
plum check .
plum test .
plum fmt --write .
```

`plum check` reports type errors without building an executable. It accepts
a project directory or a single source file. See [Running programs](RUNNING.md)
for how to compile and run your code.

The terminal preview expands tabs at eight-column stops and uses display
cells to place the caret. The location in the heading uses source columns.

### Function verification

Install Z3 and put its `z3` executable on `PATH`. Pass a source file or a
project directory and name the function to verify. Use its module-qualified
name when the function lives in a module.

```sh
plum verify main.plum --function increment
plum verify . --function numbers.increment
plum verify examples/contracts --function withdraw
```

The verifier assumes the selected function's `require` clauses, then checks
checked arithmetic and proves its `ensure` clauses. It verifies direct callees
from source before using their contracts. At each call, it checks the callee's
`require` clauses for the supplied arguments and uses the callee's `ensure`
clauses to reason about its result. A callee with a weak postcondition can leave
a caller's proof open even when the implementation always returns a suitable
value. The solver's counterexample describes the failing proof obligation
under the contracts available to the caller.

The proof applies to the modeled source behavior and to the contracts you
write. Ordinary builds still evaluate the runtime contracts. Keep tests for
expected behavior at system boundaries, including calls into native code.

The verifier supports checked `Int` arithmetic, `Bool`, `Unit`, string literals
and equality, and nonrecursive structs, `Option`, and `Result` containing
supported types. It handles field access, struct literals and spread updates,
immutable local bindings, conditionals, and acyclic direct calls to Plum
implementations. A `match` is checked in source order, with payload patterns,
alternatives, and guards. Every reachable scrutinee must select an arm.

After type checking, verification exits with `0` on success, `1` when it
finds a counterexample, and `2` when it cannot proceed or finish. Recursive
types or calls, backend-provided implementations, and unavailable Z3 all
produce exit `2`.

### JSON diagnostics

```sh
plum check main.plum --diagnostics=json
plum check . --diagnostics=json
```

`plum check --diagnostics=json` checks the current directory. JSON mode
writes one object to standard output with `schema: 1` and a `diagnostics`
array. The array contains the first error found or is empty on success.
Each diagnostic contains a string `code`, a human-readable `message`, a
nullable `location`, and nullable `data` specific to its code.

A location contains `pathHex`, the hex-encoded native path bytes, plus
`start` and `end` in zero-based Unicode scalar offsets into the source.
The end is exclusive or `null` when the compiler only knows the start.
Diagnostics with secondary source notes include a `related` array. Each
entry has a `message` and a `location` in the same format.
Return-type mismatches include `data.expected` and `data.actual`.
`ARGUMENT_TYPE_MISMATCH` includes `data.expected`, `data.actual`, and
`data.argument`, the one-based position in the called signature. That
position includes a method receiver when it supplies the first parameter.
`CALL_ARITY_MISMATCH` includes the expected and actual argument counts in
`data.expected` and `data.actual`. An implicit receiver contributes to the
count when the method is checked against a signature that includes it.
`TYPE_ARITY_MISMATCH` underlines the type path before its argument list.
It includes the written name in `data.name` and the required and supplied
type argument counts in `data.expected` and `data.actual`. It links to the
declaration when source is available.
`AMBIGUOUS_TYPE_NAME` underlines the bare type name in an annotation,
native record type argument, struct literal, update or named struct pattern.
It includes the spelling in `data.name` and the visible qualified names in
sorted order in `data.candidates`. Each
navigable declaration has a related location. The editor offers a separate
replacement for each candidate that resolves in this file and fits the
type arguments and use site. A file-local alias can supply the qualifier
when the canonical path is shadowed. For a literal or update, Plum checks
the supplied fields, their visibility and types, dotted paths, overlapping
writes and the spread base. A named pattern uses the matched value's type
first. When the name is still ambiguous, a qualification must fit that type
and the written field patterns. When Plum cannot verify a choice, it keeps
the declaration link and omits the edit.
`VARIANT_ARITY_MISMATCH` reports the tag in `data.tag`, the resolved enum
in `data.enumName`, and the payload counts in `data.expected` and
`data.actual`. It underlines the first extra payload. When a payload is
missing, it underlines the closing `)` of a call or the tag in a pattern.
If that call has no parentheses, Plum underlines the tag. The diagnostic
links to the variant declaration when source is available.
`VARIANT_PAYLOAD_TYPE_MISMATCH` reports the resolved enum and tag in
`data.enumName` and `data.tag`, the one-based payload index in `data.payload`,
and the checked types in `data.expected` and `data.actual`. It underlines
the argument in a call or the mismatching subpattern in a pattern, and
links to the variant declaration when source is available.
`UNKNOWN_VARIANT` underlines the tag in a reference, constructor call
or pattern when the qualifier, expected type or scrutinee identifies the
enum. It includes `data.tag` and the resolved `data.enumName`. Close matches
in that enum appear in `data.suggestions`. For a single match Plum checks
the edited project and confirms that the tag resolves to the same enum
before offering a quick fix. The edit preserves the qualifier and payload.
`AMBIGUOUS_VARIANT` underlines the bare tag in a reference, constructor
call or pattern. It includes the tag in `data.name`, sorted qualifications
in `data.candidates` and links to the variant declarations. Plum checks
each proposed qualification in memory against the project, including the
payload, surrounding types and match coverage. A quick fix requires the
edited tag to resolve to that enum and the project to pass type checking.
A separate error can therefore prevent a fix.
`UNRESOLVED_NAME` includes the identifier spelling in `data.name` and the
lookup kind in `data.kind`. The kind is `variable` for a value lookup and
`function` for a bare call. A type lookup uses `type` and underlines the
written type path, including its qualifier. Each nested type argument has
its own range. When Plum finds close names in scope, it includes up to
three in `data.suggestions`. Type suggestions respect visibility and the
number of type arguments. For a qualified name, suggestions include the
written qualifier. A single match offers a quick fix that replaces only
the final identifier, preserving aliases, spacing, and type arguments.
`UNKNOWN_FIELD` identifies an unknown name in a struct field read,
literal, update, or pattern. It includes the spelling in `data.field`
and the struct type known at the error in `data.receiverType`.
Suggestions use the same one-edit match for names of at least three characters.
Candidates must be accessible from the current module and unused in
the same literal, update, or pattern. A single match can be applied
as a quick fix when the edit can preserve any shorthand variable or
binding, for example by expanding `{ nmae }` to `{ name: nmae }`.
For dotted updates, the range covers the unknown path segment. A replacement
must resolve the full path and avoid a duplicate path or a parent–child
overlap. Disjoint sibling paths may share a prefix.
`PRIVATE_TYPE` underlines the inaccessible type path and links to the
declaration when the source is navigable. It reports the written name
(including aliases) in `data.name`, the canonical module in
`data.declaringModule`, and `data.kind` as `struct`, `enum`, `handle`,
or `native_record`.
`PRIVATE_FIELD` underlines the inaccessible field and links to its
declaration when the source is navigable. It includes `data.field`,
`data.receiverType`, and `data.declaringModule`, plus the full `data.path`
for dotted updates. Positional patterns point at the constructor name.
`FIELD_TYPE_MISMATCH` covers a field initializer's value and includes the
field path and both types in `data.path`, `data.expected`, and
`data.actual`. When the declaration is navigable, the diagnostic also
links to its type annotation.
`INVALID_FIELD_UPDATE_PATH` underlines the intermediate field that
prevents a dotted update from continuing. It includes the full field
path, the failing segment, and its declared type in `data.path`,
`data.segment`, and `data.declaredType`, with a link to the type
annotation when available.
`MISSING_STRUCT_FIELDS` underlines the closing brace of a struct literal
without a spread. It lists the omitted field names in declaration order
in `data.missingFields` and links to each available declaration.
`CONFLICTING_FIELD_UPDATE` identifies repeated or overlapping field paths
in a struct literal or update. The range covers the later path, and
`related` points to the earlier one. The paths are reported as strings in
`data.path` and `data.previousPath`.
`DUPLICATE_FIELD_DECLARATION` underlines the repeated field name in a
struct declaration and links to its first occurrence when the source is
navigable. It reports the names as `data.field` and `data.structName`.
`DUPLICATE_VARIANT_DECLARATION` underlines the repeated tag in an enum
declaration and links to the first occurrence in that enum when the source
is navigable. It reports the names as `data.tag` and `data.enumName`.
Non-exhaustive enum matches include entirely absent tags in
`data.missingVariants` in declaration order. Uncovered Bool or enum
payload cases appear in `data.missingPatterns`, such as `Some(false)`.
A match on Bool reports uncovered values in `data.missingPatterns` and
leaves `data.missingVariants` empty. Coverage comes from unguarded arms.
**Add missing match arms** inserts unguarded fallbacks
when the edited project passes the compiler check.
When the compiler can offer a quick fix, the diagnostic also has a `fix`
object with a `title` and a list of `edits`. Each edit has `start`, `end`,
and replacement `text` for the diagnostic's source file. An insertion has
equal `start` and `end` offsets. When there are multiple choices, `fixes`
contains an array of these objects in place of `fix`. Apply just one choice.
The language server puts the versioned edits in `data.fix` or `data.fixes`
for clients that support versioned document changes.

Exit status `0` means the check passed and `1` means it reported an
error. If the check cannot produce a report or the invocation is
invalid, it exits `2` with an explanation on standard error and leaves
standard output empty.

## Testing

A test is a top-level function named `test_*` that takes no arguments and
returns `Unit`. You can put tests alongside the code they exercise in any
module of your project. `plum test` runs only the current package's tests.
It compiles dependencies so your tests can call their functions. To run
a dependency's own tests, use `plum test .` in its project directory.

Try this in `main.plum` of a new project.

```plum
let double (n: Int): Int = n * 2

let main (): Unit = println("hello, plum")

let test_double (): Unit = assert_eq(double(21), 42)
let test_double_zero (): Unit = assert_eq(double(0), 0)
```

```sh
plum test .
```

```text
running 2 tests
test test_double ... ok
test test_double_zero ... ok
test result: ok. 2 passed; 0 failed
```

Use `assert` for a boolean condition, `assert_eq` for equality, and
`assert_ne` for inequality. The comparison assertions print both values
on failure. The runner compiles the project once and runs each test in its
own process, so a panic in one test leaves the rest of the run intact.
A failing run exits with a nonzero status.

## Formatting

```sh
plum fmt main.plum        # print formatted source
plum fmt --write .       # format the project in place
plum fmt --check .       # list files that need formatting and exit nonzero
```

Pass either a file or a directory. Formatting uses four-space indentation
and targets 100 columns. It preserves comment text and literals. Enable
format on save in your editor to use the same formatter.

To keep the layout of the next definition, statement, or expression, put
`// fmt: skip` on its own line immediately above the construct, including
any attached doc comments. Use `// fmt: off` and `// fmt: on` on their own
lines to preserve a region.

```plum fragment
// fmt: skip
let aligned (): Array[Int] = [1,   2,
                             3,   4]

// fmt: off
let compact (): Int = { let n = 1;    n }
// fmt: on
```

## Editor support

For Neovim, follow the [setup instructions](editors/nvim/README.md) for the
bundled language server configuration and Tree-sitter highlighting. In
another LSP-capable editor, associate `.plum` files with the command
`plum lsp` over standard input and output. The [Tree-sitter grammar](tools/tree-sitter-plum/README.md)
is available separately for syntax highlighting.

The language server provides diagnostics for unsaved changes, hover types
and signatures, go-to-definition, find references, completion, formatting
and expand selection. Type-aware navigation requires a project that
type-checks successfully. If the editor reports a type error, fix it and
try the navigation again. Diagnostics report the first error found at a time.

Editors that support related diagnostic information can show the declared
return type alongside a return-type mismatch and the first occurrence of
a duplicate manifest key alongside the duplicate.
For an argument type mismatch, the editor underlines the argument and can
link to the corresponding parameter when its declaration is available.
An argument-count error points to the first extra argument. If an argument
is missing, it points to the argument list's closing parenthesis when
present. Calls written without an argument list, such as `value |> f`,
use the enclosing statement's source position. When the parameter
declaration is available, the diagnostic links to the first missing parameter.

For an unresolved name, Plum suggests names in scope that differ by one
insertion, deletion, substitution, or adjacent swap. Names shorter than
three characters are ignored. Call suggestions account for the number of
arguments supplied. When there is a single match, choose
**Replace with `name`** to replace the identifier.

For a non-exhaustive match, choose **Add missing match arms** from your
editor's quick fixes. Plum inserts an arm with a typed `todo` body for
each missing variant or payload case. The pattern may use a wildcard
fallback when a bounded search leaves further payloads to cover. A stub
terminates the program with its message if reached.

If a match arm has a missing `=>` and the parser can identify the arm body,
choose **Insert `=>`** to add the arrow after the pattern or guard.

## Debug and release builds

```sh
plum build . -o app            # default debug build
plum build . -o app --release  # optimized build
plum test . --release          # run tests with the same optimization
```

Debug builds include source line information for breakpoints, stepping,
and profiling. The debug information for Plum code covers source
locations. Local variable inspection is unavailable.

### Stack traces

```sh
plum run . --trace
```

Add `--trace` to `run` or `build` to print Plum function names to stderr
when the program panics, innermost first. A tail-recursive chain appears
as a single frame. You can combine `--trace` with `--release`.

## Generated reference documentation

Add `///` comments above public declarations to describe your package's
API. For example, save this as `greeting.plum`.

```plum fragment
/// Returns a greeting for the given name.
pub let greet (name: String): String = "Hello, ${name}!"
```

```sh
plum doc . -o docs                  # Markdown
plum doc . -o docs --html           # HTML with search
```

Open `docs/index.html` in your browser for the HTML reference. The
Markdown entry point is `docs/index.md`. Add `--with-deps` to include
dependency APIs, or `--home 'Project=https://example.com/'` to add a link
to your project's site in HTML output. `--home` also accepts a relative
URL. Use a dedicated output directory at a physical path.

Use `plum doc --stdlib -o docs --html` to generate a local copy of the
[standard library reference](docs/stdlib/).

## Build-cache diagnostics

If you are investigating compilation time, set `PLUM_CACHE_TRACE=1` to
see cache decisions or `PLUM_PROFILE=1` to see compiler phase timings.
See [Build cache](RUNNING.md#build-cache) for how to inspect, bypass, or
clear cached artifacts. Compiler contributors can find cache validation
and measurement commands in [Maintenance](MAINTENANCE.md).
