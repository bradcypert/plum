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


def diagnostic_position(source, offset):
    prefix = source[:offset]
    line = prefix.count("\n")
    col = len(prefix.rsplit("\n", 1)[-1].encode("utf-16-le")) // 2
    return {"line": line, "character": col}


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

            member = "enum E { alpha, Beta }\nlet demo () = E.add_then(1)\n"
            client.notify("didChange", path, member)
            client.request("textDocument/formatting")
            [diagnostic] = client.notifications[-1]["params"]["diagnostics"]
            assert diagnostic["code"] == "TYPE_ERROR", diagnostic
            assert diagnostic["message"] == "`E` has no associated function `add_then`", diagnostic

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
            assert parameter_error["code"] == "ARGUMENT_TYPE_MISMATCH", parameter_error
            assert parameter_error["data"]["argument"] == 1, parameter_error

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
    check_argument_diagnostics(compiler)
    check_call_arity_diagnostics(compiler)
    check_variant_arity_diagnostics(compiler)
    check_variant_payload_type_diagnostics(compiler)
    check_type_arity_diagnostics(compiler)
    check_ambiguous_type_names(compiler)
    check_ambiguous_type_choices(compiler)
    check_private_type_diagnostics(compiler)
    check_identifier_diagnostics(compiler)
    check_unresolved_type_annotations(compiler)
    check_field_update_conflicts(compiler)
    check_field_type_diagnostics(compiler)
    check_invalid_field_update_paths(compiler)
    check_private_field_diagnostics(compiler)
    check_missing_struct_fields(compiler)
    check_duplicate_declarations(compiler)
    check_match_quick_fixes(compiler)
    print("source positions across line endings: ok")


def check_argument_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-argument-diagnostics-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        library = root / "dependency" / "library"
        project.mkdir()
        library.mkdir(parents=True)
        scratch.mkdir()
        path, declaration = project / "main.plum", library / "main.plum"
        library_source = 'pub let same[T] (first: T) (second: T): T = first\r\n'
        clean = "let main (): Unit = ()\n"
        (project / "plum.pkg").write_text(
            'Package { name: "app", deps: [Dep { name: "library", path: "../dependency" }] }'
        )
        (library.parent / "plum.pkg").write_text('Package { name: "library" }')
        declaration.write_bytes(library_source.encode())
        path.write_text(clean)
        client = Client(compiler, scratch)

        cases = (
            ('let repeat (n: Int): Int = n\r\n'
             'let demo (): Int = { let emoji = "😀"; repeat("three".concat("!")) }\r\n',
             '"three".concat("!")', "n: Int", path, 1, "Int", "String"),
            ('use library as lib;\r\nlet demo (): Int = lib.same(1, "bad")\r\n',
             '"bad"', "second: T", declaration, 2, "Int", "String"),
            ('let repeat (n: Int) (count: Int): Int = n\n'
             'let demo (): (Int) -> Int = repeat("three")\n',
             '"three"', "n: Int", path, 1, "Int", "String"),
            ('let repeat (n: Int) (count: Int): Int = n\n'
             'let demo (): Int = repeat(1)("three")\n',
             '"three"', "count: Int", path, 1, "Int", "String"),
            ('let repeat (n: Int): Int = n\nlet demo (): Int = "three" |> repeat(_)\n',
             '"three"', "n: Int", path, 1, "Int", "String"),
            ('let demo (f: (Int) -> Int): Int = f("three")\n',
             '"three"', None, None, 1, "Int", "String"),
            ('let demo (): Int = (|amount| amount + 1)("three")\n',
             '"three"', "amount", path, 1, "Int", "String"),
            ('struct Box { value: Int }\nlet Box.plus (b: Box) (n: Int): Int = b.value + n\n'
             'let demo (box: Box): Int = box.plus("three")\n',
             '"three"', "n: Int", path, 2, "Int", "String"),
            ('struct Box { value: Int }\nlet Box.plus (b: Int) (n: Int): Int = b + n\n'
             'let demo (): Int = (Box { value: 42 }).plus(1)\n',
             '(Box { value: 42 })', "b: Int", path, 1, "Int", "Box"),
            ('struct Box { value: Int }\nlet Box.plus (b: Int) (n: Int): Int = b + n\n'
             'let demo (): Int = 1 |> (Box { value: 42 }).plus\n',
             '(Box { value: 42 })', "b: Int", path, 1, "Int", "Box"),
            ('extern "C" { fn native(value: Int) -> Int; }\n'
             'let demo (): Int = unsafe { native("three") }\n',
             '"three"', "value: Int", path, 1, "Int", "String"),
            ('let demo (): String = "abc".replace("a", 42)\n',
             '42', None, None, 3, "String", "Int"),
            ('let demo (r: Ref[Int]): Unit = r.set("three")\n',
             '"three"', None, None, 2, "Int", "String"),
            ('let demo (r: Ref[Array[U8]]): Unit = r.set(["bad"])\n',
             '["bad"]', None, None, 2, "Array[U8]", "Array[String]"),
            ('let demo (): Int = Array.fold([1], "bad", |a, b| a + b)\n',
             '"bad"', None, None, 2, "Int", "String"),
            ('let take (values: Array[U8]): Int = 0\nlet demo (): Int = take(["bad"])\n',
             '["bad"]', "values: Array[U8]", path, 1, "Array[U8]", "Array[String]"),
            ('let take (values: Array[U8]): Int = 0\n'
             'let demo (): Int = take(if true { ["bad"] } else { ["also"] })\n',
             'if true { ["bad"] } else { ["also"] }', "values: Array[U8]", path, 1,
             "Array[U8]", "Array[String]"),
        )
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            for source, argument, parameter, target, index, expected, actual in cases:
                start = source.index(argument)
                end = start + len(argument)
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert editor["code"] == "ARGUMENT_TYPE_MISMATCH", editor
                assert editor["data"] == {"argument": index, "expected": expected, "actual": actual}, editor
                assert editor["range"] == {"start": diagnostic_position(source, start),
                                           "end": diagnostic_position(source, end)}, editor
                assert path.read_text() == clean

                path.write_bytes(source.encode())
                [worker] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_text(clean)
                for field in ("code", "message", "data"):
                    assert editor[field] == worker[field], worker
                assert (worker["location"]["start"], worker["location"]["end"]) == (start, end), worker

                if parameter is None:
                    assert "related" not in worker and "relatedInformation" not in editor, (worker, editor)
                else:
                    defining_source = source if target == path else library_source
                    param_start = defining_source.index(parameter)
                    param_end = param_start + len(parameter)
                    [note] = worker["related"]
                    location = note["location"]
                    actual_path = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
                    assert actual_path.endswith(b"/" + target.relative_to(root).as_posix().encode()), note
                    assert (location["start"], location["end"]) == (param_start, param_end), note
                    assert editor["relatedInformation"] == [{
                        "message": "Parameter declared here",
                        "location": {"uri": uri(target), "range": {
                            "start": diagnostic_position(defining_source, param_start),
                            "end": diagnostic_position(defining_source, param_end),
                        }},
                    }], editor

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


