# Plum

**[plumlang.org](https://plumlang.org)** · [Tutorial](https://plumlang.org/tutorial/) · [Language tour](https://plumlang.org/language/) · [API reference](https://plumlang.org/api/index.html)

Plum is an ML-family language with algebraic data types and exhaustive
pattern matching. It manages memory through reference counting and
reuses allocations when ownership allows it.

The compiler is written in Plum. It emits LLVM IR and uses Clang to
assemble and link native programs.

```plum
use Json;

struct Repo { name: String, stars: Int }

// A decoder is a value, so composing decoders composes their error
// paths: a failure five levels down still names all five.
let repo (): Json.Decoder[Repo] =
    Json.map2(
        Json.field("name", Json.string()),
        Json.field("stargazers_count", Json.int()),
        |n, s| Repo { name: n, stars: s })

let main (): Unit =
    match Json.decode_string(repo(), "{\"name\":\"plum\",\"stargazers_count\":412}") {
        Ok(r) => println("${r.name} has ${r.stars} stars"),
        Err(e) => println("bad payload: ${e}"),
    }
```

## Install

See the [installation guide](INSTALL.md) for Mise, the shell installer,
release archives, and building from source. With `plum` and `clang` on
your `PATH`, create and run a project.

```sh
plum new hello && cd hello && plum run .
```

## Documentation

| Guide | Covers |
|---|---|
| [Tutorial](TUTORIAL.md) | Create a project, write tests, and build an executable. |
| [Build a JSON file checker](JSON_CLI.md) | Build a CLI that reads and validates a JSON file. |
| [Language tour](LANGUAGE.md) | Functions, types, pattern matching, generics, concurrency, and C interop. |
| [Modules](MODULES.md) | Organize code and add dependencies. |
| [Running programs](RUNNING.md) | Run and build projects, cross-compile, and try the examples. |
| [Tooling](TOOLING.md) | Check, test, [verify](TOOLING.md#function-verification), format, and debug projects. Set up your editor. |
| [Grammar](GRAMMAR.md) | Syntax reference in EBNF. |
| [API reference](docs/stdlib/) | Standard library signatures and usage. |

## Status

Plum is under active development. Releases are available for Linux
(x86_64 and arm64), macOS (Apple Silicon and Intel), and Windows x86_64
with MSYS2. See the [release notes](RELEASE_NOTES.md) for compatibility
changes.

For compiler work, see [Why Plum and roadmap](VISION.md), [Design](DESIGN.md),
[Maintenance](MAINTENANCE.md), and [Porting](PORTING.md).

## License

Unless otherwise noted, Plum is licensed under the
[Apache License 2.0 with LLVM Exceptions](LICENSE)
(`Apache-2.0 WITH LLVM-exception`). This includes the compiler, runtime,
and standard library.

You can distribute programs written in Plum under your own license,
including proprietary terms. You don't need to include Plum's license
just because the compiler embeds Plum runtime code in your binary.

Third-party licenses still apply. Plum uses [Mbed TLS](vendor/mbedtls/LICENSE)
under its Apache 2.0 option. If your binary includes Mbed TLS, include its
license when you distribute it. The Tree-sitter grammar is licensed under MIT.
