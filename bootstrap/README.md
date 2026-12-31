# `bootstrap/`

Support material for self-hosting Plum (a Plum compiler written in
Plum) — see the [design archive](../docs/design-history.md)
for the historical sections cited below.

## `corpus/`

A comparison test suite, built and validated **before** writing a
single line of the self-hosted implementation — the whole point is to
turn "we forgot to handle some syntax" from a discovery made *while*
building Stage 1 (expensive: means going back and reworking whatever
was already written) into a *known, enumerated, already-passing* test
against the original Rust parser before its retirement.

Each topic subdirectory (`let_defs/`, `structs/`, `contracts/`, ...)
holds small, focused `<name>.plum` fixtures, one isolated grammar
construct each (not big narrative demos — that's what `examples/` is
for), paired with TWO golden files:

- `<name>.expected` — the fixture's canonical AST dump: a compact,
  span-free s-expression (`(let double ((n:Int)) ->Int (* n 2))`),
  generated via `plum dump-ast <file>`.
- `<name>.tokens` — the fixture's canonical TOKEN dump: a flat, space-
  separated, span-free token list (`Let Ident("double") LParen ...`),
  generated via `plum dump-tokens <file>`. Exists so the self-hosted
  Stage 1 LEXER gets its own real pass/fail signal, independent of
  whatever state the self-hosted parser is in — without it, a lexer
  bug could only ever be discovered indirectly, once the parser was
  also far enough along to expose it.

**Adding a fixture**: write `<topic>/<name>.plum`, then generate both
goldens:

```
plum dump-ast <file>    > <topic>/<name>.expected
plum dump-tokens <file> > <topic>/<name>.tokens
```

`bootstrap/bootstrap-check` discovers every fixture automatically (no
separate registration) and asserts the self-hosted lexer and parser
still match both goldens. A Rust test used to do this; it went with the
rest of the Rust code on 2026-08-25, and the coverage did not — the
same 102 fixtures are checked, by the compiler that now has to pass
them.

**Why this format, not `Debug`-derived output**: the AST's own
`#[derive(Debug)]` includes exact byte-offset `Span`s, which would make
every golden brittle to irrelevant whitespace/comment changes in a
fixture. The s-expression renderer (`plum_syntax::render`) drops spans
entirely — two parses that are semantically identical always render
identically.

**Why this lives at the repo root**: this corpus was written as a
contract between implementations rather than as one crate's test
fixtures. It was checked against the Rust parser first and the
self-hosted one second, against these exact same `.expected` files —
same acceptance bar, two
independent implementations.

## `exec_corpus/`

The execution counterpart to `corpus/` — validates Stage 3 (the
self-hosted INTERPRETER: does a real program produce the right
*output*?), which token/AST dumps can't do at all. Also reused
(unmodified) for most of Stage 4's own validation. See its own
`exec_corpus/README.md` for the full format and scope.

## `typecheck_corpus/`

The REJECTION counterpart to `exec_corpus/` — validates Stage 4 (the
self-hosted TYPE CHECKER) actually rejects ill-typed programs, not just
that it accepts well-typed ones. See its own `typecheck_corpus/
README.md`.

## `seed/`

The self-hosted compiler as LLVM IR, checked in so a fresh clone can
build a compiler with `clang` alone — no Rust toolchain:

```
./bootstrap/from-seed                          # clang only
./sh.seed build bootstrap/self_host -o sh.real
```

See `seed/README.md` for why it is IR rather than a binary, and for the
refresh rule (`check-seed` fails when the seed has fallen behind;
`gen-seed` refreshes it, deliberately, because the IR is a large
generated file).

**There is no Rust compiler.** It was retired on 2026-08-25 and the
crates are gone. This paragraph used to describe it as still present
and still serving "two jobs it is uniquely good at" — being the oracle
`example-sweep` compared against, and a from-source path for anyone
unwilling to trust a checked-in artifact. Neither is true: the sweep
compares against a checked-in recording, and the from-source path is
`bootstrap/from-seed` with clang alone. The bugs it did catch while it
existed (the `Bool`-width FFI bug, the dropped match guards, both
nested-pattern miscompilations) are real history and are in the design archive.

