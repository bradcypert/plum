# Plum design decisions

Start with [Why Plum](VISION.md) for the intended use cases and limits.
The [language tour](LANGUAGE.md) and [grammar](GRAMMAR.md) describe what
programs can do. [Maintenance](MAINTENANCE.md) covers builds and tests.

## Memory model

Plum uses atomic reference counts for heap values. The compiler tracks
last uses and can reuse storage when ownership and layout allow it.
Sharing can prevent reuse. The implementation lives in
[code generation](bootstrap/self_host/codegen/codegen.plum) and the
[LLVM runtime](bootstrap/self_host/codegen/runtime.plum).

- [Shared state and cycles](docs/decisions/shared-state.md) explains how
  to avoid retaining unreachable objects and when to reconsider collection.
- [C string ownership](docs/decisions/cstr-ownership.md) covers the lifetime
  of managed and raw pointers across a native call.
- [Memory attribution](docs/memory-attribution-design.md) describes what
  the allocation counters measure.

## Syntax and surface semantics

[Calls, pipes and display](docs/decisions/calls-and-display.md) records
the current syntax, alternatives and compatibility tradeoffs.
[Modules](MODULES.md) describes name resolution and package boundaries.

## Compilation and targets

- [Bootstrapping](bootstrap/seed/README.md) explains the checked-in LLVM
  seed and how to test it against current source.
- [C exports](docs/c-callable-exports.md) and [native record layout](docs/native-aggregate-layout.md)
  define the supported C boundary.
- [Porting](PORTING.md) describes platform assumptions and release checks.

## Earlier decisions and implementation history

The [design archive](docs/design-history.md) preserves the original section
titles cited in older source comments. Search there for historical topics
such as the self-hosting stages, parser choices and performance investigations.
Its descriptions of retired implementations and measurements are historical.

## Adding a decision

Write one short Markdown file in [the decisions directory](docs/decisions/).
Explain the problem, the choice, the cost and what would change the decision.
Link it here and check its claims when changing the corresponding behavior.
Keep this index below 100 lines and each new decision at most 150 lines.
Put dated experiments in a separate report. Run `python3 bootstrap/check-repository.py`
to check the budgets, references and tracked build artifacts.
