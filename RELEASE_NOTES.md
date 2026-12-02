# Plum v0.0.42

Plum v0.0.42 adds fixed-width integer operations, expands C interop, and
introduces tools for measuring allocations. The docs site now has a
searchable guide library and separate API references for the release and
development versions.

## Language and C interop

- Fixed-width integer types support bit operations and wrapping arithmetic.
  Use `T.try_from(value)` for checked conversions and
  `T.truncating_from(value)` when you want the low bits. `I64` is an alias
  for `Int`.
- **FFI migration.** Declare native functions that return `char*` with
  `RawCStr` as the return type. `CStr` retains Plum-owned string or byte
  storage, while `RawCStr` refers to native storage whose lifetime the
  caller must respect. Copy text into a Plum `String` inside `unsafe`
  while the native storage is readable. For binary results,
  `Bytes.from_cstr` now takes a `RawCStr` and the readable byte length.
- C interop supports fixed-width integer scalars, pointers to native
  integers with volatile access, native C record layout, and functions
  exported from Plum for a C caller. See the
  [C interop guide](https://plumlang.org/language/#ffi).
- The experimental `x86_64-unknown-none` target can emit relocatable ELF
  objects or link a kernel with a supplied linker script and runtime hooks.
  It requires Clang and LLD. See
  [freestanding builds](https://plumlang.org/running/#freestanding-objects-and-elf-linking).

## Diagnostics, libraries, and tools

- Use `--sanitize address` with native builds on Linux and macOS to run
  with AddressSanitizer. Use `--memory-stats` with the `Memory` module
  to inspect tracked Plum-cell allocations and compare snapshots.
- The `NativeBuffer` module provides reusable owned storage for native I/O.
  Streaming file and TCP reads can use a retained buffer to avoid allocating
  fresh native storage for each read.
- Collection updates, string and byte processing, and compiler operations
  allocate less temporary storage. Maps and sets share unchanged parts
  of their tries, and the compiler can reuse more storage when values are
  uniquely owned.
- The language server can find references to values and types. The
  formatter uses a roomier layout and supports `// fmt: skip`,
  `// fmt: off`, and `// fmt: on`. Run `plum fmt --check` to find files
  that need reformatting.
- `plum run` accepts `--` to separate compiler options from program
  arguments. The [JSON CLI guide](https://plumlang.org/json-cli/) walks
  through reading a file, handling errors, and building an executable.

## Installing

Download the archive and SHA-256 checksum for your platform. Releases
cover Linux x86_64 and arm64, macOS on Apple Silicon and Intel, and
Windows x86_64 with MSYS2/MinGW. Install Clang to compile Plum programs.

See the [installation guide](https://plumlang.org/install/),
[release API reference](https://plumlang.org/api/stable/index.html), and
[full comparison](https://github.com/bradcypert/plum/compare/v0.0.41...v0.0.42).
