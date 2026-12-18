# Modules and the standard library

## Modules

A directory *is* a module, with no `mod foo;` declaration anywhere. Every
`.plum` file in a directory shares one namespace; subdirectories become
nested child modules, discovered from the file tree itself.

```
myapp/
  main.plum
  shapes/
    circle.plum
    rectangle.plum   // both files are just the `shapes` module
```

```plum
// shapes/circle.plum
pub struct Circle { pub radius: Float }
pub let area (c: Circle): Float = 3.14159 * c.radius * c.radius
let internal_helper (c: Circle): Float = c.radius * 2.0   // private, no `pub`
```

```plum
// main.plum
use shapes;
let main (): Unit = println(shapes.area(shapes.Circle { radius: 2.0 }).to_string())
```

```
12.56636
```

`use` is qualify-by-default (Go-style): `shapes.area`, not a bare
`area`, so call sites stay self-explanatory without cross-referencing
imports.

Each directory adds a segment to the module path. For example, a file
in `shapes/solid/` belongs to `shapes.solid`. You can call
`shapes.solid.faces()` directly or bind the last segment with `use`.

```plum
// shapes/solid/cube.plum
pub let faces (): Int = 6
```

```plum
// main.plum
use shapes.solid;
let main (): Unit = println(solid.faces())
```

```
6
```

Parent and child modules have separate private scopes. If an older
project called `shapes.faces()` because the compiler flattened nested
directories, use the full path above or move the file into `shapes/`.

An alias applies to both functions and types in the file that declares it.
With `use shapes as geo;`, `geo.Circle` and `shapes.Circle` name the same
type. You can use either spelling in annotations, literals and patterns.
Each file chooses its own aliases, and the same visibility rules apply.

**Functions are private by default.** `pub let` opts one into being
callable from outside its module; without it, a qualified call is
rejected:

```plum
// shapes/circle.plum
let secret_helper (): Int = 1
```

```plum
// main.plum
use shapes;
let main (): Unit = println(shapes.secret_helper().to_string())
```

```
error: shapes.secret_helper is private to module `shapes`. Add `pub` to its declaration to use it from the root module
```

**Types are private by default too.** `pub struct` and `pub enum` opt
one into being named from outside its module: in an annotation, in a
literal, and in a pattern:

```plum
// secrets/s.plum
struct Secret { n: Int }
pub let make (): Secret = Secret { n: 7 }
pub let read (s: Secret): Int = s.n
```

```plum
// main.plum
use secrets;

// Fine: the VALUE may cross. `hold` never names the type.
let hold (): Int = secrets.read(secrets.make())

// Rejected: the NAME may not.
let named (): secrets.Secret = secrets.make()

let main (): Unit = println(hold().to_string())
```

```
error: struct secrets.Secret is private to module `secrets`
```

A private type that escapes through a `pub` function is **opaque**
outside its module: you can hold it and pass it on, but not take it
apart, because taking it apart means naming it. That is the same shape
a handle type has.

**Fields are private by default too**, independently of their struct:

```plum
// counter/c.plum
pub struct Counter { pub label: String, n: Int }
pub let start (label: String): Counter = Counter { label: label, n: 0 }
pub let count (c: Counter): Int = c.n
```

```plum
// main.plum
use counter;

let label_of (c: counter.Counter): String = c.label   // fine
let count_of (c: counter.Counter): Int = c.n          // rejected

let main (): Unit = println(label_of(counter.start("hits")))
```

```
error: field counter.Counter.n is private to module `counter`
```

A struct with any private field **cannot be constructed from outside
its module**, because a literal has to name every field. That is the
point rather than a side effect: it makes a constructor function the
only way in. The same applies to destructuring. `Counter { label, n }`
and the positional `Counter(label, n)` both name `n`, so both are
refused.

**Two modules may declare the same type name.** A type is identified by
the module that declared it, so `shapes.Circle` and `render.Circle` are
different types, and a bare `Circle` means the one declared where you
wrote it: your own module first, then the root, then the prelude. A
root declaration shadows a prelude one of the same name rather than
colliding with it.

If none of those scopes declares the name, a bare name may refer to a
single public type in another module. Multiple public declarations make
that fallback ambiguous, including a struct and an enum sharing a name.
Write the module-qualified name to choose one; directory discovery order
never chooses for you. Private sibling declarations do not compete with
public ones. In patterns, an unqualified struct name or variant tag can
still be determined by the scrutinee's type. An explicit enum name such
as `Shade.On` must itself resolve unambiguously.

They do not silently unify:

```plum
// inner/p.plum
pub struct P { pub v: Int }
pub let make (): P = P { v: 1 }
```

```plum
// main.plum
use inner;

pub struct P { pub v: Int }

// `P` here is the root module's own, which is not `inner.P`.
let a (): P = inner.make()

let main (): Unit = println("unreachable")
```

```
error: declared return type P doesn't match body type inner.P
```

**Anywhere a type or variant can be named, the module can be part of
the name.** When two modules declare the same enum, that is the only
way to say which one you mean: in an annotation, an expression, and a
pattern alike:

```plum
// light/shade.plum
pub enum Shade { On, Off }
```

