# Build a JSON file checker

Build a CLI that reads a JSON array from a file and prints how many items
it contains. You’ll use command-line arguments, file I/O, and `Result`.

## Create the project

Follow the [installation guide](INSTALL.md) if you need Plum or Clang.
Then create a project.

```sh
plum new json-count
cd json-count
```

Replace `main.plum` with the following program.

```plum
use Os;

let fail (message: String): Unit = {
    Os.write_stderr("json-count: ${message}\n");
    Os.exit_with(1)
}

let count (file: String): Result[Int, String] = match Os.read_file(file) {
    Err(message) => Err("could not read ${file}: ${message}"),
    Ok(text) => match json_parse(text) {
        Err(message) => Err("invalid JSON: ${message}"),
        Ok(JsonArray(items)) => Ok(items.len()),
        Ok(_) => Err("expected a JSON array"),
    },
}

let main (): Unit = match args().first() {
    None => println("Usage: json-count FILE"),
    Some(file) => match count(file) {
        Ok(items) => println(items),
        Err(message) => fail(message),
    },
}
```

Running it without a file prints the usage line.

```
Usage: json-count FILE
```

## Read a file and parse JSON

Create a sample input in the same directory.

```sh
printf '%s\n' '["apple", "pear", "plum"]' > fruit.json
plum run . -- fruit.json
```

The program prints `3`. The `--` marks the start of your program’s
arguments. `args().first()` retrieves the first one. `Os.read_file`
returns the file contents or an error. `json_parse` returns a
`JsonValue`, which the second match checks for the `JsonArray` variant.

## Handle invalid input

Try a file with a valid JSON object. The program needs an array, so it
prints `json-count: expected a JSON array` to stderr and exits with status
`1`.

```sh
printf '%s\n' '{"fruit": "plum"}' > object.json
plum run . -- object.json
```

Malformed JSON reports `invalid JSON`, and a missing file reports
`could not read`. Both failures exit with status `1` when you run the
compiled program.

## Build an executable

```sh
plum build . --release -o json-count
./json-count fruit.json
```

On Windows, use `-o json-count.exe` and run `./json-count.exe fruit.json`
from the MSYS2 shell.

See [Running programs](RUNNING.md) for build options and
[Tooling](TOOLING.md#testing) for writing tests. Look up
[file I/O](docs/stdlib/Os.md#read_file) and
[JSON parsing](docs/stdlib/prelude.md#json_parse) in the API reference.
