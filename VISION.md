# Plum

Plum is a general-purpose language for writing command-line tools,
services, and games. It combines ML-style algebraic data types and
pattern matching with native compilation and direct C interop.

## Memory management

Plum manages memory through reference counting. When a value is uniquely
owned and no longer needed, the compiler can reuse its allocation. This
lets code use immutable values while reducing allocation in cases the
compiler can prove safe. Reference counting still has a runtime cost.
Use `Ref[T]` when you need shared mutable state.

## Language design

- Explicit `Option` and `Result` values represent absence and recoverable
  errors. The compiler checks pattern matches for exhaustiveness.
- Concurrency uses OS threads, channels, and `select`.
- Generic functions can use built-in bounds such as `Eq`, `Ord`, and
  `Show`.
- Native code uses the C ABI. Plum can call C functions and export
  C-callable functions with explicit ABI types.

## Implementation

The compiler is written in Plum and emits LLVM IR. Clang assembles and
links native programs. The primary targets are Linux, macOS, and Windows.
An experimental [freestanding target](RUNNING.md#freestanding-objects-and-elf-linking)
supports kernel development on x86-64.

See the [language tour](LANGUAGE.md) for examples and [Design](DESIGN.md)
for the rationale and history.