```plum
// dark/lamp.plum
pub struct Lamp { pub watts: Int }
```

```plum
use light;
use dark;

let describe (s: light.Shade): String = match s {
    light.Shade.On => "on",
    light.Shade.Off => "off",
}

let lamp (): dark.Lamp = dark.Lamp { watts: 60 }

let main (): Unit = println(describe(light.Shade.On).concat(" at ").concat(lamp().watts.to_string()))
```

```
on at 60
```

Naming the wrong module is an error rather than a correction: a
`dark.Shade.On` pattern matched against a `light.Shade` reports the
mismatch.

The prelude is a module of its own, so `pub` applies to the standard
library too: `Map.get` is part of the interface, `Map`'s buckets are
not, and reaching for the latter is an error wherever you are.

Its module cannot be named; there is no `use prelude;` and no
`prelude.println(..)`. Prelude names are reached the way they always
were, unqualified; the module exists so that what the prelude does not
export is genuinely unavailable rather than merely undocumented.
`use shapes.Circle;` (importing one specific name unqualified) is
available as an escape hatch for names used constantly in a file.

### Standard-library modules

The prelude is available in every file. It includes functions such as
`println` and `assert_eq`, types such as `Option` and `Result`, and
namespaces such as `Array` and `String`.

Use a module explicitly in each file that needs it. For example, use
`use Os;` before calling `Os.read_file`.

```plum fragment
use Os;
use Time;

let stamp (): String = Time.rfc7231(Time.now())
let here (): String = Os.platform()
let conf (): Result[String, String] = Os.read_file("app.conf")
```

