# Maintaining Plum

How to change this compiler without breaking it, and what has broken it
before.

[DESIGN.md](DESIGN.md) is the history — why things are the way they
are. This is the operating manual.

## Before you commit

```sh
./sh build bootstrap/self_host -o sh.real   # your change, compiled in
for h in check-version help-check check-shims check-declares check-builtins cross-check \
         lsp-smoke test-smoke net-smoke cli-smoke build-cache-check \
         self-test stdin-smoke tty-smoke check-docs check-doc-names check-build-modes \
         highlight-check pkg-check time-harnesses \
         property-check doc-check alloc-check lossless-check fmt-check \
         corpus-check example-sweep \
         bootstrap-check self-sufficiency check-seed; do
    ./bootstrap/$h || echo "FAILED: $h"
done
```

**About thirteen minutes**, and four harnesses are 78% of it:
`corpus-check`, `self-sufficiency`, `check-seed` and `bootstrap-check`
spend 10 of the 13 between them. Everything else in the loop together is
under three.

This document said "about two minutes" until 2026-09-16, which was six
times wrong and wrong in the direction that matters: a developer who
budgets two minutes and spends thirteen stops running the loop. The
individual numbers had drifted as far — `bootstrap-check` was written
down as 14s and takes 93 — so `bootstrap/time-harnesses` now measures
them, and the loop entry above is that script checking, in under a
second, that the table below still names every harness in the loop and
no script that has been deleted.

If you only run two, run `corpus-check` and `bootstrap-check` — but know
that this is now five minutes rather than the cheap sanity check the
advice used to describe.

## The harnesses