def check_field_type_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-field-types-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        library = root / "dependency" / "model"
        project.mkdir()
        library.mkdir(parents=True)
        scratch.mkdir()
        path, declaration = project / "main.plum", library / "main.plum"
        model = "pub struct Box[T] { pub value: T }\r\n"
        clean = ("struct Box[T] { value: T }\n"
                 "struct Context { box: Box[Int] }\n"
                 "let extract (base: Context): Int = base.box.value\n"
                 "let use_pair[T] (pair: (U8, T, (T) -> Int)): Unit = ()\n"
                 "let main (): Unit = { let update = |base| Box { value: extract(base), ..base.box }; "
                 "let result = update(Context { box: Box { value: 1 } }); "
                 "use_pair((1, result, |p| p.value)) }\n")
        (project / "plum.pkg").write_text(
            'Package { name: "app", deps: [Dep { name: "model", path: "../dependency" }] }'
        )
        (library.parent / "plum.pkg").write_text('Package { name: "model" }')
        declaration.write_bytes(model.encode())
        path.write_text(clean)

        cases = (
            ('struct Profile { name: String }\r\n'
             'let demo (): Profile = { let emoji = "😀"; Profile { name: (41 + 1) } }\r\n',
             "(41 + 1)", "name", "String", "Int", "String", path),
            ('struct Profile { name: String }\n'
             'let demo (base: Profile): Profile = { let name = 42; Profile { name, ..base } }\n',
             "name", "name", "String", "Int", "String", path),
            ('use model as m;\nstruct User { profile: m.Box[String] }\n'
             'let demo (base: User): User = User { profile.value: { let n = 41; n + 1 }, ..base }\n',
             "{ let n = 41; n + 1 }", "profile.value", "String", "Int", "T", declaration),
            ('struct Packet { payload: Array[U8] }\n'
             'let demo (): Packet = Packet { payload: ["bad"] }\n',
             '["bad"]', "payload", "Array[U8]", "Array[String]", "Array[U8]", path),
            ('struct Packet { payload: Array[Array[U8]] }\n'
             'let demo (): Packet = Packet { payload: [[], ["bad"]] }\n',
             '[[], ["bad"]]', "payload", "Array[Array[U8]]", "Array[Array[String]]", "Array[Array[U8]]", path),
            ('struct Packet { version: U8 }\nlet version (): String = "bad"\n'
             'let demo (base: Packet): Packet = Packet { version: version(), ..base }\n',
             "version()", "version", "U8", "String", "U8", path),
            ('struct Packet { encode: (U8) -> U8 }\n'
             'let demo (): Packet = Packet { encode: |n| n.to_string() }\n',
             "|n| n.to_string()", "encode", "(U8) -> U8", "(U8) -> String", "(U8) -> U8", path),
            ('struct Packet { version: U8 }\n'
             'let demo (n: Int): Packet = Packet { version: 1 + n }\n',
             "1 + n", "version", "U8", "Int", "U8", path),
            ('struct Packet { version: I8 }\n'
             'let demo (n: Int): Packet = Packet { version: -n }\n',
             "-n", "version", "I8", "Int", "I8", path),
            ('struct Packet { version: U8 }\n'
             'let demo (): Packet = Packet { version: (|n| n.to_string())(1) }\n',
             "(|n| n.to_string())(1)", "version", "U8", "String", "U8", path),
            ('use model as m;\nlet demo (): m.Box[String] = m.Box { value: 42 }\n',
             "42", "value", "String", "Int", "T", declaration),
            ('use model as m;\n'
             'let demo (base: m.Box[String]): Unit = { let bad = m.Box { value: 42, ..base }; () }\n',
             "42", "value", "String", "Int", "T", declaration),
            ('use model as m;\nstruct User[T] { profile: m.Box[T] }\n'
             'let demo (base: User[String]): Unit = { let bad = User { profile . value: 42, ..base }; () }\n',
             "42", "profile.value", "String", "Int", "T", declaration),
            ('use model as m;\nstruct User[T] { profile: m.Box[T] }\n'
             'let base (): User[String] = User { profile: m.Box { value: "Ada" } }\n'
             'let demo (): Unit = { let bad = User { profile.value: 42, ..base() }; () }\n',
             "42", "profile.value", "String", "Int", "T", declaration),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
            for source, value, field, expected, actual, annotation, target in cases:
                start = source.rindex(value)
                end = start + len(value)
                defining_source = source if target == path else model
                annotation_start = (source.index(annotation) if target == path
                                    else model.rindex(annotation))
                annotation_end = annotation_start + len(annotation)
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert editor["code"] == "FIELD_TYPE_MISMATCH", editor
                assert editor["data"] == {"path": field, "expected": expected, "actual": actual}, editor
                assert editor["range"] == {"start": diagnostic_position(source, start),
                                           "end": diagnostic_position(source, end)}, editor
                assert editor["relatedInformation"] == [{
                    "message": "Field type declared here",
                    "location": {"uri": uri(target), "range": {
                        "start": diagnostic_position(defining_source, annotation_start),
                        "end": diagnostic_position(defining_source, annotation_end),
                    }},
                }], editor
                assert path.read_text() == clean

                path.write_bytes(source.encode())
                [worker] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_text(clean)
                for key in ("code", "message", "data"):
                    assert worker[key] == editor[key], worker
                assert (worker["location"]["start"], worker["location"]["end"]) == (start, end), worker
                [note] = worker["related"]
                assert note["message"] == "Field type declared here", note
                location = note["location"]
                actual_path = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
                assert actual_path.endswith(b"/" + target.relative_to(root).as_posix().encode()), note
                assert (location["start"], location["end"]) == (annotation_start, annotation_end), note

            source = ('struct Packet { version: U8 }\nlet version (number: U8): U8 = number\n'
                      'let demo (): Packet = Packet { version: version("bad") }\n')
            client.notify("didChange", path, source)
            client.request("textDocument/formatting")
            [inner] = client.notifications[-1]["params"]["diagnostics"]
            assert inner["code"] == "ARGUMENT_TYPE_MISMATCH", inner

            source = ('use model as m;\nlet base (): m.Box[String] = m.Box { value: "Ada" }\n'
                      'let demo (): m.Box[Int] = m.Box { value: 42, ..base() }\n')
            client.notify("didChange", path, source)
            client.request("textDocument/formatting")
            [invalid_spread] = client.notifications[-1]["params"]["diagnostics"]
            assert invalid_spread["message"].startswith("struct-literal '..' base:"), invalid_spread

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


def check_invalid_field_update_paths(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-invalid-field-update-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        library = root / "dependency" / "model"
        project.mkdir()
        library.mkdir(parents=True)
        scratch.mkdir()
        path, declaration = project / "main.plum", library / "main.plum"
        model = "pub struct Box[T] { pub value: T }\r\n"
        (project / "plum.pkg").write_text(
            'Package { name: "app", deps: [Dep { name: "model", path: "../dependency" }] }'
        )
        (library.parent / "plum.pkg").write_text('Package { name: "model" }')
        declaration.write_bytes(model.encode())
        types = "struct Name { name: String }\r\nstruct Profile { name: Name }\r\n"
        clean = types + 'let demo (base: Profile): Profile = Profile { name.name: "Ada", ..base }\r\n'
        path.write_bytes(clean.encode())
        cases = (
            (types + 'let demo (base: Profile): Profile = { let emoji = "😀"; '
             'Profile { name . name . first: "Ada", ..base } }\r\n',
             "name . first", "name.name.first", "name", "String", path, "has declared type `String`"),
            ('use model as m;\nstruct Profile { name: String }\n'
             'let demo (base: m.Box[Profile]): m.Box[Profile] = m.Box { value.name: "Ada", ..base }\n',
             "value.name", "value.name", "value", "T", declaration, "is declared as type parameter `T`"),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
            for source, failing, field_path, segment, declared_type, target, explanation in cases:
                start = source.index(failing)
                end = start + len(segment)
                defining_source = source if target == path else model
                annotation_start = defining_source.rindex(declared_type)
                annotation_end = annotation_start + len(declared_type)
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert editor["code"] == "INVALID_FIELD_UPDATE_PATH", editor
                assert explanation in editor["message"], editor
                assert editor["data"] == {
                    "path": field_path, "segment": segment, "declaredType": declared_type,
                }, editor
                assert editor["range"] == {
                    "start": diagnostic_position(source, start),
                    "end": diagnostic_position(source, end),
                }, editor
                assert editor["relatedInformation"] == [{
                    "message": "Field type declared here",
                    "location": {"uri": uri(target), "range": {
                        "start": diagnostic_position(defining_source, annotation_start),
                        "end": diagnostic_position(defining_source, annotation_end),
                    }},
                }], editor
                assert path.read_bytes() == clean.encode()

                path.write_bytes(source.encode())
                [worker] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                for key in ("code", "message", "data"):
                    assert worker[key] == editor[key], worker
                assert (worker["location"]["start"], worker["location"]["end"]) == (start, end), worker
                [note] = worker["related"]
                assert note["message"] == "Field type declared here", note
                location = note["location"]
                actual_path = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
                assert actual_path.endswith(b"/" + target.relative_to(root).as_posix().encode()), note
                assert (location["start"], location["end"]) == (annotation_start, annotation_end), note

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


def check_private_field_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-private-fields-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        library = root / "dependency" / "model"
        project.mkdir()
        library.mkdir(parents=True)
        scratch.mkdir()
        path, declaration = project / "main.plum", library / "main.plum"
        model = (
            "pub struct Profile[T] { pub name: T, secret: Int, compute: (Int) -> Int }\r\n"
            "pub struct User[T] { pub profile: Profile[T], private_profile: Profile[T] }\r\n"
            "pub struct Box[T] { hidden: T }\r\n"
            "let own (base: Profile[String]): Int = {\n"
            '    let built: Profile[String] = Profile { name: "Ada", secret: 1, compute: |n| n };\n'
            "    let edited = Profile { secret: 2, ..built };\n"
            "    let user: User[String] = User { profile: edited, private_profile: base };\n"
            "    let nested = User { profile.secret: 3, ..user };\n"
            "    match nested.profile { Profile { secret } => secret + base.secret }\n"
            "}\n"
            "let own_positional (base: Profile[String]): Int = match base { Profile(_, n, _) => n }\n"
        )
        (project / "plum.pkg").write_text(
            'Package { name: "app", deps: [Dep { name: "model", path: "../dependency" }] }'
        )
        (library.parent / "plum.pkg").write_text('Package { name: "model" }')
        declaration.write_bytes(model.encode())
        clean = "use model as m;\nlet demo (base: m.Profile[String]): String = base.name\n"
        path.write_bytes(clean.encode())
        profile, user = "model.Profile[String]", "model.User[String]"
        cases = (
            ('let demo (base: m.Profile[String]): Int = { let emoji = "😀"; base.secret }\r\n',
             "secret", "secret", profile, None),
            ('let demo (): m.Profile[String] = m.Profile { name: "Ada", secret: 42, compute: |n| n }\n',
             "secret", "secret", profile, None),
            ('let demo () = m.Box { hidden: "Ada" }\n',
             "hidden", "hidden", "model.Box[String]", None),
            ('let demo (base: m.Profile[String]): m.Profile[String] =\n'
             '    { let secret = 42; m.Profile { secret, ..base } }\n',
             "secret", "secret", profile, None),
            ('let demo (base: m.User[String]): m.User[String] = m.User { profile . secret: 42, ..base }\n',
             "secret", "secret", profile, "profile.secret"),
            ('let demo (base: m.User[String]): m.User[String] = m.User { private_profile.secret: 42, ..base }\n',
             "private_profile", "private_profile", user, "private_profile.secret"),
            ('let demo (base: m.User[String]): m.User[String] =\n'
             '    m.User { private_profile: base.profile, profile.name: "Ada", ..base }\n',
             "private_profile", "private_profile", user, None),
            ('let demo (base: m.Profile[String]): Int = match base { m.Profile { secret: n } => n }\n',
             "secret", "secret", profile, None),
            ('let demo (base: m.Profile[String]): Int = match base { Profile(_, n, _) => n }\n',
             "secret", "Profile", profile, None),
            ('let demo (base: m.Profile[String]): Int = base.compute(42)\n',
             "compute", "compute", profile, None),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
            for body, field, spelling, receiver, dotted_path in cases:
                source = "use model as m;\r\n" + body
                start = source.rindex(spelling)
                end = start + len(spelling)
                decl_start = model.index(f"{field}:")
                decl_end = decl_start + len(field)
                data = {"field": field, "receiverType": receiver, "declaringModule": "model"}
                if dotted_path is not None:
                    data["path"] = dotted_path
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert editor["code"] == "PRIVATE_FIELD", editor
                assert editor["data"] == data, editor
                assert editor["range"] == {
                    "start": diagnostic_position(source, start),
                    "end": diagnostic_position(source, end),
                }, editor
                message = f"Field `{field}` declared here"
                assert editor["relatedInformation"] == [{
                    "message": message,
                    "location": {"uri": uri(declaration), "range": {
                        "start": diagnostic_position(model, decl_start),
                        "end": diagnostic_position(model, decl_end),
                    }},
                }], editor
                assert path.read_bytes() == clean.encode()

                path.write_bytes(source.encode())
                [worker] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                for key in ("code", "message", "data"):
                    assert worker[key] == editor[key], worker
                assert (worker["location"]["start"], worker["location"]["end"]) == (start, end), worker
                [note] = worker["related"]
                location = note["location"]
                actual_path = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
                assert actual_path.endswith(b"/" + declaration.relative_to(root).as_posix().encode()), note
                assert note["message"] == message, note
                assert (location["start"], location["end"]) == (decl_start, decl_end), note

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


def check_missing_struct_fields(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-missing-struct-fields-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        library = root / "dependency" / "model"
        project.mkdir()
        library.mkdir(parents=True)
        scratch.mkdir()
        path, declaration = project / "main.plum", library / "main.plum"
        model = "pub struct Profile[T] { pub name: String, age: T }\r\n"
        (project / "plum.pkg").write_text(
            'Package { name: "app", deps: [Dep { name: "model", path: "../dependency" }] }'
        )
        (library.parent / "plum.pkg").write_text('Package { name: "model" }')
        declaration.write_bytes(model.encode())
        clean = ("struct Empty {}\n"
                 "struct Profile { name: String, age: Int }\n"
                 "struct User { profile: Profile, enabled: Bool }\n"
                 'let empty (): Empty = Empty {}\n'
                 'let full (age: Int): Profile = Profile { age, name: "Ada" }\n'
                 'let copy (base: Profile): Profile = Profile { ..base }\n'
                 'let update (base: Profile): Profile = Profile { name: "Ada", ..base }\n'
                 'let nested (base: User): User = User { profile.name: "Ada", ..base }\n')
        path.write_bytes(clean.encode())
        cases = (
            ('struct Profile { zone: Int, name: String, age: Int, active: Bool }\r\n'
             'let demo (name: String): Profile = { let emoji = "😀"; Profile { active: true, name, } }\r\n',
             "Profile { active: true, name, }", ["zone", "age"], path),
            ('struct Profile { zone: Int, age: Int }\nlet demo (): Profile = Profile {}\n',
             "Profile {}", ["zone", "age"], path),
            ('use model as m;\nlet demo (): m.Profile[U8] = m.Profile { name: "Ada" }\n',
             'm.Profile { name: "Ada" }', ["age"], declaration),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
            for source, literal, missing, target in cases:
                close = source.index(literal) + len(literal) - 1
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert editor["code"] == "MISSING_STRUCT_FIELDS", editor
                assert editor["data"] == {"missingFields": missing}, editor
                assert editor["range"] == {
                    "start": diagnostic_position(source, close),
                    "end": diagnostic_position(source, close + 1),
                }, editor
                assert path.read_bytes() == clean.encode()

                path.write_bytes(source.encode())
                [worker] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                for key in ("code", "message", "data"):
                    assert worker[key] == editor[key], worker
                assert (worker["location"]["start"], worker["location"]["end"]) == (close, close + 1), worker
                defining_source = source if target == path else model
                editor_notes = []
                assert len(worker["related"]) == len(missing), worker
                for field, note in zip(missing, worker["related"]):
                    start = defining_source.index(f"{field}:")
                    end = start + len(field)
                    message = f"Field `{field}` declared here"
                    location = note["location"]
                    actual_path = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
                    assert actual_path.endswith(b"/" + target.relative_to(root).as_posix().encode()), note
                    assert note["message"] == message, note
                    assert (location["start"], location["end"]) == (start, end), note
                    editor_notes.append({
                        "message": message,
                        "location": {"uri": uri(target), "range": {
                            "start": diagnostic_position(defining_source, start),
                            "end": diagnostic_position(defining_source, end),
                        }},
                    })
                assert editor["relatedInformation"] == editor_notes, editor

            source = ("struct Point { x: Int, y: Int }\n"
                      "struct Shape { point: Point, sides: Int }\n"
                      "let demo (point: Point): Shape = Shape { point.x: point, point.y: point }\n")
            client.notify("didChange", path, source)
            client.request("textDocument/formatting")
            [invalid_update] = client.notifications[-1]["params"]["diagnostics"]
            assert invalid_update["message"] == "a dotted struct update requires a `..` spread", invalid_update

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


def check_identifier_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-identifier-diagnostics-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        clean = "let main (): Unit = ()\r\n"
        path.write_bytes(clean.encode())
        sibling = project / "sibling"
        sibling.mkdir()
        (sibling / "sibling.plum").write_text(
            "pub let suggset (n: Int): Int = n\n"
            "let adjutx (n: Int): Int = n\n"
            "enum HiddenSignal { HiddenCase }\n"
            "pub enum Event[T] { Start(T), Stop }\n"
            "pub struct Card { pub name: String, naze: String, secret: String }\n"
            "pub struct Folder { pub card: Card }\n"
        )
        unresolved_names = (
            ('let demo (total: Int): Int = { let label = "😀"; total + totla }\r\n',
             "totla", "variable", "unbound variable: totla", ["total"]),
            ('let repeat (n: Int): Int = n\r\n'
             'let demo (): Int = { let label = "😀"; 1 + repeet(42) }\r\n',
             "repeet", "function", "unbound function: repeet", ["repeat"]),
            ('let demo (): Int = 42 |> repeet\n',
             "repeet", "function", "unbound function: repeet", []),
            ('let TOTAL: Int = 42\nlet demo (): Int = TOTLA\n',
             "TOTLA", "variable", "unbound variant/function: TOTLA", ["TOTAL"]),
            ('let Repeat (n: Int): Int = n\nlet demo (): Int = Repeet(42)\n',
             "Repeet", "function", "unbound variant/function: Repeet", ["Repeat"]),
            ('let demo (totals: Int) (costals: Int): Int = cotals\n',
             "cotals", "variable", "unbound variable: cotals", ["costals", "totals"]),
            ('let demo (zotals: Int) (totals: Int) (notals: Int) (costals: Int): Int = cotals\n',
             "cotals", "variable", "unbound variable: cotals", ["costals", "notals", "totals"]),
            ('let first: Int = globla\nlet global: Int = 42\n',
             "globla", "variable", "unbound variable: globla", []),
            ('let demo (): Int = { let ignored = { let balance = 41; balance }; balnace }\n',
             "balnace", "variable", "unbound variable: balnace", []),
            ('use sibling;\nlet demo (): Int = suggest(42)\n',
             "suggest", "function", "unbound function: suggest", []),
            ('use sibling;\nlet adjust (n: Int): Int = n\nlet demo (): Int = adjuts(42)\n',
             "adjuts", "function", "unbound function: adjuts", ["adjust"]),
            ('let transform (n: Int): Int = n\n'
             'let demo (transform: Int): Int = tranfsorm(42)\n',
             "tranfsorm", "function", "unbound function: tranfsorm", []),
            ('let demo (total: Int): Int = { let total = total + 1; totla }\n',
             "totla", "variable", "unbound variable: totla", ["total"]),
            ('let demo (apply: (Int) -> Int): Int = aapply(42)\n',
             "aapply", "function", "unbound function: aapply", ["apply"]),
            ('let demo (): Unit = priintln("hello")\n',
             "priintln", "function", "unbound function: priintln", ["println"]),
            ('enum Signal { Waiting }\nlet demo () = Waiitng\n',
             "Waiitng", "variable", "unbound variant/function: Waiitng", ["Waiting"]),
            ('enum Choice { Alpha }\nlet demo (): Int = { let x: Choice = { let y: Int = Lost; y }; 0 }\n',
             "Lost", "variable", "unbound variant/function: Lost", []),
            ('enum Choice { Alpha }\nlet demo (): Choice = { let y: Int = Lost; y }\n',
             "Lost", "variable", "unbound variant/function: Lost", []),
            ('use sibling;\nlet demo () = HiddneCase\n',
             "HiddneCase", "variable", "unbound variant/function: HiddneCase", []),
            ('enum Left { Collision }\nenum Right { Collision }\nlet demo () = Collisoin\n',
             "Collisoin", "variable", "unbound variant/function: Collisoin", []),
            ('extern "C" { fn ref(value: Int) -> Int; }\nlet demo (): Int = reff(42)\n',
             "reff", "function", "unbound function: reff", []),
            ('extern "C" { fn ref(value: Int) -> Int; }\nlet demo (): Int = unsafe { reff(42) }\n',
             "reff", "function", "unbound function: reff", ["ref"]),
            ('let follow (n: Int): Int = n\nlet demo (): Int = fololw(3, 4)\n',
             "fololw", "function", "unbound function: fololw", []),
            ('let hello (): Int = 42\nlet demo (): Int = helo()\n',
             "helo", "function", "unbound function: helo", ["hello"]),
            ('let sum_two (a: Int) (b: Int): Int = a + b\n'
             'let demo (): (Int) -> Int = sum_tow(42)\n',
             "sum_tow", "function", "unbound function: sum_tow", ["sum_two"]),
            ('let Nete (n: Int): Int = n\nlet demo (): Int = Net(42)\n',
             "Net", "function", "unbound variant/function: Net -- `Net` is a standard library "
             "module; add `use Net;` to this file", ["Nete"]),
        )
        field_reads = (
            ('struct User { name: String }\r\nstruct Other { naze: String }\r\n'
             'let demo (user: User): String = { let label = "😀 nane"; user.nane }\r\n',
             "nane", "User", ["name"]),
            ('struct User { naze: String, name: String }\n'
             'let demo (user: User): String = user.nane\n',
             "nane", "User", ["name", "naze"]),
            ('use sibling as cards;\nlet demo (card: cards.Card): String = card.nane\n',
             "nane", "sibling.Card", ["name"]),
            ('use sibling;\nlet demo (card: sibling.Card): String = card.sercet\n',
             "sercet", "sibling.Card", []),
            ('struct Box[T] { value: T }\nstruct Outer { box: Box[Int] }\n'
             'let demo (outer: Outer): Int = outer.box.vaule\n',
             "vaule", "Box[Int]", ["value"]),
        )
        user = "struct User { name: String }\n"
        field_labels = (
            (user.replace("\n", "\r\n") +
             'let demo (): User = { let label = "😀"; User { nmae: "Ada" } }\r\n',
             'nmae: "Ada"', "nmae", "User", ["name"], ""),
            (user + 'let demo (nmae: String): User = User { nmae }\n',
             "nmae }", "nmae", "User", ["name"], ": nmae"),
            (user + 'let demo (nmae: String): User = User { nmae: nmae }\n',
             "nmae: nmae", "nmae", "User", ["name"], ""),
            (user + 'let demo (base: User) (nmae: String): User = User { nmae, ..base }\n',
             "nmae, ..base", "nmae", "User", ["name"], ": nmae"),
            ('struct Box[T] { value: T }\n'
             'let demo (base: Box[U8]): Box[U8] = { let box: Box[U8] = Box { vaule: 1, ..base }; box }\n',
             "vaule: 1", "vaule", "Box[U8]", ["value"], ""),
            ('struct Box[T] { value: T }\n'
             'let demo (base: Box[Int]): Unit = { let box = Box { vaule: 1, ..base }; () }\n',
             "vaule: 1", "vaule", "Box[Int]", ["value"], ""),
            (user + 'let demo (base: User): User = User { nmae: "Ada", name: "Al", ..base }\n',
             'nmae: "Ada"', "nmae", "User", [], ""),
            (user + 'let demo (value: User): String = match value { User { nmae: x } => x, }\n',
             "nmae: x", "nmae", "User", ["name"], ""),
            (user + 'let demo (value: User): String = match value { User { nmae } => nmae, }\n',
             "nmae }", "nmae", "User", ["name"], ": nmae"),
            ('struct Src { Nmae: String }\nstruct User { Name: String }\n'
             'let demo (source: Src): User = match source { Src { Nmae } => User { Nmae }, }\n',
             "Nmae },", "Nmae", "User", ["Name"], ": Nmae"),
            ('struct User { Name: String }\n'
             'let demo (value: User): String = match value { User { Nmae } => Nmae, }\n',
             "Nmae }", "Nmae", "User", ["Name"], None),
            (user + 'let demo (value: User): String = match value { User { name: x, nmae } => x, }\n',
             "nmae }", "nmae", "User", [], ""),
            ("use sibling;\n"
             "let demo (card: sibling.Card): String = match card { sibling.Card { sercet, .. } => sercet, }\n",
             "sercet, ..", "sercet", "sibling.Card", [], ""),
            ('struct User { naze: String, name: String }\n'
             'let demo (value: User): String = match value { User { nane, .. } => nane, }\n',
             "nane, ..", "nane", "User", ["name", "naze"], ""),
        )

        def field_case(source, start, name, receiver, suggestions, suffix=""):
            struct = receiver.split("[", 1)[0]
            return (source, start, name, "UNKNOWN_FIELD", f"struct {struct} has no field named {name}",
                    {"field": name, "receiverType": receiver}, suggestions, suffix)

        def dotted_update(fields, declarations="struct User { profile: Profile, active: Bool }\r\n"):
            return ('struct Address { name: String, city: String }\r\n'
                    'struct Profile { address: Address }\r\n' + declarations +
                    'let demo (base: User): User = { let emoji = "😀"; '
                    f'User {{ {fields}, ..base }} }}\r\n')

        dotted_paths = (
            (dotted_update('porfile.address.name: "Ada"'), "porfile", "User", ["profile"]),
            (dotted_update('profile.adderss.name: "Ada"'), "adderss", "Profile", ["address"]),
            (dotted_update('profile.address.nmae: "Ada", active: true'), "nmae", "Address", ["name"]),
            (dotted_update('profilx.address.name: "Ada"',
                           'struct User { profila: Int, profile: Profile }\r\n'),
             "profilx", "User", ["profile"]),
            (dotted_update('profilx.address.name: "Ada"',
                           'struct User { profila: Profile, profile: Profile }\r\n'),
             "profilx", "User", ["profila", "profile"]),
            (dotted_update('porfile.address.missing: "Ada"'), "porfile", "User", []),
            (dotted_update('porfile.address.name: "Ada", profile: base.profile'), "porfile", "User", []),
            (dotted_update('profile.address.nmae: "Ada", profile.address.name: "Al"'), "nmae", "Address", []),
            (dotted_update('profile.address.nmae: "Ada", profile.address.city: "Paris"'), "nmae", "Address", ["name"]),
            (dotted_update('profile.adderss.name: "Ada", profile.address.city: "Paris"'),
             "adderss", "Profile", ["address"]),
            (dotted_update('porfile.address.name: "Ada", profile.address.city: "Paris"'),
             "porfile", "User", ["profile"]),
            (dotted_update('profile.adderss.name: "Ada", profile.address: base.profile.address'),
             "adderss", "Profile", []),
            ('use sibling as records;\nlet demo (base: records.Folder): records.Folder = '
             'records.Folder { crad.secret: "x", ..base }\n', "crad", "sibling.Folder", []),
            ('use sibling;\nlet demo (base: sibling.Folder): sibling.Folder = '
             'sibling.Folder { card.sercet: "x", ..base }\n', "sercet", "sibling.Card", []),
            ('struct Box[T] { value: T }\nstruct User { box: Box[Int] }\n'
             'let demo (base: User): User = User { box.vaule: 1, ..base }\n',
             "vaule", "Box[Int]", ["value"]),
            ('struct Box[T] { value: T }\nstruct User[T] { box: Box[T] }\n'
             'let demo (base: User[U8]): User[U8] = '
             '{ let updated: User[U8] = User { box.vaule: 1, ..base }; updated }\n',
             "vaule", "Box[U8]", ["value"]),
        )

        cases = [
            (source, source.rindex(name), name, "UNRESOLVED_NAME",
             message, {"name": name, "kind": kind}, suggestions, "")
            for source, name, kind, message, suggestions in unresolved_names
        ] + [
            field_case(source, source.rindex(name), name, receiver, suggestions)
            for source, name, receiver, suggestions in field_reads
        ] + [
            field_case(source, source.index(marker), name, receiver, suggestions, suffix)
            for source, marker, name, receiver, suggestions, suffix in field_labels
        ] + [
            field_case(source, source.rindex(name), name, receiver, suggestions)
            for source, name, receiver, suggestions in dotted_paths
        ]
        # Keep live sessions within the guarded compiler's process deadline.
        for start in range(0, len(cases), 20):
            check_identifier_cases(compiler, project, scratch, path, clean, cases[start:start + 20])

        choice = 'enum Choice { Alpha(Int), Beta }\r\nenum Other { Alphi, Signal }\r\n'
        variants = (
            (choice + 'let demo (): Int = { let x: Choice = Beeta; 0 }\n',
             "Beeta", "Choice", ["Beta"], ""),
            (choice + 'let demo (): Int = { let x: Choice = { let y: Other = Alphj; y }; 0 }\n',
             "Alphj", "Other", ["Alphi"], None),
            (choice + 'let demo (): Int = { let x: Choice = { let y: Int = 0; Beeta }; 0 }\n',
             "Beeta", "Choice", ["Beta"], ""),
            (choice + 'let demo (): Int = { let x: Choice = Alhpa(1); 0 }\n',
             "Alhpa", "Choice", ["Alpha"], ""),
            (choice + 'let demo (): Int = { let x: Choice = Alhpa(true); 0 }\n',
             "Alhpa", "Choice", ["Alpha"], None),
            (choice + 'let demo (): Array[Choice] = [Beeta]\n',
             "Beeta", "Choice", ["Beta"], ""),
            (choice + 'let demo (): (Choice, Bool) = (Beeta, false)\n',
             "Beeta", "Choice", ["Beta"], ""),
            (choice + 'let demo (): (Bool) -> Choice = |b| Beeta\n',
             "Beeta", "Choice", ["Beta"], ""),
            (choice + 'let demo (): Choice = { let (tx, rx) = channel[Int](); '
             'select { msg = rx => Beeta, else => Beta } }\n',
             "Beeta", "Choice", ["Beta"], ""),
            (choice + 'let demo (): Choice = if true { Beeta } else { Beta }\n',
             "Beeta", "Choice", ["Beta"], ""),
            (choice + 'let demo (v: Bool): Choice = match v { true => Beeta, _ => Beta }\n',
             "Beeta", "Choice", ["Beta"], ""),
            ('enum State { alpha, Beta }\nlet demo () = State.alhpa\n',
             "alhpa", "State", ["alpha"], ""),
            ('enum Signal { Waiting }\nlet demo (): Signal = Waiitng\n',
             "Waiitng", "Signal", ["Waiting"], ""),
            (choice + 'let demo () = { let label = "😀"; Choice.Alhpa }\r\n',
             "Alhpa", "Choice", ["Alpha"], ""),
            (choice + 'let demo (): (Int) -> Choice = Alhpa\n',
             "Alhpa", "Choice", ["Alpha"], ""),
            (choice + 'let demo (): Choice = Alhpa(1)\n',
             "Alhpa", "Choice", ["Alpha"], ""),
            (choice + 'let demo () = Choice.Alha(1)\n',
             "Alha", "Choice", ["Alpha"], ""),
            (choice + 'let demo () = Choice.Alphaa(1)\n',
             "Alphaa", "Choice", ["Alpha"], ""),
            (choice + 'let demo () = Choice.Alhpa(true)\n',
             "Alhpa", "Choice", ["Alpha"], None),
            (choice + 'let demo () = Choice.Alhpa()\n',
             "Alhpa", "Choice", ["Alpha"], None),
            (choice + 'let demo (): Choice = Choice.Alhpa\n',
             "Alhpa", "Choice", ["Alpha"], None),
            # The suggested bare tag would be ambiguous across the two declarations.
            ('enum State { Read }\nenum State { Read }\nlet demo (): State = Red\n',
             "Red", "State", ["Read"], None),
            (choice + 'let demo () = Choice.Signal\n',
             "Signal", "Choice", [], None),
            (choice + 'let demo () = Choice.Alhpa(1)\nlet Choice.Alpha (x: Int): Int = x\n',
             "Alhpa", "Choice", ["Alpha"], None),
            ('enum State { Read, Ready }\nlet demo () = State.Red\n',
             "Red", "State", ["Read"], ""),
            ('enum State { Read, Real }\nlet demo () = State.Ream\n',
             "Ream", "State", ["Read", "Real"], None),
            ('use sibling as s;\nlet demo (): s.Event[Int] = s.Event.Strat(1)\n',
             "Strat", "sibling.Event", ["Start"], ""),
            ('use sibling as s;\nlet demo (): s.Event[String] = s.Event.Strat(1)\n',
             "Strat", "sibling.Event", ["Start"], None),
            (choice + 'let demo (v: Choice): Int = match v { Alhpa(n) => n, _ => 0 }\n',
             "Alhpa", "Choice", ["Alpha"], ""),
            (choice + 'let demo (v: Choice): Int = match v { Choice.Alhpa(n) => n, _ => 0 }\n',
             "Alhpa", "Choice", ["Alpha"], ""),
            (choice + 'let demo (v: Choice): Int = match v { Alhpa(n) => n }\n',
             "Alhpa", "Choice", ["Alpha"], None),
            (choice + 'let demo (v: Choice): Int = match v { Alhpa => 1, _ => 0 }\n',
             "Alhpa", "Choice", ["Alpha"], None),
            (choice + 'let demo (v: Choice): Int = match v { Signal => 1, _ => 0 }\n',
             "Signal", "Choice", [], None),
            ('use sibling as s;\nlet demo (v: Option[s.Event[Int]]): Int = '
             'match v { Some(Strat(n)) => n, _ => 0 }\n',
             "Strat", "sibling.Event", ["Start"], ""),
            ('let demo (): Option[Int] = Option.Smoe(1)\n',
             "Smoe", "Option", ["Some"], ""),
            ('let demo (): Result[Int, String] = Result.Okk(1)\n',
             "Okk", "Result", ["Ok"], ""),
            ('use sibling;\nlet demo () = sibling.HiddenSignal.HiddneCase\n',
             "HiddneCase", "sibling.HiddenSignal", [], None),
        )
        cases = [
            (source, source.rindex(tag), tag, "UNKNOWN_VARIANT",
             f"enum {owner} has no variant named {tag}", {"tag": tag, "enumName": owner},
             suggestions, suffix)
            for source, tag, owner, suggestions, suffix in variants
        ]
        # Each edit runs a compiler check. Keep each session within sh's deadline.
        for start in range(0, len(cases), 8):
            check_identifier_cases(compiler, project, scratch, path, clean, cases[start:start + 8])

        # Dotted lowering keeps the field's declared type identity even
        # when an imported module defines a struct with the same name.
        path.write_text("use sibling;\npub struct Profile { pub name: String }\n"
                        "pub struct User { pub profile: Profile }\n")
        for update, name, owner, replacement in (("porfile.name", "porfile", "User", "profile"),
                                                  ("profile.nmae", "nmae", "Profile", "name")):
            shadowed = ("struct Profile { pub name: String }\n"
                        f'let demo (base: User): User = User {{ {update}: "Ada", ..base }}\n')
            (sibling / "sibling.plum").write_bytes(shadowed.encode())
            [report] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
            assert report["code"] == "UNKNOWN_FIELD", report
            start = shadowed.index(name)
            assert (report["location"]["start"], report["location"]["end"]) == (start, start + len(name)), report
            assert report["data"] == {"field": name, "receiverType": owner, "suggestions": [replacement]}, report
            assert report["fix"]["edits"] == [{"start": start, "end": start + len(name), "text": replacement}]
            fixed = shadowed[:start] + replacement + shadowed[start + len(name):]
            (sibling / "sibling.plum").write_bytes(fixed.encode())
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []


def check_identifier_cases(compiler, project, scratch, path, clean, cases):
    client = Client(compiler, scratch)
    document = {"uri": uri(path)}

    def change(source, version):
        client.send("textDocument/didChange", {
            "textDocument": {**document, "version": version},
            "contentChanges": [{"text": source}],
        })
        client.request("textDocument/formatting")
        notice = client.notifications[-1]["params"]
        assert notice["uri"] == document["uri"], notice
        return notice["diagnostics"]

    def actions(diagnostic):
        return client.request("textDocument/codeAction", {
            "textDocument": document,
            "range": diagnostic["range"],
            "context": {"only": ["quickfix"], "diagnostics": [diagnostic]},
        })

    try:
        client.request("initialize", {
            "capabilities": {"workspace": {"workspaceEdit": {"documentChanges": True}}}
        })
        client.send("textDocument/didOpen", {
            "textDocument": {**document, "text": clean, "version": 0}
        })
        for i, (source, start, name, code, message, data, suggestions, suffix) in enumerate(cases):
            version = i * 2 + 1
            end = start + len(name)
            [editor] = change(source, version)
            assert editor["code"] == code, editor
            if suggestions:
                quoted = [f"`{candidate}`" for candidate in suggestions]
                alternatives = " or ".join(filter(None, (", ".join(quoted[:-1]), quoted[-1])))
                message += f". Did you mean {alternatives}?"
                data["suggestions"] = suggestions
            editor_data = {key: value for key, value in editor["data"].items() if key != "fix"}
            assert editor["message"] == message and editor_data == data, editor
            assert editor["range"] == {
                "start": diagnostic_position(source, start),
                "end": diagnostic_position(source, end),
            }, editor
            assert path.read_bytes() == clean.encode()

            path.write_bytes(source.encode())
            [report] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
            if code == "UNKNOWN_FIELD":
                terminal = subprocess.run([compiler, "check", native_path(project)],
                                          capture_output=True, timeout=60, text=True, encoding="utf-8")
                output = terminal.stdout + terminal.stderr
                line = source.count("\n", 0, start) + 1
                prefix = source[source.rfind("\n", 0, start) + 1:start]
                cells = len(prefix) + prefix.count("😀")
                assert terminal.returncode == 1 and message in output, output
                assert f"main.plum:{line}:{len(prefix) + 1}" in output, output
                assert " " * len(str(line)) + " | " + " " * cells + "^" in output.splitlines(), output
            path.write_bytes(clean.encode())
            for field in ("code", "message"):
                assert report[field] == editor[field], report
            assert report["data"] == editor_data, report
            location = report["location"]
            assert (location["start"], location["end"]) == (start, end), report

            if len(suggestions) == 1 and suffix is not None:
                replacement = suggestions[0] + suffix
                title = f"Replace with `{replacement}`"
                assert report["fix"] == {
                    "title": title,
                    "edits": [{"start": start, "end": end, "text": replacement}],
                }, report
                [action] = actions(editor)
                assert action["title"] == title and action["kind"] == "quickfix", action
                assert action["edit"]["documentChanges"] == [{
                    "textDocument": {**document, "version": version},
                    "edits": [{"range": editor["range"], "newText": replacement}],
                }], action
                assert change(source[:start] + replacement + source[end:], version + 1) == []
                assert actions(editor) == []
            else:
                assert "fix" not in report and "fix" not in editor["data"], (report, editor)
                assert actions(editor) == []
            assert path.read_bytes() == clean.encode()

        assert change(clean, len(cases) * 2 + 1) == []
        assert client.request("shutdown") is None
        client.send("exit")
        client.proc.wait(timeout=10)
        assert client.proc.returncode == 0, client.proc.stderr.read().decode()
    finally:
        if client.proc.poll() is None:
            client.proc.kill()
            client.proc.wait()


def check_unresolved_type_annotations(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-unresolved-type-annotations-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        model = project / "model"
        model.mkdir(parents=True)
        scratch.mkdir()
        path = project / "main.plum"
        (model / "model.plum").write_text(
            "pub struct Box[T] { pub value: T }\n"
            "struct Secret { value: Int }\n"
            "pub struct Shared { value: Int }\n"
        )
        other = project / "other"
        other.mkdir()
        (other / "other.plum").write_text(
            "use model as alias;\npub enum Shared { Item }\n"
        )
        clean = "use model as m;\nlet demo[T] (value: m.Box[T]): Unit = ()\n"
        path.write_bytes(clean.encode())
        cases = (
            ('// Test UTF-16 columns in a CRLF source.\r\nlet caption (): String = "é😀" '
             "let demo (value: Array[Result[Strnig, Int]]): Unit = ()\r\n", "Strnig", "Strnig", ["String"]),
            ("use model as m;\nlet demo (value: Array[m . Missing]): Unit = ()\n",
             "m . Missing", "m.Missing", []),
            ("use model as m;\nstruct Envelope { box: m . Bxo[Int] }\n", "m . Bxo", "m.Bxo", ["m.Box"]),
            ("let demo (value: alias.Bxo[Int]): Unit = ()\n", "alias.Bxo", "alias.Bxo", []),
            ("let demo (value: model.Secrte): Unit = ()\n", "model.Secrte", "model.Secrte", []),
            ("let demo (value: Sharedd): Unit = ()\n", "Sharedd", "Sharedd", []),
            ("let demo (value: model.Bxo): Unit = ()\n", "model.Bxo", "model.Bxo", []),
            ("let demo (value: Strnig[Int]): Unit = ()\n", "Strnig", "Strnig", []),
            ("let demo[Element] (value: Elemnet): Unit = ()\n", "Elemnet", "Elemnet", ["Element"]),
            ("let demo (value: Elemnet): Unit = ()\n", "Elemnet", "Elemnet", []),
            ("let demo (value: Arrya[Int]): Unit = ()\n", "Arrya", "Arrya", ["Array"]),
            ("let demo (value: Reslut[Int, String]): Unit = ()\n", "Reslut", "Reslut", ["Result"]),
            ("struct Cat {}\nenum Cot { Item }\nlet demo (x: Cut): Unit = ()\n", "Cut", "Cut", ["Cat", "Cot"]),
            ("struct Cat {}\nstruct Cot {}\nstruct Cit {}\nstruct Cet {}\nlet demo (x: Cut): Unit = ()\n",
             "Cut", "Cut", ["Cat", "Cet", "Cit"]),
            ("struct Box {}\nlet demo (x: Bxo[Int]): Unit = ()\n", "Bxo", "Bxo", []),
            ("let demo (x: Bxo[Int]): Unit = ()\n", "Bxo", "Bxo", ["Box"]),
            ("let demo (): Unit = { let number: Missing = 42; () }\n", "Missing", "Missing", []),
            ("let demo () = |x: Missing| x + 1\n", "Missing", "Missing", []),
            ("let demo () = Array.map([1], |x: Missing| x + 1)\n", "Missing", "Missing", []),
            ('extern "C" struct Layout { member: Missing }\n', "Missing", "Missing", []),
            ('extern "C" struct Layout { member: Strnig }\n', "Strnig", "Strnig", []),
            ("let demo (value: RawPtr[Strnig]): Unit = ()\n", "Strnig", "Strnig", []),
            ('extern "C" struct Header { value: Int }\nlet demo (p: RawPtr[Haeder]): Unit = ()\n',
             "Haeder", "Haeder", ["Header"]),
            ('extern "C" struct Header { value: Int }\nlet demo (p: RawPtr[Haeder[]]): Unit = ()\n',
             "Haeder", "Haeder", []),
            ('extern "C" struct Header { value: Int }\nextern "C" struct Layout { member: Haeder[] }\n',
             "Haeder", "Haeder", []),
            ("let demo (x: model . // keep this comment\r\n Bxo[Int]): Unit = ()\r\n",
             "model . // keep this comment\r\n Bxo", "model.Bxo", ["model.Box"]),
            ("let demo (x: Secrte): Unit = ()\n", "Secrte", "Secrte", []),
            ("let demo (x: RawPrt[Int]): Unit = ()\n", "RawPrt", "RawPrt", ["RawPtr"]),
            ("let demo (x: RawPrt[String]): Unit = ()\n", "RawPrt", "RawPrt", []),
        )
        client = Client(compiler, scratch)
        document = {"uri": uri(path)}

        def change(source, version):
            client.send("textDocument/didChange", {
                "textDocument": {**document, "version": version},
                "contentChanges": [{"text": source}],
            })
            client.request("textDocument/formatting")
            notice = client.notifications[-1]["params"]
            assert notice["uri"] == uri(path), notice
            return notice["diagnostics"]

        try:
            client.request("initialize", {
                "capabilities": {"workspace": {"workspaceEdit": {"documentChanges": True}}}
            })
            client.send("textDocument/didOpen", {
                "textDocument": {**document, "text": clean, "version": 0}
            })
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
            for i, (source, spelling, name, suggestions) in enumerate(cases):
                version = i * 2 + 1
                start = source.index(spelling)
                end = start + len(spelling)
                message = f"unknown type: {name}"
                data = {"name": name, "kind": "type"}
                if suggestions:
                    data["suggestions"] = suggestions
                    quoted = [f"`{s}`" for s in suggestions]
                    alternatives = " or ".join(filter(None, (", ".join(quoted[:-1]), quoted[-1])))
                    message += f". Did you mean {alternatives}?"

                path.write_bytes(source.encode())
                [report] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                assert report["code"] == "UNRESOLVED_NAME", report
                assert (report["message"], report["data"]) == (message, data), report
                location = report["location"]
                file_bytes = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
                assert file_bytes.endswith(b"/project/main.plum"), location
                assert (location["start"], location["end"]) == (start, end), location

                [editor] = change(source, version)
                assert editor["code"] == report["code"], editor
                editor_data = {key: value for key, value in editor["data"].items() if key != "fix"}
                assert (editor["message"], editor_data) == (message, data), editor
                assert editor["range"] == {
                    "start": diagnostic_position(source, start),
                    "end": diagnostic_position(source, end),
                }, editor
                actions = client.request("textDocument/codeAction", {
                    "textDocument": document,
                    "range": editor["range"],
                    "context": {"only": ["quickfix"], "diagnostics": [editor]},
                })
                if len(suggestions) == 1:
                    replacement = suggestions[0].rsplit(".", 1)[-1]
                    leaf = end - len(name.rsplit(".", 1)[-1])
                    title = f"Replace with `{replacement}`"
                    assert report["fix"] == {
                        "title": title, "edits": [{"start": leaf, "end": end, "text": replacement}],
                    }, report
                    [action] = actions
                    assert action["title"] == title and action["kind"] == "quickfix", action
                    assert action["edit"]["documentChanges"] == [{
                        "textDocument": {**document, "version": version},
                        "edits": [{"range": {
                            "start": diagnostic_position(source, leaf),
                            "end": diagnostic_position(source, end),
                        }, "newText": replacement}],
                    }], action
                    fixed = source[:leaf] + replacement + source[end:]
                    assert change(fixed, version + 1) == []
                    path.write_bytes(fixed.encode())
                    assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
                    path.write_bytes(clean.encode())
                else:
                    assert actions == [] and "fix" not in report and "fix" not in editor["data"], editor
                assert path.read_bytes() == clean.encode()

            assert change(clean, len(cases) * 2 + 1) == []
            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()


def check_field_update_conflicts(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-field-update-conflicts-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        types = ("struct Address { name: String, city: String }\r\n"
                 "struct Profile { address: Address }\r\n"
                 "struct User { profile: Profile }\r\n")
        update = 'let demo (base: User): User = { let label = "😀"; User { '
        clean = types + update + 'profile.address.name: "Ada", profile.address.city: "Paris", ..base } }\r\n'
        path.write_bytes(clean.encode())
        cases = (
            ('struct Point { x: Int }\r\nlet demo (): Point = Point { x: 1, x: 2 }\r\n',
             "x: 1", "x: 2", "x", "x"),
            (types + update + 'profile.address.name: "first", profile . address . name: "second", ..base } }\r\n',
             'profile.address.name:', 'profile . address . name:', "profile.address.name", "profile.address.name"),
            (types + update + 'profile: base.profile, profile.address.name: "Ada", ..base } }\r\n',
             "profile: base", 'profile.address.name: "Ada"', "profile", "profile.address.name"),
            (types + update + 'profile.address.name: "Ada", profile.address: base.profile.address, ..base } }\r\n',
             'profile.address.name: "Ada"', "profile.address: base", "profile.address.name", "profile.address"),
            (types + update + 'profile.address.name: "Ada", profile.address.city: "Paris", '
             'profile: base.profile, ..base } }\r\n',
             'profile.address.name: "Ada"', "profile: base", "profile.address.name", "profile"),
        )
        client = Client(compiler, scratch)
        document = {"uri": uri(path)}
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
            for source, earlier, later, previous, written in cases:
                first, start = source.index(earlier), source.index(later)
                first_end = first + earlier.index(":")
                end = start + later.index(":")
                message = f"field update `{written}` conflicts with earlier update `{previous}`"
                note = f"Earlier update to `{previous}`"
                data = {"path": written, "previousPath": previous}
                expected_range = {"start": diagnostic_position(source, start),
                                  "end": diagnostic_position(source, end)}
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                published = client.notifications[-1]["params"]
                assert published["uri"] == uri(path), published
                [editor] = published["diagnostics"]
                assert (editor["code"], editor["message"], editor["data"]) == (
                    "CONFLICTING_FIELD_UPDATE", message, data), editor
                assert editor["range"] == expected_range, editor
                assert editor["relatedInformation"] == [{
                    "location": {"uri": uri(path), "range": {
                        "start": diagnostic_position(source, first),
                        "end": diagnostic_position(source, first_end),
                    }},
                    "message": note,
                }], editor
                assert client.request("textDocument/codeAction", {
                    "textDocument": document, "range": expected_range,
                    "context": {"only": ["quickfix"], "diagnostics": [editor]},
                }) == []
                assert path.read_bytes() == clean.encode()
                path.write_bytes(source.encode())
                [report] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                assert (report["code"], report["message"], report["data"]) == (
                    "CONFLICTING_FIELD_UPDATE", message, data), report
                location = report["location"]
                assert (location["start"], location["end"]) == (start, end), report
                assert report["related"] == [{
                    "location": {"pathHex": location["pathHex"], "start": first, "end": first_end},
                    "message": note,
                }], report
                assert "fix" not in report, report
                terminal = subprocess.run([compiler, "check", native_path(project)], capture_output=True,
                                          timeout=60, text=True, encoding="utf-8")
                line = source.count("\n", 0, start) + 1
                column = start - source.rfind("\n", 0, start)
                assert terminal.returncode == 1 and message in terminal.stdout + terminal.stderr, terminal
                assert f"main.plum:{line}:{column}" in terminal.stdout + terminal.stderr, terminal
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


def check_ambiguous_type_choices(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-ambiguous-choices-") as directory:
        root = Path(directory)
        app, dep = root / "app", root / "dep"
        for base, module in ((app, "bad-name"), (app, "let"), (app, "other"), (dep, "kit")):
            path = base / module / "types.plum"
            path.parent.mkdir(parents=True)
            path.write_text("pub struct Shade {}\n")
        (app / "plum.pkg").write_text('Package { name: "app", deps: [Dep { name: "kit", path: "../dep" }] }')
        (dep / "plum.pkg").write_text('Package { name: "kit" }')
        main = app / "main.plum"
        source = "use other as kit;\nlet demo (x: Shade): Unit = ()\n"

        def check(text, status=1):
            main.write_text(text)
            return cli_json_report(compiler, status, native_path(app), "--diagnostics=json")["diagnostics"]

        [report] = check(source)
        assert report["data"]["candidates"] == ["bad-name.Shade", "kit.Shade", "let.Shade", "other.Shade"]
        assert [fix["edits"][0]["text"] for fix in report["fixes"]] == ["kit.kit.Shade", "other.Shade"]
        for fix in report["fixes"]:
            assert check(source.replace("Shade", fix["edits"][0]["text"]), 0) == []

        (app / "other" / "duplicate.plum").write_text("pub struct Shade {}\n")
        [duplicate] = check(source)
        assert duplicate["data"] == report["data"]
        assert duplicate["fix"] == report["fixes"][0] and "fixes" not in duplicate
        assert len({note["location"]["pathHex"] for note in duplicate["related"]}) == 5

        (app / "other" / "types.plum").write_text('pub extern "C" struct Header { outer: Outer }\n')
        (dep / "kit" / "types.plum").write_text('pub extern "C" struct Header { id: U32 }\n')
        inline = 'pub extern "C" struct Outer { field: Header }\n'
        [cycle] = check(inline)
        assert cycle["data"]["candidates"] == ["kit.Header", "other.Header"]
        assert cycle["fix"]["edits"][0]["text"] == "kit.Header" and "fixes" not in cycle
        assert check(inline.replace("Header", "kit.Header"), 0) == []

        # Each layer shares both children. Check each record once, even in the
        # diagnostic path where the regular layout cache may still be empty.
        shared = 'extern "C" struct Pair0 { value: U8 }\n'
        for i in range(1, 32):
            shared += f'extern "C" struct Pair{i} {{ a: Pair{i-1}, b: Pair{i-1} }}\n'
        shared += 'pub extern "C" struct Header { pair: Pair31 }\n'
        (app / "other" / "types.plum").write_text(shared)
        [graph] = check(inline)
        assert [fix["edits"][0]["text"] for fix in graph["fixes"]] == ["kit.Header", "other.Header"]
        assert check(inline.replace("Header", "other.Header"), 0) == []


def check_ambiguous_type_names(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-ambiguous-types-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        scratch.mkdir()
        definitions = {
            "left": 'let caption (): String = "é😀" pub struct Shade { pub value: Int }\r\n'
                    'pub struct Box[T] { pub value: T }\r\n'
                    'pub struct Pair { pub n: Int, pub label: String }\r\n'
                    'pub struct Choice { pub n: Int }\r\n'
                    'pub struct Wrap { pub tag: Option[Int], pub coords: (Int, Bool), pub id: U8 }\r\n'
                    'pub struct Cell { pub x: Int, pub y: Int }\r\n'
                    'pub struct View[T] { pub item: Cell, pub value: T }\r\n'
                    'pub extern "C" struct Header { pub id: U32 }\r\n'
                    'let label (): String = "é😀" pub enum Zulu { Ready, Mark(Int), Reset() }\r\n'
                    'pub enum Amber { Ready }\r\n'
                    'pub enum Store[T] { Put(T, T) }\r\n',
            "right": 'pub enum Shade { Dark }\n'
                     'pub enum Box { Empty }\n'
                     'pub struct Pair { pub n: Int, pub label: String }\n'
                     'pub struct Choice { pub n: String }\n'
                     'pub struct Wrap { pub tag: Option[String], pub coords: (Bool, Int), pub id: Int }\n'
                     'pub struct Cell { pub x: Int, y: Int }\n'
                     'pub struct View[T] { pub item: Cell, pub value: T }\n'
                     'pub extern "C" struct Header { other: U32 }\n'
                     'pub enum Alpha { Ready, Mark(String), Reset() }\n'
                     'pub enum Bag[T] { Put(T, String) }\n',
            "third": 'pub handle Shade { on_drop: release }\n'
                     'extern "C" { fn release(raw: Int); }\n'
                     'pub struct Header { value: Int }\n',
            "hidden": 'struct Shade { value: Int }\nstruct Box { value: Int }\n'
                      'extern "C" struct Header { value: U8 }\n'
                      'enum Secret { Reset() }\n',
        }
        paths = {}
        for module, text in definitions.items():
            declaration = project / module / "types.plum"
            declaration.parent.mkdir(parents=True)
            declaration.write_bytes(text.encode())
            paths[module] = declaration

        shades = ["left.Shade", "right.Shade", "third.Shade"]
        headers = ["left.Header", "right.Header", "third.Header"]
        boxes = ["left.Box", "right.Box"]
        pairs = ["left.Pair", "right.Pair"]
        cells = ["left.Cell", "right.Cell"]
        views = ["left.View", "right.View"]
        wraps = ["left.Wrap", "right.Wrap"]
        choices = ["left.Choice", "right.Choice"]
        cases = (
            ('let caption (): String = "😀" let demo (x: Array[Shade]): Unit = ()\r\n',
             shades, shades),
            ("use right as left;\nuse left as l;\nlet demo (x: Shade): Unit = ()\n",
             shades, ["l.Shade", "right.Shade", "third.Shade"]),
            ("use right as left;\nlet demo (x: Shade): Unit = ()\n", shades, shades[1:]),
            ("struct Wrapper { field: Box[Int] }\n", boxes, ["left.Box"]),
            ("let demo (x: Box[Int, String]): Unit = ()\n", boxes, []),
            ("let demo (x: Header): Unit = ()\n", headers, ["third.Header"]),
            ("let demo (x: RawPtr[Header]): Unit = ()\n", headers, headers[:2]),
            ("let demo (x: RawPtr[Header[]]): Unit = ()\n", headers, []),
            ("let demo () = unsafe { RawPtr.from_address[Header](0) }\n", headers, headers[:2]),
            ('extern "C" struct Wrapper { field: Header }\n', headers, headers[:2]),
            ("let size = NativeLayout.size_of[Header]()\n", headers, headers[:2]),
            ("let align = NativeLayout.align_of[Header]()\n", headers, headers[:2]),
            ('let off = NativeLayout.offset_of[Header]("id")\n', headers, headers[:1]),
            ('let off = NativeLayout.offset_of[Header]("other")\n', headers, []),
            ('let demo () = |s| match s { Wrap { tag: Some(1) } => 0, _ => 1 }\n', wraps, wraps[:1]),
            ('let demo () = |s| match s { Wrap { tag: Option.Some(1) } => 0, _ => 1 }\n',
             wraps, wraps[:1]),
            ('let demo () = |s| match s { Wrap { tag: Some("ok") } => 0, _ => 1 }\n', wraps, wraps[1:]),
            ('let demo () = |s| match s { Wrap { tag: Some(1, 2) } => 0 }\n', wraps, []),
            ('let demo () = |s| match s { Wrap { coords: (true, 1) } => 0 }\n', wraps, wraps[1:]),
            ('let demo () = |s| match s { Wrap { coords: (1, true, 2) } => 0 }\n', wraps, []),
            ('let demo () = |s| match s { Wrap { id: 256 } => 0 }\n', wraps, wraps[1:]),
            ('let demo () = |s| match s { Wrap { id: 1 | 2 } => 0 }\n', wraps, wraps),
            ('let demo () = |s| match s { Wrap { id: 1 | false } => 0 }\n', wraps, []),
            ('let demo () = |s| match s { Choice { n } => n, _ => 1 }\n', choices, choices[:1]),
            ('let demo () = |s| match s { Choice { n } => n + 1 }\n', choices, choices[:1]),
            ('let demo () = |s| (match s { Choice { n } => n }) + 1\n', choices, choices[:1]),
            ('let demo () = |s| 1 + (match s { Choice { n } => n })\n', choices, choices[:1]),
            ('let demo () = |s| { let n = match s { Choice { n } => n }; n + 1 }\n',
             choices, choices[:1]),
            ('let demo () = |s| match s { Pair { n } if true == true => n, _ => 0 }\n', pairs, pairs),
            ('let demo () = |s| match s { Pair { n } if true < true => n, _ => 0 }\n', pairs, []),
            ('let demo () = |s| match s { Choice { n } if n == 1 => 0, _ => 1 }\n',
             choices, choices[:1]),
            ('let demo () = |s| match s { Choice { n } => n }\n', choices, choices),
            ('let choose[T] (a: T) (b: T): T = a\n'
             'let demo (arg: left.Choice) = choose((|s| match s { Choice { n } => n })(arg), "bad")\n',
             choices, []),
            ('let choose[T] (a: T) (b: T): T = a\n'
             'let demo (arg: left.Choice) = choose(1, (|s| match s { Choice { n } => n })(arg))\n',
             choices, choices[:1]),
            ('let choose[T] (f: (T) -> Int) (x: T): Int = 0\n'
             'let demo () = choose(|s| match s { Choice { n } => n }, "bad")\n', choices, []),
            ('let choose[T] (f: (T) -> Int) (x: T): Int = 0\n'
             'let demo () = choose(|s| match s { Choice { n } => n }, left.Choice { n: 1 })\n',
             choices, choices[:1]),
            ('let choose (f: (Int) -> Int) (x: String): Int = 0\n'
             'let demo () = |x| choose(|unused| match x { Choice { n } => n }, x)\n',
             choices, []),
            ('let choose (f: (Int) -> Int) (x: left.Choice): Int = 0\n'
             'let demo () = |x| choose(|unused| match x { Choice { n } => n }, x)\n',
             choices, choices[:1]),
            ('let choose (f: (U8) -> Int) (x: String): Int = 0\n'
             'let demo () = |x| choose(|unused| -(match x { Choice { n } => n }), x)\n',
             choices, []),
            ('let choose (f: (U8) -> Int) (x: left.Choice): Int = 0\n'
             'let demo () = |x| choose(|unused| -(match x { Choice { n } => n }), x)\n',
             choices, choices[:1]),
            ('let choose (f: (U8) -> Int) (x: String): Int = 0\n'
             'let demo () = |x| choose(|unused| (match x { Choice { n } => n }) + 1, x)\n',
             choices, []),
            ('let choose (f: (U8) -> Int) (x: left.Choice): Int = 0\n'
             'let demo () = |x| choose(|unused| (match x { Choice { n } => n }) + 1, x)\n',
             choices, choices[:1]),
            ('let choose[U] (f: (Int) -> U) (x: String): U = f(1)\n'
             'let demo () = |x| choose(|u| { let a: Int = match x { Choice { n } => n }; a }, x)\n',
             choices, []),
            # The seeded callback has no verified result constraint.
            ('let choose[U] (f: (Int) -> U) (x: left.Choice): U = f(1)\n'
             'let demo () = |x| choose(|u| { let a: Int = match x { Choice { n } => n }; a }, x)\n',
             choices, []),
            ('let demo (flag: Bool) = |s| match s { _ if flag => { s << 1; 0 }, Choice { n } => 0 }\n',
             choices, []),
            ('let demo (flag: Bool) = |s| match s { _ if flag => 0, Choice { n } => 0 }\n',
             choices, choices),
            ('let apply_two (first: (Int) -> Int) (second: (Int) -> Int): Int = 0\n'
             'let demo () = |s| apply_two(|u| { s << 1; 0 }, |u| match s { Choice { n } => n })\n',
             choices, []),
            ('let apply_two (first: (Int) -> Int) (second: (Int) -> Int): Int = 0\n'
             'let demo () = |s| apply_two(|u| 0, |u| match s { Choice { n } => n })\n',
             choices, choices[:1]),
            ('let apply (f: (Int) -> Int): Int = f(0)\nlet require_string (x: String): Int = 0\n'
             'let demo () = |s| (apply(|u| match s { Choice { n } => n }), require_string(s))\n',
             choices, []),
            ('let apply (f: (Int) -> Int): Int = f(0)\nlet require_string (x: String): Int = 0\n'
             'let demo () = |s| [apply(|u| match s { Choice { n } => n }), require_string(s)]\n',
             choices, []),
            ('let apply (f: (Int) -> Int): Int = f(0)\nlet require_string (x: String): Int = 0\n'
             'let demo () = |s| { let t: (Int, Int) = '
             '(apply(|u| match s { Choice { n } => n }), require_string(s)); t }\n', choices, []),
            ('let apply (f: (Int) -> Int): Int = f(0)\nlet require_string (x: String): Int = 0\n'
             'let demo () = |s| { let t: Array[Int] = '
             '[apply(|u| match s { Choice { n } => n }), require_string(s)]; t }\n', choices, []),
            ('let apply (f: (Int) -> Int): Array[Int] = [0]\nlet require_string (x: String): Int = 0\n'
             'let demo () = |s| apply(|u| match s { Choice { n } => n })[require_string(s)]\n',
             choices, []),
            ('let apply (f: (Int) -> Int): Array[Int] = [0]\n'
             'let demo () = |s| apply(|u| match s { Choice { n } => n })[0]\n', choices, choices[:1]),
            ('struct Callbacks { first: (Int) -> Int, second: String }\n'
             'let demo () = |s| Callbacks { first: |u| match s { Choice { n } => n }, second: s }\n',
             choices, []),
            ('struct Callbacks { first: (Int) -> Int }\n'
             'let demo () = |s| Callbacks { first: |u| match s { Choice { n } => n } }\n',
             choices, choices[:1]),
            ('let demo () = |s| match s { Choice { n } => n, Choice(m) => m }\n', choices, choices),
            ('let demo () = |s| match s { Choice { n } => n, Choice(1) => 1 }\n', choices, choices[:1]),
            ('let demo () = |s| match s { Choice { n } => n, Choice(a, b) => a }\n', choices, []),
            ('let demo () = |s| match s { Choice { n } => n, right.Choice(m) => m }\n', choices, []),
            ('let demo () = |s| match s { Cell { x } => x, Cell(a, b) => a }\n', cells, cells[:1]),
            ('let demo () = |s| match (s << 1) { Choice { n } => n }\n', choices, []),
            ('let demo () = |s| { let Choice { n } = s << 1; n }\n', choices, []),
            ('let apply (f: (Int) -> Int): Array[Int] = [0]\nlet require_string (x: String): Int = 0\n'
             'let demo () = |s| apply(|u| match s { Choice { n } => n }).push(require_string(s))\n',
             choices, []),
            ('let apply (f: (Int) -> Int): Array[Int] = [0]\n'
             'let demo () = |s| apply(|u| match s { Choice { n } => n }).push(0)\n', choices, choices[:1]),
            ('let apply (f: (Int) -> Int): Int = 0\n'
             'let demo () = |s| apply(|u| match s { Choice { n } => n }) + (s << 1)\n', choices, []),
            ('let demo () = |s| match s { Some(Choice { n }) => n }\n', choices, []),
            ('let demo () = |s| match s { Some(Choice { n }) => n, _ => 0 }\n', choices, choices[:1]),
            ('let demo () = |s| match s { None => 0, Some(Choice { n }) => n }\n', choices, choices[:1]),
            ('let demo () = |s| match s { Some(Choice { n }) => n, None => 0 }\n', choices, choices[:1]),
            ('let demo () = |s| { let a: Int = match s { Choice { n } => n }; let b: String = s; a }\n',
             choices, []),
            ('let demo () = |s| { let a: Int = match s { Choice { n } => n }; a }\n',
             choices, choices[:1]),
            ('let demo () = |s| { let a: Int = match s { Choice { n } => n }; s + 1 }\n',
             choices, []),
            ('let demo () = |s| { let a: Int = match s { Choice { n } => n }; a + 1 }\n',
             choices, choices[:1]),
            ('let demo () = |s| { let a: Int = match s { Choice { n } => n }; a == "x" }\n',
             choices, []),
            ('let demo () = |s| { let a: Int = { match s { Choice { n } => n } }; let b: String = s; a }\n',
             choices, []),
            ('let demo () = |s| { let a: Int = { match s { Choice { n } => n } }; a }\n',
             choices, choices[:1]),
            ('let demo () = |s| { let a: Int = -(match s { Choice { n } => n }); let b: String = s; a }\n',
             choices, []),
            ('let demo () = |s| { let a: Int = (match s { Choice { n } => n }) + 1; let b: String = s; a }\n',
             choices, []),
            ('let demo (k: Int) = |s| match k { 0 => 0, 1 => match s { Choice { n } => n }, '
             '_ => { let b: String = s; 0 } }\n', choices, []),
            ('let demo () = |s| { let mut a = 0; a = match s { Pair { n } => n }; '
             'let b: right.Pair = s; a }\n', pairs, []),
            ('let accept[T] (f: (T) -> Int): Unit = ()\n'
             'let demo () = accept(|s| if true { match s { Pair { n } => n } } '
             'else { let b: right.Pair = s; 0 })\n', pairs, []),
            ('let accept[T] (f: (T) -> Int): Unit = ()\n'
             'let demo (rx: Receiver[Int]) = accept(|s| select { v = rx => match s { Pair { n } => n }, '
             'else => { let b: right.Pair = s; 0 } })\n', pairs, []),
            ('let demo () = |s| { let a = s << 1; match s { Pair { n } => n } }\n', pairs, []),
            ('let demo () = |s| { let a = s << 1; let Pair { n } = s; n }\n', pairs, []),
            ('let demo () = |s| { let a = 1; match s { Pair { n } => n } }\n', pairs, pairs),
            ('let demo () = |s| { let x = match s { Choice { n } => n }; x == x }\n', choices, choices),
            ('let demo (x: Bool) = |s| { let x = match s { Choice { n } => n }; x == x }\n',
             choices, choices),
            ('let demo () = |s| { let x = match s { Choice { n } => n }; x + x }\n', choices, choices[:1]),
            ('let demo (x: String) = |s| { let x = match s { Choice { n } => n }; x + x }\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice) (x: Int): String = x + ((|s| match s { Choice { n } => n })(arg))\n',
             choices, []),
            ('let demo (arg: left.Choice) (x: Int): Int = x + ((|s| match s { Choice { n } => n })(arg))\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice) (x: Int): String = '
             'x + ((|s| { match s { Choice { n } => n } })(arg))\n', choices, []),
            ('let demo (arg: left.Choice) (x: Int): Int = '
             'x + ((|s| { match s { Choice { n } => n } })(arg))\n', choices, choices[:1]),
            ('let demo (arg: left.Choice) (x: Int): String = '
             'x + ((|s| { let Choice { n } = s; n })(arg))\n', choices, []),
            ('let demo (arg: left.Choice) (x: Int): Bool = x == ((|s| match s { Choice { n } => n })(arg))\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice) (x: Int): Int = x == ((|s| match s { Choice { n } => n })(arg))\n',
             choices, []),
            ('let demo (arg: left.Choice) = (|s| match s { Choice { n } => n })(arg)\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice) = !((|s| match s { Choice { n } => n })(arg))\n',
             choices, []),
            ('let demo (arg: left.Choice): String = -((|s| match s { Choice { n } => n })(arg))\n',
             choices, []),
            ('let demo (arg: left.Choice): Int = -((|s| match s { Choice { n } => n })(arg))\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice): String = (|s| match s { Choice { n } => n })(arg) + 1\n',
             choices, []),
            ('let demo (arg: left.Choice): Bool = (|s| match s { Choice { n } => n })(arg) == 1\n',
             choices, choices[:1]),
            ('let demo () = !((|a| |s| match s { Choice { n } => n == 1 })(1))\n', choices, []),
            ('let demo () = (|a| |s| match s { Choice { n } => n })(1)\n', choices, choices),
            ('let demo () = |a| |s| match s { Choice { n } => n }\n', choices, []),
            ('let demo (arg: left.Choice) (x: String) = '
             '(|s| { let x = 1; match s { Choice { n } => n } })(arg) == x\n', choices, []),
            ('let demo (arg: left.Choice) (x: Int) = '
             '(|s| { let x = "ok"; match s { Choice { n } => n } })(arg) == x\n', choices, choices[:1]),
            ('let demo (arg: left.Choice) = !!((|s| match s { Choice { n } => n == 1 })(arg))\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice) = !((|s| match s { Choice { n } => n == 1 })(arg))\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice) = !((|s| { let Choice { n } = s; n })(arg))\n',
             choices, []),
            ('let demo (arg: right.Choice) = (|s| match s { Choice { n } => n })(arg) + 1\n',
             choices, []),
            ('let demo (arg: left.Choice) = (|s| match s { Choice { n } => n })(arg) + 1\n',
             choices, choices[:1]),
            ('let demo () = (|a| (|s, b| match s { Choice { n } => n })('
             'right.Choice { n: "ok" }, left.Box { value: "ok" }))(left.Box { value: 1 })\n',
             choices, choices[1:]),
            ('let demo () = (|a| (|s, b| match s { Choice { n } => n })('
             'left.Choice { n: 1 }, left.Box { value: 1 }))(left.Box { value: "ok" })\n',
             choices, choices[:1]),
            ('let demo (arg: right.Choice): String = (|s| match s { Choice { n } => n })(arg)\n',
             choices, choices[1:]),
            ('let demo (arg: left.Choice): String = (|s| match s { Choice { n } => n })(arg)\n',
             choices, []),
            ('let demo (arg: Int) = (|s| match s { Choice { n } => n })(arg)\n', choices, []),
            ('let demo (arg: left.Box[String]) = (|s| match s { Box { value: 1 } => 1, _ => 0 })(arg)\n',
             boxes, []),
            ('let demo (arg: left.Box[Int]) = (|s| match s { Box { value: 1 } => 1, _ => 0 })(arg)\n',
             boxes, boxes[:1]),
            ('let demo (arg: left.Choice) = (|s| { let Choice { n } = s; n })(arg)\n',
             choices, choices[:1]),
            ('let demo (arg: left.Choice) = { let f = |s| match s { Choice { n } => n }; f(arg) }\n',
             choices, []),
            ('let demo () = (|s| match s { Choice { n } => n })(left.Choice { n: 1 })\n',
             choices, choices[:1]),
            ('let demo () = |arg| (|s| match s { Choice { n } => n })(arg)\n', choices, []),
            ('let demo (arg: left.Choice) = (|a, s| match s { Choice { n } => n })(arg)\n',
             choices, []),
            ('let demo () = |s| !(match s { Choice { n } => n })\n', choices, []),
            ('let demo () = |s| !(match s { Choice { n } => n == 1 })\n', choices, choices[:1]),
            ('let demo () = |s| -(match s { Choice { n } => n })\n', choices, choices[:1]),
            ('let demo () = |s| !{ let Choice { n } = s; n }\n', choices, []),
            ('let accept[T] (f: (T) -> Bool): Unit = ()\n'
             'let demo () = accept(|s| { let Choice { n } = s; n })\n', choices, []),
            ('let accept[T] (f: (T) -> Int): Unit = ()\n'
             'let demo () = accept(|s| { let Choice { n } = s; n })\n', choices, choices[:1]),
            ('let demo () = |s| { let Choice { n } = s; n }\n', choices, choices),
            ('let demo () = |s| { let Choice { n } = s; n == 1 }\n', choices, choices[:1]),
            ('let demo () = |s| { let Choice { n } = s; n + 1 }\n', choices, choices[:1]),
            ('let demo () = |s| { let Pair { n } = s; let t: right.Pair = s; n }\n', pairs, []),
            ('let demo () = |s| match s { Pair { n } => n, _ => "bad" }\n', pairs, []),
            ('let demo[T] (s: T): Int = match s { Pair { n } => n }\n', pairs, []),
            ('let demo () = |s| match s { Pair { n } => n }\n', pairs, pairs),
            ('let demo () = |s| { let Pair { n, .. } = s; n }\n', pairs, pairs),
            ('let demo () = |s| match s { Pair {} => 1 }\n', pairs, pairs),
            ('let demo () = |s| match s { Pair { .. } => 1 }\n', pairs, pairs),
            ('let demo () = |s| match s { Cell { y: value } => value }\n', cells, cells[:1]),
            ('let demo () = |s| match s { Pair { missing } => 0 }\n', pairs, []),
            ('let demo () = |s| match s { Pair { n: true } => 0, _ => 1 }\n', pairs, []),
            ('let demo () = |s| match s { Pair { n: 1, label: "ok" } => 0, _ => 1 }\n',
             pairs, pairs),
            ('let demo () = |s| match s { Shade { value } => value }\n', shades, shades[:1]),
            ('let demo () = |s| match s { Header { value } => value }\n', headers, []),
            ('let demo () = |s| match s { Header { .. } => 1 }\n', headers, headers[2:]),
            ('use right as left;\nuse left as l;\nlet demo () = |s| match s { Cell { y } => y }\n',
             cells, ["l.Cell"]),
            ('let demo () = |s| match s { (1, Pair { n }) => n, _ => 0 }\n', pairs, pairs),
            ('let demo () = |s| match s { Pair { n } => n, _ => 0 }\n', pairs, pairs),
            ('let demo () = |s| match s { Pair { n } => n, right.Pair { n } => n }\n',
             pairs, pairs[1:]),
            ('let demo () = |s| match s { Pair { n } => n, 1 => 1 }\n', pairs, []),
            ('let demo () = |s| match s { Pair { n } | right.Pair { n } => n }\n',
             pairs, pairs[1:]),
            ('let demo () = |s| match s { Pair { n } | _ => n }\n', pairs, []),
            ('let demo () = |s| match s { Pair { n } | right.Pair { label: n } => 0 }\n',
             pairs, []),
            ('let demo () = |s| match s { (1, Pair { n }) => n, (2, right.Pair { n }) => n }\n',
             pairs, pairs[1:]),
            ('let demo () = |s| match s { (x, Pair { n }) => n }\n', pairs, []),
            ('let demo (s: Int): Int = match s { Pair { n } => n }\n', pairs, []),
            ('let demo (s: (Int, Int)): Int = match s { (x, Pair { n }) => n }\n', pairs, []),
            ('let demo () = |s| match s { Pair { n: _ } => 0 }\n', pairs, pairs),
            ('let demo () = |s| match s { Pair { n: "bad" } => 0 }\n', pairs, []),
            ('let demo () = |s| match s { Box { value: 1 } => 0, _ => 1 }\n', boxes, boxes[:1]),
            ('let demo () = |s| match s { Box { value } => value }\n', boxes, []),
            ('let demo () = |s| match s { View { item: Cell { y } } => y }\n', views, []),
            ('let demo () = |s| match s { View { item: Cell { y }, value: 1 } => y }\n',
             views, views[:1]),
            ('let demo () = |s| match s { View { item: Cell { x }, value: 1 } => x }\n',
             views, views),
            ('let demo () = |s| match s { View { item: Cell { x: false }, value: 1 } => 0 }\n',
             views, []),
            ('let demo () = |s| match s { View { item: right.Cell { x }, value: 1 } => x }\n',
             views, views[1:]),
            ('let caption (): String = "é😀" let demo () = |s| match s {\r\n'
             '    Pair { n, .. } => n\r\n}\r\n', pairs, pairs),
            ('let caption (): String = "😀" let demo () = Shade { value: 1 }\r\n', shades, shades[:1]),
            ("use right as left;\nuse left as l;\nlet demo () = Shade { value: 1 }\n",
             shades, ["l.Shade"]),
            ("let demo () = Shade {}\n", shades, []),
            ("let demo () = Shade { value: true }\n", shades, []),
            ("let demo () = Header { value: 1 }\n", headers, []),
            ('let demo (n: Int) = Pair { n, label: "ok" }\n', pairs, pairs),
            ('let n: Int = 1\nlet demo () = Pair { n, label: "ok" }\n', pairs, pairs),
            ('let demo (n: Int) = Pair { n: n + 1, label: "ok" }\n', pairs, pairs),
            ('let base = left.Pair { n: 1, label: "ok" }\n'
             'let demo () = Pair { n: 2, ..base }\n', pairs, pairs[:1]),
            ('let demo () = |base| Pair { n: 2, ..base }\n', pairs, []),
            ('let choose[T] (first: T) (second: T): T = first\n'
             'let demo (p: left.Pair) = choose(Pair { n: 1, label: "ok" }, p)\n', pairs, []),
            ('let choose[T] (first: T) (second: T): T = first\n'
             'let demo (p: left.Pair) = choose(p, Pair { n: 1, label: "ok" })\n', pairs, pairs[:1]),
            ('let choose[T] (first: T) (second: T): T = first\n'
             'let demo (p: left.Pair) = choose(Pair { n: 2, ..p }, p)\n', pairs, []),
            ('let demo (): left.Pair = Pair { n: 1, label: "ok" }\n', pairs, pairs[:1]),
            ('let demo (): Int = Pair { n: 1, label: "ok" }\n', pairs, []),
            ('let demo (): left.Pair = { Pair { n: 1, label: "ok" } }\n', pairs, pairs[:1]),
            ('let demo (): Array[left.Pair] = [Pair { n: 1, label: "ok" }]\n', pairs, pairs[:1]),
            ('let demo (p: left.Pair): Array[left.Pair] = [Pair { n: 1, label: "ok" }].push(p)\n',
             pairs, pairs[:1]),
            ('let demo (rx: Receiver[Int]): left.Pair = select { v = rx => Pair { n: 1, label: "ok" } }\n',
             pairs, pairs[:1]),
            ('let demo (rx: Receiver[Int]) = select { v = rx => left.Pair { n: 1, label: "ok" }, '
             'else => Pair { n: 2, label: "ok" } }\n', pairs, pairs[:1]),
            ('let demo (): left.Pair = [Pair { n: 1, label: "ok" }][0]\n', pairs, pairs[:1]),
            ('let take (p: left.Pair): Unit = ()\n'
             'let demo () = take([Pair { n: 1, label: "ok" }][0])\n', pairs, pairs[:1]),
            ('let demo (p: left.Pair): Array[left.Pair] = [Pair { n: 1, label: "ok" }].push(p).push(p)\n',
             pairs, pairs[:1]),
            ('let demo (): Array[left.Pair] = if true { [] } else { [Pair { n: 1, label: "ok" }] }\n',
             pairs, pairs[:1]),
            ('let consume (f: (Bool) -> Array[left.Pair]): Array[left.Pair] = f(true)\n'
             'let demo () = consume(|flag| match flag { true => [], false => [Pair { n: 1, label: "ok" }], })\n',
             pairs, pairs[:1]),
            ('let demo (): Ref[Ref[left.Pair]] = ref(ref(Pair { n: 1, label: "ok" }))\n', pairs, pairs[:1]),
            ('let demo (): Ref[Ref[left.Pair]] = Pair { n: 1, label: "ok" } |> ref |> ref\n', pairs, pairs[:1]),
            ('let demo (): Ref[left.Pair] = ref(Pair { n: 1, label: "ok" })\n', pairs, pairs[:1]),
            ('let use_pair (f: (Unit) -> left.Pair): left.Pair = f(())\n'
             'let demo () = use_pair(|u| Pair { n: 1, label: "ok" })\n', pairs, pairs[:1]),
            ('let demo (): (Unit) -> left.Pair = |u| Pair { n: 1, label: "ok" }\n', pairs, pairs[:1]),
            ('let demo (): Array[left.Pair] = Array.map([1], |n| Pair { n, label: "ok" })\n', pairs, pairs[:1]),
            ('let demo () = Array.fold([1], left.Pair { n: 1, label: "ok" }, '
             '|p, n| Pair { n, label: "ok" })\n', pairs, pairs[:1]),
            ('let demo (): left.Pair = { { { Pair { n: 1, label: "ok" } } } }\n', pairs, pairs[:1]),
            ('let demo (): Ref[left.Pair] = Pair { n: 1, label: "ok" } |> ref\n', pairs, pairs[:1]),
            ('let println (x: Int): Int = x\n'
             'let demo () = Pair { n: println(1), label: "ok" }\n', pairs, []),
            ('let convert (x: Int): Int = x\n'
             'let demo () = |x| Pair { n: convert(x), label: x }\n', pairs, []),
            ('let consume[T] (p: left.Pair) (a: T) (b: T): Unit = ()\n'
             'let demo () = |x| consume(Pair { n: x, label: "ok" }, x, "text")\n', pairs, []),
            ('let consume[T] (p: left.Pair) (a: T) (b: T): Unit = ()\n'
             'let demo () = |x| consume(Pair { n: x, label: "ok" }, x, 1)\n', pairs, []),
            ('let convert (x: Int): Int = x\n'
             'let demo () = |x| Pair { n: convert(x), label: "ok" }\n', pairs, []),
            ('let convert (x: Int): Int = x\n'
             'let demo (x: Int) = Pair { n: convert(x), label: "ok" }\n', pairs, pairs),
            ('let demo () = |n| Pair { n, label: "ok" }\n', pairs, []),
            ('let demo () = Pair { n: 1 }\n', pairs, []),
            ('let demo () = Pair { n: 1, label: "ok", other: 2 }\n', pairs, []),
            ('let demo (base: right.Pair) = Pair { n: 2, ..base }\n', pairs, pairs[1:]),
            ('let demo (base: left.Pair) = Pair { ..base }\n', pairs, pairs[:1]),
            ('let demo () = Pair { n: 2, ..left.Pair { n: 1, label: "ok" } }\n', pairs, pairs[:1]),
            ('let demo (base: Int) = Pair { n: 2, ..base }\n', pairs, []),
            ('let demo (base: left.Pair) = Pair { n: 1, n: 2, ..base }\n', pairs, []),
            ('let demo () = Cell { x: 1, y: 2 }\n', cells, cells[:1]),
            ('let demo (base: right.Cell) = Cell { y: 2, ..base }\n', cells, []),
            ('let demo (base: left.View[Int]) = View { item.x: 2, item.y: 3, ..base }\n', views, views[:1]),
            ('let demo (base: right.View[Int]) = View { item.x: 2, ..base }\n', views, views[1:]),
            ('let demo (base: right.View[Int]) = View { item.y: 2, ..base }\n', views, []),
            ('let demo (base: left.View[Int]) = View { item.x: 2, item.x: 3, ..base }\n', views, []),
            ('let demo (base: left.View[Int]) = View { item: base.item, item.x: 3, ..base }\n', views, []),
            ('let demo (base: left.View[Int]) = View { item.z: 2, ..base }\n', views, []),
            ('let demo (base: left.View[Int]) = View { value.x: 2, ..base }\n', views, []),
            ('let demo (base: left.View[Int]) = View { value: "x", ..base }\n', views, []),
            ('let demo () = View { item.x: 2 }\n', views, []),
            ('let choose[T] (first: left.Box[T]) (second: T): Unit = ()\n'
             'let demo () = choose(Box { value: 1 }, "text")\n', boxes, []),
            ('let choose[T] (first: T) (second: left.Box[T]): Unit = ()\n'
             'let demo () = choose(1, Box { value: 2 })\n', boxes, boxes[:1]),
            ('let demo (): left.Box[Int] = Box { value: 1 }\n', boxes, boxes[:1]),
            ('let consume[T] (p: left.Box[Int]) (a: T) (b: T): Unit = ()\n'
             'let demo () = |x| { let base = left.Box { value: x }; '
             'consume(Box { value: 1, ..base }, x, "text") }\n', boxes, []),
            ('let demo () = |x| { let base = left.Box { value: x }; '
             'Pair { n: base.value, label: "ok" } }\n', pairs, []),
            ('let demo () = Box { value: 1 }\n', boxes, boxes[:1]),
            ('let demo (base: left.Box[U8]) = Box { value: 2, ..base }\n', boxes, boxes[:1]),
            ('let make (): left.Box[U8] = left.Box { value: 1 }\n'
             'let demo () = Box { value: 2, ..make() }\n', boxes, []),
            ('let demo (n: U8) = Box { value: n, ..left.Box { value: 2 } }\n', boxes, []),
            ('let demo (n: U8) = Box { value: 1, ..left.Box { value: n } }\n', boxes, []),
            ('let make (): left.Pair = left.Pair { n: 1, label: "ok" }\n'
             'let demo () = Pair { n: 2, ..make() }\n', pairs, pairs[:1]),
        )
        # The guarded compiler has a per-process deadline. Keep each live
        # session short even on slower runners without relaxing that limit.
        for start in range(0, len(cases), 16):
            check_ambiguous_name_batch(compiler, project, scratch, paths, definitions,
                                       cases[start:start + 16], "AMBIGUOUS_TYPE_NAME")

        ready = ["left.Amber.Ready", "left.Zulu.Ready", "right.Alpha.Ready"]
        marks = ["left.Zulu.Mark", "right.Alpha.Mark"]
        resets = ["hidden.Secret.Reset", "left.Zulu.Reset", "right.Alpha.Reset"]
        puts = ["left.Store.Put", "right.Bag.Put"]
        variants = (
            ('let label (): String = "é😀" let demo () = Ready\r\n', ready, ready),
            ('let demo () = Mark\n', marks, marks),
            ('let demo (): right.Alpha = Ready\n', ready, ready[2:]),
            ('let demo (): Int = Ready\n', ready, []),
            ('let demo (): (Int) -> left.Zulu = Mark\n', marks, marks[:1]),
            ('let demo (): (Int) -> right.Alpha = Mark\n', marks, []),
            ('let demo () = [Ready, left.Zulu.Ready]\n', ready, ready[1:2]),
            ('let demo () = Ready.to_string()\n', ready, ready),
            ('let demo (left: Int) = Ready\n', ready, ready[2:]),
            ('use left as l;\nlet demo (left: Int) = Ready\n',
             ready, ["l.Amber.Ready", "l.Zulu.Ready", "right.Alpha.Ready"]),
            ('use left as l;\nlet demo () = Mark(1)\n', marks, marks[:1]),
            ('use left as l;\nlet demo (left: Int) = Mark("text")\n', marks, marks[1:]),
            # left.Zulu.Ready would typecheck as a field read, not the variant.
            ('let demo (left: Shadow) = Ready\n'
             'struct Fake { pub Ready: Int } struct Shadow { pub Zulu: Fake }\n', ready, ready[2:]),
            ('use right as left;\nuse left as l;\nlet demo () = Mark(1)\n', marks, ["l.Zulu.Mark"]),
            ('let demo () = Mark(1)\n', marks, marks[:1]),
            ('let demo () = Mark(1) let bad (): Int = "oops"\n', marks, []),
            ('let demo () = Mark("text")\n', marks, marks[1:]),
            ('let demo () = Mark(true)\n', marks, []),
            ('let demo () = Mark(1, 2)\n', marks, []),
            ('let demo (): right.Alpha = Mark(1)\n', marks, []),
            ('let demo () = Reset()\n', resets, resets[1:]),
            ('let demo () = Put(1, "text")\n', puts, puts[1:]),
            ('let demo () = Put(1, 2)\n', puts, puts[:1]),
            ('let demo (): left.Store[String] = Put(1, 2)\n', puts, []),
            ('let take (x: right.Alpha): Unit = ()\nlet demo () = take(Mark("a"))\n', marks, marks[1:]),
            ('let demo () = |s| match s { Ready => 1, _ => 0 }\n', ready, ready),
            ('let demo () = |s| match s { Ready => 1 }\n', ready, ready[:1]),
            ('let demo () = |s| match s { Mark(n) => 0, _ => 0 }\n', marks, marks),
            ('let demo () = |s| match s { Mark(n) => n, _ => 0 }\n', marks, marks[:1]),
            ('let demo () = |s| match s { Mark(n) => n, _ => "unknown" }\n', marks, marks[1:]),
            ('let demo () = |s| match s { Mark(n) => n + 1, _ => 0 }\n', marks, marks[:1]),
            ('let demo () = |s| match s { Mark(1) => 0, _ => 1 }\n', marks, marks[:1]),
            ('let demo () = |s| match s { Mark(a, b) => 1, _ => 0 }\n', marks, []),
            ('let demo () = |s| match s { Mark(n) => 0, right.Alpha.Ready => 2, _ => 1 }\n',
             marks, marks[1:]),
            ('let demo () = |s| match s { Some(Mark(n)) => n, _ => 0 }\n', marks, marks[:1]),
            ('let demo () = |s| match s { Reset() => 1, _ => 0 }\n', resets, resets[1:]),
        )
        # Each candidate can start a compiler check, including an alias retry.
        for start in range(0, len(variants), 5):
            check_ambiguous_name_batch(compiler, project, scratch, paths, definitions,
                                       variants[start:start + 5], "AMBIGUOUS_VARIANT")


def check_ambiguous_name_controls(code, check_disk, change, clean):
    if code == "AMBIGUOUS_TYPE_NAME":
        for source in (
            'let demo (s: left.Pair): Int = match s { Pair { n } => n }\n',
            'let demo (s: right.Pair): Int = { let Pair { n } = s; n }\n',
            'let demo (): (right.Pair) -> Int = |s| match s { Pair { n } => n }\n',
            'let demo (): (left.Pair) -> Int = |s| { let Pair { n } = s; n }\n',
            'let use_pair (f: (left.Pair) -> Int): Unit = ()\n'
            'let demo () = use_pair(|s| match s { Pair { n } => n })\n',
            'let demo (s: left.View[Int]): Int = match s { View { item: Cell { y } } => y }\n',
        ):
            assert check_disk(source, 0) == []
        [wrong] = check_disk('let demo (s: left.Pair): Int = match s { right.Pair { n } => n }\n', 1)
        assert 'left.Pair != right.Pair' in wrong['message'], wrong
        [handle] = check_disk("let demo () = third.Shade {}\n", 1)
        assert "handle Shade cannot be built" in handle["message"], handle
    else:
        for source in (
            'let demo (s: right.Alpha): Int = match s { Ready => 1, _ => 0 }\n',
            'let demo (s: left.Zulu): Int = match s { Mark(n) => n, _ => 0 }\n',
            'enum Local { Ready, Mark(Int) }\nlet demo (): Local = Ready\nlet make (): Local = Mark(1)\n',
            'let demo () = left.Zulu.Mark(1)\n',
        ):
            assert check_disk(source, 0) == []
            assert change(source) == []
        source = 'enum Repeat { On }\nenum Repeat { On }\nlet demo () = On\n'
        [report] = check_disk(source, 1)
        [editor] = change(source)
        assert report["code"] == editor["code"] == "AMBIGUOUS_VARIANT"
        assert report["data"] == editor["data"] == {"name": "On", "candidates": ["Repeat.On"]}
        for diagnostic in (report, editor["data"]):
            assert "fix" not in diagnostic and "fixes" not in diagnostic
        offsets = [m.start() for m in re.finditer(r"\bOn\b", source)]
        assert [note["location"]["start"] for note in report["related"]] == offsets[:2]
        assert [link["location"]["range"]["start"] for link in editor["relatedInformation"]] == [
            diagnostic_position(source, offset) for offset in offsets[:2]
        ]
        assert change(clean) == []


def check_ambiguous_name_batch(compiler, project, scratch, paths, definitions, cases, code):
    path = project / "main.plum"
    clean = "struct Shade {}\nlet demo (x: Shade): Shade = Shade {}\n"
    path.write_bytes(clean.encode())
    document = {"uri": uri(path)}
    client = Client(compiler, scratch)

    version = 0

    def change(source):
        nonlocal version
        version += 1
        client.send("textDocument/didChange", {
            "textDocument": {**document, "version": version},
            "contentChanges": [{"text": source}],
        })
        client.request("textDocument/formatting")
        notice = client.notifications[-1]["params"]
        assert notice["uri"] == uri(path), notice
        return notice["diagnostics"]

    def actions(editor):
        return client.request("textDocument/codeAction", {
            "textDocument": document, "range": editor["range"],
            "context": {"only": ["quickfix"], "diagnostics": [editor]},
        })

    def check_disk(source, status):
        path.write_bytes(source.encode())
        return cli_json_report(compiler, status, native_path(project), "--diagnostics=json")["diagnostics"]

    try:
        client.request("initialize", {"capabilities": {
            "workspace": {"workspaceEdit": {"documentChanges": True}},
            "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
        }})
        client.send("textDocument/didOpen", {
            "textDocument": {**document, "text": clean, "version": 0}
        })
        assert check_disk(clean, 0) == []
        check_ambiguous_name_controls(code, check_disk, change, clean)
        path.write_bytes(clean.encode())
        for source, candidates, choices in cases:
            name = candidates[0].rsplit(".", 1)[1]
            # A positional pattern may repeat the name after the ambiguous one.
            # Qualified names in annotations and spreads are excluded.
            occurrence = re.search(r"(?<![.\w])" + re.escape(name) + r"\b", source)
            start = occurrence.start()
            end = start + len(name)
            span = {"start": diagnostic_position(source, start),
                    "end": diagnostic_position(source, end)}
            data = {"name": name, "candidates": candidates}
            [report] = check_disk(source, 1)
            assert report["code"] == code and report["data"] == data, report
            if code == "AMBIGUOUS_VARIANT":
                assert "write " + candidates[0] in report["message"], report
            location = report["location"]
            assert (location["start"], location["end"]) == (start, end), report
            path.write_bytes(clean.encode())
            [editor] = change(source)
            assert editor["range"] == span, editor
            assert (editor["code"], editor["message"]) == (report["code"], report["message"]), editor
            assert {k: v for k, v in editor["data"].items() if k not in ("fix", "fixes")} == data
            assert len(report["related"]) == len(editor["relatedInformation"]) == len(candidates)
            for identity, note, link in zip(candidates, report["related"], editor["relatedInformation"]):
                module, *owner, _ = identity.split(".")
                text = definitions[module]
                # Two variants can share a spelling in the same file.
                first = text.index(name, text.index("enum " + owner[0]) if owner else 0)
                last = first + len(name)
                loc = note["location"]
                file_bytes = bytes.fromhex(loc["pathHex"]).replace(b"\\", b"/")
                assert file_bytes.endswith(f"/project/{module}/types.plum".encode()), note
                assert (loc["start"], loc["end"]) == (first, last), note
                assert link == {"message": f"{identity} declared here", "location": {
                    "uri": uri(paths[module]), "range": {
                        "start": diagnostic_position(text, first),
                        "end": diagnostic_position(text, last),
                    },
                }}, link
            fixes = [{"title": f"Replace with `{choice}`",
                      "edits": [{"start": start, "end": end, "text": choice}]} for choice in choices]
            if len(fixes) == 1:
                assert report.get("fix") == fixes[0] and "fixes" not in report, (source, report)
            elif fixes:
                assert report.get("fixes") == fixes and "fix" not in report, (source, report)
            else:
                assert "fix" not in report and "fixes" not in report, report
            offered = actions(editor)
            assert len(offered) == len(choices), offered
            for choice, fix, action in zip(choices, fixes, offered):
                assert action["title"] == fix["title"] and action["kind"] == "quickfix", action
                assert action["edit"]["documentChanges"] == [{
                    "textDocument": {**document, "version": version},
                    "edits": [{"range": span, "newText": choice}],
                }], action
                assert check_disk(source[:start] + choice + source[end:], 0) == []
            path.write_bytes(clean.encode())
            assert change(clean) == []
            assert actions(editor) == []
        [typo] = change("let demo (x: Shdae): Unit = ()\n")
        assert typo["code"] == "UNRESOLVED_NAME" and actions(typo) == [], typo
        assert client.request("shutdown") is None
        client.send("exit")
        client.proc.wait(timeout=10)
        assert client.proc.returncode == 0, client.proc.stderr.read().decode()
    finally:
        if client.proc.poll() is None:
            client.proc.kill()
            client.proc.wait()


def check_private_type_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-private-types-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        model = project / "model"
        model.mkdir(parents=True)
        scratch.mkdir()
        path, declaration = project / "main.plum", model / "model.plum"
        definitions = (
            'let label (): String = "é😀" struct Secret[T] { value: T }\r\n'
            "enum Shade { Dark }\r\n"
            'extern "C" { fn release(raw: Int); }\r\n'
            "handle Resource { on_drop: release }\r\n"
            'extern "C" struct Header { value: Int }\r\n'
            'extern "C" struct Packet { header: Header }\r\n'
            "let own (s: Secret[Int]) (shade: Shade) (r: Resource) (p: RawPtr[Header]): Unit = ()\r\n"
            "pub struct Public { pub value: Int }\r\n"
        )
        declaration.write_bytes(definitions.encode())
        clean = "use model as m;\nlet demo (x: m.Public): Unit = ()\n"
        path.write_bytes(clean.encode())
        cases = (
            ('use model as m;\r\nlet label (): String = "😀" '
             "let demo (x: Array[m . Secret[Int]]): Unit = ()\r\n", "m . Secret", "struct"),
            ("let demo (x: Secret[Int]): Unit = ()\n", "Secret", "struct"),
            ("use model as m;\nstruct Wrapper { value: m.Secret }\n", "m.Secret", "struct"),
            ("use model as m;\nlet demo (): m.Shade = ()\n", "m.Shade", "enum"),
            ("let demo (x: model.Resource): Unit = ()\n", "model.Resource", "handle"),
            ("use model as m;\nlet demo (x: m.Resource): Unit = ()\n", "m.Resource", "handle"),
            ("use model as m;\nlet demo (x: m.Header): Unit = ()\n", "m.Header", "native_record"),
            ("use model as m;\nlet demo (p: RawPtr[m.Header]): Unit = ()\n", "m.Header", "native_record"),
            ('use model as m;\nextern "C" struct Outer { header: m.Header }\n', "m.Header", "native_record"),
            ("use model as m;\nlet size = NativeLayout.size_of[m.Header]()\n", "m.Header", "native_record"),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            assert cli_json_report(compiler, 0, native_path(project), "--diagnostics=json")["diagnostics"] == []
            for source, spelling, kind in cases:
                start = source.index(spelling)
                end = start + len(spelling)
                name = spelling.replace(" ", "")
                leaf = name.rsplit(".", 1)[-1]
                first = definitions.index(leaf)
                last = first + len(leaf)
                data = {"name": name, "kind": kind, "declaringModule": "model"}
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                notice = client.notifications[-1]["params"]
                assert notice["uri"] == uri(path), notice
                [editor] = notice["diagnostics"]
                assert editor["code"] == "PRIVATE_TYPE" and editor["data"] == data, editor
                assert editor["range"] == {"start": diagnostic_position(source, start),
                                           "end": diagnostic_position(source, end)}, editor
                assert path.read_bytes() == clean.encode()
                path.write_bytes(source.encode())
                [report] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                for key in ("code", "message", "data"):
                    assert report[key] == editor[key], report
                location = report["location"]
                assert (location["start"], location["end"]) == (start, end), report
                [note] = report["related"]
                loc = note["location"]
                file_bytes = bytes.fromhex(loc["pathHex"]).replace(b"\\", b"/")
                assert file_bytes.endswith(b"/project/model/model.plum"), note
                assert (loc["start"], loc["end"]) == (first, last), note
                assert editor["relatedInformation"] == [{
                    "message": "Type declared here",
                    "location": {"uri": uri(declaration), "range": {
                        "start": diagnostic_position(definitions, first),
                        "end": diagnostic_position(definitions, last),
                    }},
                }], editor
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


def check_type_arity_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-type-arity-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        model = project / "model"
        model.mkdir(parents=True)
        scratch.mkdir()
        path, declaration = project / "main.plum", model / "model.plum"
        definitions = ('let label (): String = "é😀" pub struct Box[T] { pub value: T }\r\n'
                       "pub enum Choice[A, B] { First(A), Second(B) }\r\n")
        declaration.write_bytes(definitions.encode())
        clean = "use model as m;\nlet demo (value: m.Box[Int]): Unit = ()\n"
        path.write_bytes(clean.encode())
        cases = (
            ("let demo (x: Array): Unit = ()\n", "Array", 1, 0, None),
            ("let demo (x: Array[]): Unit = ()\n", "Array", 1, 0, None),
            ("let demo (x: Array[Int, String]): Unit = ()\n", "Array", 1, 2, None),
            ('let label (): String = "é😀" let demo (x: Array[Result[Int]]): Unit = ()\r\n',
             "Result", 2, 1, None),
            ("let demo (x: RawPtr[]): Unit = ()\n", "RawPtr", 1, 0, None),
            ("let demo (x: I64[Int]): Unit = ()\n", "I64", 0, 1, None),
            ("use model as m;\r\nlet demo (x: m . Box): Unit = ()\r\n", "m . Box", 1, 0, "Box"),
            ("use model as m;\nlet demo (x: Array[m.Choice[Int]]): Unit = ()\n",
             "m.Choice", 2, 1, "Choice"),
            ("use model as m;\nstruct Wrapper { value: m.Box[Int, String] }\n",
             "m.Box", 1, 2, "Box"),
            ("struct Wrapper { value: Later[] }\nstruct Later[T] { value: T }\n", "Later", 1, 0, "struct Later"),
            ("enum Same { Case }\nstruct Same[T] { item: T }\nlet demo (x: Same): Unit = ()\n",
             "Same", 1, 0, "struct Same"),
            ("let demo[T] (x: T[Int]): Unit = ()\n", "T", 0, 1, "T"),
            ('extern "C" { fn release(raw: Int); }\nhandle Resource { on_drop: release }\n'
             'let demo (x: Resource[Int]): Unit = ()\n', "Resource", 0, 1, "Resource"),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            for source, spelling, expected, actual, declared in cases:
                start = source.index(spelling) if spelling == "Later" else source.rindex(spelling)
                end = start + len(spelling)
                name = spelling.replace(" ", "")
                data = {"name": name, "expected": expected, "actual": actual}
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                notice = client.notifications[-1]["params"]
                assert notice["uri"] == uri(path), notice
                [editor] = notice["diagnostics"]
                assert editor["code"] == "TYPE_ARITY_MISMATCH" and editor["data"] == data, editor
                assert editor["range"] == {"start": diagnostic_position(source, start),
                                           "end": diagnostic_position(source, end)}, editor
                assert path.read_bytes() == clean.encode()
                path.write_bytes(source.encode())
                [report] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                for key in ("code", "message", "data"):
                    assert report[key] == editor[key], report
                location = report["location"]
                assert (location["start"], location["end"]) == (start, end), report
                if declared is None:
                    assert "related" not in report and "relatedInformation" not in editor
                else:
                    target, text = (declaration, definitions) if "." in name else (path, source)
                    last = text.index(declared) + len(declared)
                    first = last - len(name.rsplit(".", 1)[-1])
                    [note] = report["related"]
                    loc = note["location"]
                    file_bytes = bytes.fromhex(loc["pathHex"]).replace(b"\\", b"/")
                    assert file_bytes.endswith(b"/" + target.relative_to(root).as_posix().encode()), note
                    assert (loc["start"], loc["end"]) == (first, last), note
                    assert editor["relatedInformation"] == [{
                        "message": note["message"],
                        "location": {"uri": uri(target), "range": {
                            "start": diagnostic_position(text, first),
                            "end": diagnostic_position(text, last),
                        }},
                    }], editor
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


def check_call_arity_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-call-arity-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        double = "let double (n: Int): Int = n * 2\r\n"
        add = "let add (first: Int) (second: Int): Int = first + second\r\n"
        clean = (add + "let unit (): Int = 1\r\n"
                 "let partial (): (Int) -> Int = add(unit())\r\n"
                 "let lookup (m: Map[Int, Int]): (Int) -> Option[Int] = m.get()\r\n"
                 "let join_with (xs: Array[String]): (String) -> String = xs.join()\r\n"
                 "struct Box { value: Int }\r\n"
                 "let Box.get (box: Box): Box = box\r\n"
                 "let chain (box: Box): Box = box" + ".get()" * 24 + "\r\n")
        path.write_bytes(clean.encode())
        cases = (
            (double + 'let demo (): Int = { let label = "😀"; double(1, 2 + 3) }\r\n',
             "2 + 3", 1, 2, None),
            (add + "let demo (): Int = add()\r\n", ")", 2, 0, "first: Int"),
            ("let demo (values: Array[Int]): Array[Int] = values.map()\n", ")", 2, 1, None),
            ('extern "C" { fn foreign(a: Int, b: Int) -> Int; }\n'
             'let demo (): Int = unsafe { foreign(1) }\n', ")", 2, 1, "b: Int"),
            ("let demo (apply: (Int) -> Int): Int = apply()\n", ")", 1, 0, None),
            ("let Namespace.add (a: Int) (b: Int): Int = a + b\n"
             "let demo (): Int = Namespace.add(1)()\n", ")", 1, 0, "b: Int"),
            ("let demo (): Int = (|a: Int, remaining: Int| a + remaining)(1)()\n",
             ")", 1, 0, "remaining"),
            ('let demo (): Unit = 42 |> println("extra")\n', "42", 1, 2, None),
            ('let demo (): Int = "abc".hash(42)\n', "42", 0, 1, None),
            ('let demo (): String = "a".concat()\n', ")", 2, 1, None),
            ('let demo (): String = String.concat()\n', ")", 2, 0, None),
            ('let demo (): CStr = String.as_cstr("a", 42)\n', "42", 1, 2, None),
            ("let demo (r: Ref[Int]): Int = r.get(9)\n", "9", 1, 2, None),
            ("let demo (r: Ref[Int]): Unit = r.set(1, 2)\n", "2", 1, 2, None),
            ("let demo (r: Ref[Int]): Unit = Ref.set(r, 1, 2)\n", "2", 2, 3, None),
            ("let demo (xs: Array[Int]): Array[Int] = xs.set(0)\n", ")", 2, 1, None),
            ("let demo (t: Task[Int]): Int = t.join(9)\n", "9", 1, 2, None),
            ("let demo () = channel[Int](42)\n", "42", 0, 1, None),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            client.request("textDocument/formatting")
            assert client.notifications[-1]["params"]["diagnostics"] == []
            for source, highlighted, expected, actual, parameter in cases:
                start = source.rindex(highlighted)
                end = start + len(highlighted)
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                [editor] = client.notifications[-1]["params"]["diagnostics"]
                assert editor["code"] == "CALL_ARITY_MISMATCH", editor
                assert editor["data"] == {"expected": expected, "actual": actual}, editor
                assert editor["range"] == {"start": diagnostic_position(source, start),
                                           "end": diagnostic_position(source, end)}, editor
                assert path.read_bytes() == clean.encode()

                path.write_bytes(source.encode())
                [report] = cli_json_report(compiler, 1, native_path(path), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                for field in ("code", "data", "message"):
                    assert report[field] == editor[field], report
                location = report["location"]
                assert (location["start"], location["end"]) == (start, end), report
                if parameter is None:
                    assert "related" not in report and "relatedInformation" not in editor
                else:
                    param_start = source.index(parameter)
                    param_end = param_start + len(parameter)
                    [related] = report["related"]
                    assert related["location"] == {"pathHex": location["pathHex"],
                                                    "start": param_start, "end": param_end}, related
                    assert editor["relatedInformation"] == [{
                        "message": "Parameter declared here",
                        "location": {"uri": uri(path), "range": {
                            "start": diagnostic_position(source, param_start),
                            "end": diagnostic_position(source, param_end),
                        }},
                    }], editor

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


def check_variant_arity_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-variant-arity-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        module = project / "events"
        module.mkdir()
        declaration = module / "events.plum"
        definitions = 'let label (): String = "é😀"\r\npub enum Event[T] { Pair(T, T), Empty }\r\n'
        declaration.write_bytes(definitions.encode())

        local = "enum State { Ready(Int), Done }\n"
        imported = "use events as e;\r\n"
        clean = imported + "let demo (): e.Event[Int] = e.Event.Pair(1, 2)\r\n"
        path.write_bytes(clean.encode())
        cases = (
            (local + "let demo (): State = Ready()\n",
             ")", "Ready", "State", 1, 0, path),
            (local + "let demo () = Ready(1, 2 + 3)\n",
             "2 + 3", "Ready", "State", 1, 2, path),
            (imported + 'let demo (): e.Event[Int] = { let label = "😀"; e.Event.Pair(1) }\r\n',
             ")", "Pair", "events.Event", 2, 1, declaration),
            (imported + "let demo () = 1 |> e.Event.Pair\r\n",
             "Pair", "Pair", "events.Event", 2, 1, declaration),
            (imported + "let demo () = 42 |> e.Event.Empty\r\n",
             "42", "Empty", "events.Event", 0, 1, declaration),
            (imported + "let demo () = e.Event.Empty(e.Event.Pair(1, 2))\r\n",
             "e.Event.Pair(1, 2)", "Empty", "events.Event", 0, 1, declaration),
            (imported + "let demo () = Some(e.Event.Pair(1))\r\n",
             "))", "Pair", "events.Event", 2, 1, declaration),
            (local + "let demo (v: State): Int = match v { Ready => 1, Done => 0 }\n",
             "Ready", "Ready", "State", 1, 0, path),
            (imported + "let demo (v: e.Event[Int]): Int = match v { e.Event.Pair() => 1, _ => 0 }\r\n",
             "Pair", "Pair", "events.Event", 2, 0, declaration),
            (imported + 'let demo (v: e.Event[Int]): Int = { let label = "😀"; '
             'match v { e.Event.Pair(x, y, (1, false)) => x, _ => 0 } }\r\n',
             "(1, false)", "Pair", "events.Event", 2, 3, declaration),
            (imported + "let demo (v: Option[e.Event[Int]]): Int = match v { Some(e.Event.Pair(x)) => x, _ => 0 }\r\n",
             "Pair", "Pair", "events.Event", 2, 1, declaration),
            (imported + "let demo (v: Option[e.Event[Int]]): Int = match v { Some(e.Event.Empty(_)) => 1, _ => 0 }\r\n",
             "_)", "Empty", "events.Event", 0, 1, declaration),
            ("let demo (): Option[Int] = Some()\n",
             ")", "Some", "Option", 1, 0, None),
        )
        check_variant_diagnostic_cases(compiler, project, scratch, path, clean, [
            (
                source, marker, 1 if marker in ("))", "_)") else len(marker),
                "VARIANT_ARITY_MISMATCH",
                {"tag": tag, "enumName": owner, "expected": expected, "actual": actual},
                None if declared is None else (declared, source if declared == path else definitions),
            )
            for source, marker, tag, owner, expected, actual, declared in cases
        ])


def check_variant_payload_type_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-variant-payload-type-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        module = project / "events"
        module.mkdir()
        declaration = module / "events.plum"
        definitions = ('let label (): String = "é😀"\r\n'
                       'pub enum Inner { End }\r\n'
                       'pub enum Other { Nope }\r\n'
                       'pub struct Cell[T] { pub item: T }\r\n'
                       'pub enum Event[T] { Pair(T, T), Tuple((T, Bool)), Record(Cell[T]), Nested(Inner), '
                       'Callback((U8) -> U8), Fn((Int) -> Int), Work((Int) -> Event[Int]) }\r\n')
        declaration.write_bytes(definitions.encode())
        imported = "use events as e;\r\n"
        clean = imported + "let demo (): e.Event[Int] = e.Event.Pair(1, 2)\r\n"
        path.write_bytes(clean.encode())
        cases = (
            ('let demo () = e.Event.Pair(1, "wrong")\r\n',
             '"wrong"', "Pair", 2, "Int", "String"),
            ('let demo (): e.Event[Int] = e.Event.Pair("wrong", 1)\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo (): Option[e.Event[Int]] = { let label = "😀"; Some(e.Event.Pair("wrong", 1)) }\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo () = { let value: e.Event[Int] = e.Event.Pair("wrong", 1); value }\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo () = { let value: e.Event[Int] = e.Event.Pair("wrong", 1); '
             'value == e.Event.Pair(0, 0) }\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo () = { let value: Array[(e.Event[Int], Bool)] = '
             '[(e.Event.Pair("wrong", 1), true)]; value }\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo () = { let f: (Int) -> e.Event[Int] = |n| e.Event.Pair("wrong", n); f }\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let take (value: e.Event[Int]): Unit = ()\r\n'
             'let demo () = take(e.Event.Pair("wrong", 1))\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo (wide: Int): e.Event[U8] = e.Event.Pair(1, wide)\r\n',
             'wide', "Pair", 2, "U8", "Int"),
            ('let demo () = { let label = "😀"; Some(e.Event.Pair(1, "wrong")) }\r\n',
             '"wrong"', "Pair", 2, "Int", "String"),
            ('let demo (): e.Event[Int] = "wrong" |> e.Event.Pair(1)\r\n',
             '"wrong"', "Pair", 2, "Int", "String"),
            ('let demo (): e.Event[Int] = e.Event.Callback(|n| "wrong")\r\n',
             '|n| "wrong"', "Callback", 1, "(U8) -> U8", "(U8) -> String"),
            ('let demo (): e.Event[Int] = e.Event.Fn(|a, b| if a { b + 1 } else { 0 })\r\n',
             '|a, b| if a { b + 1 } else { 0 }', "Fn", 1, "(Int) -> Int", "(Bool, Int) -> Int"),
            ('let demo () = e.Event.Work(|n| e.Event.Pair("wrong", n))\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo (v: e.Event[Int]): Int = match v { e.Event.Pair(1, "wrong") => 1, _ => 0 }\r\n',
             '"wrong"', "Pair", 2, "Int", "String"),
            ('let demo (v: Option[e.Event[Bool]]): Int = '
             'match v { Some(e.Event.Pair(-0, _)) => 1, _ => 0 }\r\n',
             '-0', "Pair", 1, "Bool", "Int"),
            ('let demo (v: e.Event[Int]): Int = { let label = "😀"; '
             'match v { e.Event.Tuple((1, "éscaped\\\\t")) => 1, _ => 0 } }\r\n',
             '"éscaped\\\\t"', "Tuple", 1, "Bool", "String"),
            ('let demo (v: e.Event[Int]): Int = '
             'match v { e.Event.Record(e.Cell { item: 2.5 }) => 1, _ => 0 }\r\n',
             '2.5', "Record", 1, "Int", "Float"),
            ('let demo (v: e.Event[Int]): Int = '
             'match v { e.Event.Pair((1 | "wrong"), 2) => 1, _ => 0 }\r\n',
             '"wrong"', "Pair", 1, "Int", "String"),
            ('let demo (v: e.Event[Int]): Int = '
             'match v { e.Event.Nested(e.Other.Nope) => 1, _ => 0 }\r\n',
             'e.Other.Nope', "Nested", 1, "events.Inner", "events.Other"),
            ('let demo (v: e.Event[Bool]): Int = '
             'match v { e.Event.Pair(_, ((1, "wrong"), true)) => 1, _ => 0 }\r\n',
             '((1, "wrong"), true)', "Pair", 2, "Bool", "((Int, String), Bool)"),
            ('let demo (v: e.Event[Bool]): Int = '
             'match v { e.Event.Pair(_, e.Cell { item: (1, "wrong") }) => 1, _ => 0 }\r\n',
             'e.Cell { item: (1, "wrong") }', "Pair", 2, "Bool", "events.Cell[(Int, String)]"),
            ('let demo (v: e.Event[Bool]): Int = '
             'match v { e.Event.Pair(_, e.Event.Pair("a", "b")) => 1, _ => 0 }\r\n',
             'e.Event.Pair("a", "b")', "Pair", 2, "Bool", "events.Event[String]"),
        )
        cases = [
            (
                imported + source, highlighted, len(highlighted), "VARIANT_PAYLOAD_TYPE_MISMATCH",
                {"tag": tag, "enumName": "events.Event", "payload": payload,
                 "expected": expected, "actual": actual},
                (declaration, definitions),
            )
            for source, highlighted, tag, payload, expected, actual in cases
        ] + [
            (
                'let demo (v: Option[Int]): Int = match v { Some(false) => 1, _ => 0 }\n',
                'false', 5, "VARIANT_PAYLOAD_TYPE_MISMATCH",
                {"tag": "Some", "enumName": "Option", "payload": 1, "expected": "Int", "actual": "Bool"},
                None,
            ),
        ]
        for start in range(0, len(cases), 10):
            check_variant_diagnostic_cases(compiler, project, scratch, path, clean, cases[start:start + 10])


def check_variant_diagnostic_cases(compiler, project, scratch, path, clean, cases):
    client = Client(compiler, scratch)
    try:
        client.request("initialize", {"capabilities": {
            "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
        }})
        client.notify("didOpen", path, clean)
        client.request("textDocument/formatting")
        assert client.notifications[-1]["params"]["diagnostics"] == []
        for source, marker, width, code, data, declared in cases:
            start = source.rindex(marker)
            end = start + width
            client.notify("didChange", path, source)
            client.request("textDocument/formatting")
            [editor] = client.notifications[-1]["params"]["diagnostics"]
            assert editor["code"] == code, (source, editor)
            assert editor["data"] == data, (source, editor)
            assert editor["range"] == {
                "start": diagnostic_position(source, start), "end": diagnostic_position(source, end),
            }, (source, editor)
            assert path.read_bytes() == clean.encode()

            path.write_bytes(source.encode())
            [report] = cli_json_report(compiler, 1, native_path(project), "--diagnostics=json")["diagnostics"]
            path.write_bytes(clean.encode())
            for field in ("code", "data", "message"):
                assert report[field] == editor[field], report
            location = report["location"]
            assert (location["start"], location["end"]) == (start, end), (source, report)
            if declared is None:
                assert "related" not in report and "relatedInformation" not in editor
            else:
                declared_path, text = declared
                tag = data["tag"]
                tag_start = text.index(tag)
                tag_end = tag_start + len(tag)
                message = f'{data["enumName"]}.{tag} declared here'
                [related] = report["related"]
                assert related["message"] == message, related
                related_loc = related["location"]
                related_path = bytes.fromhex(related_loc["pathHex"]).replace(b"\\", b"/")
                assert related_path.endswith(f"/project/{declared_path.relative_to(project).as_posix()}".encode()), related
                assert (related_loc["start"], related_loc["end"]) == (tag_start, tag_end), related
                assert editor["relatedInformation"] == [{
                    "message": message,
                    "location": {"uri": uri(declared_path), "range": {
                        "start": diagnostic_position(text, tag_start),
                        "end": diagnostic_position(text, tag_end),
                    }},
                }], editor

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



def check_type_diagnostics(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-type-diagnostics-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        both = ('let count ():\n    Int = "bad"\n'
                'enum State { Ready, Done, Busy }\n'
                'let score (state: State): Int = {\n'
                '    let label = "é😀"; match state {\n'
                '        Ready => 1\n'
                '    }\n'
                '}\n')
        missing = both.replace('"bad"', '0')
        clean = (missing.replace('():\n    Int', '(): Int')
                 .replace('Ready => 1', 'Ready => 1, Done => 2, Busy => 3'))
        path.write_text(clean)
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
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
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert (editor.get("code"), editor.get("data"), editor["message"]) == (code, data, message), editor
                assert editor["range"] == {"start": diagnostic_position(source, start),
                                           "end": diagnostic_position(source, end)}, editor
                assert path.read_text() == clean
                if code == "RETURN_TYPE_MISMATCH":
                    declared = source.index("Int")
                    assert editor["relatedInformation"] == [{
                        "location": {"uri": uri(path), "range": {
                            "start": diagnostic_position(source, declared),
                            "end": diagnostic_position(source, declared + len("Int")),
                        }},
                        "message": "Return type declared here",
                    }], editor
                else:
                    assert "relatedInformation" not in editor, editor

                path.write_bytes(source.encode())
                expected = check_report(compiler, path, 2)
                [worker] = expected["diagnostics"]
                assert (worker.get("code"), worker.get("data"), worker["message"]) == (code, data, message), worker
                if code == "NON_EXHAUSTIVE_MATCH":
                    fix = worker["fix"]
                    assert fix["title"] == "Add missing match arms", fix
                    assert [edit["text"] for edit in fix["edits"]] == [
                        ",", '        Done => todo("implement Done"),\n'
                             '        Busy => todo("implement Busy"),\n',
                    ], fix
                    assert all(edit["start"] == edit["end"] for edit in fix["edits"]), fix
                else:
                    assert "fix" not in worker, worker
                location = worker["location"]
                assert (location["start"], location["end"]) == (start, end), worker
                if code == "RETURN_TYPE_MISMATCH":
                    assert worker["related"] == [{
                        "location": {"pathHex": location["pathHex"], "start": declared,
                                     "end": declared + len("Int")},
                        "message": "Return type declared here",
                    }], worker
                else:
                    assert "related" not in worker, worker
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
                if code == "RETURN_TYPE_MISMATCH":
                    assert project_error["related"] == [{
                        **worker["related"][0],
                        "location": {**worker["related"][0]["location"],
                                     "pathHex": project_location["pathHex"]},
                    }], project_error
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


def check_duplicate_declarations(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-duplicate-declarations-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        clean = (
            "struct Profile { age: Int }\n"
            "struct Account { age: String }\n"
            "enum Signal { Ready }\n"
            "enum TaskState { Ready(Int) }\n"
            "let signal (): Signal = Signal.Ready\n"
            "let task (): TaskState = TaskState.Ready(1)\n"
        )
        path.write_bytes(clean.encode())
        cases = (
            ("struct Profile { age: Int, age: Int }\n", "struct field", "Profile", "age"),
            # Keep the emoji on the declarations' line to exercise both UTF-16 columns.
            ('// Unicode with CRLF\r\nlet caption (): String = "é😀" '
             "pub struct Box[T] { pub value: T, pub value: Int }\r\n", "struct field", "Box", "value"),
            ("enum Signal { Ready, Ready }\n", "enum variant", "Signal", "Ready"),
            ("enum Signal { Ready(Int), Ready }\n", "enum variant", "Signal", "Ready"),
            ("enum Signal { Ready }\r\n"
             'let caption (): String = "é😀" pub enum TaskState[T] { Ready(T), Ready(Int) }\r\n',
             "enum variant", "TaskState", "Ready"),
        )
        client = Client(compiler, scratch)
        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, clean)
            assert cli_json_report(compiler, 0, native_path(path), "--diagnostics=json")["diagnostics"] == []
            for source, kind, owner, name in cases:
                body = source.index("{", source.index(owner))
                first = source.index(name, body)
                second = source.index(name, first + len(name))
                message = f"duplicate {kind} declaration `{name}`"
                if kind == "struct field":
                    code = "DUPLICATE_FIELD_DECLARATION"
                    note_message = f"Field `{name}` first declared here"
                    data = {"field": name, "structName": owner}
                else:
                    code = "DUPLICATE_VARIANT_DECLARATION"
                    note_message = f"Variant `{name}` first declared here"
                    data = {"tag": name, "enumName": owner}
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                report = client.notifications[-1]["params"]
                assert report["uri"] == uri(path), report
                [editor] = report["diagnostics"]
                assert editor["code"] == code, editor
                assert (editor["message"], editor["data"]) == (message, data), editor
                assert editor["range"] == {
                    "start": diagnostic_position(source, second),
                    "end": diagnostic_position(source, second + len(name)),
                }, editor
                assert editor["relatedInformation"] == [{
                    "message": note_message,
                    "location": {"uri": uri(path), "range": {
                        "start": diagnostic_position(source, first),
                        "end": diagnostic_position(source, first + len(name)),
                    }},
                }], editor
                assert path.read_bytes() == clean.encode()

                path.write_bytes(source.encode())
                [report] = cli_json_report(compiler, 1, native_path(path), "--diagnostics=json")["diagnostics"]
                path.write_bytes(clean.encode())
                assert (report["code"], report["message"], report["data"]) == (code, message, data), report
                [note] = report["related"]
                assert note["message"] == note_message, note
                for location, start in ((report["location"], second), (note["location"], first)):
                    file_bytes = bytes.fromhex(location["pathHex"]).replace(b"\\", b"/")
                    assert file_bytes.endswith(b"/project/main.plum"), location
                    assert (location["start"], location["end"]) == (start, start + len(name)), location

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


def check_match_quick_fixes(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-match-quick-fixes-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path = project / "main.plum"
        disk = "let main (): Unit = ()\n"
        path.write_bytes(disk.encode())
        manifest = project / "plum.pkg"
        manifest.write_text('Package { name: "quickfix" }')
        states = "enum State { Ready, Busy(Int, String), paused }\r\n"
        cases = (
            states + 'let f (s: State): Int = { let label = "😀"; match s { Ready => 1} }\r\n',
            states + "let f (s: State): Int = match s {\r\n"
                     "    Ready => 1 // existing arm\r\n"
                     "}\r\n",
            states + "let f (s: State): Int = match s {\r\n"
                     "    Ready => 1, // existing comma\r\n"
                     "}\r\n",
        )
        client = Client(compiler, scratch)
        document = {"uri": uri(path)}

        def check_source(text, version, open_document=False):
            if open_document:
                client.send("textDocument/didOpen", {
                    "textDocument": {**document, "text": text, "version": version}
                })
            else:
                client.send("textDocument/didChange", {
                    "textDocument": {**document, "version": version},
                    "contentChanges": [{"text": text}],
                })
            client.request("textDocument/formatting")
            return client.notifications[-1]["params"]["diagnostics"]

        def actions(diagnostic, only="quickfix", range_override=None):
            return client.request("textDocument/codeAction", {
                "textDocument": document,
                "range": range_override or diagnostic["range"],
                "context": {"only": [only], "diagnostics": [diagnostic]},
            })

        def offset(text, position):
            lines = text.splitlines(keepends=True)
            index = position["line"]
            prefix = lines[index].encode("utf-16-le")[:2 * position["character"]]
            return sum(len(line) for line in lines[:index]) + len(prefix.decode("utf-16-le"))

        def apply_action(source, version, action, title):
            assert action["title"] == title and action["kind"] == "quickfix", action
            [change] = action["edit"]["documentChanges"]
            assert change["textDocument"] == {**document, "version": version}, change
            insertions = []
            for edit in change["edits"]:
                start = offset(source, edit["range"]["start"])
                assert start == offset(source, edit["range"]["end"]), edit
                insertions.append((start, edit["newText"]))
            fixed = source
            for start, new_text in sorted(insertions, reverse=True):
                fixed = fixed[:start] + new_text + fixed[start:]
            return fixed

        cli_source = root / "coverage.plum"

        def check_coverage_fix(source, version, data, patterns):
            [diagnostic] = check_source(source, version)
            assert diagnostic["code"] == "NON_EXHAUSTIVE_MATCH", diagnostic
            assert {key: diagnostic["data"][key] for key in data} == data, diagnostic
            [action] = actions(diagnostic)
            fixed = apply_action(source, version, action, "Add missing match arms")
            for pattern in patterns:
                assert f'{pattern} => todo(' in fixed, fixed
            if source.count("\n") == source.count("\r\n"):
                assert fixed.count("\n") == fixed.count("\r\n"), fixed
            assert check_source(fixed, version + 1) == []
            assert actions(diagnostic) == []

            cli_source.write_bytes(source.encode())
            [report] = cli_json_report(
                compiler, 1, native_path(cli_source), "--diagnostics=json"
            )["diagnostics"]
            assert (report["code"], report["data"]) == (diagnostic["code"], data), report
            assert report["fix"]["title"] == action["title"], report
            cli_fixed = source
            for edit in sorted(report["fix"]["edits"], key=lambda edit: edit["start"], reverse=True):
                start = edit["start"]
                assert start == edit["end"], edit
                cli_fixed = cli_fixed[:start] + edit["text"] + cli_fixed[start:]
            assert cli_fixed == fixed, report
            cli_source.write_bytes(cli_fixed.encode())
            assert cli_json_report(
                compiler, 0, native_path(cli_source), "--diagnostics=json"
            )["diagnostics"] == []

        try:
            caps = client.request("initialize", {
                "capabilities": {"workspace": {"workspaceEdit": {"documentChanges": True}}}
            })["capabilities"]
            assert caps.get("codeActionProvider"), caps
            for index, source in enumerate(cases):
                version = 2 * index + 1
                [diagnostic] = check_source(source, version, open_document=index == 0)
                assert diagnostic["code"] == "NON_EXHAUSTIVE_MATCH", diagnostic
                assert actions(diagnostic, "refactor") == []
                outside = {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 1}}
                assert actions(diagnostic, range_override=outside) == []
                [action] = actions(diagnostic)
                fixed = apply_action(source, version, action, "Add missing match arms")
                assert 'Busy(_, _) => todo("implement Busy"),' in fixed, fixed
                assert 'State.paused => todo("implement paused"),' in fixed, fixed
                assert fixed.count("\n") == fixed.count("\r\n"), fixed
                if index == 1:
                    assert "Ready => 1, // existing arm" in fixed, fixed
                if index == 2:
                    assert "Ready => 1, // existing comma" in fixed, fixed
                assert check_source(fixed, version + 1) == []
                assert actions(diagnostic) == []
                assert path.read_bytes() == disk.encode(), path

            [old_diagnostic] = check_source(cases[0], 8)
            assert len(actions(old_diagnostic)) == 1
            # An unsaved manifest makes the check unavailable and leaves
            # the old diagnostic published. Its edit must still expire.
            client.notify("didOpen", manifest, 'Package { name: "other" }')
            client.notifications.clear()
            client.send("textDocument/didChange", {
                "textDocument": {**document, "version": 9},
                "contentChanges": [{"text": "// conflict\r\n" + cases[0]}],
            })
            assert actions(old_diagnostic) == []
            assert client.notifications == []
            client.notify("didClose", manifest)

            shadowed = cases[0].replace('let label = "😀";', 'let todo = 1;')
            [diagnostic] = check_source(shadowed, 10)
            assert diagnostic["code"] == "NON_EXHAUSTIVE_MATCH" and actions(diagnostic) == [], diagnostic

            arrow_cases = (
                ('let f (x: Bool): Int = { let label = "😀"; match x { true 1, false => 0 } }\r\n',
                 "true 1", "true => 1"),
                ("let f (x: Bool): Int = match x {\r\n"
                 "    true if x // keep this comment\r\n"
                 "        match x { true => 1, false => 0 },\r\n"
                 "    _ => 0,\r\n}\r\n",
                 "true if x //", "true if x => //"),
                ('let f (x: Bool): String = match x { true"yes", false => "no" }\n',
                 'true"yes"', 'true => "yes"'),
            )
            worker_source = root / "arrow.plum"
            for index, (source, before, after) in enumerate(arrow_cases):
                version = 11 + 2 * index
                [diagnostic] = check_source(source, version)
                assert diagnostic["code"] == "MISSING_MATCH_ARM_ARROW", diagnostic
                assert "expected '=>'" in diagnostic["message"], diagnostic
                assert actions(diagnostic, "refactor") == []
                [action] = actions(diagnostic)
                fixed = apply_action(source, version, action, "Insert `=>`")
                assert fixed == source.replace(before, after, 1), fixed

                worker_source.write_bytes(source.encode())
                [worker] = check_report(compiler, worker_source, 2)["diagnostics"]
                assert worker["code"] == diagnostic["code"] and worker["data"] is None, worker
                [edit] = worker["fix"]["edits"]
                assert worker["fix"]["title"] == action["title"], worker
                assert edit["start"] == edit["end"], edit
                at = edit["start"]
                assert source[:at] + edit["text"] + source[at:] == fixed, edit

                assert check_source(fixed, version + 1) == []
                assert actions(diagnostic) == []
                assert path.read_bytes() == disk.encode(), path

            no_body = (
                "let f (x: Bool): Int = match x { true }\n",
                "let f (x: Bool): Int = match x { true",
                "let f (x: Bool): Int = match x { true\n false => 0 }\n",
            )
            for version, source in enumerate(no_body, start=17):
                [diagnostic] = check_source(source, version)
                assert diagnostic["code"] == "PARSE_ERROR" and actions(diagnostic) == [], diagnostic

            # A lowercase tag needs a qualifier that resolves to the scrutinee's
            # enum in the edited file, even if another enum has the same tags.
            for module in ("shapes", "other"):
                (project / module).mkdir()
                (project / module / "types.plum").write_text("pub enum Shade { Light, dark(Int) }\n")
            (project / "unrelated").mkdir()
            (project / "unrelated" / "types.plum").write_text("pub struct Point { pub x: Int }\n")
            (project / "helper.plum").write_text(
                "use shapes as elsewhere;\nlet shade (): elsewhere.Shade = elsewhere.Shade.Light\n"
            )
            body = "let f (): Int = match shade() { Light => 1, }\n"
            for version, imports, qualifier in [
                (20, "use shapes as geo;\n", "shapes.Shade"),
                (22, "use shapes as geo;\nuse other as shapes;\n", "geo.Shade"),
                (24, "use shapes as geo;\nuse unrelated as shapes;\n", "geo.Shade"),
            ]:
                source = imports + body
                [diagnostic] = check_source(source, version)
                assert diagnostic["code"] == "NON_EXHAUSTIVE_MATCH", diagnostic
                [action] = actions(diagnostic)
                fixed = apply_action(source, version, action, "Add missing match arms")
                assert f'{qualifier}.dark(_) => todo("implement dark"),' in fixed, fixed
                assert check_source(fixed, version + 1) == []

            # Only helper.plum has an alias for the original module.
            [diagnostic] = check_source("use other as shapes;\n" + body, 26)
            assert diagnostic["code"] == "NON_EXHAUSTIVE_MATCH" and actions(diagnostic) == [], diagnostic

            match_start = states + "let f (s: State) (allow: Bool): Int = match s {\r\n"
            guarded_cases = (
                ("    Ready if allow => 1,\r\n    Busy(_, _) => 2,\r\n    State.paused => 3,\r\n",
                 ["Ready"], ["Ready"]),
                ("    State.paused | Ready if allow => 1,\r\n    Busy(_, _) => 2,\r\n",
                 ["Ready", "paused"], ["Ready", "State.paused"]),
                ("    Ready => 1,\r\n    _ if allow => 2\r\n",
                 ["Busy", "paused"], ["Busy(_, _)", "State.paused"]),
                ("    Ready => 1,\r\n    rest if allow => 2\r\n",
                 ["Busy", "paused"], ["Busy(_, _)", "State.paused"]),
            )
            version = 27
            for arms, missing, patterns in guarded_cases:
                source = match_start + arms + "}\r\n"
                check_coverage_fix(source, version, {"missingVariants": missing}, patterns)
                version += 2

            for fallback in ("_", "rest"):
                source = match_start + "    Ready if allow => 1,\r\n    " + fallback + " => 2,\r\n}\r\n"
                assert check_source(source, version) == []
                version += 1

            bool_start = (
                'let f (value: Option[Bool]) (allow: Bool): Int = { let emoji = "🐣"; match value {\r\n'
                "    Some(true) => 1,\r\n"
            )
            nested_cases = (
                (bool_start + "    None => 2,\r\n}}\r\n", [], ["Some(false)"], ["Some(false)"]),
                (bool_start + "    Some(_) if allow => 2\r\n}}\r\n",
                 ["None"], ["Some(false)"], ["None", "Some(false)"]),
                ("enum Flag { Up, down }\n"
                 "enum State { Data(Flag), Idle }\n"
                 "let f (value: State): Int = match value { Data(Up) => 1, Idle => 0 }\n",
                 [], ["Data(Flag.down)"], ["Data(Flag.down)"]),
                ("let f (value: Option[Result[Bool, String]]): Int = match value {\n"
                 "    Some(Ok(true)) => 1, Some(Err(_)) => 2, None => 0\n}\n",
                 [], ["Some(Ok(false))"], ["Some(Ok(false))"]),
                ("enum Pair { Bits(Bool, Bool) }\n"
                 "let f (value: Pair): Int = match value { Bits(true, true) | Bits(false, false) => 1 }\n",
                 [], ["Bits(false, true)", "Bits(true, false)"],
                 ["Bits(false, true)", "Bits(true, false)"]),
                ("enum Tree { Tip, Fork(Tree) }\n"
                 "let f (value: Tree): Int = match value { Tip => 0, Fork(Tip) => 1 }\n",
                 [], ["Fork(Fork(_))"], ["Fork(Fork(_))"]),
            )
            for source, missing, holes, patterns in nested_cases:
                check_coverage_fix(source, version, {"missingVariants": missing, "missingPatterns": holes}, patterns)
                version += 2

            for fallback in ("Some(false)", "Some(_)", "Some(rest)"):
                source = bool_start + "    None => 2,\r\n    " + fallback + " => 3,\r\n}}\r\n"
                assert check_source(source, version) == []
                version += 1

            complete_cases = (
                "let f (v: Option[Bool]): Int = match v { Some(true) | _ => 1 }\n",
                "enum Never {}\n"
                "let f (v: Option[Option[Never]]): Int = match v { Some(None) => 1, None => 0 }\n",
                "enum Never { Cycle(Never) }\n"
                "let f (v: Option[Option[Never]]): Int = match v { Some(None) => 1, None => 0 }\n",
                "let f (v: Option[Int]): Int = match v { Some(1) => 1, None => 0 }\n",
            )
            for source in complete_cases:
                assert check_source(source, version) == []
                version += 1

            wide = "enum Wide { Bits(" + ", ".join(["Bool"] * 12) + ") }\n"
            arm = "Bits(" + ", ".join(["true | false"] * 11 + ["true"]) + ") => 1"
            pattern = "Bits(" + ", ".join(["_"] * 11 + ["false"]) + ")"
            source = wide + "let f (v: Wide): Int = match v { " + arm + " }\n"
            check_coverage_fix(source, version, {"missingVariants": [], "missingPatterns": [pattern]}, [pattern])
            version += 2

            # Every pair must have equal bits to fall through. This has
            # more gaps than can be listed, but a wildcard closes them all.
            product = "enum Product { Bits(" + ", ".join(["Bool"] * 20) + ") }\n"
            arms = []
            for index in range(0, 20, 2):
                for pair in (["false", "true"], ["true", "false"]):
                    cells = ["_"] * index + pair + ["_"] * (18 - index)
                    arms.append("Bits(" + ", ".join(cells) + ") => 1")
            source = product + "let f (v: Product): Int = match v { " + ", ".join(arms) + " }\n"
            cli_source.write_bytes(source.encode())
            [report] = cli_json_report(compiler, 1, native_path(cli_source), "--diagnostics=json")["diagnostics"]
            holes = report["data"]["missingPatterns"]
            assert 0 < len(holes) <= 16, report
            assert holes[0] == "Bits(" + ", ".join(["false"] * 20) + ")", report
            wildcard = "Bits(" + ", ".join(["_"] * 20) + ")"
            check_coverage_fix(source, version, {"missingVariants": [], "missingPatterns": holes}, [wildcard])
            version += 2

            bool_match = 'let f (flag: Bool) (allow: Bool): Int = { let emoji = "🐣"; match flag { '
            bool_cases = (
                ("true => 1", ["false"]),
                ("true => 1, _ if allow => 2", ["false"]),
                ("false => 1, true if allow => 2", ["true"]),
                ("true | false if allow => 1", ["false", "true"]),
            )
            for arms, missing in bool_cases:
                source = bool_match + arms + " }}\r\n"
                check_coverage_fix(source, version, {"missingVariants": [], "missingPatterns": missing}, missing)
                version += 2

            for arms in ("true => 1, false => 2", "true => 1, _ => 2", "true => 1, rest => 2",
                         "true | false => 1", "_ => 1, true if allow => 2"):
                assert check_source(bool_match + arms + " }}\r\n", version) == []
                version += 1

            # These closure parameters become Bool after the match is checked.
            deferred_bools = (
                "let f (): (Bool) -> Int = |flag| match flag { _ if false => 1 }\n",
                "let f (): Int = { let pick = |flag| { let result = match flag { _ if false => 1 }; "
                "if flag { result } else { 0 } }; pick(true) }\n",
                "let pick: (Bool) -> Int = |flag| match flag { _ if false => 1 }\n",
                "let pick = |flag| match flag { _ if false => 1 }\n"
                "let f (): Int = { let local = pick; local(true) }\n",
            )
            for source in deferred_bools:
                missing = ["false", "true"]
                check_coverage_fix(source, version, {"missingVariants": [], "missingPatterns": missing}, missing)
                version += 2

            deferred_int = "let f (): (Int) -> Int = |value| match value { _ if false => 1 }\n"
            assert check_source(deferred_int, version) == []
            version += 1

            # The edit closes coverage but the edited project still fails
            # to check, so the worker must withhold the action.
            for before, missing in ((nested_cases[0][0], ["Some(false)"]),
                                    (bool_match + "true => 1 }}\r\n", ["false"])):
                source = before + "let invalid (): Int = false\n"
                [diagnostic] = check_source(source, version)
                assert diagnostic["code"] == "NON_EXHAUSTIVE_MATCH", diagnostic
                assert diagnostic["data"]["missingPatterns"] == missing, diagnostic
                assert actions(diagnostic) == []
                cli_source.write_bytes(source.encode())
                [report] = cli_json_report(
                    compiler, 1, native_path(cli_source), "--diagnostics=json"
                )["diagnostics"]
                assert report["data"] == {"missingVariants": [], "missingPatterns": missing}, report
                assert "fix" not in report and "fixes" not in report, report
                version += 1

            # The caller pins the global closure to Bool, but the diagnostic
            # and the quick fix use the module containing the closure.
            imported = root / "imported"
            (imported / "flags").mkdir(parents=True)
            (imported / "main.plum").write_text(
                "use flags;\nlet score (): Int = { let local = flags.pick; local(true) }\n"
            )
            for local_todo in ("", "let todo (message: String): Int = 0\n"):
                (imported / "flags" / "match.plum").write_text(
                    "pub let pick = |flag| match flag { _ if false => 1 }\n" + local_todo
                )
                [report] = cli_json_report(
                    compiler, 1, native_path(imported), "--diagnostics=json"
                )["diagnostics"]
                assert report["code"] == "NON_EXHAUSTIVE_MATCH", report
                assert report["data"] == {"missingVariants": [], "missingPatterns": ["false", "true"]}, report
                path_bytes = bytes.fromhex(report["location"]["pathHex"]).replace(b"\\", b"/")
                assert path_bytes.endswith(b"/flags/match.plum"), report
                assert ("fix" in report) == (local_todo == ""), report

            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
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
                client.notify("didChange", path, source)
                client.request("textDocument/formatting")
                published = client.notifications[-1]["params"]
                assert published["uri"] == uri(path), published
                [diagnostic] = published["diagnostics"]
                assert diagnostic.get("code") == code and message in diagnostic["message"], diagnostic
                assert diagnostic["range"] == {
                    "start": diagnostic_position(source, start),
                    "end": diagnostic_position(source, end),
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


def editor_command(compiler, args, exit_code=0):
    body = json.dumps([arg.encode().hex() for arg in args]).encode()
    frame = b"Content-Length: %d\r\n\r\n" % len(body) + body
    result = subprocess.run([compiler, "__lsp_command"], input=frame, capture_output=True, timeout=60)
    assert result.returncode == exit_code, result
    return json.loads(result.stdout)


def check_report(compiler, path, exit_code):
    return editor_command(compiler, ["__check_diagnostics", native_path(path)], exit_code)


def check_symbol_metadata(compiler):
    # Only the editor needs to match a reference to a particular definition.
    # Both transports must otherwise return the same fields.
    with tempfile.TemporaryDirectory(prefix="plum-query-") as directory:
        root = Path(directory)
        source = root / "main.plum"
        line = "let main (): Unit = { let p = Point { x: 7 }; println(twice(p.x)) }"
        source.write_text("pub struct Point { pub x: Int }\n"
                          "pub let twice (x: Int): Int = x + x\n" + line + "\n")

        def cli(args):
            return json.loads(subprocess.check_output([compiler, *args], timeout=60))

        args = ["defs", native_path(root)]
        public = cli(args)
        internal = editor_command(compiler, args)
        symbols = {d["name"]: d["symbol"] for d in internal}
        assert all("symbol" not in d for d in public), public
        assert internal == [dict(d, symbol=symbols[d["name"]]) for d in public], internal
        for name in ("Point", "twice"):
            args = ["query", native_path(root), native_path(source), "3", str(line.index(name) + 1)]
            public = cli(args)
            internal = editor_command(compiler, args)
            assert "symbol" not in public, public
            assert symbols[name] and internal == dict(public, symbol=symbols[name]), (name, internal)

        # Discovery joins paths using native separators. Keep the alternate
        # spelling raw so this also exercises path matching on Unix.
        alternate = native_path(root) + "/.//main.plum"
        for command in ("query", "locals", "members", "references"):
            col = line.index("p.x") + (3 if command == "members" else 1)
            args = [command, native_path(root), native_path(source), "3", str(col)]
            if command == "references":
                args.append("true")
            expected = editor_command(compiler, args)
            assert expected, command
            args[2] = alternate
            actual = editor_command(compiler, args)
            assert actual == expected, (command, actual, expected)
    print("query and definition symbols stay in the editor protocol: ok")


def cli_json_report(compiler, exit_code, *args, cwd=None):
    compiler = native_path(Path(compiler).absolute())
    result = subprocess.run([compiler, "check", *args], cwd=cwd, capture_output=True, timeout=60)
    assert result.returncode == exit_code and result.stderr == b"", result
    return json.loads(result.stdout)


if __name__ == "__main__":
    check_symbol_metadata(sys.argv[1])
    check(sys.argv[1])
