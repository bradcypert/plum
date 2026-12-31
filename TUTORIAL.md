# Plum tutorial

This tutorial starts with a new project and ends with a tested native
executable. Follow the [installation guide](INSTALL.md) if you need to
set up Plum or Clang.

## 1. Create a project

```sh
plum new hello
cd hello
plum run .
```

`plum new` creates `hello/main.plum`. The starter prints `hello, plum`.
Stay in `hello` and replace `main.plum` with each example in turn, then
run `plum run .` to see the result.

## 2. Functions and type inference

```plum
let double (n: Int) = n * 2

let main (): Unit = println(double(21).to_string())
```

```
42
```

Top-level functions declare their parameter types. Plum infers that
`double` returns `Int` from its body. A local binding such as
`let total = double(21)` can infer its type too.

Add a return annotation when the body leaves the type open, as in
`let empty (): Array[Int] = []`, or when return inference would follow
a recursive cycle. An explicit return annotation also lets the compiler
check that the function returns the type you intended. See the
[language tour](LANGUAGE.md#functions-inference-recursion) for the full rules.

A function returns the value of its body. In a block, the final
expression gives the block its value.

```plum
let describe (n: Int): String = {
    let label = if n > 0 { "positive" } else { "not positive" };
    "${label}: ${n}"
}

let main (): Unit = println(describe(7))
```

```
positive: 7
```

Inside a string, `${n}` evaluates the expression and inserts its text.

## 3. Structs

```plum
struct Point { x: Int, y: Int }

let shifted (p: Point) (by: Int): Point = Point { x: p.x + by, y: p.y + by }

let main (): Unit = {
    let p = Point { x: 1, y: 2 };
    let q = shifted(p, 10);
    println("${q.x}, ${q.y}")
}
```

```
11, 12
```

Declare each parameter in its own parentheses and separate arguments
with commas at the call site. `shifted(p, 10)` returns a new point. The
original `p` still has coordinates `(1, 2)`.

To change one field of a big struct, use functional update. `..base`
fills in the rest:

```plum
struct Config { host: String, port: Int, verbose: Bool }

let main (): Unit = {
    let base = Config { host: "localhost", port: 80, verbose: false };
    let dev = Config { port: 8080, ..base };
    println("${dev.host}:${dev.port}")
}
```

```
localhost:8080
```

## 4. Enums and pattern matching

```plum
enum Shape {
    Circle(Int),
    Rect(Int, Int),
}

let area (s: Shape): Int = match s {
    Circle(r) => 3 * r * r,
    Rect(w, h) => w * h,
}

let main (): Unit = println(area(Rect(3, 4)).to_string())
```

```
12
```

Delete the `Rect` arm and the compiler stops you:

```
error: match is not exhaustive — missing variant(s): Rect
```

The compiler checks matches for exhaustiveness, including after you
add a variant to an enum. Restore the `Rect` arm to run the program again.

## 5. Option and Result

Use `Option[T]` for a value that may be absent. Match on `Some(value)`
or `None` to handle both cases.

```plum
let main (): Unit = {
    let found = Array.find([1, 2, 3], |n| n > 2);
    let text = match found {
        Some(n) => "found ${n}",
        None => "nothing",
    };
    println(text)
}
```

```
found 3
```

An operation that can fail is a `Result[T, E]`:

```plum
let main (): Unit = {
    match String.parse_int("41") {
        Ok(n) => println((n + 1).to_string()),
        Err(e) => println("bad number: ${e}"),
    }
}
```

```
42
```

Use `unwrap_or` when you have a fallback value.

```plum
let main (): Unit =
    println(String.parse_int("nope").unwrap_or(0).to_string())
```

```
0
```

## 6. Arrays and methods

```plum
let double (n: Int) = n * 2

let main (): Unit = {
    let xs = [1, 2, 3, 4];
    let doubled = xs.map(double);
    println(doubled.to_string());
    println(Array.fold(doubled, 0, |acc, n| acc + n).to_string())
}
```

```
[2, 4, 6, 8]
20
```

Pass `double` by name to apply it to each element. `xs.map(double)` is
shorthand for `Array.map(xs, double)`. You can use the same
syntax for your own types. Define a function under the type's name with
the receiver as its first parameter.

```plum
struct Point { x: Int, y: Int }

let Point.magnitude_squared (p: Point): Int = p.x * p.x + p.y * p.y

let main (): Unit = println(Point { x: 3, y: 4 }.magnitude_squared().to_string())
```

```
25
```

## 7. Read compiler errors

Type errors point at the source and say what they wanted:

```plum
let main (): Unit = println(1 + "one")
```

```
error: '+': Int != String
```

Integer overflow is checked, not wrapped. A program that overflows
stops rather than quietly continuing with a wrong number. Division by
zero stops too.

## 8. Tests

The starter project includes a test. To add your own, write a
top-level function named `test_*` that takes no arguments and has an
explicit `: Unit` return annotation. Replace `main.plum` with this example.

```plum
let double (n: Int): Int = n * 2

let main (): Unit = println(double(21).to_string())

let test_double (): Unit = assert_eq(double(21), 42)
let test_double_zero (): Unit = assert_eq(double(0), 0)
```

```sh
plum test .
```

```
running 2 tests
test test_double ... ok
test test_double_zero ... ok

test result: ok. 2 passed; 0 failed
```

Each test runs in its **own process**, so one that crashes does not take
the rest of the run with it.

## 9. Build an executable

```sh
plum build . -o out
./out
```

`plum build` keeps the executable so you can run it again. On Windows,
use `-o out.exe` and run `./out.exe`.

## Where to go next

- [Build a JSON file checker](JSON_CLI.md) to practice file I/O and error handling.
- [Language tour](LANGUAGE.md) for types, generics, concurrency, and C interop.
- [Modules and packages](MODULES.md) for organizing a larger project.
- [Tooling](TOOLING.md) for formatting, testing, and editor setup.
- [Runnable examples](RUNNING.md#examples) and the [API reference](docs/stdlib/).
