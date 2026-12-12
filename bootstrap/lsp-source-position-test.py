#!/usr/bin/env python3
"""Source offsets survive LF, CR, CRLF, and mixed document line endings."""
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from lsp_test_support import native_path

# The lifecycle harness owns the framed client and snapshot cleanup checks.

spec = importlib.util.spec_from_file_location("snapshot", Path(__file__).with_name("lsp-snapshot-test.py"))
snapshot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshot)
Client = snapshot.Client
uri = snapshot.uri


def check(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-source-positions-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        lines = ["// a comment before the code", "let number (): Int = {",
                 "    let value = 7;", "    value", "}",
                 "let main (): Unit = println(number().to_string())", ""]
        client = Client(compiler, scratch)
        try:
            client.request("initialize")
            for endings in [["\n"] * 6, ["\r"] * 6, ["\r\n"] * 6,
                            ["\r\n", "\r", "\n", "\r", "\r\n", "\n"]]:
                text = "".join(line + ending for line, ending in zip(lines, endings))
                # write_bytes avoids Python's/platform's newline translation.
                path.write_bytes(text.encode())
                client.notify("didOpen", path, text)
                params = {"textDocument": {"uri": uri(path)},
                          "position": {"line": 3, "character": 7}}
                name_range = {"start": {"line": 3, "character": 4},
                              "end": {"line": 3, "character": 9}}
                hover = client.request("textDocument/hover", params)
                assert hover is not None and "Int" in hover["contents"]["value"], (endings, hover)
                assert hover["range"] == name_range, (endings, hover)
                definition = client.request("textDocument/definition", params)
                assert definition["range"] == {
                    "start": {"line": 2, "character": 8},
                    "end": {"line": 2, "character": 13}}, (endings, definition)
                selection = client.request("textDocument/selectionRange", {
                    "textDocument": {"uri": uri(path)}, "positions": [params["position"]]})
                assert selection[0]["range"] == name_range, (endings, selection)
                completions = client.request("textDocument/completion", params)
                assert any(item["label"] == "value" for item in completions["items"]), completions

                ir = subprocess.run([compiler, "emit-llvm", str(project)],
                                    capture_output=True, timeout=60)
                assert ir.returncode == 0, ir.stderr.decode()
                # Block functions currently anchor at the final expression.
                assert re.search(rb'DISubprogram\(name: "number",[^\r\n]*line: 4,', ir.stdout), endings
                assert re.search(rb'DISubprogram\(name: "main",[^\r\n]*line: 6,', ir.stdout), endings
                assert b"DILocation(line: 3," in ir.stdout, endings
                assert b"DILocation(line: 4," in ir.stdout, endings

                broken = text.replace("    value", "    missing")
                before = len(client.notifications)
                client.notify("didChange", path, broken)
                client.request("textDocument/formatting")  # Drain the diagnostic notification.
                diagnostics = [m["params"]["diagnostics"] for m in client.notifications[before:]
                               if m.get("method") == "textDocument/publishDiagnostics"]
                assert diagnostics and diagnostics[-1], (endings, diagnostics)
                assert diagnostics[-1][0]["range"]["start"] == {
                    "line": 3, "character": 4}, (endings, diagnostics)
                path.write_bytes(broken.encode())
                error = subprocess.run([compiler, "check", str(project)], capture_output=True, timeout=60)
                assert error.returncode != 0
                # Windows may translate the compiler's output newlines.
                diagnostic = (error.stdout + error.stderr).replace(b"\r\n", b"\n")
                assert b"main.plum:4:5" in diagnostic, diagnostic
                assert b"4 |     missing\n" in diagnostic, diagnostic
                assert b"\r" not in diagnostic, diagnostic
                client.notify("didClose", path)

            broken = ("let demo (): Result[Int, String] =\n"
                      "    Result.add_then(Ok(1), |n| Ok(n))\n")
            fixed = broken.replace("add_then", "and_then")
            path.write_text(fixed)
            client.notify("didOpen", path, broken)
            client.request("textDocument/formatting")
            report = client.notifications[-1]["params"]
            assert report["uri"] == uri(path), report
            [diagnostic] = report["diagnostics"]
            assert diagnostic["range"] == {
                "start": {"line": 1, "character": 11},
                "end": {"line": 1, "character": 19},
            }, diagnostic
            assert diagnostic["message"] == "`Result` has no associated function `add_then`", diagnostic

            client.notify("didChange", path, fixed)
            client.request("textDocument/formatting")
            assert client.notifications[-1]["params"]["diagnostics"] == [], client.notifications[-1]

            broken = ("let parse (text: String): Array[String] = String.lines(text)\n"
                      "let demo (input: Result[String, String]): Result[Array[String], String] =\n"
                      "    input |> Result.and_then(_, parse)\n")
            client.notify("didChange", path, broken)
            client.request("textDocument/formatting")
            report = client.notifications[-1]["params"]
            assert report["uri"] == uri(path), report
            [diagnostic] = report["diagnostics"]
            assert diagnostic["range"] == {
                "start": {"line": 2, "character": 32},
                "end": {"line": 2, "character": 37},
            }, diagnostic
            assert diagnostic["message"] == (
                "`Result.and_then` expects a callback that returns a `Result`, "
                "but this callback returns `Array[String]`"
            ), diagnostic
            assert diagnostic["code"] == "CALLBACK_RETURN_TYPE_MISMATCH", diagnostic
            assert diagnostic["data"]["argument"] == 2, diagnostic
            assert diagnostic["data"]["expected"].startswith("Result["), diagnostic
            assert diagnostic["data"]["actual"] == "Array[String]", diagnostic

            fixed = broken.replace("Result.and_then", "Result.map")
            client.notify("didChange", path, fixed)
            client.request("textDocument/formatting")
            assert client.notifications[-1]["params"]["diagnostics"] == [], client.notifications[-1]

            # The same diagnostic applies to callers outside the prelude.
            # An astral character before the callback distinguishes UTF-16
            # positions from the scalar offsets used by the compiler.
            generic = ('let render (n: Int): String = "bad"\r\n'
                       'let apply_predicate (f: (Int) -> Bool): Bool = f(1)\r\n'
                       'let demo (): Bool = { let label = "é😀"; apply_predicate(render) }\r\n')
            client.notify("didChange", path, generic)
            client.request("textDocument/formatting")
            [diagnostic] = client.notifications[-1]["params"]["diagnostics"]
            prefix = generic.splitlines()[2].split("render")[0]
            col = len(prefix.encode("utf-16-le")) // 2
            assert diagnostic["range"] == {
                "start": {"line": 2, "character": col},
                "end": {"line": 2, "character": col + len("render")},
            }, diagnostic
            assert diagnostic["code"] == "CALLBACK_RETURN_TYPE_MISMATCH", diagnostic
            assert diagnostic["data"] == {"argument": 1, "expected": "Bool", "actual": "String"}, diagnostic
            assert diagnostic["message"] == (
                "`apply_predicate` expects a callback that returns `Bool`, "
                "but this callback returns `String`"
            ), diagnostic

            # The worker supplies the exact unconverted range and typed data.
            path.write_bytes(generic.encode())
            with_code = check_report(compiler, path, 2)
            assert with_code["schema"] == 1, with_code
            [reported] = with_code["diagnostics"]
            start = generic.rindex("render")
            location = reported["location"]
            report_path = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
            assert report_path.endswith(b"/project/main.plum"), reported
            assert (location["start"], location["end"]) == (start, start + len("render")), reported
            assert reported["code"] == diagnostic["code"] and reported["data"] == diagnostic["data"], reported

            wrong_parameter = generic.replace('(n: Int): String = "bad"', '(n: String): Bool = true')
            client.notify("didChange", path, wrong_parameter)
            client.request("textDocument/formatting")
            [parameter_error] = client.notifications[-1]["params"]["diagnostics"]
            assert parameter_error["code"] == "TYPE_ERROR", parameter_error

            path.write_bytes(generic.replace(': String = "bad"', ': Bool = true').encode())
            assert check_report(compiler, path, 0) == {"schema": 1, "diagnostics": []}

            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()
    check_syntax_diagnostics(compiler)
    check_type_diagnostics(compiler)
    print("source positions across line endings: ok")


def check_type_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-type-diagnostics-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        both = ('let count (): Int = "bad"\n'
                'enum State { Ready, Done, Busy }\n'
                'let score (state: State): Int = {\n'
                '    let label = "é😀"; match state {\n'
                '        Ready => 1\n'
                '    }\n'
                '}\n')
        missing = both.replace('"bad"', '0')
        clean = missing.replace('Ready => 1', 'Ready => 1, Done => 2, Busy => 3')
        path.write_text(clean)
        client = Client(compiler, scratch)
        try:
            client.request("initialize")
            client.notify("didOpen", path, clean)
            cases = (
                (both, "RETURN_TYPE_MISMATCH", {"expected": "Int", "actual": "String"},
                 "function count: declared return type Int doesn't match body type String (String != Int)",
                 '"bad"'),
                (missing, "NON_EXHAUSTIVE_MATCH", {"missingVariants": ["Done", "Busy"]},
                 "match is not exhaustive — missing variant(s): Done, Busy",
                 'match state {\n        Ready => 1\n    }'),
            )
            for source, code, data, message, expression in cases:
                start = source.index(expression)
                end = start + len(expression)
                def position(offset):
                    prefix = source[:offset]
                    line = prefix.count("\n")
                    col = len(prefix.rsplit("\n", 1)[-1].encode("utf-16-le")) // 2
                    return {"line": line, "character": col}

                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert (editor.get("code"), editor.get("data"), editor["message"]) == (code, data, message), editor
                assert editor["range"] == {"start": position(start), "end": position(end)}, editor
                assert path.read_text() == clean

                path.write_bytes(source.encode())
                expected = check_report(compiler, path, 2)
                [worker] = expected["diagnostics"]
                assert (worker.get("code"), worker.get("data"), worker["message"]) == (code, data, message), worker
                location = worker["location"]
                assert (location["start"], location["end"]) == (start, end), worker
                assert cli_json_report(compiler, 1, native_path(path), "--diagnostics=json") == expected
                [project_error] = cli_json_report(
                    compiler, 1, "--diagnostics=json", native_path(project)
                )["diagnostics"]
                for field in ("code", "data", "message"):
                    assert project_error[field] == worker[field], project_error
                project_location = project_error["location"]
                assert (project_location["start"], project_location["end"]) == (start, end), project_error
                project_path = bytes.fromhex(project_location["pathHex"]).replace(b"\\", b"/")
                assert project_path.endswith(b"/project/main.plum"), project_error
                path.write_text(clean)

            empty = {"schema": 1, "diagnostics": []}
            assert cli_json_report(compiler, 0, native_path(path), "--diagnostics=json") == empty
            assert cli_json_report(compiler, 0, "--diagnostics=json", cwd=project) == empty
            client.notify("didChange", path, clean)
            client.request("textDocument/formatting")
            assert client.notifications[-1]["params"]["diagnostics"] == []
            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()


def check_syntax_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-syntax-diagnostics-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        clean = "let demo (): Unit = ()\n"
        path.write_bytes(clean.encode())
        client = Client(compiler, scratch)
        try:
            client.request("initialize")
            client.notify("didOpen", path, clean)
            cases = (
                ('// a CRLF line\r\nlet demo (): Unit = { let label = "é😀"; ` }\r\n', '`',
                 "LEX_ERROR", "unexpected character"),
                ('let demo (): String = "é😀${1 + `}"\r\n', '`',
                 "LEX_ERROR", "unexpected character"),
                ('let true = 1\n', 'true', "PARSE_ERROR", "expected an identifier"),
                ('let demo (): Int =', '', "PARSE_ERROR", "expected an expression"),
            )
            for source, token, code, message in cases:
                start = source.index(token) if token else len(source)
                end = start + len(token)
                prefix = source[:start]
                line = prefix.count("\n")
                col = len(prefix.rsplit("\n", 1)[-1].encode("utf-16-le")) // 2
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                published = client.notifications[-1]["params"]
                assert published["uri"] == uri(path), published
                [diagnostic] = published["diagnostics"]
                assert diagnostic.get("code") == code and message in diagnostic["message"], diagnostic
                assert diagnostic["range"] == {
                    "start": {"line": line, "character": col},
                    "end": {"line": line, "character": col + len(token)},
                }, diagnostic
                assert path.read_bytes() == clean.encode()

                path.write_bytes(source.encode())
                [reported] = check_report(compiler, path, 2)["diagnostics"]
                location = reported["location"]
                assert reported["code"] == code and reported["message"] == diagnostic["message"], reported
                assert (location["start"], location["end"]) == (start, end), reported
                path.write_bytes(clean.encode())

            client.notify("didChange", path, clean)
            client.request("textDocument/formatting")
            assert client.notifications[-1]["params"]["diagnostics"] == []
            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()


def check_report(compiler, path, exit_code):
    args = ["__check_diagnostics", native_path(path)]
    body = json.dumps([arg.encode().hex() for arg in args]).encode()
    frame = b"Content-Length: %d\r\n\r\n" % len(body) + body
    result = subprocess.run([compiler, "__lsp_command"], input=frame, capture_output=True, timeout=60)
    assert result.returncode == exit_code, result
    return json.loads(result.stdout)


def cli_json_report(compiler, exit_code, *args, cwd=None):
    compiler = native_path(Path(compiler).absolute())
    result = subprocess.run([compiler, "check", *args], cwd=cwd, capture_output=True, timeout=60)
    assert result.returncode == exit_code and result.stderr == b"", result
    return json.loads(result.stdout)


if __name__ == "__main__":
    check(sys.argv[1])
