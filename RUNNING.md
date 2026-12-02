# Running Plum programs

## Running a program

Create a project directory with `plum new`, then run it.

```sh
plum new myapp
cd myapp
plum run .
```

The project starts with a `main.plum` file. Each directory is a
[module](MODULES.md#modules), and the root module defines the entry point,
usually `let main (): Unit = ...`.

`plum run` compiles and executes the project as a native program. Use
`plum run main.plum` to run a single file or `plum check .` to check the
project without building an executable.

The program inherits your working directory and terminal streams.
Pass arguments such as filenames after the project path.

```sh
plum run . input.txt
```

Starting with Plum 0.0.42, use `--` to separate a program option from a
Plum compiler option with the same name. For example, `plum run . -- --release`
passes `--release` to your program.

## Building an executable

Use `plum build` to keep the binary.

```sh
plum build . -o myapp
./myapp
```

On Windows, use `-o myapp.exe` and run `./myapp.exe` from the MINGW64
shell. Without `-o`, Plum writes an executable named after the project
in the current working directory.

Both `run` and `build` compile in debug mode by default. Use `--release`
for an optimized build. See [Tooling](TOOLING.md#debug-and-release-builds)
for source locations and stack traces.

## Build cache

`plum run` caches LLVM IR and, on supported Clang toolchains, native
object files. Each run links a fresh executable. Source and dependency
changes invalidate affected artifacts. If a cache entry is unusable,
Plum recompiles it. macOS and custom `PLUM_CC` toolchains reuse IR
and compile native objects each time.

```sh
plum cache list build               # inspect build artifacts
plum cache clean build              # clear build artifacts
PLUM_NO_BUILD_CACHE=1 plum run .    # rebuild without using the cache
PLUM_NO_OBJECT_CACHE=1 plum run .   # reuse IR, recompile native objects
```

`plum cache clean build` leaves fetched packages intact. By default, the
build cache lives under `$XDG_CACHE_HOME/plum/build/v1` or
`~/.cache/plum/build/v1`. Set `PLUM_CACHE` to choose the cache root
for both packages and build artifacts. Use a directory writable only by
trusted users. Cached IR can retain data from `@embed_file` until its
entry is removed.

The default build cache budget is 1 GiB. Set
`PLUM_BUILD_CACHE_MAX_BYTES` to change it. A value of zero retains no
completed entries. See [Tooling](TOOLING.md#build-cache-diagnostics) for
cache tracing and compiler timings.

## Building for another platform

Use `plum build --target` with a C driver that can compile and link for
your target. For example, with Zig installed:

```sh
PLUM_CC="zig cc" plum build . --target aarch64-linux-musl -o myapp-arm64
```

Plum supports 64-bit targets. The C toolchain supplies the target's
headers and libraries. `plum run` and `plum test` build for the host.
See the [porting notes](PORTING.md) for tested platforms.

## Freestanding objects and ELF linking

The experimental `x86_64-unknown-none` target can emit a relocatable
ELF object or link a kernel with your own linker script. It requires
Clang's x86 backend and `ld.lld` on your `PATH`.

```sh
plum build mykernel --target x86_64-unknown-none --emit-object -o kernel.o

plum build mykernel --target x86_64-unknown-none \
  --linker-script kernel.ld --link-asm start.S -o kernel.elf

plum link --target x86_64-unknown-none --linker-script kernel.ld \
  --link-object kernel.o --link-object start.o -o kernel.elf
```

Use `--link-c`, `--link-asm`, or `--link-object` to add native inputs
when building. `plum link` takes prebuilt objects. Input paths are
relative to your working directory. Choose either `--emit-object` or
`--linker-script` when building.

Your kernel supplies its boot code, allocator, panic and halt hooks,
and any required native memory primitives. Its Plum entry point must
be `main (): Unit`. The freestanding profile supports core language
operations. Hosted services such as files, networking, and threads
require a hosted target. See the
[target contract](docs/freestanding-x86_64.md) for the supported
features, startup sequence, and runtime ABI.

## Examples

Run these [example projects](examples/) from the Plum repository root.
For example, `plum run examples/json_and_files` writes and reads JSON
in the current directory.

| Example | What it demonstrates |
|---|---|
| [adts_and_matching](examples/adts_and_matching/main.plum) | Structs, enums, exhaustive matching, and guards |
| [option_result](examples/option_result/main.plum) | Optional values and error handling |
| [json_and_files](examples/json_and_files/main.plum) | Encoding and reading JSON |
| [concurrency](examples/concurrency/main.plum) | Threads and channels |
| [generics_and_assoc_fns](examples/generics_and_assoc_fns/main.plum) | Generic types and associated functions |
| [shared_mutability](examples/shared_mutability/main.plum) | Sharing mutable state through `Ref[T]` |
| [contracts](examples/contracts/main.plum) | Function preconditions and postconditions |
| [currying](examples/currying/main.plum) | Partial application |
| [semver](examples/semver/) | Parsing and comparing versions |
| [packages](examples/packages/README.md) | Using a local package dependency |

The [Asteroids example](examples/asteroids/README.md) demonstrates C
interop and uses raylib. Its README covers setup, builds, and controls.
