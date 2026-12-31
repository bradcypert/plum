# Language tour

## Functions, inference, recursion

Top-level functions declare their parameter types. The empty parameter
`()` stands for `Unit`. Plum can infer the return type from the function
body, including types built from the function's declared type parameters.
An explicit return type constrains the body and is checked against it.

```plum
let total_of (values: Array[Int]) = Array.fold(values, 0, |a, v| a + v)

let sum (n: Int) (acc: Int): Int = if n == 0 { acc } else { sum(n - 1, acc + n) }

let main (): Unit = {
    let total = total_of([1, 2, 3]);
    println(sum(3, total).to_string())
}
```

```
12
```

Inferable functions can call later declarations. Plum fixes each omitted
return type from the body before using it at call sites. If the body leaves
part of the type open, supply a return annotation such as `: Array[Int]`
for a body of `[]`. Add an annotation to a directly recursive function,
or to a function in each cycle of mutually dependent omitted returns.

[C exports](docs/c-callable-exports.md) require explicit return types.
Test discovery requires an explicit `Unit` result for
[test functions](TUTORIAL.md#8-tests).

A self-recursive call in tail position runs in constant stack space,
including in debug builds. A pair of mutually recursive functions can
also reuse a stack frame. For mutual recursion with different
signatures, frame reuse relies on the build's optimization level
(`-Og` in the default debug build).

With [stack traces](TOOLING.md#stack-traces) enabled, a tail-recursive
chain appears as a single frame.

## Tuples

```plum
let pair (): (Int, String) = (1, "a")
let swap (p: (Int, String)): (String, Int) = match p { (n, s) => (s, n) }

let main (): Unit = println(swap(pair()).to_string())
```

```
("a", 1)
```

Tuples can nest, appear in arrays and structs, and pass through generic
functions. Printing, interpolation and `.to_string()` use parentheses,
comma-separated elements and quoted strings. A singleton keeps its
trailing comma, as in `(42,)`. Each element needs a text form. For a
`Ref`, read its value with `.get()` before constructing the tuple to print.

## Types: integers, `Float`, `Bool`, `String`, `Unit`

Plum has signed `I8`, `I16`, `I32`, and `Int` integers, and unsigned `U8`,
`U16`, `U32`, and `U64` integers. `I64` aliases `Int`: both names denote one
type, including in containers, generics, existing C extern declarations, and
associated functions such as `I64.abs(n)`. Diagnostics use `Int` for this alias.

| Type | Minimum | Maximum |
| --- | ---: | ---: |
| `I8` | -128 | 127 |
| `I16` | -32768 | 32767 |
| `I32` | -2147483648 | 2147483647 |
| `Int` / `I64` | -9223372036854775808 | 9223372036854775807 |
| `U8` | 0 | 255 |
| `U16` | 0 | 65535 |
| `U32` | 0 | 4294967295 |
| `U64` | 0 | 18446744073709551615 |

Each width and signedness is a distinct value type. Typed values never
implicitly widen, narrow, or change signedness. Arithmetic and comparisons
require matching operand types. Integer literals adopt a known expected type
in annotations, returns, arguments, fields, containers, callbacks, and branches;
otherwise they default to `Int`. Signed minima and `U64`'s full range are valid
literals. Out-of-range literals are compile-time errors, including in patterns.
An unannotated binding defaults when its initializer is checked; a later use
does not change the binding's type. Generic calls infer arguments from left to
right: an expected result or an earlier argument must determine the integer
kind before a literal is inferred.

```plum
let increment (value: U8): U8 = value + 1
let limit: U64 = 18446744073709551615
let bytes: Array[U8] = [0, 254, 255]
let next: U8 = increment(254)
// let inferred = 1              // Int
// let byte: U8 = inferred        // type error; no implicit conversion
```

`+`, `-`, `*`, `/`, and `%` are checked in debug and release builds. Overflow
and division by zero stop execution. Signed minimum divided or remaindered by
`-1` also stops execution. Negation is signed-only and checked, including
negating a runtime `Int` minimum. Unsigned comparisons and division use the
unsigned mathematical values, even above `Int`'s maximum.

All integer types support decimal `.to_string()`, interpolation, equality,
ordering, and structural hashing. They work in arrays, records, tuples, enum
payloads, closures, references, and existing generics. Their mathematical ranges
do not imply packed or native storage: the current implementation uses a word
per scalar value in Plum-managed storage.

`Type.wrapping_add(a, b)`, `wrapping_sub`, and `wrapping_mul` are available
for every integer type. Both operands must have that type. Results wrap modulo
2^N, where N is the type width; signed results use two's-complement
interpretation. These named operations support checksums, hashes, and binary
protocols without changing ordinary checked arithmetic. Existing `Int`/`I64`
wrapping behavior is unchanged. All integer kinds support direct scalar C
extern parameters and returns on x86-64/arm64 Linux, macOS and Windows, and
x86_64-unknown-none. Aggregates containing new-width integers remain rejected;
scalar ABI support does not promise packed storage or C-compatible record
layout. `Int`/`I64` retain the existing C ABI. See
[scalar integer FFI](docs/integer-scalar-ffi.md) for mappings and target rules.

### Integer bit operations

`&`, `|`, `^` and `~` operate on the integer type's own bits. Binary operands
must have the same type, and the result retains that type. Signed results
use two's-complement interpretation. Contextual literals work; typed values
require explicit conversion when their types differ.

`value << count` and `value >> count` take an `Int` count and return the
value's type. Left shifts discard high bits; right shifts are arithmetic
for signed values and logical for unsigned values. Negative operator counts
panic. Counts at least the value's width produce zero for left shifts and
unsigned right shifts, or sign fill (-1 or 0) for signed right shifts. Counts
are not masked modulo the width. This preserves existing `Int`/`I64` behavior.

`Type.shr_logical(value, count)` provides zero-fill right shifts for every
integer type. As with the existing Int helper, nonpositive counts return the
original value and counts at least the width return zero.
`Type.count_ones(value)` returns an `Int` counting one bits within that width;
`I8.count_ones(-1)` is 8. These operations support flags, binary formats,
network protocols, hashing and checksums without changing checked arithmetic.

```plum
let byte: U8 = ~0 // 255
let count: Int = 1
let shifted: U8 = byte << count // 254
let signed: I8 = -1
let arithmetic: I8 = signed >> count // -1
let logical: I8 = I8.shr_logical(signed, count) // 127
```

### Explicit integer conversions

`Destination.from(value)` is allowed only when the destination holds the
source type's **entire range**. Identity conversions work. For example, `U8`
to `I16` and `I8` to `Int` are safe; `U8` to `I8`, `Int` to `I32`, and every
signed-to-unsigned conversion require `try_from`, regardless of the particular
value. Neither `from` nor `try_from` truncates or reinterprets bits.

`Destination.try_from(value)` accepts any known integer source type and returns
`Result[Destination, IntegerConversionError]`. It returns `Ok` when the value
fits, or `Err` when it does not. All conversion forms evaluate the source
expression exactly once.

`Destination.truncating_from(value)` explicitly reduces the source's
mathematical value modulo 2^N, where N is the destination width. The result
uses the destination's unsigned or signed two's-complement interpretation.
This rule also applies when widening: negative signed sources sign-extend,
and unsigned sources zero-extend. For example, converting `-1: I8` to `U16`
gives `65535`, while converting `255: U8` to `I16` gives `255`. Identity
conversions work, and equal-width signedness changes preserve the bits.
Truncation returns the destination value directly and allocates no conversion
storage; evaluating its argument can still allocate or panic. Use it for
explicit low-bit extraction in binary formats, network protocols, hashes,
checksums and native interop. It does not establish a new C ABI or record layout.

```plum
let byte: U8 = 255
let wider: I16 = I16.from(byte)
let checked: Result[I8, IntegerConversionError] = I8.try_from(byte)
let signed: I8 = I8.truncating_from(byte) // -1
let low_byte: U8 = U8.truncating_from(511) // 255
// I8.from(byte) is a type error: U8's full range does not fit I8.
```

A conversion error has two public fields, `source` and `destination`, of type
`IntegerKind`. Its tags are `Signed8`, `Signed16`, `Signed32`, `Signed64`,
`Unsigned8`, `Unsigned16`, `Unsigned32`, and `Unsigned64`. `Int` and `I64` both
use `Signed64`; the alias does not create another integer kind. The error holds
neither the rejected value nor an allocated error-message string. Ordinary
`Result` and error storage may allocate.

These are integer-only compiler built-ins, not a general overloading or generic
numeric-constraint mechanism. The source's integer type must be known at the
call. The destination does not contextualize the argument: an unannotated
literal still defaults to `Int`, so `U8.from(1)` is rejected even though `1`
fits. Use `U8.try_from(1)` or write `let value: U8 = 1` directly. For values
above `Int`'s maximum, annotate the source as `U64` before converting it.
Use call syntax for these built-ins; to pass a conversion as a value, wrap it
in a typed closure such as `let widen: (U8) -> Int = |x| Int.from(x)`.

`String` is the surface-syntax keyword for text (its type is
occasionally referred to as `Str` in compiler-internal contexts, but
`String` is what you write in source). `Int`/`Float` conversions are
explicit, never implicit: `n.to_float()` (widening, always succeeds,
though not always *exact* for very large `Int` values, since `Float`'s
53-bit mantissa can't represent every `i64` value precisely),
`x.to_int()` (truncates toward zero), `x.round_to_int()` (rounds to the
nearest integer first, same convention `Float.round()` itself uses).
Both `Float`-to-`Int` conversions are saturating, never undefined
behavior: `NaN` becomes `0`, and a value outside `Int`'s range becomes
whichever bound it overshot. `Float.to_int(x)` and `x.to_int()` are
the same call.

```plum
let z (): Float = 0.0

let main (): Unit = {
    println((3.7).to_int().to_string());
    println((0.0 - 3.7).to_int().to_string());
    println((3.5).round_to_int().to_string());
    println((z() / z()).to_int().to_string());
    println((1.0 / z()).to_int().to_string())
}
```

```
3
-3
4
0
9223372036854775807
```

**`==` works on anything; `<`, `<=`, `>` and `>=` need an ordered
type.** Equality is structural: arrays, structs, enums and their
payloads, all the way down. Ordering is defined for all integer types, `Float` and
`String` only, and comparing anything else is a compile error naming
the type. Arrays and structs could be given a lexicographic order and
deliberately have not been: nothing needs it, enums have no obvious
answer, and rejecting can be relaxed later while the reverse cannot.

## Algebraic data types and pattern matching

```plum fragment
struct Point { x: Float, y: Float }

enum Shape {
    Circle(Point, Float),
    Rectangle(Point, Point),
}

let area (s: Shape): Float = match s {
    Circle(_, r) => 3.14159 * r * r,
    Rectangle(a, b) => (b.x - a.x) * (b.y - a.y),
}
```

`match` is exhaustive; the compiler rejects a `match` missing a
variant, unless a trailing wildcard (`_ => ...`) catches the rest.
Struct/enum equality (`==`) and `.to_string()` are structural and work
recursively through nested structs/enums/arrays, generated for every
type automatically, with no `derive` needed or available.

Or-patterns share one arm: `A(x) | B(x) if x > 0 => x` tests the
alternatives from left to right, binds the first match, then evaluates
the guard once. A false guard continues at the next arm. Every
alternative must bind the same names with compatible types; positions
may differ. Alternatives compose inside enum payloads, tuples, and
struct fields, including nested structural patterns.

Literal patterns can match negative integers as well as positive values.
Use `|` to give several values the same result:

```plum
let classify (code: Int): String = match code {
    -1 => "closed",
    0 | 1 | 2 => "small",
    _ => "other",
}

let main (): Unit = {
    println(classify(-1));
    println(classify(2));
    println(classify(9))
}
```

```
closed
small
other
```

Alternatives can also select payloads from different variants, even
when the shared binding occurs in different positions:

```plum
enum Choice { Direct(String), Tagged(Int, String), Empty }

let describe (choice: Choice): String = match choice {
    Direct(text) | Tagged(_, text) if text != "" => text,
    _ => "empty",
}

let main (): Unit = {
    println(describe(Direct("hello")));
    println(describe(Tagged(7, "world")));
    println(describe(Empty))
}
```

```
hello
world
empty
```

Nested alternatives such as `Some("yes" | "ok")` work too. An arm
like `Some(x) | None => x` is rejected because `None` does not bind
`x`. Guarded arms do not establish exhaustiveness, so include an
unguarded arm for the remaining cases. When matching an enum, Plum also
checks Bool and nested enum payloads. For example, `Some(true)` and
`None` leave `Some(false)` uncovered. An unguarded `Some(_)` covers
both Bool values.

Field access (`.radius`, `.x`, ...) needs its receiver's type to
already be known at that point in inference. An unannotated
function/closure parameter that's only ever used for field access
won't infer a struct type from that alone, so give it an explicit type
annotation (as `area` does above).

## Struct updates

A struct literal without a spread must initialize every declared field.

There's no field mutation (`p.x = 5` isn't valid); structs are updated
functionally, by spreading the rest of an old value's fields into a new
one, with the spread always last:

```plum fragment
let p2 = Point { x: 9.0, ..p }
```

For a NESTED field, a dotted path in the field key avoids having to
hand-reconstruct every intermediate level:

```plum fragment
struct Vec2 { x: Float, y: Float }
struct Ship { position: Vec2, rotation: Float }
struct Game { ship: Ship, score: Int }

let move_ship (g: Game) (nx: Float) (ny: Float): Game =
    Game { ship.position.x: nx, ship.position.y: ny, ..g }
```

Paths sharing a prefix merge into one nested update per level. In this
example, both changes to `position` are applied to the same copy of the
original position. Plum evaluates the field values once in source order,
then evaluates the `..` spread once to supply the untouched fields.
Every intermediate segment (`ship`, `position`) must have a declared
struct type. A field declared as a type parameter cannot be an
intermediate segment.

## Generics

```plum fragment
struct Pair[T] { first: T, second: T }

let swap[T] (p: Pair[T]): Pair[T] = Pair { first: p.second, second: p.first }
```

**A comparison through a type parameter is checked where the type is
known.** `<` needs an ordered type and `==` needs one that is not a
function, and both rules apply inside a generic just as they do outside
it:

```plum
struct Point { x: Int }

let biggest [T] (a: T) (b: T): T = if a > b { a } else { b }

let fine (): Int = biggest(3, 7)
let broken (): Point = biggest(Point { x: 1 }, Point { x: 2 })

let main (): Unit = println(fine().to_string())
```

```
error: call to biggest: T is Point, but biggest requires T to be ordered
```

The error lands on the **call**, because that is where the type is
chosen. The definition is correct code and stays legal. It is only the
attempt to use it on something unorderable that is not.

The same applies to `.to_string()`: rendering a type parameter requires
the type argument to have a text form, so `show(ref(1))` is rejected at
the call rather than accepted and then refused by the build.

Bounds may also be written down. `[T: Ord]`, `[T: Eq]`, `[T: Show]` and `[T: Hash]`
— and are then required of callers whether or not the body compares or
renders anything. Writing one is optional: it pins the requirement into
the signature so a body that stops needing it does not silently widen
what callers may pass.

`x.hash()` returns a non-negative structural hash and requires `Hash`.
Equal values have equal hashes, including positive and negative floating-point
zero, also when nested in arrays, tuples, structs or enum payloads. References
hash their identity, so changing a reference's contents does not change its hash.
Functions, C strings and opaque resources have no structural hash. Hashes are
not cryptographic and may change between releases; do not persist them.

`Map` keys and `Set` members require both `Eq` and `Hash`. Key equality remains
ordinary `==`: NaN is unsuitable as a key or member, including inside aggregates,
because IEEE equality makes it unequal to itself. Hashing does not allocate a
formatted copy of a key. Persistent bucket updates still have their existing
copying costs; this does not imply constant-time updates or precise last-use
reclamation of every temporary.

## Associated functions: `Type.func(args)`

```plum
struct Point { x: Int, y: Int }

let Point.add (a: Point) (b: Point): Point = Point { x: a.x + b.x, y: a.y + b.y }
let Point.show (p: Point): String = p.x.to_string().concat(",").concat(p.y.to_string())

let main (): Unit = {
    let p = Point { x: 1, y: 2 };
    let q = Point { x: 10, y: 20 };
    // The same call, written both ways.
    println(Point.show(Point.add(p, q)));
    println(Point.show(p.add(q)))
}
```

```
11,22
11,22
```

`let Type.func (...) = ...` declares a real, per-type associated
function. It can be called either way: `Type.func(receiver, args)` with
the receiver as an ordinary first argument, or `receiver.func(args)`.
The two are the same call; the second is defined as the first, which is
why `xs.map(f)` works at all (see [Standard
library](MODULES.md#standard-library)).

This works for any struct/enum you declare, not just the standard
library's own types, which is exactly how `Option.map`,
`Array.reverse`, `Map.get`, and the rest of the standard library below
are themselves built.

Two types can each declare a function with the same name (`Point.add`
and `Circle.add` coexist fine); there's no collision, since each
lives in its own type's namespace. This is unrelated to (and doesn't
change) qualified enum-variant construction, `Type.Variant(args)`,
(e.g. `Shape.Circle(radius)`, always legal even without a `use`, the
same as a bare `Circle(radius)`) still constructs a variant, not an
associated-function call. The two are disambiguated by capitalization:
an associated function name is always lowercase, a variant tag is
always UpperCamelCase.

## Option and Result: no null, anywhere

```plum fragment
enum Option[T] { Some(T), None }
enum Result[T, E] { Ok(T), Err(E) }
```

These are ordinary generic enums, available in every program with no
`use`/declaration of your own, the same as if you'd written them
yourself at the top of the file. There's no `?`-operator/early-return
sugar yet; propagate a `Result` with an explicit `match`:

```plum fragment
use Os;

let read_two (): Result[String, String] = match Os.read_file("a.txt") {
    Err(e) => Err(e),
    Ok(a) => match Os.read_file("b.txt") {
        Err(e) => Err(e),
        Ok(b) => Ok(a.concat(b)),
    },
}

let main (): Unit = println(read_two(()))
```

Note the call site: `read_two(())`, not `read_two()`. Every function
takes exactly one (possibly curried) argument; a `()` parameter list
in a declaration is shorthand for one `Unit`-typed parameter, not zero
parameters, so calling it explicitly passes the unit value `()`.

For the common cases, combinators avoid writing the `match` out by
hand. [MODULES.md](MODULES.md#standard-library) has the full list;
the common ones are:

```plum fragment
let doubled = Option.map(Some(21), |x| x * 2);          // Some(42)
let chosen = Option.or(None, Some(42));                // Some(42)
let lazy = Option.or_else(Some(21), || Some(42));      // Some(21); closure is not called
let total = Result.unwrap_or(Os.read_file("a.txt"), "");    // "" if the file is missing
```

`Option.or` chooses the first present option; its fallback is evaluated
eagerly. `Option.or_else` calls its fallback closure only when the first
option is `None`. Both return an `Option`; `Option.unwrap_or` instead
returns the contained value or a default value.

## Arrays

```plum fragment
let xs = [1, 2, 3];
let doubled = Array.map(xs, |x| x * 2);          // [2, 4, 6]
let evens = Array.filter(xs, |x| x % 2 == 0);    // [2]
let total = Array.fold(xs, 0, |acc, x| acc + x); // 6
let ys = xs.push(4);                             // [1, 2, 3, 4]; xs itself is untouched
```

`map`/`filter`/`fold` are the one part of the standard library that's
implemented as compiler primitives (not ordinary Plum functions) —
called as `Array.map(xs, f)`, never `xs.map(f)`. Dot-call syntax
(`value.name(...)`) is reserved exclusively for the small, fixed set of
zero-argument core value conversions (`.to_string()`, `.to_int()`,
`.round_to_int()`, `.to_float()`, `.as_cstr()`, plus true mutation-shaped
array/string operations like `.push()`/`.len()`); every stdlib function
that takes real arguments, `map`/`filter`/`fold` included, is always
`Type.func(value, ...args)`. This keeps the rule simple to remember
("does it take extra arguments? then it's `Type.func(...)`") and avoids
ambiguity between field access and method dispatch.

Array mutation-shaped methods (`.push()`, `.pop()`, `.set()`,
`.remove()`) are all *functional*: they return a new array rather than
mutating in place, but the compiler applies a reuse-in-place
optimization (FBIP) under the hood when it can prove the original array
is no longer needed, so this is often as cheap as a real mutation
without giving up value semantics.

## Pipe

`x |> f(a, b)` inserts `x` as `f`'s *last* argument, `f(a, b, x)`, and
`x |> f` (no parens) means `f(x)`. Chains read top to bottom instead of
inside out:

```plum fragment
[1, 2, 3]
    |> Array.map(_, |x| x * 2)
    |> Array.filter(_, |x| x > 2)
    |> Array.fold(_, 0, |acc, x| acc + x)   // 10
```

Since most stdlib functions take their array/subject *first*, not last,
a bare `_` in one of `f`'s arguments marks where `x` actually goes
instead of appending it. That's what `_` is doing in every call above:
without it, `[1,2,3] |> Array.map(f)` would (wrongly) mean
`Array.map(f, [1,2,3])`. At most one `_` per call; a plain single-
argument call like `xs |> Array.reverse` doesn't need one.

Use `Result.and_then` to chain calls that can fail, and `Result.map` to
transform a successful value. Both pass an existing error through to the
caller.

```plum fragment
Net.write(fd, request)
    |> Result.and_then(_, |ignored| read_response(fd))
    |> Result.and_then(_, parse_response)
```

Wrap steps in a closure when a later call needs an earlier successful
value.

## Strings

String literals support `\n`, `\t`, `\r`, `\\`, `\"`, and `\$`.
Use `\xNN` for a character written with exactly two hexadecimal digits,
or `\u{...}` for a Unicode scalar value written with one to six digits:

```plum
let main (): Unit = {
    println("\x41\u{42}");
    println("\u{1f600}")
}
```

```
AB
😀
```

Unknown escapes, malformed hexadecimal escapes, and invalid Unicode
scalar values are compile errors.

```plum fragment
let s = "hello";
s.len()                    // 5
s.concat(" world")         // "hello world"
s.split(",")                // Array[String]
s.trim()
s.to_upper() / s.to_lower()
s.starts_with("he") / s.ends_with("lo") / s.contains("ell")
s.replace("l", "L")
s.runes()                  // Array[Int]: Unicode codepoints
s[0]                       // indexing returns a raw byte, not a character
```

**Bytes or characters?** `.len()` counts BYTES; everything else in the
string library counts characters. `String.slice` can never split a
multi-byte character in half, because it works on codepoints and never
sees bytes at all. When you need a count that matches, use
`String.char_len`:

```plum fragment
"café".len()               // 5 (bytes)
String.char_len("café")    // 4 (characters)
String.slice("café", 0, 3) // "caf"
```

Padding counts characters too, which is the point of it: text lined
up in columns by byte count puts an accented name in the wrong place:

```plum fragment
String.pad_left("7", 5, "0")     // "00007"
String.pad_right("ab", 5, ".")   // "ab..."
```

Both return the string unchanged rather than truncating it when it is
already at least that wide, and unchanged rather than panicking when
the fill is not exactly one character.

**Interpolation**: `"${...}"` inside any double-quoted string, no
prefix needed —

```plum fragment
let name = "world";
let n = 41;
println("hello, ${name}! n=${n + 1}")   // hello, world! n=42
```

is exactly `"hello, ".concat(name.to_string()).concat("! n=").concat((n
+ 1).to_string())`, pure syntax sugar over `.concat()`/`.to_string()`
(both already generic over every type), resolved entirely by the
lexer/parser, so it works everywhere a string literal does. A bare `$`
not followed by `{` is always literal; `\$` escapes one that would
otherwise start an interpolation. `${...}`'s contents can be any
ordinary expression (arithmetic, field access, calls, ...) but can't
itself contain a block expression, a closure with a block body, or a
nested string with its own `${...}`; pull those into a variable first.

## Local mutability, `if`/blocks as expressions

```plum fragment
let go (): Int = {
    let mut total = 0;
    let mut i = 0;
    for i in 0..10 {
        total = total + i;
    };
    total
}
```

`if`/`match`/blocks are all expressions; the last expression in a
block (no trailing `;`) is its value. `else` always requires either
`else if` or a `{ }` block; a bare `else <expr>` isn't valid syntax.

## Compile-time builtins: `@name(...)`

A leading `@` marks a call the **compiler** performs while reading your
source, rather than one your program performs while running. There is
one today:

`@embed_file("path")` is replaced by that file's contents, as a
`String`, while the source is being parsed:

```plum fragment
let template (): String = @embed_file("templates/adr.md")
```

The path resolves against **the source file's own directory**, not the
working directory the compiler was launched from, so a build does not
depend on where you started it. A module in a subdirectory embeds
relative to itself.

The argument must be a literal string. The file is read at compile
time, so it cannot depend on a value, and an interpolated string
counts as a value, not a literal:

```plum fragment
@embed_file("templates/${name}.md")   // error, and says why
```

Embedded text is data. It is never re-lexed as Plum, so `${...}` inside
an embedded file stays exactly as written.

The sigil also keeps builtins out of the identifier namespace, so
nothing is reserved; `embed_file` remains an ordinary name you are
free to define:

```plum fragment
let embed_file (p: String): String = read_or_default(p)   // fine
```

Text only: the result is a `String`, so this covers templates, schemas,
SQL, fixtures and help text, but not images. A missing file is a
compile error pointing at the call.

## Shared references and cycles

A `Ref[T]` owns its current value. A closure stored in a reference can
capture that same reference. Dropping the last outside name then leaves
both objects alive. Plum has no weak reference or cycle collector.

For a graph, keep the nodes in one owning collection and store IDs for
back edges. Look up an ID when needed and handle a missing node. Avoid
reusing an ID while a stale reference could still name it.

When a callback must capture its slot, clear the slot on completion and
on cancellation. Here the callback unregisters itself before returning.

```plum
let main (): Unit = {
    let slot: Ref[Option[(Int) -> Unit]] = ref(None);
    slot.set(Some(|n: Int| {
        slot.set(None);
        println(n)
    }));
    match slot.get() {
        Some(callback) => callback(42),
        None => (),
    };
}
```

```
42
```

## Concurrency

`spawn`/`.join()` for tasks, and channels (`Sender`/`Receiver`) with
`send`/`recv` for communication between them. `channel[T]()` needs its
type argument written out, because there is nothing else in the expression to
infer it from.

Spawned tasks can share a `Ref[T]`. Each `get` and `set` takes effect at a
single point during the call. A value read before a replacement remains
valid afterward. Nested references keep their identity. Two tasks calling
`counter.set(counter.get() + 1)` can both read the same old value and
lose an increment. To serialize a compound update, send requests to one
task that owns the state.

`tx.send(value)` returns `Ok(())` when queued, or `Err(value)` when every
receiver has been dropped. The error returns ownership of the unsent value.
`rx.recv()` returns `Some(value)` or, once all senders have been dropped and
queued values have been delivered, `None`. Repeated receives keep returning
`None`. Sends are unbounded and do not apply backpressure; queued payloads
are released immediately when the last receiver is dropped.

**`select`** waits on several channels at once and takes whichever is
ready first:

```plum fragment
let got = select {
    n = numbers => match n { Some(value) => value.to_string(), None => "numbers closed" },
    s = words => match s { Some(value) => value, None => "words closed" },
};
```

Each receive arm binds an `Option[T]` using a name or `_`; match `Some` and
`None` inside its body. A drained, closed receiver is ready, including in a
select with `else` or a timeout. Remove closed receivers from subsequent
selects: arms are swept in written order, so an earlier closed arm keeps
winning ties and can starve later arms. Two ways
of not waiting forever:

```plum fragment
// Take one if ready, otherwise carry on. Never blocks.
// Some(None) means closed; None means no arm was ready.
select {
    n = rx => Some(n),
    else => None,
}

// Wait up to a Duration, then take the timeout arm.
select {
    n = rx => Ok(n),
    Time.millis(200) => Err("timed out"),
}
```

A timeout arm is any expression of type `Time.Duration`, so a
configurable deadline can be held in a variable. `else` is exactly a
timeout of zero, and having both in one `select` is rejected; `else`
would fire first every time, so the timeout could never be reached.
An empty `select {}` is rejected too, as is one with no channel arm:
neither is waiting for anything.

See DESIGN.md's "Concurrency" section for the full memory-ownership
story around sending heap values across task boundaries.

## FFI

```plum fragment
extern "C" {
    fn strlen(s: CStr) -> Int;
}

let go (): Int = unsafe { strlen("hello".as_cstr()) }
```

Extern calls are only allowed inside an `unsafe { }` block. Extern
functions require all arguments at the call site; they cannot be used as
ordinary function values or partially applied. The extern
type surface in the self-hosted compiler includes integer scalars, `Float`,
`Bool`, `CStr`, `RawCStr`, `RawPtr[T]` and `Unit` returns. Each integer kind maps to its
matching C `intN_t`/`uintN_t`; `Int`/`I64` map to `int64_t`, `Float` to `double`,
and `Bool` to C `int`. CStr is input-only. New-width integers inside aggregate
or callback types are rejected. C-variadic functions and extern globals are
outside this interface.
See [scalar integer FFI](docs/integer-scalar-ffi.md) for the target ABI contract.

`.as_cstr()` converts `String` or `Bytes` into an **owned CStr**, sharing
the existing cell without copying bytes or allocating a wrapper. A CStr
keeps its storage alive when stored, returned, captured, or passed through
Plum calls. It follows ordinary Perceus reference counting, moves and drops.
Creating a CStr is safe; an extern call still requires `unsafe`.

The native marshaller passes the cell's data pointer to C and retains the
owner through the call. C must not free, mutate, or retain that pointer
beyond the owner's lifetime. Shared String/Bytes storage is immutable;
CStr is not permission to write into it. Binary calls need an explicit
length; embedded NUL bytes are preserved, while C string operations stop
at the first NUL.

Native functions return **RawCStr**, an unmanaged `char*`, rather than
CStr. RawCStr does not retain or free native storage. The caller must
honor its native lifetime, including invalidation by subsequent calls.
It can also be passed to an extern parameter declared RawCStr, without
conversion. CStr and RawCStr are distinct types and do not coerce.

```plum fragment
extern "C" { fn greeting() -> RawCStr; }
let copied_greeting (): String = unsafe { greeting().as_string() }
```

Both CStr and RawCStr support `.as_string()` inside `unsafe`: it copies
through the first NUL into a fresh String. The bytes must be valid UTF-8;
a RawCStr must also remain readable through its NUL terminator. For binary
native results, `unsafe { Bytes.from_cstr(raw, length) }` copies exactly
the supplied readable length, including embedded NUL. Copy before the
native owner invalidates or frees the pointer. If a native return aliases
a CStr input, keep that input owner alive through the copy, with an explicit
later use if necessary; returning RawCStr does not transfer that owner.
For example, use `let copy = raw.as_string(); inspect(owner); copy` inside
`unsafe`, where `inspect` borrows the original CStr. A lexical binding alone
does not promise to defeat last-use release.

For C APIs that write into storage, use the owned `NativeBuffer` helper.
Its scoped leases keep the address stable and reject conflicting alias access.
Text edits return an owned, UTF-8-validated String before ending the lease;
binary operations keep an explicit readable length and writable capacity.
See the [native-buffer contract and reusable widget adapter](docs/native-buffers.md).
CStr remains an immutable input view, not permission to write shared Plum cells.

### Raw pointers to native integers

`RawPtr[T]` is a nullable, unmanaged pointer to a concrete integer kind on
x86-64 Linux and `x86_64-unknown-none`. Direct C parameters and results use the
native pointer ABI. Copying a pointer carries no ownership of the pointee.

`.is_null()` is safe. Explicit `U64` address conversions, `.offset_bytes(Int)`,
loads and stores require `unsafe`. The caller supplies live, aligned storage
with the right access permissions. Use `.load_volatile()` and
`.store_volatile(value)` for volatile accesses at the pointee's native width.
Synchronization and hardware ordering require separate operations.
See the [raw pointer contract](docs/raw-pointer-design.md) for syntax and rules.

### Native C records

`extern "C" struct` declares a naturally aligned C layout with integer and
nested native-record fields. Use `NativeLayout.size_of[T]()`,
`NativeLayout.align_of[T]()`, and `NativeLayout.offset_of[T]("field")` to query
layout in bytes. A `RawPtr[T]` to a native record can cross a C call as a data
pointer. Inside `unsafe`, `.field_ptr("field")` gives a pointer to an accessible
field, where the scalar load and store methods apply. The caller supplies the
storage and keeps it alive. [Native aggregate layout](docs/native-aggregate-layout.md)

### C-callable Plum functions

`extern "C" let` emits a stable C symbol for an ordinary Plum function.
The export supports scalar parameters and results, `RawPtr[T]` for an
admitted integer or native record, and `Unit` results. Call it synchronously
from native code on the Plum entry thread while `main` is active. The
supported targets are hosted x86-64 Linux and `x86_64-unknown-none`.
[C-callable exports](docs/c-callable-exports.md)

### Where the C goes

A project's own C sources live in `native/`, and are compiled and
linked automatically. Nothing has to name them.

```
myproject/
  main.plum
  native/
    helpers.c          every target
    posix/term.c       Linux and macOS
    linux/epoll.c      Linux only
    macos/kqueue.c     macOS only
    windows/term.c     Windows only
```

A `.c` file directly under `native/` is compiled for every target. A
subdirectory named for a target is compiled only when building for it,
which is what lets a POSIX-only shim coexist with its Windows
counterpart instead of failing to compile on one of them.

The four names are `linux`, `macos`, `windows` and `posix`, the last
meaning Linux and macOS. They are the same strings `Os.platform()`
returns, so there is one spelling of "windows" to remember rather than
two.

Anything else is an error rather than something skipped:

```
native/win32: not a target directory.
  Plum understands linux, macos, windows and posix. A `.c` file
  directly under `native/` is compiled for every target.
```

Files that are not `.c` are left alone wherever they sit, so headers
live beside the sources that include them.

Cross-compiling selects by the **target**, not by the machine you are
on: `plum build . --target x86_64-pc-windows-gnu` compiles `windows/`
and ignores `posix/`.

A **dependency** can carry `native/` too, with the same rules, so a
package is free to be a binding over a C library rather than pure Plum.

A package says what its shim links against, so the consumer does not
have to know:

```plum manifest
Package {
    name: "sqlite",
    link: [ "sqlite3" ],
}
```

Collected from every dependency, transitively, and added to the link
alongside anything the build passes with `--link-lib`.

`link` takes library **names**, what `-l` takes: `sqlite3`, `ws2_32`,
`stdc++`. A linker flag is not a library name and is rejected, because a
manifest that could carry `-Wl,--wrap=malloc` would be a manifest that
injects arbitrary linker behaviour into someone else's build.

Libraries differ by platform, so there are four more optional fields
using the same names as `native/`'s subdirectories, `posix` meaning
Linux and macOS in both:

```plum manifest
Package {
    name: "term",
    link: [ "m" ],
    link_posix: [ "pthread" ],
    link_windows: [ "ws2_32" ],
}
```

Selection follows the target, so cross-compiling asks for the right
ones.
