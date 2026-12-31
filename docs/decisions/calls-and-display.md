# Function calls, pipes and display

## Decision

Keep the existing grammar. Declare each parameter in a separate typed
group. Use one comma-separated argument list for a full call. For
`let scale (factor: Int) (x: Int) = factor * x`, write `scale(2, 3)`.
Use `scale(2)` when the result should be a function. Splitting every full
call obscures where partial application is intentional.

For an ordinary callback, pass its name. Use a closure to adapt arguments
or capture local state. For data-first operations, write
`xs.map(double).filter(positive)`. This gives the array a consistent place
without changing the argument order of the standard library.

## Alternative considered

Making the pipe insert first would shorten `xs |> Array.map(_, double)`.
It would also silently reverse the operands of existing calls such as
`10 |> subtract(3)`, which means `subtract(3, 10)`. Type checking cannot
detect the change when both arguments have the same type. Keep insertion
last by default and one explicit `_` for a different position. Prefer
`xs.map(double)` when the receiver belongs first. Revisit the default
only with a migration that preserves the meaning of existing pipelines.

## Text

Use interpolation for messages and `.to_string()` for a standalone text
value. Use `.concat()` to join existing strings and `Array.join` for a
list of parts. For human-readable tuples, preserve parentheses, quote
nested strings and keep the comma for a singleton. This display form
is for people. Use an explicit encoder for stored or transmitted data.

The [language examples](../../LANGUAGE.md#pipe) and the native
[pipe](../../bootstrap/exec_corpus/pipe/main.plum) and
[tuple](../../bootstrap/exec_corpus/tuples/main.plum) fixtures exercise
these rules.