## Scripts

| script | what it proves |
|---|---|
| `bootstrap-check` | the compiler compiled by itself is the same compiler |
| `self-sufficiency` | it can build itself with no Rust compiler, from any directory |
| `check-seed` | the checked-in seed still bootstraps to today's compiler |
| `example-sweep` | every `examples/` project matches its checked-in recording |
| `corpus-check` | every corpus fixture compiles, runs, prints the right thing, aborts when it should, and leaks nothing |
| `test-smoke` | `plum test` really runs tests |
| `net-smoke` | TCP and HTTP work in a compiled binary |
| `lsp-smoke` | the language server answers a real session |
| `check-shims` | the embedded C shims match `native_stdlib/` |
| `record-examples` | regenerates the `examples/*/expected.txt` the sweep checks against |

This is a selection; MAINTENANCE.md's table is the full one, and is
where the pre-commit loop and the per-harness timings live.

No counts in this table on purpose: a number here is a number to keep
current by remembering to, and this project has been wrong about
exactly that kind of number more than once. The scripts print their
own. That paragraph used to sit in the MIDDLE of this table, between
`corpus-check` and `test-smoke`, which ended the table early and left
the last five rows rendering as loose text — the table was making the
argument and losing it at the same time.

These divide differently than the names suggest, and the difference is
what each can SEE:

- `example-sweep` and `corpus-check` compare against CHECKED-IN
  recordings. A recording does not move when the compilers do, so it
  catches drift -- including both compilers drifting together, which no
  comparison between them can see.
- `property-check` compares against INVARIANTS, which is the only thing
  here that can catch both halves being wrong together. It found two
  such bugs on the day it was written — `parse_int` rejecting `Int`'s
  own minimum, and `parse_float` landing one ulp out.

Everything runs with no Rust toolchain at all, because there is no Rust
left.

`example-sweep` used to run the real compiler too and require it to
match the same recording. That went with the Rust BACKEND on
2026-08-21 — there is no second code generator left to compare
against. What a recording still catches is DRIFT: it does not move when
the compiler does.


An interpreter was kept as a test oracle for exactly this reason — a
second implementation of the SEMANTICS is worth more than a second
implementation of the compiler. It was retired on 2026-08-25 anyway:
an oracle can only find DISAGREEMENTS, and the bugs that were left were
ones it shared. See the design archive.

## `self_host/`

