# Installing Plum

Install the `plum` executable and make sure `clang` is on your `PATH`.
Plum uses Clang to assemble and link native programs.

## Installation methods

| Method | How to install |
|---|---|
| Mise | `mise use -g github:bradcypert/plum@latest` |
| Shell script | Run the [installer command](#shell-installer). |
| Manual download | Choose an archive from [GitHub Releases](https://github.com/bradcypert/plum/releases). |
| From source | [Build the development compiler](#building-the-toolchain). |

Install Clang first if `clang --version` fails. On Linux, use your
distribution's package manager. On macOS, install the Xcode Command
Line Tools. On Windows, follow the [MSYS2 setup](#windows).

### Mise

To pin Plum for one project, run `mise use github:bradcypert/plum@0.0.41`
in that project and commit the resulting `mise.toml`. If Mise isn't
activated in your shell, prefix Plum commands with `mise exec --`, as in
`mise exec -- plum version`.

### Shell installer

```sh
curl -fsSL https://raw.githubusercontent.com/bradcypert/plum/main/install.sh | sh
```

The installer puts `plum` in `~/.local/bin` by default. If it prints a
`PATH` command, run it in your shell and add it to your shell configuration
for future sessions. Set `PLUM_PREFIX` to choose a different directory or
`PLUM_VERSION` to install a specific release tag.

### Windows

Open an [MSYS2](https://www.msys2.org/) MINGW64 shell and install
[MinGW Clang](https://packages.msys2.org/packages/mingw-w64-x86_64-clang).

```sh
pacman -S mingw-w64-x86_64-clang
```

Run the [shell installer](#shell-installer) and build Plum programs from
that shell so the matching toolchain is on your `PATH`.

### Manual download

Choose the archive for your operating system and CPU from
[GitHub Releases](https://github.com/bradcypert/plum/releases). Each archive
has a companion SHA-256 checksum. Extract it and put the `plum` executable
(`plum.exe` on Windows) in a directory on your `PATH`.

### Platforms

| Operating system | Release architectures |
|---|---|
| Linux | x86_64, arm64 |
| macOS | Apple Silicon (arm64), Intel (x86_64) |
| Windows (MSYS2/MinGW) | x86_64 |

## Verify your installation

```sh
clang --version
plum version
plum new hello
cd hello
plum run .
```

The example prints `hello, plum`. Continue with the [tutorial](TUTORIAL.md)
to edit the program, run its tests, and build a standalone executable.

The guides track development on `main`. Use the
[latest release API reference](https://plumlang.org/api/stable/index.html)
for the standard library that ships with the installer. See
[release notes](https://github.com/bradcypert/plum/releases/latest) for changes.

## Building the toolchain

To use the current development compiler, get a copy of the
[source repository](https://github.com/bradcypert/plum) and run these
commands from its root with Clang available.

```sh
./bootstrap/from-seed -o plum
./plum build bootstrap/self_host -o plum
./plum version
```

The first command turns the checked-in LLVM IR seed into a compiler.
The second builds the compiler from the current Plum source. Put the
resulting executable on your `PATH` to use it from other projects.

See [Maintenance](MAINTENANCE.md) and the [porting notes](PORTING.md) if
you are working on the compiler or targeting another platform.
