#!/usr/bin/env python3
"""Exercise the public verifier against a real Z3 binary."""

from pathlib import Path
import subprocess
import sys
import tempfile


def check(plum, source, program, function, status, *expected):
    source.write_text(program, encoding="utf-8")
    check_command(plum, ["verify", str(source), "--function", function], status, *expected)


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
        step = """let increment (n: Int): Int
    require n < 9223372036854775807 : "increment would overflow"
    ensure result == n + 1
= n + 1
"""
        # Each of these proofs needs the callee's postcondition, including
        # the second call's precondition in the nested call.
        check(
            plum, source, step + """let twice (n: Int): Int
    require n < 9223372036854775806
    ensure result == n + 2
= increment(increment(n))
""",
            "twice", 0, "verified twice",
        )
        check(
            plum, source, step + """
let caller (n: Int): Int
= increment(n)
""",
            "caller", 1, "main.plum:7:14: caller: precondition of increment",
            "increment would overflow", "counterexample: n = 9223372036854775807",
        )
        check(
            plum, source, step + """let branch (n: Int): Int
    ensure result >= n
= if n < 9223372036854775807 { increment(n) } else { n }
""",
            "branch", 0, "verified branch",
        )
        check(
            plum, source, step + """let lazy_call (n: Int): Bool
    ensure result
= n == 9223372036854775807 || increment(n) > n
""",
            "lazy_call", 0, "verified lazy_call",
        )
        check(
            plum, source, """let one (): Int
    ensure 0 / result == 0
= 1
let caller (): Bool
    ensure result
= one() != 0
""",
            "caller", 0, "verified caller",
        )
        check(
            plum, source, """let bad (n: Int): Int
    ensure result > n : "must grow"
= n
let caller (n: Int): Bool
    ensure result
= bad(n) > n
""",
            "caller", 1, "bad: ensure: must grow", "counterexample: n = ",
        )
        check(
            plum, source, """let weak (): Int = 1
let caller (): Int
    ensure result == 1
= weak()
""",
            "caller", 1, "caller: ensure",
        )
        check(
            plum, source, """let first (n: Int): Int = second(n)
let second (n: Int): Int = first(n)
""",
            "first", 2, "recursive call to first cannot be verified",
        )
        check(
            plum, source, """let wrapping_add_raw (a: Int) (b: Int): Int = 0
let caller (): Int
    ensure result == 0
= wrapping_add_raw(1, 2)
""",
            "caller", 2, "backend-provided implementation of wrapping_add_raw cannot be verified",
        )
        check(
            plum, source, """let other (n: Int): Int = n
let caller (n: Int): Int = { let f = |k: Int| other(k); f(n) }
""",
            "caller", 2, "expression type outside the verification subset",
        )

        module = source.parent / "number"
        module.mkdir()
        (module / "main.plum").write_text(step.replace("let increment", "pub let increment"), encoding="utf-8")
        source.write_text(
            """use number as num;
let caller (n: Int): Int
    require n < 9223372036854775807
    ensure result > n
= num.increment(n)
""",
            encoding="utf-8",
        )
        project = ["verify", str(source.parent), "--function"]
        check_command(plum, project + ["caller"], 0, "verified caller")
        check_command(plum, project + ["number.increment"], 0, "verified number.increment")
        check_command(plum, project + ["missing"], 2, "no function named missing")
        check_command(plum, ["verify"], 2, "usage: plum verify <file-or-project> --function <name>")
        withdraw = Path(__file__).resolve().parents[1] / "examples/contracts/main.plum"
        check_command(plum, ["verify", str(withdraw.parent), "--function", "withdraw"], 0, "verified withdraw")
        unguarded = withdraw.read_text(encoding="utf-8").replace(
            '    require amount <= account.balance : "insufficient funds"\n', ""
        )
        check(
            plum, source, unguarded, "withdraw", 1,
            "withdraw: checked arithmetic in function body",
            "counterexample: account = Account { balance: ",
        )
        check(
            plum, source, """struct Pair[T] { first: T, second: Bool }
let update (p: Pair[Int]) (n: Int): Pair[Int]
    ensure result.first == n && result.second == p.second
= Pair { first: n, ..p }
let call_update (flag: Bool) (n: Int): Int
    ensure result == n
= match update(Pair { second: flag, first: 0 }, n) {
    Pair { first: value, second: _ } => value,
}
""", "call_update", 0, "verified call_update",
        )
        check(
            plum, source, """let pick (n: Int): Option[Int]
    ensure match result { Some(value) => value >= 0, None => n < 0 }
= if n >= 0 { Some(n) } else { None }
let read (n: Int): Int
    ensure result >= 0
= match pick(n) { Some(value) => value, None => 0 }
""", "read", 0, "verified read",
        )
        check(
            plum, source, """let guarded (value: Option[Int]): Int
    ensure result == 0
= match value {
    Some(n) if n != 0 => 0 / n,
    Some(_) => 0,
    None => 0,
}
""", "guarded", 0, "verified guarded",
        )
        check(
            plum, source, """let unsafe_guard (value: Option[Int]): Int
= match value {
    Some(n) if 0 / n == 0 => n,
    Some(_) => 0,
    None => 0,
}
""", "unsafe_guard", 1, "checked arithmetic in function body", "counterexample: value = Some(0)",
        )
        # Scalar matches can type-check without being exhaustive. The
        # verifier must find the missing path; newer compilers already
        # reject corresponding missing arms for Option and Result.
        check(
            plum, source, """let missing_arm (value: Int): Int
= match value { 0 => 0 }
""", "missing_arm", 1, "match may fall through without an arm", "counterexample: value = ",
        )
        check(
            plum, source, """let status (n: Int): Result[Int, String]
    ensure match result {
        Ok(value) => value == n && n >= 0,
        Err(message) => n < 0 && message == "invalid π",
    }
= if n >= 0 { Ok(n) } else { Err("invalid π") }
let read (n: Int): Int
    ensure result >= 0
= match status(n) { Ok(value) => value, Err(_) => 0 }
""", "read", 0, "verified read",
        )
        check(
            plum, source, r"""let literal (s: String): Bool
    require s == "a\x00\\\"π"
    ensure result
= match s { "a\x00\\\"π" => true, _ => false }
""",
            "literal", 0, "verified literal",
        )
        check(
            plum, source, """let merge (value: Result[Int, Int]): Int
    ensure result == match value { Ok(n) => n, Err(n) => n }
= match value { Ok(n) | Err(n) => n }
""", "merge", 0, "verified merge",
        )
        check(
            plum, source, """let nonnegative (value: Result[Option[Int], Bool]): Int
    ensure result >= 0
= match value { Ok(Some(n)) => n, Ok(None) => 0, Err(_) => 0 }
""", "nonnegative", 1, "counterexample: value = Ok(Some(-",
        )
        check(
            plum, source, """let make (value: Bool): Option[Unit]
    ensure match result { Some(()) => true, None => false }
= Some(())
""", "make", 0, "verified make",
        )
        check(
            plum, source, """struct Loop { next: Option[Loop] }
let recursive_value (value: Loop): Bool = true
""", "recursive_value", 2, "unsupported verification parameter type Loop",
        )
    print("verify-check: arithmetic, calls, structs, Option, Result, match, and CLI checks passed")


if __name__ == "__main__":
    main()
