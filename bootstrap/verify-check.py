#!/usr/bin/env python3
"""Exercise the single-function verifier against a real Z3 binary."""

from pathlib import Path
import subprocess
import sys
import tempfile


def check(plum, source, program, function, status, *expected):
    source.write_text(program, encoding="utf-8")
    check_command(plum, ["__verify_function", str(source), function], status, *expected)


def check_command(plum, args, status, *expected):
    run = subprocess.run(
        [plum, *args],
        capture_output=True,
        text=True,
        timeout=45,
    )
    output = run.stdout + run.stderr
    if run.returncode != status or any(text not in output for text in expected):
        raise SystemExit(
            f"{args}: expected exit {status} and {expected}, "
            f"got exit {run.returncode}\n{output}"
        )


def main():
    plum = str(Path(sys.argv[1] if len(sys.argv) > 1 else "./sh.real").resolve())
    with tempfile.TemporaryDirectory(prefix="plum-verify-") as work:
        source = Path(work) / "main.plum"
        guard = "    require n < 9223372036854775807\n"
        increment = (
            "let increment (n: Int): Int\n"
            + guard
            + "    ensure result > n\n"
            "= { let next = n + 1; next }\n"
        )
        check(plum, source, increment, "increment", 0, "verified increment")
        check(
            plum, source, increment.replace(guard, ""), "increment", 1,
            "checked arithmetic in function body",
            "counterexample: n = 9223372036854775807",
        )
        check(
            plum, source, "let intermediate (n: Int): Int = (n + 1) - 1\n",
            "intermediate", 1, "checked arithmetic in function body",
            "counterexample: n = 9223372036854775807",
        )
        for function, expression in [
            ("divide_zero", "42 / n"),
            ("remainder_zero", "42 % n"),
            ("divide_min", "n / -1"),
            ("remainder_min", "n % -1"),
            ("negate_min", "-n"),
            ("subtract_min", "n - 1"),
            ("multiply_min", "n * 2"),
        ]:
            value = "0" if function.endswith("zero") else "-9223372036854775808"
            program = f"let {function} (n: Int): Int require n == {value} = {expression}\n"
            check(
                plum, source, program, function, 1,
                "checked arithmetic in function body", f"counterexample: n = {value}",
            )
        check(
            plum, source,
            """let signed (): Bool
    ensure result
= -7 / 3 == -2 && -7 % 3 == -1 && 7 / -3 == -2 && 7 % -3 == 1
""",
            "signed", 0, "verified signed",
        )
        check(
            plum, source,
            """let lazy (enabled: Bool) (n: Int): Bool
    ensure result == enabled
= if enabled { n == 0 || 0 / n == 0 } else { enabled && 1 / n == 0 }
""",
            "lazy", 0, "verified lazy",
        )
        check(
            plum, source,
            """let ordered (n: Int): Int
    require n != 0
    require 1 / n >= -1
    ensure 0 / n == 0
= 0
""",
            "ordered", 0, "verified ordered",
        )
        check(
            plum, source,
            """let unsafe_require (n: Int): Int
    require 0 / n == 0 : "evaluated first"
    require n != 0
= n
""",
            "unsafe_require", 1, "arithmetic in require: evaluated first",
            "counterexample: n = 0",
        )
        check(
            plum, source,
            """let unsafe_ensure (n: Int): Int
    ensure 0 / result == 0
= n
""",
            "unsafe_ensure", 1, "arithmetic in ensure", "counterexample: n = 0",
        )
        check(
            plum, source,
            "let discarded (n: Int): Int = { 42 / n; 0 }\n",
            "discarded", 1, "checked arithmetic in function body", "counterexample: n = 0",
        )
        check(
            plum, source,
            """let wrong (flag: Bool) (n: Int): Int
    require flag
    require n == -1
    ensure result >= 0 : "nonnegative"
= n
""",
            "wrong", 1, "ensure: nonnegative", "counterexample: flag = true, n = -1",
        )
        check(
            plum, source,
            "let impossible (n: Int): Int require n < 0 require n > 0 = n\n",
            "impossible", 2, "contradictory require clauses",
        )
        check(
            plum, source,
            "let other (n: Int): Int = n\nlet caller (n: Int): Int = other(n)\n",
            "caller", 2, "expression outside the verification subset",
        )
        check(
            plum, source,
            "let wrapping_add_raw (a: Int) (b: Int): Int = 0\n",
            "wrapping_add_raw", 2, "backend-provided implementation cannot be verified",
        )
    print("verify-check: guarded proof and scalar counterexamples passed")


if __name__ == "__main__":
    main()