For the full list of modules and their functions, see the
[standard library reference](#standard-library).

### HTTP and HTTPS

`Http.get`, `Http.post`, and `Http.request` accept both `http://` and
`https://` URLs and return `Result[Http.Response, String]`. A response
contains its status code, headers, and body as `Bytes`:

```plum fragment
use Http;

let fetch (): Unit = match Http.get("https://example.com/") {
    Ok(response) => {
        println(response.status.to_string());
        match response.text() {
            Ok(text) => println(text),
            Err(message) => println(message),
        }
    },
    Err(message) => println(message),
}
```

Bodies are raw bytes. Pass `"hello".as_bytes()` to send text, and call
`response.text()` or `request.text()` to decode a UTF-8 body. Those
helpers return an error for invalid UTF-8. They perform no charset
conversion or decompression. Use `Bytes.empty()` for an empty body.

HTTP buffers whole messages in memory. There is no streaming API or
total header or body size limit.

HTTPS verifies the server's certificate and hostname. Plum embeds Mbed
TLS, so no separate TLS development library is needed to build a
client. Root certificates come from the system: conventional CA files
on Unix and the Windows ROOT certificate store. No CA bundle ships
with Plum; a system without usable roots cannot establish a verified
HTTPS connection.

Redirects are returned to the caller rather than followed. Connections
close after each request, and chunked transfer encoding is unsupported.
`Http.serve` and `Http.serve_once` serve plain HTTP; HTTPS support is
for the client. See [the Http API reference](docs/stdlib/Http.md) for
the request and server functions.

## Packages

Add a `plum.pkg` at your project root to declare dependencies. A
`path` is relative to the manifest.

```plum manifest
// plum.pkg
Package {
    name: "myapp",
    version: "0.1.0",
    deps: [
        Dep { name: "parsec", path: "../parsec" },
    ],
}
```

The parser reads `plum.pkg` as data. See the
[package example](examples/packages/README.md) for a complete project
and library. Continue with [Git dependencies](#depending-on-a-git-repository)
to fetch code from a repository.

### Source boundaries

By default, projects accept relative symbolic links that resolve within
their root. Set `symlinks: "reject"` in `Package` to refuse source
links. Cycles, duplicate paths to the same source, and links outside the
root are errors. Use a path dependency for code outside the root.

When you select a subdirectory or file, Plum uses the nearest ancestor
manifest for its dependencies and symlink policy. The source selection
still begins at the directory or file you named. Each dependency uses
its own root and policy. Save manifest changes before requesting editor
navigation so the language server sees the new configuration.

### Depending on a git repository

A dependency can also name a repository and a commit:

```plum manifest
// plum.pkg
Package {
    name: "myapp",
    version: "0.1.0",
    deps: [
        Dep {
            name: "parsec",
            git: "https://github.com/someone/parsec",
            rev: "9f2a1c4e8b7d3f6a0c5e2b9d4a8f1c3e7b6d0a52",
            hash_version: 2,
            sha256: "3b8f1d0c6a24e7593f8c1b0d4a6e29f7c53b8d1a0f462e97c8b3d5a1f0e6c294",
        },
    ],
}
```

Use a full commit hash for `rev`. Replace the example URL and revision
with your dependency's values. To verify its contents, first fetch
without `sha256`, then copy the `hash_version` and `sha256` values
printed by `plum fetch` into the manifest. Subsequent builds verify the
recorded hash. Version 2 includes symlinks and empty directories. For an
older version 1 dependency with symlinks, fetch without the old hash,
review the contents, and record both new fields.

Run these commands from the project directory. Git is required for
`plum fetch`. Builds use files already fetched or vendored.

```sh
plum fetch        # download Git dependencies
plum vendor       # copy dependencies into vendor/ for offline builds
plum cache list   # list fetched packages
plum cache clean  # remove fetched packages
```

The package cache shares a root across projects. It defaults to
`$XDG_CACHE_HOME/plum` or `~/.cache/plum`. Set `PLUM_CACHE` to override
it. Builds prefer matching vendored copies in `vendor/`, keeping the
same manifest entries and integrity checks.

Qualify dependency modules with their package name. Import a module with
`use parsec.json;` to call it as `json`, or use an alias if two modules
would share a name in a file.

```plum fragment
use parsec.json as pj;
use core.json as cj;
```

A module with the same name as its package uses the name once. For a
`semver` package with a `semver/` module, call `semver.parse(...)`.
The same rule applies to children. In a package named `parsec`,
`parsec/text/` exports `parsec.text` and `json/token/` exports
`parsec.json.token`. Two directories cannot export the same module.
For example, `text/` and `parsec/text/` would both export `parsec.text`.

For compatibility, an explicit package prefix such as
`use parsec.parsec.text as txt;` also resolves to `parsec.text` unless
a module actually declares the longer path. Prefer the shorter spelling.

Inside a package, use its own module paths directly. A file in `parsec/`
can use `use json.token as tok;` whether compiled alone or as a dependency.
The package's own `json.token` takes precedence over a consumer's module
with that name. Only exported `pub` declarations can be used across
module and package boundaries.

Relative dependency paths are resolved from the manifest that declares
them. If a dependency declares its own package name, the name in the
consuming manifest must match.

### A library's code goes in module subdirectories

Keep library source in module subdirectories. A project selected as a
dependency cannot have `.plum` files at its root. This layout works both
when you check a library directly and when another project depends on it.

```text
parsec/
  plum.pkg
  parsec/
    parser.plum
  json/
    json.plum
```

Your own module names must be distinct from dependency package names.
Rename the local module to resolve a collision.

### A manifest is data

`plum.pkg` accepts literal values such as strings, arrays, and records.
Function calls, string interpolation, and unknown fields are errors.
The version field records metadata. Dependency selection uses the path
or Git commit you specify.

### Native dependencies

If a package uses [native C code](LANGUAGE.md#where-the-c-goes), declare
`native_deps: []` when its native sources and linked libraries have no
embedded TLS dependencies. Declare `native_deps: ["tls"]` when they
need Plum's TLS shim, Mbed TLS, or PSA APIs. When the field is omitted,
packages with native inputs get the TLS bundle. Each package declares
its own requirements.

Use `--native-deps none` or `--native-deps tls` to describe additional
native inputs passed with `--link-c` or `--link-lib`.

## Standard library

Browse the [generated API reference](docs/stdlib/) for signatures and
usage details. Start with the [prelude](docs/stdlib/prelude.md) for
functions available in every file.

| If you need to… | Start with |
|---|---|
| Work with collections or text | [Array](docs/stdlib/prelude.Array.md), [Map](docs/stdlib/prelude.Map.md), [Set](docs/stdlib/prelude.Set.md), [String](docs/stdlib/prelude.String.md), [Bytes](docs/stdlib/prelude.Bytes.md) |
| Read files or handle paths | [Os](docs/stdlib/Os.md), [Path](docs/stdlib/Path.md) |
| Decode JSON | [Json](docs/stdlib/Json.md), [json_parse](docs/stdlib/prelude.md#json_parse) |
| Make network requests | [Http](docs/stdlib/Http.md), [Net](docs/stdlib/Net.md), [Url](docs/stdlib/Url.md) |
| Run commands or handle time | [Process](docs/stdlib/Process.md), [Time](docs/stdlib/Time.md) |
| Encode or decode data | [Encoding](docs/stdlib/Encoding.md) |
| Hash data, encrypt and authenticate messages, derive keys or generate secure random bytes | [Crypto](docs/stdlib/Crypto.md) |

In the HTML reference, search by function or type name. To generate a
reference for your own package, see [Tooling](TOOLING.md#generated-reference-documentation).

For a large input, start with `Crypto.sha256_init()` and keep the state
returned by each `Crypto.sha256_update(state, chunk)`. Call
`Crypto.sha256_finish(state).to_hex()` for the same digest as hashing all
the chunks together.

To verify a message from a sender who shares a secret key, compute
`Crypto.hmac_sha256(key, message)` over the original bytes. On `Ok(tag)`,
compare the decoded tag from the sender with `Crypto.secure_equal(tag, received)`.
Reject the message if decoding or authentication fails.

For encryption within a running process, call `Crypto.generate_key()` and
keep the resulting `SecretKey`. Use `Crypto.seal(key, message, context)`
to encrypt and authenticate a message with ChaCha20-Poly1305. Pass the
entire result to `Crypto.open(key, sealed, context)`. The context can be
public metadata such as a record ID. Keep it separately and supply the
same bytes when opening the message. Use `Bytes.empty()` for no context.
Keys cannot be exported, so messages cannot be recovered after a restart.
