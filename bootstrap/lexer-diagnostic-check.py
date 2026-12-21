#!/usr/bin/env python3
"""Lexing and interpolation parsing retain original source positions."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def run(compiler, command, target, *args):
    return subprocess.run([compiler, command, str(target), *args], capture_output=True,
                          text=True, timeout=60)


def check(compiler):
    count = 0
    with tempfile.TemporaryDirectory(prefix="plum-lexer-diagnostics-") as directory:
        project = Path(directory)
        (project / "main.plum").write_text('let main (): Unit = println("ok")\n')
        module = project / "nested"
        module.mkdir()
        path = module / "bad.plum"
        # Non-ASCII prefix distinguishes character offsets from byte offsets.
        prefix = '// header\nlet bad (): String = {\n    let prefix = "é😀"; '
        cases = [
            ('99999999999999999999', '99999999999999999999', 'integer literal out of range'),
            ('1e400', '1e400', 'float literal out of range'),
            ('-1e400', '1e400', 'float literal out of range'),
            ('"\\q"', '\\q', 'unknown escape'),
            ('"\\xG0"', '\\xG0', 'requires exactly two hexadecimal digits'),
            ('"\\u1234"', '\\u1234', 'must use the form'),
            ('"\\u{}"', '\\u{}', 'requires 1 to 6 hexadecimal digits'),
            ('"\\u{D800}"', '\\u{D800}', 'not a Unicode scalar value'),
            ('"\\u{110000}"', '\\u{110000}', 'not a Unicode scalar value'),
            ('@', '@', 'expected a builtin name'),
            ('`', '`', 'unexpected character'),
            ('"${99999999999999999999}"', '99999999999999999999', 'integer literal out of range'),
            ('"${1e400}"', '1e400', 'float literal out of range'),
            ('"${"\\q"}"', '\\q', 'unknown escape'),
            ('"${"${1e400}"}"', '1e400', 'float literal out of range'),
            # Repeated raw text must not confuse an index-of based mapping.
            ('"1e400 ${1e400}"', '1e400}', 'float literal out of range'),
            ('"${@}"', '@', 'expected a builtin name'),
            ('"${`}"', '`', 'unexpected character'),
            ('"${1 + }"', '}', 'expected an expression'),
            ('"${1; unexpected}"', '; unexpected', 'expected the end of the file'),
            ('"${1 2}"', '2', 'expected the end of the file'),
            ('"${"${1; unexpected}"}"', '; unexpected', 'expected the end of the file'),
        ]
        for ending in ('\n', '\r', '\r\n'):
            for literal, marker, message in cases:
                source = (prefix + literal + ';\n    ""\n}\n').replace('\n', ending)
                path.write_bytes(source.encode())
                line = (prefix + literal + ';').split('\n')[-1]
                column = line.index(marker) + 1
                # The emoji takes two display cells and one source column.
                expected = 'error:', message, f'{path}:3:{column}', f'3 | {line}', '  | ' + ' ' * column + '^'
                for command in ('check', 'emit-llvm'):
                    result = run(compiler, command, project)
                    output = result.stdout + result.stderr
                    assert result.returncode == 1, (command, literal, output)
                    assert all(part in output for part in expected), (command, literal, expected, output)
                    assert '<source>' not in output, output
                    count += 1
        # Lex errors from byte-backed fragments must count units in the
        # fragment before adding its start in the original source.
        fragment_cases = [
            ('"${call("界😀", 1e400)}"', '1e400', 'float literal out of range'),
            ('"${call("界😀", `)}"', '`', 'unexpected character'),
            ('"${"🐦 ${99999999999999999999}"}"', '99999999999999999999',
             'integer literal out of range'),
        ]
        for ending in ('\n', '\r', '\r\n'):
            for literal, marker, message in fragment_cases:
                source = (prefix + literal + ';\n    ""\n}\n').replace('\n', ending)
                path.write_bytes(source.encode())
                result = run(compiler, 'check', project, '--diagnostics=json')
                assert result.returncode == 1, result
                [diagnostic] = json.loads(result.stdout)['diagnostics']
                assert message in diagnostic['message'], diagnostic
                assert diagnostic['location']['start'] == source.index(marker), diagnostic
                count += 1
        caret_cases = [
            ('\t1 + ', ' ' * 8 + '1 + ', 12, '`', 'unexpected character'),
            ('\tlet label = "界😀"; ', ' ' * 8 + 'let label = "界😀"; ',
             28, '`', 'unexpected character'),
            ('    let label = "e\u0301";\t', '    let label = "e\u0301";' + ' ' * 4,
             24, 'missing_name', 'unbound variable'),
            ('    let label = "👩‍💻"; ', '    let label = "👩‍💻"; ',
             22, '`', 'unexpected character'),
            ('\tlet label = "\t\ufe0f\t"; ',
             ' ' * 8 + 'let label = "' + ' ' * 3 + '\ufe0f' + ' ' * 7 + '"; ',
             35, '`', 'unexpected character'),
        ]
        for ending in ('\n', '\r', '\r\n'):
            for before, shown, cells, marker, message in caret_cases:
                source = ending.join(['let bad (): Int = {', before + marker, '}', ''])
                path.write_bytes(source.encode())
                result = run(compiler, 'check', project)
                output = result.stdout + result.stderr
                assert result.returncode == 1 and message in output, output
                assert f'  --> {path}:2:{len(before) + 1}' in output.splitlines(), output
                assert f'2 | {shown}{marker}' in output.splitlines(), output
                assert '  | ' + ' ' * cells + '^' in output.splitlines(), output
                report = run(compiler, 'check', project, '--diagnostics=json')
                [diagnostic] = json.loads(report.stdout)['diagnostics']
                location = diagnostic['location']
                start = source.index(marker)
                assert (location['start'], location['end']) == (start, start + len(marker)), diagnostic
                count += 1
        # EOF is deliberate: no final newline or generated closing delimiters.
        eof_cases = [
            ('"plain', '"plain', 'unterminated string literal'),
            ('"${1}', '"${', 'unterminated string literal'),
            ('"${1', '${', 'unterminated string interpolation'),
            ('"${"nested', '"nested', 'unterminated string literal'),
            ('"trailing\\', '\\', 'incomplete escape sequence'),
            ('"\\x4Z"', '\\x4Z', 'requires exactly two hexadecimal digits'),
            ('"\\u{10fXfF}"', '\\u{10fXfF}', 'requires 1 to 6 hexadecimal digits'),
            ('"\\u{0000000}"', '\\u{0000000}', 'requires 1 to 6 hexadecimal digits'),
            ('"\\u{10fXfF', '\\u{10fXfF', 'requires 1 to 6 hexadecimal digits'),
        ]
        for literal in ('000_18_446_744_073_709_551_616__', '1_000_000_000_000_000_000_000'):
            message = (f"integer literal out of range: {literal.replace('_', '')} "
                       '(maximum magnitude is 18446744073709551615)')
            eof_cases.append((literal, literal, message))
        for literal in ('1_0.0_0e+4_00', '1e4_00_'):
            message = f"float literal out of range: {literal.replace('_', '')}"
            eof_cases.append((literal, literal, message))
        for literal, marker, message in eof_cases:
            source = prefix + literal
            path.write_bytes(source.encode())
            column = source.split('\n')[-1].index(marker) + 1
            for command, target, *args in [('check', project), ('emit-llvm', project),
                                           ('tokens', path), ('fmt', path), ('relex', path),
                                           ('relex', path, '--tokens')]:
                result = run(compiler, command, target, *args)
                output = result.stdout + result.stderr
                assert result.returncode == 1, (command, literal, output)
                assert message in output and f'{path}:3:{column}' in output, output
                count += 1
        manifest = project / 'plum.pkg'
        for text, marker, message in [('Package { name: "\\q" }', '\\q', 'unknown escape'),
                                      ('Package { version: 1e400 }', '1e400', 'float literal out of range')]:
            manifest.write_text(text)
            result = run(compiler, 'check-manifest', manifest)
            output = result.stdout + result.stderr
            assert result.returncode == 1 and message in output, output
            assert f'{manifest}:1:{text.index(marker) + 1}' in output, output
            count += 1
        manifest.unlink()
        # Valid strings, nesting, and the enclosing parser context still work.
        path.unlink()
        valid = '''let main (): Unit = {
    let number = 7;
    println("${number} ${"${number}"} ${number}");
    println("line one
line two");
}
'''
        main = project / 'main.plum'
        main.write_text(valid)
        result = run(compiler, 'check', project)
        assert result.returncode == 0, result.stdout + result.stderr
        main.write_text(valid.replace('println("line one', 'missing("line one'))
        result = run(compiler, 'check', project)
        assert result.returncode == 1 and f'{main}:4:' in result.stdout + result.stderr, result
        # Query the real identifier recording path, including nested fragments,
        # repeated names, escaped literal text, and restored parent context.
        # Character columns must survive Unicode and every supported newline.
        lines = [
            '// unrelated tokens precede the interpolation',
            'let value = "global"',
            'let main (): Unit = {',
            '    let value = 7;',
            '    println("é😀 \\n value ${value} ${"${value}"} ${value}");',
            '    println(value.to_string());',
            '}',
        ]
        for ending in ('\n', '\r', '\r\n'):
            main.write_bytes((ending.join(lines) + ending).encode())
            # The same spelling outside interpolation is literal text; it
            # must not acquire a type entry from a fragment-local token index.
            positions = [(5, lines[4].index('value') + 1, False)]
            positions += [(5, i + 3, True) for i in range(len(lines[4]))
                          if lines[4].startswith('${value}', i)]
            positions += [(6, lines[5].index('value') + 1, True)]
            for line, column, typed in positions:
                result = subprocess.run(
                    [compiler, 'query', str(project), str(main), str(line), str(column)],
                    capture_output=True, text=True, timeout=60)
                assert result.returncode == 0, result.stdout + result.stderr
                answer = json.loads(result.stdout)
                if typed:
                    assert answer == {'name': 'value', 'type': 'Int',
                                      'defLine': 4, 'defCol': 9}, (ending, line, column, answer)
                else:
                    assert answer == {}, (ending, line, column, answer)
                count += 1
    print(f'lexer-diagnostic-check: {count} positioned diagnostics/queries and parent context restoration pass')


if __name__ == '__main__':
    check(str(Path(sys.argv[1] if len(sys.argv) > 1 else './sh.real').resolve()))