| script | what it proves | time |
|---|---|---|
| `check-version` | the version string, the tag and the built binary agree | <1s |
| `help-check` | `plum help`/`--help`/`-h` print usage, extra args ignored | <1s |
| `check-docs` | `docs/stdlib/`, pages and index, matches what `plum doc --stdlib` produces — a generated file in the repo is only trustworthy if something asserts it was regenerated | 1s |
| `highlight-check` | `plum highlight` gives the source back byte for byte with the tags stripped, over 296 files — highlighting cannot corrupt code a reader is about to copy. Note what it does NOT assert: `plum highlight` was quadratic for weeks and every file passed, because passing only requires finishing | 9s |
| `pkg-check` | path dependencies resolve (including transitively, and through a cycle) and every command sees them; git dependencies fetch, verify against their `sha256` on every build, and two commits of one package coexist — against a git repo made in a temp directory, so it stays offline; and `plum.pkg` stays DATA: a call, a name, an interpolation or an `if` in a manifest is rejected | 17s |
| `check-builtins` | every compiler builtin is offered by completion and listed in the reference -- a builtin is a chain of `if`s that nothing can enumerate, so this compares the chain against the table beside it | <1s |
| `check-doc-names` | every standard-library name the documentation mentions in prose exists, with the `use` list DERIVED from `parser.std_module_names()` rather than typed out | <1s |
| `check-build-modes` | a debug build and a release build differ in the ways they are supposed to | 17s |
| `cli-smoke` | the user-facing commands nothing else runs: `plum new` scaffolds a project that runs AND whose embedded test passes, `plum doc` on an ordinary project directory, `dump-tokens`, `dump-ast` — and which `native/*.c` sources a target selects, proved with an `#error` in the directory that must not be reached | 5s |
| `build-cache-check` | isolated IR/object reuse, content/membership/embed/dependency invalidation, header/library search changes, assembler file inputs, compiler/configuration changes, mode separation, failed edits, integrity repair, inherited streams, concurrent writers/cleaning, cache I/O fallback, bounded retention, live/abandoned staging and linked debug locations after object hits/edits; `--require-objects` makes adapter bypass a failure in pinned Linux CI | ~3m |
| `time-harnesses` | this table names every harness in the loop, and every row names a script that exists. `--measure` re-measures the `time` column instead, which takes as long as the loop does | <1s |
| `check-site-links` | a built site links only to pages it contains. Not in the loop above — it needs `build-site` to have run first, and CI runs the pair | <1s |
| `check-shims` | the embedded C shims match `native_stdlib/`, and include no non-portable header outside a platform guard | 1s |
| `check-declares` | every symbol the runtime declares is actually called -- an unused one silently blocks a user `extern "C"` block | <1s |
| `lsp-smoke` | the language server answers a real session: live diagnostics on unsaved text, hover, go-to-definition, and completion from all three sources | 7s |
| `test-smoke` | `plum test` really runs tests. It said "and both engines agree" until 2026-09-13; there has been one engine since the Rust interpreter was retired on 2026-08-25 | 1s |
| `tty-smoke` | `is_tty` says YES and `Terminal.size` reports the real size, under a pseudo-terminal — the only thing here that exercises `isatty` returning true or `TIOCGWINSZ` at all | 2s |
| `stdin-smoke` | timed stdin reads bound the whole call and keep a partial line across a timeout — the cases a corpus fixture cannot reach, because `Process.run` feeds a child from a FILE and a file never times out | 4s |
| `self-test` | the compiler's OWN internals, via `plum test` on `bootstrap/self_host` -- the only harness that can reach platform-conditional code, since a Windows branch is unreachable on Linux rather than merely untested | 7s |
| `property-check` | invariants hold over generated inputs -- the only harness that can catch the compiler being confidently wrong | 3s |
| `doc-check` | every snippet in the published docs compiles, runs, and prints what the page says it prints — and every ```plum manifest block parses and passes the manifest validator, which is what a `fragment` tag left checked by nothing | 24s |
| `alloc-check` | allocation counts have not RISEN -- the only harness that measures the memory model rather than correctness | 17s |
| `debug-info-check` | a debug build carries Plum line information at the right LINES, and a release build carries none | 2s |
| `mem-check` | peak RSS of `emit-llvm` and `check` is under a PER-PLATFORM ceiling — the `SH_MEM` cgroup guard is inert on CI, so this is the only memory assertion that runs there | 40s |
| `net-smoke` | TCP and HTTP work in a compiled binary | 6s |
| `cross-check` | every C shim compiles, and the compiler links, for macOS arm64/x86_64 and Windows | 4s |
| `platform-smoke` | a compiler *binary* builds and runs every execution fixture on the machine it is sitting on, plus timed stdin reads over a real PIPE — the one path a corpus fixture cannot reach, since `Process.run` feeds a child from a file | 119s |
| `example-sweep` | every `examples/` project matches its recorded output | 13s |
| `fmt-check` | repository sources are formatted (position-sensitive inputs excluded), tokens are preserved, formatting is idempotent, and `fmt_corpus` reformats as recorded | 27s |
| `lossless-check` | every `.plum` file survives a round trip through the token stream, and nothing but trivia sits between tokens -- the floor a formatter stands on | 7s |
| `bootstrap-check` | the compiler compiled by itself is the same compiler | 93s |
| `check-seed` | the checked-in seed still bootstraps to today's compiler | 136s |
| `self-sufficiency` | it builds itself with no Rust, from any directory | 168s |
| `corpus-check` | every corpus fixture compiles, runs, prints the right thing, aborts when it should, and leaks nothing — and every `typecheck_corpus` fixture is rejected WITH the recorded message and position, which 53 of 55 did not assert until 2026-09-14 | 199s |

`cross-check` needs `zig` and skips cleanly without it. Run it after
touching anything in `native_stdlib/`: it compiles every shim for macOS
and Windows from this Linux box in a few seconds, using Zig's
vendored libc headers, so no Xcode SDK or Windows toolchain is needed.
It proves compilation and linking only -- **nothing it produces is ever
run**. It exists because two consecutive Windows CI failures were the
same shape, a POSIX header or call left outside a platform guard,
invisible on Linux where the guard is inert. Both would have been
caught here in a second rather than a round trip. It has since caught a
third.

`platform-smoke` is the odd one out and is not part of the loop above.
It is the only harness that runs on macOS and Windows, so it is written
in POSIX `sh` and uses no GNU `timeout`, no ASan and no `./sh` wrapper —
see its header and [PORTING.md](PORTING.md). On Linux it is redundant
with `corpus-check`, which checks strictly more; run it when you have
changed the shims, the shell-outs, or anything about how `plum build`
reaches `clang`.

Every harness here runs with `clang` alone. There is no Rust in this
repository — see "Things that are deliberately true".

`self-test` is the one to reach for after touching anything that
branches on `Os.platform()`. Every other harness drives the compiler
from outside -- give it a program, compare what it prints -- which
cannot reach a function whose behaviour depends on being somewhere you
are not. Two releases in a row shipped a language-server bug of that
shape, both correct on Linux and wrong under the Windows convention,
each reported by CI fifteen minutes later as a single line. The fix is
to make the convention an ARGUMENT rather than something read from the
host, and then test both readings here; `lsp.uri_to_path_in` is the
worked example.

`property-check` is the one to reach for after touching the prelude or
the runtime. Everything else here compares against a CHECKED-IN answer,
which is whatever the compiler produced last time -- so a bug that was
present when the answer was recorded is invisible to all of them. The
properties compare against invariants instead. They cover round trips
(int, float, JSON, split/join, slice), the laws arrays and strings obey
(reverse twice, take ++ drop, contains agreeing with index_of), float
ordering, sorting, and arithmetic near the overflow guards.

Add properties when you add stdlib functions. Two of the first six
found real bugs, and both were bugs the retired Rust interpreter had
too -- which is why they had survived.

Four generators, run deliberately rather than routinely: `gen-seed`,
`gen-shims`, `record-examples`, `record-typecheck-errors`. And one packager,
`package-release`, which the release workflow calls once per platform;
it can be run by hand to reproduce exactly what a release job produced.

## The seed

`bootstrap/seed/plum.ll` is the compiler as LLVM IR. It is **the only
way to get a compiler from a clean clone** — nothing else in the
repository can build `bootstrap/self_host`.

**Refresh it when `check-seed` fails, and not before.** The seed does
not need to be current; it needs to compile today's source into a
compiler with the required behavior after CI's single source rebuild.

```sh
./bootstrap/check-seed     # fails when the seed has fallen behind
./bootstrap/gen-seed       # then, and only then
./bootstrap/check-seed     # confirm
```

Each refresh puts ~6MB of generated text into history, so it belongs in
its own commit with a reason. A good reason: `check-seed` failed, or
you are cutting a release.

`check-seed` proves five things: the seed carries every shim in `native_stdlib/`, at its
current content; clang can build the seed; the seed compiler can build
today's source; and what it produces emits IR identical to the current
compiler. It also exercises native filename bytes using that source-built
compiler. A seed that built
but produced a *different* compiler would silently bootstrap something
other than this source tree.

**What makes the seed go stale** has three causes, and only the first is
obvious.

1. The compiler's own source uses a language or prelude feature the
   seed's compiler does not have. Adding `print` to the prelude and
   calling it from `main.plum` did exactly that.
2. **A shim was added, renamed, or EDITED.** The seed embeds the shim
   sources it writes out when *it* builds something, so a seed that
   predates a shim change bootstraps a compiler carrying the old one.
   Presence is checked by name; content is checked against
   `bootstrap/seed/shims.sha256`, a fingerprint `gen-seed` records of
   `native_stdlib/*.c` at the moment the seed was built. Nothing else
   can see this: the seed's *output* is identical whether its embedded
   copy is current or three edits stale.
3. **An embedded stdlib change affects the compiler's own behavior.**
   The seed's embedded library compiles the compiler, while the source
   library is embedded for programs that compiler will build. Thus a
   newly built compiler can still run old `Path` code while compiling
   correct path code into user programs. Comparing its emitted IR does
   not detect that difference. The native-filename smoke test catches
   this case; validate other affected behavior with the compiler from
   `from-seed` followed by exactly one source rebuild, rather than a
   locally rebuilt compiler that has already propagated the change.

Cause 2 was found on 2026-08-23 and is why `check-seed` grew its first
step. It is invisible on Linux — every harness passes, because the
harnesses pass the shims to clang themselves — and shows up only on a
platform where a shim supplies a libc name that is genuinely absent
(`compat_shim.c` on macOS and Windows), as an unresolved-symbol error
with nothing connecting it to the seed.

## Merge conflicts in generated files

Four checked-in files are build OUTPUTS, and every one of them conflicts
whenever two branches touch the compiler:

| file | produced by |
|---|---|
| `sh.real` | `./sh build bootstrap/self_host -o sh.real` |
| `bootstrap/seed/plum.ll` | `./bootstrap/gen-seed` |
| `bootstrap/seed/shims.sha256` | `./bootstrap/gen-seed` |
| `bootstrap/self_host/shims/shims.plum` | `python3 bootstrap/gen-shims` |

**Never resolve one by choosing a side, and never hand-edit one.**
Picking "ours" or "theirs" gives you an artifact built from source that
no longer exists — a compiler binary missing half the merge, or a seed
that disagrees with `native_stdlib/`. Neither fails at merge time. Both
fail later, somewhere confusing.

`sh.real` makes this obvious because git cannot even pretend: it is a
binary, so you get `warning: Cannot merge binary files` and whichever
side git happened to leave in the tree. The other three are text and
will happily produce a "clean" result that is garbage — `plum.ll` is a
quarter of a million lines of generated IR, and a three-way merge of it
means nothing at all.

So: **resolve the real source first, then rebuild the outputs from it**,
in dependency order, because each one feeds the next.

```sh
# 1. Resolve every hand-written conflict (source, docs) and check it.
git status --short | grep '^UU'
./sh check bootstrap/self_host

# 2. Shims first -- the compiler EMBEDS them, so they must be right
#    before it is built. Needed whenever native_stdlib/ changed on
#    either side.
python3 bootstrap/gen-shims

# 3. The compiler, from the merged source, using whatever working
#    compiler you have (the conflicted `sh.real` in your tree is fine
#    -- it only has to compile the merge, not contain it).
./sh build bootstrap/self_host -o sh.real.new && mv sh.real.new sh.real

# 4. The seed, from the compiler you just built.
./bootstrap/gen-seed

git add sh.real bootstrap/seed bootstrap/self_host/shims/shims.plum
```

Then **verify before committing**, because a merge is the one moment
when two sets of compiler changes run together for the first time and
nothing has ever tested that combination:

```sh
./bootstrap/bootstrap-check     # the fixed point is the real test
./bootstrap/corpus-check
./bootstrap/check-seed
./bootstrap/check-shims
```

A merge that compiles is not a merge that works. The fixed point is
what catches a compiler that builds but miscompiles itself, which is
exactly the failure a bad artifact resolution produces.

## Bootstrap generations

**A compiler carries the prelude it was built with.** So
`bootstrap/self_host` cannot call a prelude function that the compiler
compiling it does not have — even though that function is right there
in the source you are compiling.

Symptom: you add a prelude function, use it in the compiler, and the
build fails with `unbound function: yours`.

Do it in two steps:

```sh
# 1. add the prelude function ONLY. Do not use it yet.
./sh build bootstrap/self_host -o sh.real     # now the compiler HAS it

# 2. now use it in the compiler's own source.
./sh build bootstrap/self_host -o sh.real
```

A prelude change that the compiler itself does not use needs only one
rebuild — but it takes **two** to show up in behaviour that the
compiler's own code depends on. When a prelude fix appears not to work,
this is usually why: `String.parse_float`'s precision fix took two
generations to reach the compiler's own lexer.

## Traps that have bitten more than once

### Emitted IR depends on the PATH you name, not just the source

Since debug builds carry line tables, the IR records the path it was
given: `DIFile(filename: "bootstrap/self_host/parser/parser.plum")`.
Name the same source `$PWD/bootstrap/self_host` instead and every
filename in the output differs, so two emissions compare unequal for a
compiler that is byte-identical.

Anything diffing two `emit-llvm` runs must therefore name the source
the SAME way on both sides, from the same directory. `check-seed` did
not -- it ran one side from a scratch directory with an absolute path --
and reported a stale seed twice for a compiler that was fine, including
once immediately after `gen-seed` had just refreshed it, which is the
tell: a genuinely stale seed does not survive being regenerated.

`bootstrap-check` and `self-sufficiency` were already consistent.
Whether the compiler works from another directory is
`self-sufficiency`'s question, and it varies the directory on both
sides rather than one.


**A static cell is only safe because every in-place path tests
`rc == 1` exactly.** There are four -- `@plum_reuse_ok`,
`@plum_array_reuse`, `@plum_str_concat_reuse`, `@plum_array_push_grow`
-- and a fifth that tested `<= 1`, or `!= 0`, would silently start
writing through string literals, hoisted constants and capture-free
closures. Check that property before adding one. `plum_rc_inc` and
`cg_rel_head` skip negative counts, which is the other half.

**Constant cells are written out BY HAND, so their layout is not the
one the stores produce.** Eight bytes per slot means an `i1` needs seven
bytes of padding after it and the cell must be PACKED -- unpacked, LLVM
lays two adjacent `i1`s at offsets 8 and 9 and every `cg_field_offset`
reading them is wrong. An enum constant pads to the enum's WIDEST
variant, because pattern matching loads a payload before confirming the
tag. `const_literal_layout` covers both.

**Closures capture free variables, and the scan must account for the
closure's OWN parameters.** `cg_used_captures` asks `cg_reads_max`
whether the body reads each enclosing slot, but that function applies
the parameter-shadowing rule only when IT walks a `TClosure`; asked
about a bare body it skips the step, and `|x| x * 10` kept capturing an
outer `x`. Dropping a capture that is needed fails the compile loudly
("unbound variable reached codegen"); KEEPING an outer binding that an
inner one shadows computes the wrong number silently, which is what
`closure_capture_shadowing` is for.

**Two analyses now move values out of slots.**
`cg_movable_params` hands a slot's reference to a `concat`; the
last-use pass (`lv_*`) hands one to `@plum_alloc_reuse`. A slot moved
twice is a double free. They are kept apart in `cg_reuse_slot`, which
declines any name `cg_movable_params` already claimed, and `movable` is
computed from the REWRITTEN body so the read a reuse adds is counted.
If you add a third thing that moves, it belongs in that same
arrangement — do not reason about why the shapes cannot overlap, they
overlapped once already.

**A closure's CAPTURES are borrowed, and no analysis may spend them.**
Captures are whole-environment, so a closure cell holds names its body
never mentions — and the cell owns them, released by the closure's own
generated release function. A body that moves a capture out of its slot
nulls a local COPY of the pointer and the release then drops the same
cell twice. `lv_dead` therefore answers `false` for any name not in
`scope`, and a closure body gets a FRESH `LvCtx` whose scope is its own
parameters. Its continuation still carries `body`, which is what keeps
the closure's own parameters live — they are not in `cg_movable_params`
(computed for the enclosing function), so that is the only thing
stopping `Some(x)` from recycling `x`'s cell into itself.
`exec_corpus/closure_capture_reuse` pins it; the 149-fixture corpus and
the bootstrap fixed point both missed this, because the compiler does
not write that shape.

**`cg_movable_params` is not filtered by type, on purpose.** It looks
like it should be -- its consumer `cg_move_or_own` seems to serve only
`cg_concat` -- but it has two callers, and the other is `cg_array_push`,
whose in-place growth depends on it. Narrowing the set to String-shaped
parameters took `array_push` from 10 allocations to 1002 and nothing
failed; only `alloc-check` noticed.

**Each reuse path decides its own drop, and they are not
interchangeable.** A struct's children are dropped INLINE under the
`rc == 1` branch, because its layout is fixed. An enum's are dropped by
a generated companion (`cg_emit_relc_fn`), because which children a
cell has depends on its runtime tag -- inlining that switch at every
reuse site is what the companion exists to avoid. `@plum_array_reuse`
deliberately does NOT release the source when it declines, because the
caller is about to read it; the caller compares pointers and releases
only when they differ. Six exec fixtures hold these apart
(`reuse_aliased`, `reuse_heap_fields`, `reuse_replaced_field`,
`reuse_array_aliased`, `reuse_enum_payload`, `reuse_enum_aliased`);
each fails a different way, none is redundant.

**Array reuse releases each source element INSIDE the loop, and the
branch guarding that must not be hoisted away.** `map` and `filter`
recycle a dead source cell, so nothing else will ever release the
elements it held: the slots are overwritten (`map`) or compacted over
(`filter`), and the cell itself becomes the result and is never
released. So the loop drops the source's reference to element `i` as it
passes -- `cg_reuse_elem_drop`.

It does that **only when `@plum_array_reuse` returned the pointer it
was given**, which is the loop-invariant `same`. A declined reuse means
either another owner still holds the array or it did not fit; in the
first case dropping its elements corrupts an array somebody else is
still reading, and nothing would catch it but a crash somewhere else
later. The branch looks like something an optimiser pass should hoist,
and hoisting it is a correctness bug.

`exec_corpus/array_reuse_heap_elems` covers this under ASan with leak
detection, which is the only way any of it is visible: every case in
that fixture prints the right answer while leaking.

**Duplicate `declare`.** A symbol belongs in the runtime's declare list
OR in a user `extern` block, never both. LLVM rejects the second one.
This has happened five times — `memcmp`, `strlen`, `stdout_flush`,
`process_run_inherit`, `getenv`. Grep before adding.

**Runtime symbol names collide with Plum function names.** A Plum
function `f` compiles to `@plum_f`. So a runtime function named
`@plum_print` collides with the prelude's own `print`. Name a runtime
function after its intercepted *stub* (`print_raw` → `@plum_print_raw`)
— a stub is never emitted, so its mangled name is free.

**Do not copy IR out of DESIGN.md's older sections.** The Rust runtime
used `@plum_alloc_array` with elements at offset 24; this one uses
`@plum_array_new` with elements at 16. Those snippets are history, and
transplanting one is often right and sometimes silently wrong. The
wrong *name* fails to link, which is lucky; the wrong *offset* links
fine.

**Currying hides a missed call site.** Add a parameter to a function
and miss a caller, and the call becomes a partial application rather
than an error. It surfaces far away as `expected Function(...), found
X`. If you see that message, look for a call with too few arguments.

**Temp directories leak.** Two separate leaks filled `/tmp` with 21GB
across 54,000 directories, and the resulting failures looked like real
compiler bugs. Anything that `mktemp`s must clean up on every path,
including the failing ones.

**Your machine has libraries CI does not.** `example-sweep` passed
locally and failed the first release because raylib happened to be
installed here. A harness that depends on a system library should
degrade with a stated reason, not fail.

**A directory is a project.** Nesting a test fixture inside another
project makes it part of that project. A fixture with deliberate errors
will poison the enclosing project's diagnostics.

## Where a change goes

**A new prelude function** → `bootstrap/std/prelude.plum` (ordinary
Plum, baked in via `@embed_file` from `codegen/prelude.plum`).
If the compiler itself will use it, remember the two-generation rule.
There is one prelude now; a second one in the Rust interpreter used to
drift from it, and that is how the missing networking stack was
found.

**A new runtime primitive** → three places: a stub in `prelude.plum`, an
interception in `cg_runtime_fn` (`codegen.plum`), and the implementation
in `runtime.plum`.

**A new C shim** → `native_stdlib/`, then `./bootstrap/gen-shims` to
embed it, or `check-shims` will fail. A shim that a compiled *program*
calls must be embedded even if the compiler itself never calls it.

**A new fixture** — pick by what it needs to prove:

| | |
|---|---|
| a program that runs and prints | `bootstrap/exec_corpus/` |
| a program that must be REJECTED | `bootstrap/typecheck_corpus/` |
| a program that must DIE with a message | `bootstrap/abort_corpus/` |
| a token or AST shape | `bootstrap/corpus/` |
| anything needing a live process, a port, or a timeout | its own `*-smoke` script |

That last row is not a formality. A networking fixture in
`exec_corpus` hung for ten minutes, and a hang there blocks every
future run of everything.

## Documentation rots faster than code

Every false claim found in this repository was in a comment or a README
that nothing executed. Four in one week: a test runner documented as
interpreting when it compiled, two corpora described as validated that
nothing ran, a `Ref[T]` limitation that had been fixed months earlier,
and a promise about division by zero that was not kept.

Two habits help:

- **Run it, do not recall it.** Before writing that something works,
  run it. Before writing a number, count it.
- **Prefer a script to a sentence.** `bootstrap/example-sweep` exists
  because a hand-maintained gap table in DESIGN.md was wrong three
  times running, always understating what was left.

Numbers in prose are the worst offenders. Neither this document's
script table nor `bootstrap/README.md`'s carries fixture counts, for
that reason — the scripts print their own.

The timings above are the exception, and they are the case worth
studying, because they show how the habit fails when neither habit
applies. A time is not a property of the repository, so no script can
assert one; and "approximate on purpose" — what this paragraph said
until 2026-09-16 — reads as a licence to leave them alone, which is
what happened. They were measured once, in a much smaller repository,
and then drifted by up to 7x while every one of them still looked
plausible. Nothing was wrong enough to notice, and the total was wrong
enough to change behaviour.

So they carry a DATE and a machine instead, and
`bootstrap/time-harnesses --measure` reproduces them. Re-measure when
the total has visibly moved, or when you have added something slow, and
say when you did it:

    2026-09-16, 24 cores, idle. Loop total 12m48s.

Measure on an idle machine. The first attempt at this recorded 1953s
for a harness that takes 189, because a build was running in another
terminal — a wrong number arrived at carefully is still a wrong number,
and it is more convincing than the one it replaced.

## Cutting a release

Edit the version in `bootstrap/compiler-metadata.json`, then regenerate
the compiler declarations and build the candidate from the checked-in seed.

```sh
./bootstrap/gen-compiler-metadata
./bootstrap/from-seed -o sh.seed
./sh.seed build bootstrap/self_host -o sh.real
PLUM=./sh.real ./bootstrap/check-version v0.0.42
PLUM=./sh.real ./bootstrap/check-seed --seed-compiler ./sh.seed
```

If the seed check calls for a refresh, run
`PLUM=./sh.real ./bootstrap/gen-seed`, rebuild the seed executable,
and repeat the seed check. Before tagging, run the release checks and
test an archive on your platform with `bootstrap/package-release`.

Commit the version, generated declarations, and release notes before
creating the release tag. Push the tag when the release is ready to publish.

```sh
git tag -a v0.0.42 -m "Plum v0.0.42"
git push origin v0.0.42
```

Pushing the tag runs `.github/workflows/release.yml`. It has a version
gate, four build jobs (including a two-platform macOS matrix), and a
publish job, and produces **five archives**: Linux x86_64, Linux arm64,
macOS arm64, macOS x86_64, Windows x86_64. Each is built on the
platform it targets — nothing is cross-compiled — from the checked-in
seed, which is the same path a user takes.

The jobs check different amounts, deliberately. `linux` runs the release
validation harnesses; `linux-arm64` runs corpus, platform, LSP, and property
checks. `macos` and `windows` run `bootstrap/platform-smoke` only,
because the rest of `bootstrap/` is Linux-only development tooling.
macOS x86_64 is here and not in `ci.yml`: Intel Mac runners are scarce
enough to queue for hours, which is tolerable on a tag and not on a
push.

Every job ends in `bootstrap/package-release`, which packages the
archive and then **unpacks it and uses the binary inside** to build and
run a program before anything is published. It names the file from the
version the binary reports, and adds `.exe` for Windows.

`check-version` compares the tag against the version the *built binary*
reports, not just against the source — checking the source alone passes
on a stale binary.

The release workflow runs it twice, at different strengths. A `version`
job gates all four build jobs with `--source-only`, which needs no
compiler and so fails a mis-tagged commit in seconds; the `linux` job
then runs the full three-way check. Both exist because they catch
different mistakes: `v0.0.3` was first tagged on a commit still saying
0.0.2, and without the gate, macOS and Windows each built and packaged
a wrongly-named artifact before Linux noticed.

Update `RELEASE_NOTES.md`; it becomes the release body. Check its
claims by running them. Two of the 0.0.1 notes were wrong when drafted
from memory.

## Things that are deliberately true

Worth knowing before you "fix" them:

- **`plum test` compiles.** It does not interpret. It used to, and
  every test calling `assert_eq` failed for months.
- **Integer overflow stops the program.** `+`, `-`, `*` are checked.
  Roughly 1.6x on arithmetic-dense loops, unmeasurable on real code.
- **There is no Rust here.** The Rust front end and interpreter were
  retired on 2026-08-25. `property-check` replaced them: an oracle can
  only find *disagreements*, and the two bugs found the day it was
  written were ones the interpreter shared. See DESIGN.md's
  "Properties, and two bugs an oracle could never find".
- **The guard wrapper degrades.** `./sh` uses a cgroup memory cap where
  one is available and a plain timeout where it is not. The cap exists
  because of a real 44.9GB OOM that killed a terminal.
- **`known_64_bit_arches()` is an allow-list, on purpose.** Adding a
  new architecture means adding its name there, and forgetting to is a
  clear refusal rather than a bug. Inverting it into a block-list would
  read as more permissive and be strictly worse: cell layout assumes
  8-byte slots, so an unrecognized 32-bit target would not fail to
  link, it would silently miscompile. See DESIGN.md's
  cross-compilation section.
- **`platform_libs` takes the TARGET, never `Os.platform()`.** Reading
  the host's platform there was the single line that made a cross-build
  impossible, and it is an easy one to reintroduce because on a native
  build the two are the same and nothing fails.
- **`plum run` and `plum test` ignore `--target` by design.** Both
  execute what they build. For `run`, everything after the project
  directory belongs to the program being run, so a `--target` there is
  the program's argument and must stay that way.
- **`embed_file` is handled in the PARSER, not codegen.** It has to be:
  it resolves against the source file's own directory, and the parser
  is the only stage that knows which file it is reading. A consequence
  is that `embed_file` is a reserved name — a user function by that
  name is intercepted and never reached.
- **The calendar functions use `plum__floor_div`, never `/`.** Plum's
  `/` truncates toward zero, which silently moves every date before
  1970 into 1970. If you add a calendar function, use the floor
  helpers, and add a timestamp before the epoch to
  `exec_corpus/time_calendar`.
- **`String.len` is bytes; everything else in that section is
  codepoints.** `String.char_len` is the character count. Padding uses
  the character count deliberately — that is what padding is for.
- **Builtins are `@name`, lexed as ONE token.** Adding one means a
  branch in `builtin_expr` and an entry in the error message that lists
  what exists. There is deliberately no bare `@` token — `@ 5` is a lex
  error, not a parse error.
- **`parser.std_module_names()` is THE list of stdlib modules.**
  `codegen` looks source up by those names; `typecheck` uses them for
  the missing-`use` hint. Adding a module means adding the name there
  and a file `bootstrap/std/<Name>.plum` plus a `@embed_file` arm in
  `codegen/stdlib.plum` — a name with no source fails
  the build loudly, which is the intended direction.
- **`use` is load-bearing for stdlib modules only.** For directory
  modules it is still documentation the compiler does not check; module
  membership comes from the directory. Do not assume removing a `use`
  will break a directory-module call, because it will not.
- **Prefer `"${a} ${b}"` to `a.concat(" ").concat(b)`.** Interpolation
  lowers to exactly the same chain — measured identical, 800
  allocations and 504,980 bytes either way — so it is free, and a
  ten-`concat` line building LLVM IR is unreadable. `${x.to_string()}`
  is redundant; interpolation already calls it.
  **Verify a bulk rewrite by diffing EMITTED IR before and after**, not
  by running the corpus: if every fixture's `.ll` is byte-identical, the
  rewrite provably changed nothing. That is stronger than any test.
- **`Terminal` is the platform layer only.** `is_tty`, `size`, `write`,
  `flush` — the part that needs a C shim and has no design space to get
  wrong. Semantic key events are #35 and deliberately NOT here: that is
  pure Plum with no C, so it is the most vendorable piece and the one
  where a frozen API would hurt most.
- **Hover is markdown only when there IS documentation.** A `///` block
  makes hover fence the signature and show the prose below it; a
  declaration without one keeps the plain-text answer it always had.
  `lsp-smoke` asserts both, because the second is the one a change here
  would quietly break.
- **`plum doc --html` makes NO network requests.** System fonts, one
  local stylesheet, no CDN. A docs folder is read from `file://`, behind
  proxies and on planes; a generator that needs the internet to render
  fails exactly where documentation is most needed. Do not add a web
  font.
- **Anchors are the declared NAME, not the signature.** `id="Array.map"`
  survives a parameter being renamed; an anchor built from the signature
  would break every inbound link the first time one changed.
- **`plum doc` splits a module by NAMESPACE, uniformly.** A `T.f`
  declaration goes to `<module>.T.md`, and a type named `T` joins that
  page when the namespace exists — so `enum Option` leads the page about
  `Option`. Split by namespace rather than by size, because a threshold
  would make a page's URL depend on how many functions were written that
  week. A type with no methods stays with its module.
- **`plum build` does not fetch, and that is the decision the package
  system rests on.** A git dependency missing from the cache is an error
  naming `plum fetch`, never a download. Cargo and Go both fetch
  implicitly and it is a real convenience; it is also a build that
  reaches the network without being asked, and every harness in
  `bootstrap/` currently runs offline. Implicit fetching can be added
  later. It cannot be taken back once builds depend on it.
  `pkg-check` asserts both halves: the refusal, and that a refused build
  wrote nothing to the cache.
- **A `rev` is a full 40-character commit hash, enforced in the
  manifest.** A branch or a tag moves, and "the manifest is the
  lockfile" is false the moment a dependency can change underneath a
  build. An abbreviated hash is refused for the same reason one level
  down: it is a pin that can become ambiguous as a repository grows.
- **The tree hash is a hash OF HASHES, and every part is
  length-prefixed.** Hashing one concatenated buffer would hold the
  whole package in memory and would be built by `acc = acc.concat(..)`,
  which is the shape behind seven accidental quadratics here. Without
  length prefixes, a file `a` holding `b/c` and a file `a/b` holding `c`
  serialize identically and two different trees get one hash — the
  classic mistake in this construction, and invisible in testing.
  Relative paths in the hash use `/` unconditionally, never
  `Path.separator()`, or a `sha256` would hold on one platform and fail
  the build on another. It does NOT cover file modes, empty directories
  or symlinks; changing that changes every existing hash, so it is a
  version bump of the scheme rather than a fix.
- **`PLUM_CACHE` exists for the harnesses before it exists for users.**
  A test that fetches must not write into the developer's real
  `~/.cache/plum`. An override only the tests need is still the first
  thing to add, because without it the tests cannot run at all without
  side effects.
- **A manifest example is tagged ```plum manifest, not ```plum
  fragment.** `fragment` means "real Plum that cannot stand alone", and
  a `plum.pkg` is not Plum at all, so the tag was a lie that also left
  it unchecked. `manifest` routes it to `plum check-manifest`, which
  parses and validates without resolving dependencies — the
  documentation's manifests name packages that do not exist, and what
  they claim is that the FORM is right.
- **In generated docs `##` means "a declaration" and nothing else.** The
  namespace index is bold text, not a heading, because anything parsing
  the output — a search index, an HTML renderer — would otherwise count
  it as one.
- **`docs/stdlib/` is GENERATED, index and all; the README links to it
  and lists nothing itself.** The README's hand-written list was
  accurate and unchecked, which is a promise that holds only while
  somebody keeps remembering. Do not reintroduce one — add to the source
  comments instead, which is where the pages come from.
- **One generator, not two.** `STDLIB.md` and `plum stdlib-reference`
  were retired in 0.0.29: a second generator for the same library is a
  second chance to disagree, and both had drifted in opposite
  directions, one listing `Map.get` twice and the other missing
  `Array.map` altogether. A flat list of everything is
  `docs/stdlib/index.md`, written by the same pass as the pages.
- **A compiler BUILTIN has no declaration, so nothing that walks
  declarations can see it.** `typecheck.builtin_methods` carries a `doc`
  for each, and `main.plum`'s `builtin_items` turns them into items by
  writing Plum and parsing it. Add a builtin, and give it a `doc`; the
  reference then documents it like anything else. A builtin that is
  ALSO declared in Plum is dropped in favour of the declaration.
- **The standard library documents itself through `plum doc --stdlib`,
  the same generator a user project uses.** It is not a bespoke path —
  `cg_parse_std` already sets a source context per module, which is what
  carries the doc trivia. A module's own description is the `///` block
  at the top of its source, which reaches the generator attached to
  whatever the module declares first (usually its `extern` block) and
  would otherwise be silently dropped.
- **Doc comments are `///`; `//` is a note to maintainers.** They reach
  the AST as `ItemNode.doc`, read from the gap the lexer already records
  between tokens. **A comment never becomes a token** — that is the
  constraint that keeps the `.tokens` goldens and `lossless-check`
  untouched, and a `TokComment` in the stream would be a far more
  invasive change than this.
- **A blank line severs a doc run.** Only the gap's FINAL line is
  skipped (the token's own indentation); every other empty line ends the
  block. Skipping empties generally is the obvious rule and is wrong —
  it attaches a block that was deliberately separated.
  `exec_corpus/doc_comments` covers this and the first-item-in-a-file
  case, which token index 0 makes easy to get wrong.
- **Raw mode clears `ISIG` on purpose.** A default SIGINT ends a process
  WITHOUT running `atexit`, so Ctrl+C with signals still enabled would
  leave the terminal raw — defeating the handles. As a byte, the program
  exits normally and everything is restored. Do not "fix" this by
  keeping signals.
- **Entering a terminal mode twice is counted, not refused.** The first
  entry saves the state; the last release restores it. Saving on every
  entry would restore the terminal to raw.
- **A corpus fixture is never a terminal**, so it can only prove the
  negative answers. `bootstrap/tty-smoke` allocates a pty for the
  positive ones, and sets the size to 137x42 so a hardcoded 80x24
  cannot pass and a transposition fails.
- **A `handle` is released on panic and on `Os.exit_with`, not only on
  scope exit.** Live handles are registered at creation and released by
  an `atexit` handler, LIFO. Unregistration happens BEFORE the cleanup
  runs, so a cleanup that exits is not run twice. Only DECLARED handles
  are tracked — `Task`/`Sender`/`Receiver` own memory and threads, which
  the OS reclaims.
- **Shim lists are DERIVED from `native_stdlib/*.c` everywhere except
  `cross-check`.** `gen-shims` used to hold a hand-written list, so
  `check-shims` passed while a new shim was not embedded at all. The
  exception is real: `net_shim.c` needs `-lws2_32` on Windows, so an
  unused shim costs nothing to run and can still cost a library to
  link. A new shim the COMPILER calls must be added to `cross-check` by
  hand; its `seed -> binary` leg fails loudly if you forget.
- **`mem-check`'s ceilings are per platform, and macOS is ~1.5x Linux
  and ~20 MB noisier.** Do not compare a macOS number to a Linux one;
  RSS on 16 KB pages is not the same quantity as on 4 KB. When it fails,
  check the printed value against the table in its header BEFORE
  assuming a regression — a value inside the recorded range is the guard
  being too tight. That happened once already: twelve macOS runs climbed
  108 → 128 MB against a 128 MB ceiling while Linux never moved off 75.
- **A prelude GLOBAL costs every program, always.** Globals are
  initialised eagerly by `@plum_init_globals` and are not dead-code
  eliminated, so `chars_of(..)` hoisted to a prelude global charges its
  allocations to programs that never call the function. `alloc-check`
  reports this as the SAME constant rise across every unrelated fixture
  — a uniform offset is one startup problem, not many. Hoisting a table
  out of a per-character loop is still right; hoisting one that most
  programs never reach is not.
- **`Float.to_fixed` rounds the DIGITS itself; do not hand the rounding
  back to `snprintf`.** The C library is correctly rounded on every
  platform and does not agree across them: glibc rounds ties to even,
  Microsoft's CRT rounds them away from zero, so `to_fixed(2.5, 0)` was
  "2" on Linux and "3" on Windows. The library is asked for 18 decimals
  and the rule is applied here. Half-to-even is IEEE 754's default and
  is unbiased; `Float.round` is half-away because C specifies `round()`
  that way, and that pair is not an inconsistency.
- **A number-formatting fixture must print exact HALVES.** This bug was
  invisible to every Linux harness and only reachable through
  `platform-smoke` on Windows, because nothing else printed a tie.
- **`Int.to_radix` is signed and reversible; `Int.to_bits` is the bit
  pattern.** `to_binary(-1)` is `"-1"`, `to_bits(-1)` is sixty-four
  ones. Keep them distinct — collapsing them loses one of the two
  questions.
- **`|` is both the closure delimiter and bitwise-or, and that is safe
  only because Plum has no juxtaposition application.** A closure can
  start only where an expression is expected; `|` is an operator only
  where one has ended. If a `f x` call form is ever added, this breaks
  and needs real disambiguation.
  `corpus/expressions/bitwise_or_vs_closure` is the golden that would
  catch it.
- **Shifts are GUARDED, like division.** LLVM's `shl`/`ashr` are poison
  past the word width — poison, not a crash, so the optimiser is free to
  bake in a wrong answer. `cg_shift_guard` clamps, and aborts on a
  negative count. Never emit a bare `shl`/`ashr`.
- **Bitwise binds tighter than comparison, and shifts bind like
  multiplication.** Both differ from C deliberately. Precedence is
  pinned by AST goldens in `corpus/expressions/` and by
  `test_bitwise_laws` — no algebraic law can catch a precedence change,
  because every law holds under either reading once parenthesised.
- **A mask of the form `(1 << k) - 1` TRAPS at k = 63.** `1 << 63` is
  the most negative `Int`, and subtracting one overflows. Use
  `~((0 - 1) << k)`, which is the same mask from a shift and a NOT.
- **A runtime `declare` shadows a user's `extern "C"` of the same name.**
  `cg_emit_extern_decls` skips any name the runtime already declares —
  read out of the runtime IR text at emit time, never a second list.
  Without it, adding `declare double @sin` to the runtime stops every
  program that declares `sin` itself from linking, which is how
  `examples/asteroids` broke. Adding a runtime declare is therefore a
  QUIET claim on that C name for every program; prefer a `plum_`-prefixed
  wrapper for anything not already a standard libc symbol.
- **The RNG cannot use bitwise ops or wrapping multiply, because Plum
  has neither.** `&`/`|`/`^`/`<<` do not lex, and `*` traps on overflow.
  That rules out PCG, xoshiro and splitmix64 entirely. `Rng` is
  L'Ecuyer's combined generator, whose largest intermediate is ~8.6e13.
  Any change here must keep every intermediate inside i64 by
  construction, not by hoping.
- **`exec_corpus/math_and_rng` must not print raw trig results.** libm
  differs in the last ulp across platforms and `platform-smoke` runs
  this fixture on three of them. Print a rounded value or a boolean from
  an identity. The RNG's own numbers are exact and printed in full — if
  they change, the algorithm changed.
- **There is ONE stdin reader, and it does not use stdio.** `poll` asks
  the kernel what is available and knows nothing about bytes `fgetc`
  has already buffered, so a timed read layered over stdio reports
  "timed out" with a whole line sitting in the stdio buffer. The
  language server's private `stdin_read_line`/`stdin_read_n` still use
  stdio — they are a different consumer that never does timed reads.
  Mixing the two families in one program loses bytes; do not build a
  third reader.
- **A stdin test that needs a PIPE goes in `platform-smoke`, not the
  corpus.** `Process.run` feeds a child's stdin from a temp FILE, and a
  file is always ready — so `TimedOut` is unreachable from a corpus
  fixture and Windows would only ever exercise `GetFileType`'s
  FILE_TYPE_DISK branch. The pipe cases there print a VERDICT rather
  than a transcript, because the number of timeouts before data arrives
  depends on the machine.
- **A timeout bounds the WHOLE call and keeps what it read.** Bytes
  already buffered survive, so calling again resumes mid-line. Bounding
  only the wait for the first byte would pass every terminal test and
  hang past its deadline on a pipe. `bootstrap/stdin-smoke` is what
  proves it; the corpus cannot.
- **A `Child` handle KILLS its process when it dies.** The policy lives
  in one `drop_policy` field in `process_shim.c`, set in one place and
  read in one place, so offering a choice later is an addition rather
  than a redesign. `exec_corpus/process_async` pins the behaviour with a
  marker file a surviving child would leave behind; if you change the
  default, that fixture is what will tell you, and it should be a
  deliberate edit.
- **`Process.start`, not `spawn` — `spawn` is a keyword.** A member name
  after `.` must be an identifier, so `Process.spawn(..)` does not
  parse. Do not rename it back without doing the grammar work first.
- **A spawned child's output is readable only after it exits.** The
  status is collected once, on the running-to-finished transition, and
  fills the same buffers the blocking path fills — which is why
  `process_exit_code` and its neighbours work unchanged, and repeatedly.
- **`Json` is decoders, not the JSON type.** `JsonValue`, `json_parse`
  and `json_stringify` stay in the prelude; `use Json;` brings in
  `Decoder` and its combinators. `field` requires the key, `nullable`
  permits a null value, `optional_field` accepts either — three states,
  three answers, and `exec_corpus/json_decode` shows all of them next to
  each other. Its `expected.txt` is the contract for every error
  message; changing one is changing a documented string.
- **`Os`, `Time`, `Net`, `Http` and `Process` are modules; the type namespaces
  are not, and cannot be.** `T.f(x)` is the method-call mechanism, so
  `Array.map` being in scope is what makes `xs.map(f)` work. Adding a
  module means a name in `parser.std_module_names()`, a file
  `bootstrap/std/<Name>.plum`, and a `@embed_file` arm in
  `codegen/stdlib.plum`.
- **A new fixture that calls `Os.` needs `use Os;`.** The harnesses
  will catch it, but the error is a type error at build time rather
  than something obviously about the fixture.
- **A prelude RENAME needs three builds; a prelude MOVE needs one.** A
  compiler carries the prelude it was built with, so source using a new
  prelude name cannot be compiled until a compiler knows it: build with
  both names, switch the call sites, build, delete the old names, build
  again. Then run `bootstrap/gen-seed` — `check-seed` fails until you
  do, and says so. A move behind `use` needs none of this, because the
  old compiler simply ignores the `use` and resolves from its own
  prelude.
- **`StdModule.needs` is how one stdlib module uses another.** `Http`
  needs `Net`. Adding an edge means adding it to `cg_std_needs`;
  forgetting produces a module whose body references something never
  injected, which surfaces as a confusing user-facing type error.
- **`pub` is enforced for functions, types and fields.** Functions:
  `check_visible` in `typecheck/infer.plum`. Types:
  `type_is_visible` guards annotations and native record lookups, which
  report `fail_private_type` at the written type path. Construction and
  destructuring use `check_type_visible`. Field reads, writes, and both pattern forms
  use `type_is_visible` and `fail_private_field` to enforce field privacy.
  Keep coverage for every path. A positional pattern reaches every
  field and points at the constructor when one is private.
- **Ambiguous type names.** `select_type_name` applies local, root and
  prelude precedence before collecting visible fallback candidates. Only
  positioned type uses report `AMBIGUOUS_TYPE_NAME`. Speculative lookups
  for spelling suggestions skip ambiguous names. Keep the candidate list
  independent of which choices can be used as edits. Struct literals keep
  their parsed type name span. Their fix checks reuse field path resolution
  and the write index with a separate substitution for each candidate.
- **Marking a `pub struct`'s fields is not automatic.** `Map`, `Set`
  and `MapEntry` keep private fields on purpose; every other prelude
  and compiler struct had its fields opened when this landed. If you
  add a `pub struct` meant to cross a module boundary, its fields need
  `pub` too. `bootstrap/gen-shims` also emits a struct declaration —
  keep it in step or `check-shims` fails.
- **Type IDENTITY is still the bare name.** `ITStruct(name, args)`
  carries no module, so two modules cannot share a type name. The
  visibility lookup prefers the viewer's own module precisely so that a
  duplicate name cannot make a module think its own type is private —
  but the type the checker then uses is still whichever the flat lookup
  finds. `lsp-smoke` has a fixture with two `struct P` and is the thing
  that catches regressions here.
- **`resolve_ann` does not check; `resolve_ann_seen` does.** The
  wrapper passes `ANY_MODULE` so context building is exempt. If you add
  a site where user source names a type, call the `_seen` form with the
  right viewer, or it silently will not be checked.
- **A new cross-module call needs `pub` on the callee.** The compiler
  had zero violations when this landed, so a failure here is almost
  certainly a genuinely missing `pub` rather than a false positive.
- **The prelude is its own module, `parser.PRELUDE_MODULE()`.** A new
  prelude function that user code should reach needs `pub`, or it will
  read as unbound from outside. That includes anything the PARSER
  generates a call to — see `__contract_require`.
- **`cg_mangle` sanitizes every non-identifier character, not just
  `.`.** Do not narrow it back: module names come from directory names,
  and a directory with a dash in it produced invalid LLVM before this.
- **A type's identity is its QUALIFIED name**, via
  `parser.qualify_type` — the one rule, used by the checker and the
  backend. Root-module types stay bare; builtins (`Array`, `Task`,
  `Sender`, `Receiver`, `Box`) have no module and stay bare too, which
  is why `name == "Array"` tests still work.
- **`find_struct`/`find_enum` take a QUALIFIED name;
  `best_struct`/`best_enum` take a bare one** and resolve it the way
  the viewer should see it. Passing the wrong form does not error, it
  returns `None` — which for a visibility check means it silently
  passes. Check both forms when a lookup is on a checking path.
- **`ity_namespace` must return the BARE name.** An associated function
  is declared `let Circle.area (..)` whatever module it lives in.

## The website

[plumlang.org](https://plumlang.org) is built on deploy and never
committed. `.github/workflows/site.yml` builds the compiler from the
seed, runs `bootstrap/build-site`, and publishes `site/public`.

```sh
bootstrap/build-site           # into site/public
bootstrap/build-site --serve   # and then hugo server on :1313
```

Two generators feed one tree, and the split matters:

- **Hugo** renders the prose from `site/content`. Most of that content
  is *copied out of the repository root Markdown by `build-site`*, so
  each document has exactly one source of truth and the site cannot
  drift from the repo. Editing `site/content/tutorial.md` edits a file
  that is regenerated and gitignored; edit `TUTORIAL.md`.
  `site/content/_index.md` and `site/content/install.md` are the two
  hand-written pages, and they are tracked.
- **`plum highlight`** colours the Plum code blocks in the prose,
  after Hugo has rendered them. Chroma has no Plum lexer, and teaching
  it about Plum would mean maintaining a second lexer, in Go, in
  someone else's repository. `bootstrap/highlight-site` runs the real
  one over the built pages instead. A block the compiler will not lex
  is left plain rather than dropped — documentation is full of
  illustrative fragments, and they still have to render.
- **`plum doc --stdlib --html`** renders `/api`, verbatim, after Hugo
  has run — Hugo's `cleanDestinationDir` empties `public` first, so the
  order is not arbitrary. It is deliberately *not* run through Hugo:
  the reference has to look here exactly as it looks for someone who
  ran `plum doc` on their own package, or the site stops being a
  demonstration of the tool it documents.

The two generators know nothing about each other, so the links
*between* them are the ones nothing else checks — that is what
`check-site-links` is for, and it is why it looks at unquoted
attributes as well as quoted ones (Hugo's `--minify` drops the quotes,
and a quoted-only pattern reports a clean bill of health for a site it
never looked at).

**The palette is duplicated on purpose.** `site/static/style.css` and
`doc_css()` in `bootstrap/self_host/main.plum` define the same
variables. The reference must stand alone in a folder on someone's disk
with no build step and no network, so it cannot import a stylesheet
from the site. Change one, change the other.

## Measuring embedded native dependency selection

`bootstrap/native-deps-check [compiler]` verifies the `native_deps`
manifest contract, legacy fallback, native-only TLS calls, and cache edits.
It runs on Linux, macOS, and Windows CI. See MODULES.md for the public
contract. Keep undeclared/opaque inputs conservative; a source-text search
is not evidence that a C input or linked library has no TLS dependency.

For repeatable measurements on an idle host:

```sh
./bootstrap/measure-native-deps --baseline /path/to/old-plum \
    --candidate /path/to/new-plum --samples 3 --out /tmp/native-deps.json
```

The baseline receives identical Plum/C code without the new manifest field;
the candidate is measured with omitted, empty, and TLS declarations. For a
selection-only comparison on one host, use the same current compiler for
both arguments. The report includes wall/phase times, executable sizes,
and per-command maximum RSS on POSIX. Windows RSS is left unavailable;
measure it separately rather than confusing executable size with runtime
memory. The tool measures compiler invocations, not application runtime RSS.


## Build-cache validation

`bootstrap/build-cache-check --require-objects` is used in the pinned
Clang 18 Linux job to require object reuse. It checks linked Plum and C
debug locations on cold and warm runs, including after edits. Ordinary
platform runs also exercise fallback when object reuse is unavailable.

On an idle host, use
`bootstrap/measure-build-cache --baseline <original-compiler> --out <report.json>`
to compare uncached, cold, warm, and edited builds. The harness compares
LLVM IR for identical inputs and records compiler digests, timings and
phase profiles. See the [build-cache results](docs/issue-63-results.md).

## Windows native-object cache validation

`bootstrap/build-cache-check ./sh.real --require-objects` requires LLVM
object hits and a fresh link on Linux and supported Windows toolchains.
Windows CI uses native MinGW Python so native process IDs, directory
junctions, and PE debug locations are checked. `windows-cache-probe.c`
also verifies loader fingerprints independently of cache diagnostics:
compiler/DLL replacements with unchanged size/time must alter identity;
a DLL loaded outside the supported directories must bypass; repeated
success/failure probes must release handles. Accelerated and portable
SHA-256 providers must agree.

Windows temporary directories are reserved with atomic directory creation,
shared by cache staging and ordinary temporary workspaces. Reserving a file,
deleting it, then creating a directory leaves a name-reuse race between
concurrent callers. The native probe stresses both directory callers with
eight threads and 512 retained reservations, in addition to the concurrent
cache-clean regression.

`bootstrap/measure-windows-cache ./sh.real --out measurements.json` runs
cold, warm, object-cache-disabled, all-cache-disabled, and edited-header
cases. It records phase timings, cache bytes, and sampled working sets of
the compiler process tree, using native Windows Python. The memory figure
is a sum of sampled process working sets: shared pages may be counted more
than once, and short peaks can be missed. It is neither application runtime
memory nor an exact physical-RAM peak. Windows CI uploads this report.