The self-hosted implementation itself — ONE project (Go-style
directory modules, the design archive's "Module system" section), not one
project per stage: `lexer/`, `parser/`, `typecheck/`, `codegen/`,
`lsp/` and `shims/` are library modules, `main.plum` at the root is the
one real entry point.

```
./sh tokens <file>.plum            # lexer only
./sh ast    <file>.plum            # lexer + parser
./sh check  <file-or-project>      # lexer + parser + type checker
./sh emit-llvm <project>           # + codegen: LLVM IR text
./sh build  <project> -o <out>     # + clang: a native binary
./sh run    <project>              # build to a temp binary and execute
./sh test   <project>              # compile once, run each test in its own process
./sh lsp                           # language server over stdio
```

`run` and `test` COMPILE — there is no interpreter here. There was one,
Stage 3 of the bootstrap below, and it was removed on 2026-08-20 once
both commands compiled instead. Keeping a second implementation of the
semantics inside one compiler meant every feature had to be written
twice, and the second half kept not happening: `run` fell seven features
behind `build`, and `test` was broken for every test that called
`assert_eq` — for months, unnoticed, because nothing exercised it. See
the design archive's "The test runner was running on the wrong engine".

Plum has no interpreter now. The Rust one was retired on 2026-08-25;
`plum run` compiles and executes.

- **`lexer/`** — DONE, 98/98 corpus fixtures. Two real, concrete bugs
  found by actually running it against the corpus (a golden-generator
  bug, and a stack-cost limit in the since-removed interpreter) — see
  the design archive's
  "Stage 1: self-hosted lexer" section.
- **`parser/`** — DONE, 98/98 corpus fixtures, both `tokens` and `ast`
  modes. Found and FIXED a genuine, previously-undiscovered bug in
  `plum-types::infer` itself along the way (non-generic function-to-
  function forward references couldn't do field access on the callee's
  struct-typed return value — a real gap in the type checker, not just
  this bootstrap effort, now closed for every Plum program). See
  the design archive's "Stage 2: self-hosted parser" section for the full story,
  including one narrower, related gap found but NOT fixed (worked
  around in Plum source instead, documented at its exact call site).
- **`interp/`** — REMOVED 2026-08-20. It reached 15/15 execution-corpus
  fixtures and was a genuine stage of the bootstrap (see the design archive's
  "Stage 3: self-hosted interpreter"), but once `run` and `test` both
  compiled it was reachable from nothing, exercised by no harness, and
  still described here as live — which is exactly the state in which the
  `sh test` bug survived for months. The history is in the design archive and in
  git; the code is not worth carrying unexecuted.
- **`typecheck/`** — DONE, 11/12 `exec_corpus` fixtures accepted (1
  real, documented exclusion — Plum has no tuple type-ANNOTATION
  syntax) + 5/5 `typecheck_corpus` fixtures correctly rejected, PLUS
  closures (fresh-var-typed `EClosure`, `ITFunction` unification at
  call sites, including the record-of-closures pattern) AND arrays
  (`Array[T]` represented as `ITStruct("Array", [T])` — the exact same
  representation the real compiler uses, reusing existing `ITStruct`
  machinery with zero new `ITy` cases) added afterward. Real Hindley-
  Milner: `types.plum` (`ITy`/`Subst`/`unify`, faithfully ported
  including a real self-loop-avoidance bug fix the real compiler found
  the hard way once already), `context.plum` (struct/enum templates),
  `infer.plum` (fresh vars, `TyEnv`, `infer_expr`/pattern-typing). Two
  deliberate simplifications made "full HM in one session" tractable:
  top-level signatures originally required full annotations (sidestepping
  the real compiler's hardest, most bug-prone piece — the Phase 1/Phase 2
  signature-bootstrapping split — entirely) and no `Scheme`/
  `generalize` machinery (Plum's generics are always explicitly
  declared, never discovered by generalization, a real difference from
  textbook ML, not a cut corner). See the design archive's "Stage 4: self-hosted
  type checker," "Closures-as-values," and "Arrays" sections for the
  full story, including a real bug found by the very first test
  (`Option.unwrap_or`'s eager-evaluation trap). See the
  [language tour](../LANGUAGE.md#functions-inference-recursion) for the
  current rules for omitted return types.

## What's next

**Self-hosting is done.** The compiler compiles itself to a
byte-identical fixed point, builds itself with no Rust compiler involved
from any directory (`self-sufficiency`), and a fresh clone bootstraps
from `seed/` with clang alone. Every project in `examples/` matches its
recorded output.

The paragraph that stood here described four stages and said "still not
self-hosting" — accurate when written, wrong for a long time after, and
nobody noticed because nothing checks prose. That is the argument for
`example-sweep`: **run it, and believe it over anything written here**,
including this sentence.

A paragraph under it listed completion, live-as-you-type diagnostics and
field/variant resolution as things "the Rust implementation still has"
and this one did not, and pointed at an "Editor support" table in the
root README. The Rust implementation has not existed since 2026-08-25,
the self-hosted language server does all three — `lsp-smoke` asserts
hover, go-to-definition, live diagnostics on unsaved text and completion
from all three sources, and `check-builtins` asserts every builtin is
among them — and the table it named is not in the README either. Three
false claims in one sentence, each independently true when written.
