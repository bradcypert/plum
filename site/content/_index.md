```plum
let main (): Unit =
    match String.parse_int("41") {
        Ok(n) => println(n + 1),
        Err(message) => println("Invalid number: ${message}"),
    }
```

```
42
```
