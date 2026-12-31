#!/usr/bin/env python3
"""Check tracked native artifacts and current design notes from the repo root."""

import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
errors = []

# An executable bit also marks scripts, and native programs can have no
# extension. Inspect file signatures and leave intentional assets alone.
magic = (
    b"\x7fELF", b"MZ", b"!<arch>\n", b"\x00asm",
    b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf",
)
for raw in subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0"):
    if not raw:
        continue
    path = Path(os.fsdecode(raw))
    if path.is_symlink() or not path.is_file():
        continue
    with path.open("rb") as stream:
        prefix = stream.read(8)
    if prefix.startswith(magic) or path.suffix.lower() in {".exe", ".dll", ".obj", ".o", ".dylib", ".so"}:
        errors.append(f"{path}: compiled artifact, keep it outside Git")

index = Path("DESIGN.md")
notes = sorted(Path("docs/decisions").glob("*.md"))
contents = index.read_text(encoding="utf8")
for path in [index, *notes]:
    text = path.read_text(encoding="utf8")
    limit = 99 if path == index else 150
    if len(text.splitlines()) > limit:
        errors.append(f"{path}: exceeds the {limit}-line design budget")
    if path != index and f"]({path})" not in contents:
        errors.append(f"{path}: link this decision from {index}")
    for link in re.findall(r"\]\(([^)]+)\)", text):
        target = link.split("#")[0]
        if target and "://" not in target and not (path.parent / target).exists():
            errors.append(f"{path}: missing link target {target}")

for path in [index, *notes, *map(Path, ("LANGUAGE.md", "GRAMMAR.md", "VISION.md", "README.md"))]:
    if "crates/plum-" in path.read_text(encoding="utf8"):
        errors.append(f"{path}: retired Rust path, use the current source or the archive")

if errors:
    sys.exit("\n".join(errors))
print(f"Repository checks passed, including {len(notes)} design decisions")
