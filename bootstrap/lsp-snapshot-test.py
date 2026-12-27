#!/usr/bin/env python3
"""Semantic requests use current buffers and release each project snapshot."""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from lsp_test_support import file_uri as uri, native_path, make_symlink


def frame(message):
    body = json.dumps({"jsonrpc": "2.0", **message}).encode()
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


class Client:
    def __init__(self, compiler, scratch):
        temp = native_path(scratch)
        env = {**os.environ, "TMPDIR": temp + "/", "TMP": temp, "TEMP": temp}
        self.proc = subprocess.Popen([compiler, "lsp"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        self.answers = queue.Queue()
        self.ident = 0
        self.notifications = []
        self.scratch = scratch
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            while True:
                header = self.proc.stdout.readline()
                if not header:
                    raise EOFError("LSP exited before replying")
                size = int(header.split(b":", 1)[1])
                assert self.proc.stdout.readline() == b"\r\n"
                self.answers.put(json.loads(self.proc.stdout.read(size)))
        except Exception as error:
            self.answers.put(error)

    def send(self, method, params=None, ident=None):
        self.proc.stdin.write(frame({"method": method, "params": params or {},
                                    **({"id": ident} if ident is not None else {})}))
        self.proc.stdin.flush()

    def request(self, method, params=None):
        self.ident += 1
        self.send(method, params, self.ident)
        while True:
            message = self.answers.get(timeout=30)
            if isinstance(message, Exception):
                raise message
            if "id" in message:
                assert message["id"] == self.ident, message
                assert not list(self.scratch.iterdir()), "snapshot survived a request"
                return message["result"]
            self.notifications.append(message)

    def notify(self, method, path, text=None):
        params = {"textDocument": {"uri": uri(path)}}
        if method == "didChange":
            params["contentChanges"] = [{"text": text}]
        elif text is not None:
            params["textDocument"]["text"] = text
        self.send("textDocument/" + method, params)

    def query(self, method, path, text, token, occurrence=0, after=False):
        return self.request("textDocument/" + method, {
            "textDocument": {"uri": uri(path)},
            "position": position(text, token, occurrence, after)})


def position(text, token, occurrence=0, after=False):
    off = -1
    for _ in range(occurrence + 1):
        off = text.index(token, off + 1)
    if after:
        off += len(token)
    prefix = text[:off]
    return {"line": prefix.count("\n"), "character": len(prefix.rsplit("\n", 1)[-1])}


def check_closure_bindings(client, path):
    text = """let sample (item: String) (xs: Array[Int]): String = {
    let mapped = Array.map(xs, |item| {
        let saved = item;
        let flags = Array.map([true], |item| if item { saved } else { 0 });
        item + saved
    });
    let ignored = Array.map(xs, |unused| 1);
    item
}
let later (): Int = {
    let identity = |input| input;
    identity(42)
}
let fixed (f: (U8) -> U8): U8 = f(1)
let test (): U8 = fixed(|byte| byte)
let total (xs: Array[Int]): Int = Array.fold(xs, 0, |sum, elem| sum + elem)
let inc (n: Int): Int = n + 1
let nested (): Array[Int] = Array.map([inc], |apply| apply(1))
let choose (opt: Option[Int]): Int = match opt { Some(n) => n, None => 0 }
let select_case (): Unit = {
    let (tx, rx) = channel[Int]();
    select { msg = rx => println("ready"), else => println("no") }
}
let G: (Int) -> Int = |arg| arg
let call (): Int = { let alias = G; alias(5) }
let loop (nums: Array[Int]): Unit = { for num in nums { println(num.to_string()) }; () }
"""
    client.notify("didChange", path, text)

    def variables(token, occurrence=0, after=False):
        result = client.query("completion", path, text, token, occurrence, after)
        local = [item for item in result["items"] if item["kind"] == 6]
        assert len({item["label"] for item in local}) == len(local), local
        return {item["label"]: item["detail"] for item in local}

    # Each item shadows a different type. The initializer's own binding
    # is still out of scope, and a sibling callback cannot see saved.
    assert variables("item;") == {"xs": "xs: Array[Int]", "item": "item: Int"}
    inner = variables("item { saved")
    assert inner["item"] == "item: Bool" and inner["saved"] == "saved: Int", inner
    assert variables("item + saved")["item"] == "item: Int"
    unused = variables("1);")
    assert unused["unused"] == "unused: Int" and "saved" not in unused, unused
    outer = variables("item\n")
    assert outer["item"] == "item: String" and {"unused", "saved", "flags"}.isdisjoint(outer), outer

    # Fresh types can be constrained after the closure, and the last
    # token of an expression can end exactly at the completion cursor.
    assert variables("input", 1, after=True) == {"input": "input: Int"}
    for occurrence in (0, 1):
        hover = client.query("hover", path, text, "input", occurrence)
        assert hover["contents"]["value"] == "input: Int", hover
    assert variables("byte)") == {"byte": "byte: U8"}
    folded = variables("sum + elem")
    assert folded["sum"] == "sum: Int" and folded["elem"] == "elem: Int", folded

    # Other lexical scopes use the same environment snapshot. A binding
    # from one arm or a rechecked initializer cannot escape to another.
    assert variables("arg\n") == {"arg": "arg: Int"}
    assert variables("alias(5)") == {"alias": "alias: (Int) -> Int"}
    assert variables("n, None")["n"] == "n: Int"
    assert "n" not in variables("0 }\n")
    assert "msg" in variables('println("ready")')
    assert "msg" not in variables('println("no")')
    assert "num" in variables("num.to_string")
    assert "num" not in variables("() }")

    def site(name, n):
        return {"uri": uri(path), "range": {
            "start": position(text, name, n), "end": position(text, name, n, after=True)}}

    # A local used as a callee should navigate just like a value read.
    assert client.query("definition", path, text, "apply(1)") == site("apply", 0)
    for use, declaration in [(2, 1), (4, 3), (5, 1), (6, 0)]:
        target = client.query("definition", path, text, "item", use)
        assert target == site("item", declaration), (use, target)

    for name, source, include, expected in [
            ("item", 1, False, [2, 5]), ("item", 4, True, [3, 4]),
            ("item", 0, True, [0, 6]), ("apply", 0, False, [1])]:
        refs = client.request("textDocument/references", {
            "textDocument": {"uri": uri(path)}, "position": position(text, name, source),
            "context": {"includeDeclaration": include}})
        assert len(refs) == len(expected) and all(site(name, i) in refs for i in expected), refs


def check(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-lsp-snapshot-") as directory:
        root = Path(directory)
        project, scratch = root / "project üni %23#+", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        a, b = project / "main.plum", project / "other üni %23#+.plum"
        disk = 'let disk (): Int = 1\n'
        a.write_text(disk)
        b.write_text('let helper (): Int = 2\n')
        client = Client(compiler, scratch)
        try:
            client.request("initialize")
            live = 'let consume (): String = {\n    let current = helper();\n    current\n}\n'
            sibling = '\n\nlet helper (): String = "live"\n'
            client.notify("didOpen", a, live)
            client.notify("didOpen", b, sibling)
            hover = client.query("hover", a, live, "current", 1)
            assert hover is not None and hover["contents"]["value"] == "current: String", hover
            assert hover["range"] == {"start": {"line": 2, "character": 4},
                                      "end": {"line": 2, "character": 11}}, hover
            target = client.query("definition", a, live, "current", 1)
            assert target["uri"] == uri(a) and target["range"]["start"] == {"line": 1, "character": 8}, target
            target = client.query("definition", a, live, "helper")
            assert target["uri"] == uri(b) and target["range"]["start"]["line"] == 2, target
            # A declaration hover uses defs rather than the checker table.
            declaration = client.query("hover", b, sibling, "helper")
            assert "String" in declaration["contents"]["value"], declaration
            assert client.notifications[-1]["params"]["diagnostics"] == [], client.notifications

            # Rename and move a local, interleaving another buffer change.
            changed = 'let consume (): String = {\n\n    let renamed = helper();\n    renamed\n}\n'
            client.notify("didChange", a, changed)
            client.notify("didChange", b, sibling + "\n")
            target = client.query("definition", a, changed, "renamed", 1)
            assert target["range"]["start"] == {"line": 2, "character": 8}, target
            assert "String" in client.query("hover", a, changed, "renamed", 1)["contents"]["value"]
            # Snapshot overlays include new unsaved files in nested modules.
            nested = project / "nested"
            new = nested / "new" / "api.plum"
            old = nested / "old" / "api.plum"
            for file in (new, old):
                file.parent.mkdir(parents=True)
                client.notify("didOpen", file, 'pub struct Point { pub x: Int }\npub let fresh (): Int = 3\n')
            use_new = ('use nested.new as current;\n'
                       'let consume (p: current.Point) (q: nested.old.Point): Int = '
                       'current.fresh() + nested.old.fresh()\n')
            client.notify("didChange", a, use_new)
            for index, file in enumerate((new, old)):
                for token in ("fresh", "Point"):
                    target = client.query("definition", a, use_new, token, index)
                    assert target and target["uri"] == uri(file), (token, target)
            client.notify("didClose", old)
            client.notify("didClose", new)
            client.request("textDocument/formatting")  # Finish snapshot reads before writing a.

            # Both member types and locals come from the current buffer.
            old_members = 'struct Old { old: Int }\nlet consume (): Int = { let value = Old { old: 1 }; value.old }\n'
            a.write_text(old_members)
            members = 'struct New { fresh: Int }\nlet consume (): Int = { let receiver = New { fresh: 1 }; receiver.fresh }\n'
            client.notify("didChange", a, members)
            completions = client.query("completion", a, members, "receiver.", after=True)
            labels = {item["label"] for item in completions["items"]}
            assert "fresh" in labels and "old" not in labels, completions
            locals_ = client.query("completion", a, members, "receiver", 1)
            assert any(item["label"] == "receiver" and item["kind"] == 6 for item in locals_["items"]), locals_
            check_closure_bindings(client, a)
            # An incomplete edit still offers general names/keywords.
            incomplete = members + 'let unfinished (): Int = '
            client.notify("didChange", a, incomplete)
            general = client.query("completion", a, incomplete, "unfinished")
            assert any(item["label"] == "let" for item in general["items"]), general
            assert client.query("hover", a, incomplete, "receiver", 1) is None

            # An unterminated token must not be lexed inside the server after
            # the isolated formatter refuses it.
            client.notify("didChange", a, 'let broken = "unterminated')
            assert client.request("textDocument/formatting", {"textDocument": {"uri": uri(a)}}) == []
            # Empty buffers never silently fall back to the disk program.
            client.notify("didChange", a, "")
            assert client.query("hover", a, "disk", "disk") is None
            client.notify("didClose", a)
            assert "Old" in client.query("hover", a, old_members, "Old")["contents"]["value"]

            # Repeat successful and failing requests in one live session.
            for _ in range(20):
                client.notify("didOpen", a, changed)
                assert client.query("hover", a, changed, "renamed", 1) is not None
                client.notify("didChange", a, 'let broken = +')
                assert client.query("hover", a, 'let broken = +', "broken") is None
                client.notify("didClose", a)
            # A missing source directory forces copy failure. Never analyze
            # a partial snapshot containing just this buffer (#166).
            client.request("textDocument/formatting")  # Drain the final didClose notification.
            missing = root / "missing" / "main.plum"
            before = len(client.notifications)
            client.notify("didOpen", missing, 'let broken (): Int = "bad"\n')
            assert client.query("hover", missing, "broken", "broken") is None
            assert len(client.notifications) == before
            # Force an overlay write failure using an existing directory.
            unwritable = project / "directory.plum"
            unwritable.mkdir()
            before = len(client.notifications)
            client.notify("didOpen", unwritable, 'let broken (): Int = "bad"\n')
            assert client.query("definition", a, old_members, "Old") is None
            assert client.request("textDocument/completion", {
                "textDocument": {"uri": uri(a)}, "position": {"line": 0, "character": 0}}) == []
            assert len(client.notifications) == before
            client.notify("didClose", unwritable)
            client.request("textDocument/formatting")  # Finish diagnostics before changing the project tree.
            # Copy preserves links, but source discovery must refuse this
            # absolute dangling link. Windows may not allow symlinks.
            link = project / "dangling"
            try:
                link.symlink_to(project / "absent")
            except (OSError, NotImplementedError):
                pass
            else:
                assert client.query("hover", a, old_members, "Old") is None
                link.unlink()
            assert client.query("hover", a, old_members, "Old") is not None
            # A URI sharing the directory's textual prefix is outside it.
            outside = root / (project.name + "-other")
            outside.mkdir()
            unrelated = outside / "main.plum"
            unrelated.write_text('let outside (): Int = 1\n')
            client.notify("didOpen", unrelated, 'let broken = +')
            assert client.query("hover", a, old_members, "Old") is not None
            assert a.read_text() == old_members
            assert b.read_text() == 'let helper (): Int = 2\n'
            assert not new.exists()
            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
            assert not list(scratch.iterdir())
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()
    print("lsp snapshot lifecycle: ok")


def check_roots(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-lsp-roots-") as directory:
        base = Path(directory)
        project, dependency, scratch = (base / name for name in ("project", "dependency", "scratch"))
        for folder in (project, dependency, scratch):
            folder.mkdir()
        nested = project / "nested"
        nested.mkdir()
        manifest = project / "plum.pkg"
        manifest.write_text('Package { name: "app", deps: [Dep { name: "dep", path: "../dependency" }] }')
        (dependency / "plum.pkg").write_text('Package { name: "dep" }')
        (dependency / "dep").mkdir()
        dep = dependency / "dep" / "main.plum"
        dep.write_text('pub let answer (): Int = 1\n')
        source = nested / "main-üni.plum"
        # The local declaration comes first in the project-wide index.
        text = ('use dep;\nlet consume (): String = { let value = dep.answer(); value }\n'
                'let answer (): Int = 2\n')
        source.write_text(text)
        client = Client(compiler, scratch)
        try:
            client.request("initialize")
            client.notify("didOpen", source, text)
            client.notify("didOpen", dep, 'pub let answer (): String = "live"\n')
            hover = client.query("hover", source, text, "value", 1)
            assert hover and hover["contents"]["value"] == "value: String", hover
            target = client.query("definition", source, text, "answer")
            assert target and target["uri"] == uri(dep), target
            client.notify("didClose", dep)
            client.notify("didClose", source)
            client.request("textDocument/formatting")  # Drain closes before changing dependency files.
            # Transitive external roots are rebound inside the snapshot too.
            transitive = base / "transitive"
            (transitive / "leaf").mkdir(parents=True)
            (transitive / "plum.pkg").write_text('Package { name: "leaf" }')
            leaf = transitive / "leaf" / "main.plum"
            leaf.write_text('pub let answer (): Int = 1\n')
            (dependency / "plum.pkg").write_text('Package { name: "dep", deps: [Dep { name: "leaf", path: "../transitive" }] }')
            dep.write_text('use leaf;\npub let answer (): String = leaf.answer()\n')
            client.notify("didOpen", leaf, 'pub let answer (): String = "live"\n')
            hover = client.query("hover", source, text, "value", 1)
            assert hover and "String" in hover["contents"]["value"], hover
            client.notify("didClose", leaf)
            client.request("textDocument/formatting")
            dep.write_text('pub let answer (): Int = 1\n')
            # Replacing several copied inodes must not retain obsolete
            # identities that could be recycled for another buffer's target.
            overlays = []
            for index in range(12):
                extra = project / ("buffer%d.plum" % index)
                disk = 'let buffer%d (): Int = 0\n' % index
                live = 'let buffer%d (): Int = %d\n' % (index, index + 1)
                extra.write_text(disk)
                overlays.append((extra, live, disk))
            # Prepare disk state before notifications start snapshot workers.
            for extra, live, _ in overlays:
                client.notify("didOpen", extra, live)
            extra, live, disk = overlays[-1]
            assert client.query("hover", extra, live, "buffer11") is not None
            for extra, live, disk in overlays:
                assert extra.read_text() == disk
                client.notify("didClose", extra)
            # Notifications have no response: closing one buffer may still
            # be reading another during project diagnostics. Wait for all
            # closes before unlinking files (Windows refuses open files).
            client.request("textDocument/formatting")
            for extra, _, _ in overlays:
                extra.unlink()
            # Invalid manifests are isolated in the worker, not the server.
            manifest.write_text('Package {')
            assert client.query("hover", source, text, "value", 1) is None
            manifest.write_text('Package { name: "app" }')
            source.unlink()
            hidden = project / ".hidden"
            hidden.mkdir()
            physical = hidden / "target.plum"
            physical.write_text('let disk (): Int = 1\n')
            alias = project / "visible.plum"
            try:
                make_symlink(alias, ".hidden/target.plum")
            except (OSError, NotImplementedError):
                print("lsp alias cases: symlinks unavailable")
            else:
                live = 'let consume (): String = { let value = "live"; value }\n'
                client.notify("didOpen", physical, live)
                hover = client.query("hover", physical, live, "value", 1)
                if hover is None:
                    # Keep a failed Windows snapshot reviewable: the worker's
                    # refusal is deliberately hidden from normal LSP replies.
                    with tempfile.TemporaryDirectory(dir=scratch) as debug:
                        payload = {"path": uri(physical), "container": uri(Path(debug)),
                                   "buffers": [{"uri": uri(physical), "text": live}]}
                        body = json.dumps(payload).encode()
                        result = subprocess.run([compiler, "__lsp_snapshot"],
                            input=b"Content-Length: %d\r\n\r\n" % len(body) + body,
                            capture_output=True, timeout=30)
                        raise AssertionError(("snapshot worker", result.returncode, result.stdout, result.stderr,
                            "original entries", sorted(os.listdir(project)),
                            "copied entries", sorted(os.listdir(Path(debug) / "project")),
                            "original alias", alias.is_symlink(), alias.exists(),
                            os.readlink(alias) if alias.is_symlink() else None))
                assert "String" in hover["contents"]["value"], hover
                target = client.query("definition", physical, live, "value", 1)
                assert target and target["uri"] == uri(physical), target
                if len(native_path(physical)) > 1 and native_path(physical)[1] == ":":
                    case_uri = "file:///" + native_path(physical).upper()
                    client.send("textDocument/didOpen", {"textDocument": {"uri": case_uri, "text": live}})
                    assert client.query("hover", physical, live, "value", 1) is not None
                    client.send("textDocument/didChange", {"textDocument": {"uri": case_uri},
                        "contentChanges": [{"text": live.replace('"live"', '"conflict"')}]})
                    assert client.query("hover", physical, live, "value", 1) is None
                    client.send("textDocument/didClose", {"textDocument": {"uri": case_uri}})
                client.notify("didOpen", alias, live)
                assert client.query("hover", alias, live, "value", 1) is not None
                client.notify("didChange", alias, live.replace('"live"', '"different"'))
                assert client.query("hover", physical, live, "value", 1) is None
                client.notify("didClose", alias)
                client.request("textDocument/formatting")
                # The policy applies to both buffer overlays and discovery.
                manifest.write_text('Package { name: "app", symlinks: "reject" }')
                assert client.query("hover", physical, live, "value", 1) is None
                manifest.write_text('Package { name: "app" }')
                physical.unlink()
                assert client.query("hover", physical, live, "value", 1) is not None
                assert not physical.exists(), "overlay modified original dangling target"
                client.notify("didClose", physical)
                client.request("textDocument/formatting")
                alias.unlink()
            assert dep.read_text() == 'pub let answer (): Int = 1\n'
            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()
    print("lsp declared roots and aliases: ok")


def check_diagnostics(compiler):
    """Replay notifications as an editor does: each publish replaces a URI's list."""
    with tempfile.TemporaryDirectory(prefix="plum-lsp-diagnostics-") as directory:
        base = Path(directory)
        project, unrelated, scratch = (base / name for name in ("project", "unrelated", "scratch"))
        for folder in (project, unrelated, scratch):
            folder.mkdir()
        a, b, c = (project / name for name in ("main.plum", "other üni %.plum", "third.plum"))
        clean = {a: 'let main (): Unit = ()\n', b: 'let helper (): Int = 1\n',
                 c: 'let third (): Int = 2\n'}
        broken = 'let broken (): Int = "bad"\n'
        for path, text in clean.items():
            path.write_text(text)
        b.write_text(broken)
        other = unrelated / "main.plum"
        other.write_text(broken)
        client = Client(compiler, scratch)
        visible = {}

        def drain():
            client.request("textDocument/formatting")  # Barrier after all earlier notifications.
            for message in client.notifications:
                assert message["method"] == "textDocument/publishDiagnostics", message
                params = message["params"]
                assert "scratch" not in params["uri"], params
                visible[params["uri"]] = params["diagnostics"]
            client.notifications.clear()

        try:
            client.request("initialize")
            client.notify("didOpen", a, clean[a])
            drain()
            assert visible.get(uri(b)), visible
            # A later check of A succeeds after the disk error in B is fixed.
            b.write_text(clean[b])
            client.notify("didSave", a)
            drain()
            assert not visible.get(uri(b)), ("stale cross-file diagnostic after success", visible)
            b.write_text(broken)
            client.notify("didSave", a)
            drain()
            assert visible.get(uri(b)), visible
            b.write_text(clean[b])
            c.write_text(broken)
            client.notify("didSave", a)
            drain()
            assert not visible.get(uri(b)) and visible.get(uri(c)), visible
            c.write_text(clean[c])
            # Moving the error must clear the previous target, even when a
            # different document initiates the next check of the same project.
            client.notify("didOpen", b, broken)
            client.notify("didOpen", other, broken)
            drain()
            assert visible.get(uri(b)) and visible.get(uri(other)), visible
            client.notify("didChange", b, clean[b])
            client.notify("didOpen", c, broken)
            drain()
            assert not visible.get(uri(b)) and visible.get(uri(c)), visible
            assert visible.get(uri(other)), "another project's result was cleared"
            # Closing the buffer changes the snapshot back to disk. Recheck
            # while A/B remain open; closing the last observer clears B too.
            client.notify("didClose", c)
            drain()
            assert not visible.get(uri(c)), visible
            b.write_text(broken)
            client.notify("didClose", b)
            drain()
            assert visible.get(uri(b)), visible
            client.notify("didClose", a)
            drain()
            assert not visible.get(uri(b)), ("last close left a cross-file diagnostic", visible)
            assert visible.get(uri(other)), visible
            client.notify("didClose", other)
            drain()
            assert all(not diagnostics for diagnostics in visible.values()), visible
            # Repeated sessions of documents must not retain stale publications.
            for _ in range(10):
                client.notify("didOpen", a, clean[a])
                client.notify("didClose", a)
                drain()
                assert not visible.get(uri(b)), visible
            # Two project checks can own the same dependency diagnostic.
            # Clearing or closing one must preserve the other's publication.
            dependency = base / "dependency"
            dependency.mkdir()
            (dependency / "plum.pkg").write_text('Package { name: "dep" }')
            module = dependency / "dep"
            module.mkdir()
            shared = module / "main.plum"
            shared.write_text('pub let shared (): Int = "bad"\n')
            apps = []
            for name in ("app1", "app2"):
                app = base / name
                app.mkdir()
                (app / "plum.pkg").write_text(
                    'Package { name: "%s", deps: [Dep { name: "dep", path: "../dependency" }] }' % name)
                source = app / "main.plum"
                source.write_text('use dep;\nlet main (): Unit = ()\n')
                apps.append(source)
                client.notify("didOpen", source, source.read_text())
            drain()
            assert len(visible.get(uri(shared), [])) == 1, visible
            assert "relatedInformation" not in visible[uri(shared)][0], visible
            client.notify("didClose", apps[0])
            drain()
            assert visible.get(uri(shared)), "closing one owner cleared another's diagnostic"
            shared.write_text('pub let shared (): Int = 1\n')
            client.notify("didSave", apps[1])
            drain()
            assert not visible.get(uri(shared)), visible
            # Closing a live dependency overlay also rechecks its consumers.
            client.notify("didOpen", shared, 'pub let shared (): Int = "bad"\n')
            client.notify("didSave", apps[1])
            drain()
            assert visible.get(uri(shared)), visible
            client.notify("didClose", shared)
            drain()
            assert not visible.get(uri(shared)), visible
            client.notify("didClose", apps[1])
            drain()
            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()
    print("lsp diagnostic ownership: ok")


def check_project_loading(compiler):
    with tempfile.TemporaryDirectory(prefix="plum-lsp-project-load-") as directory:
        root = Path(directory)
        project, scratch = root / "project", root / "scratch"
        project.mkdir()
        scratch.mkdir()
        path, manifest = project / "main.plum", project / "plum.pkg"
        source = "let main (): Unit = ()\n"
        valid = 'Package { name: "app" }'
        path.write_text(source)
        manifest.write_text('Package { name: 12 }')
        client = Client(compiler, scratch)
        visible = {}

        def drain():
            client.request("textDocument/formatting")
            for message in client.notifications:
                if message["method"] == "textDocument/publishDiagnostics":
                    params = message["params"]
                    visible[params["uri"]] = params["diagnostics"]
            client.notifications.clear()

        def diagnostic(code, text):
            [item] = visible.get(uri(manifest), [])
            assert item.get("code") == code and text in item["message"], item
            assert not visible.get(uri(path)), visible
            return item

        def name_range(text, start):
            def position(offset):
                prefix = text[:offset]
                return {"line": prefix.count("\n"),
                        "character": len(prefix.rsplit("\n", 1)[-1].encode("utf-16-le")) // 2}
            return {"start": position(start), "end": position(start + len("name"))}

        try:
            client.request("initialize", {"capabilities": {
                "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
            }})
            client.notify("didOpen", path, source)
            drain()
            diagnostic("INVALID_MANIFEST", "string")

            manifest.write_text('Package {')
            client.notify("didSave", path)
            drain()
            item = diagnostic("PARSE_ERROR", "expected")
            assert item["range"]["start"] == {"line": 0, "character": len("Package {")}, item

            duplicate = ('Package { name: "app", deps: [Dep { name: "long_name", path: "." }, '
                         'Dep { name: "long_name", path: "." }] }')
            manifest.write_text(duplicate)
            client.notify("didSave", path)
            drain()
            item = diagnostic("INVALID_MANIFEST", "duplicate dependency name")
            assert item["range"] == name_range(duplicate, duplicate.rindex("name:")), item
            first_dep = duplicate.index("Dep { name:") + len("Dep { ")
            assert item["relatedInformation"] == [{
                "location": {"uri": uri(manifest), "range": name_range(duplicate, first_dep)},
                "message": "first dependency name `long_name` is here",
            }], item

            duplicate_field = 'Package {\r\n    name: "a😀", name: "app"\r\n}\r\n'
            manifest.write_bytes(duplicate_field.encode())
            client.notify("didSave", path)
            drain()
            item = diagnostic("INVALID_MANIFEST", "duplicate field")
            first, second = duplicate_field.index("name:"), duplicate_field.rindex("name:")
            first_message = "first field `name` is here"
            assert item["range"] == name_range(duplicate_field, second), item
            assert item["relatedInformation"] == [{
                "location": {"uri": uri(manifest), "range": name_range(duplicate_field, first)},
                "message": first_message,
            }], item
            result = subprocess.run([compiler, "check", native_path(project), "--diagnostics=json"],
                                    capture_output=True, timeout=60)
            assert result.returncode == 1 and not result.stderr, result
            [reported] = json.loads(result.stdout)["diagnostics"]
            location = reported["location"]
            assert reported["code"] == item["code"] and reported["message"] == item["message"], reported
            assert (location["start"], location["end"]) == (second, second + len("name")), reported
            assert reported["related"] == [{
                "location": {"pathHex": location["pathHex"], "start": first, "end": first + len("name")},
                "message": first_message,
            }], reported

            missing = 'Package { name: "app", deps: [Dep { name: "lib", path: "../missing" }] }'
            manifest.write_text(missing)
            client.notify("didSave", path)
            drain()
            missing_report = diagnostic("MISSING_DEPENDENCY", "lib")
            # Snapshot and direct checks report the same expected configuration failure.
            args = ["__check_diagnostics", native_path(path)]
            body = json.dumps([arg.encode().hex() for arg in args]).encode()
            wire = b"Content-Length: %d\r\n\r\n" % len(body) + body
            result = subprocess.run([compiler, "__lsp_command"], input=wire, capture_output=True, timeout=60)
            assert result.returncode == 2, result
            [reported] = json.loads(result.stdout)["diagnostics"]
            assert reported["code"] == missing_report["code"], reported

            manifest.write_text(valid)
            # An unsaved manifest makes the snapshot unavailable. Keep the
            # previous result until a valid check can replace it.
            client.notify("didOpen", manifest, valid + "\n")
            drain()
            assert visible[uri(manifest)] == [missing_report], visible
            client.send("textDocument/didSave", {"textDocument": {"uri": uri(manifest)}, "text": valid})
            drain()
            assert visible[uri(manifest)] == [], visible

            client.notify("didClose", manifest)
            dependency = root / "lib"
            dependency.mkdir()
            dep_manifest = dependency / "plum.pkg"
            dep_manifest.write_bytes(duplicate_field.encode())
            manifest.write_text(missing.replace("../missing", "../lib"))
            client.notify("didSave", path)
            drain()
            [dep_error] = visible[uri(dep_manifest)]
            assert dep_error["code"] == "INVALID_MANIFEST", dep_error
            assert dep_error["relatedInformation"] == [{
                "location": {"uri": uri(dep_manifest), "range": name_range(duplicate_field, first)},
                "message": first_message,
            }], dep_error
            dep_manifest.write_text('Package { name: "lib" }')
            client.notify("didSave", path)
            drain()
            assert visible[uri(dep_manifest)] == [], visible

            client.notify("didClose", path)
            assert client.request("shutdown") is None
            client.send("exit")
            client.proc.wait(timeout=10)
            assert client.proc.returncode == 0, client.proc.stderr.read().decode()
        finally:
            if client.proc.poll() is None:
                client.proc.kill()
                client.proc.wait()
    print("lsp project loading diagnostics: ok")


if __name__ == "__main__":
    check(sys.argv[1])
    check_roots(sys.argv[1])
    check_diagnostics(sys.argv[1])
    check_project_loading(sys.argv[1])
