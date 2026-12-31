# Why Plum

Plum is a general-purpose language for native programs. Start with a
command-line tool that reads files, decodes JSON and reports errors.
An enum can describe each outcome, and an exhaustive match tells you
which case you missed when you add another one. The
[JSON file checker](JSON_CLI.md) walks through a complete example.

## What you get

- **Typed data and errors.** Pattern matching, generic types, `Option`
  and `Result` make success and failure paths explicit.
- **Value semantics.** Updating an array leaves earlier values intact.
  The compiler can reuse storage when the original has a single owner.
  Sharing may force a copy.
- **Native integration.** Plum emits LLVM IR and calls Clang to build an
  executable. You can bind C functions and export Plum functions to C.

## Current limits

Building programs requires Clang. The FFI supports a subset of C types
and layouts. Check the [FFI guide](LANGUAGE.md#ffi) before choosing a
library. Concurrency uses OS threads and unbounded channels. Automatic
reference counting has a cost and cannot reclaim [shared reference
cycles](LANGUAGE.md#shared-references-and-cycles). The language is evolving,
so check the release notes before upgrading.

## Roadmap

These are status labels, with no promised delivery dates. The guides
track development. Check the [latest release](https://github.com/bradcypert/plum/releases/latest)
and [release API](https://plumlang.org/api/stable/index.html) for a specific build.

| Status | Scope |
|---|---|
| Shipped | Native builds on [Linux, macOS and Windows](INSTALL.md#platforms), a self-hosted compiler, command-line testing, formatting and editor support. |
| Experimental | [Freestanding x86-64 ELF targets](RUNNING.md#freestanding-objects-and-elf-linking) require platform-specific runtime hooks. |
| Proposed | [Application allocation budgets](https://github.com/bradcypert/plum/issues/582), [shared editor diagnostics](https://github.com/bradcypert/plum/issues/571) and a [replayable simulation](https://github.com/bradcypert/plum/issues/584) have open proposals. |
| Exploratory | WebAssembly has no supported build target. Game examples and HTTP libraries demonstrate use cases without promising a game engine or web framework. |

[Install Plum](INSTALL.md) or read the [language tour](LANGUAGE.md).
