import hashlib
import json
import os
from pathlib import Path
import subprocess
import unicodedata

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "tests/fixtures/english_source_audit.json"


def contains_han(text):
    return any(
        unicodedata.name(char, "").startswith(
            ("CJK UNIFIED IDEOGRAPH-", "CJK COMPATIBILITY IDEOGRAPH-")
        )
        for char in text
    )


def test_tracked_product_text_matches_english_audit():
    exceptions = json.loads(MANIFEST.read_text(encoding="utf-8"))
    text_exceptions = exceptions["text"]
    binary_exceptions = exceptions["binary"]
    tracked = subprocess.check_output(
        ["git", "ls-files", "--cached", "--deduplicate", "-z"], cwd=ROOT
    )
    seen_text = set()
    seen_binary = set()
    failures = []

    for name in map(os.fsdecode, tracked.rstrip(b"\0").split(b"\0")):
        if contains_han(name):
            failures.append(f"{name}: Han ideographs in tracked path")
        data = (ROOT / name).read_bytes()
        if name in binary_exceptions:
            seen_binary.add(name)
            digest = hashlib.sha256(data).hexdigest()
            if digest != binary_exceptions[name]["sha256"]:
                failures.append(f"{name}: reviewed binary changed; inspect its visible text")
            continue

        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError:
            failures.append(f"{name}: expected UTF-8 or an explicitly reviewed binary")
            continue
        matches = [
            (lineno, line)
            for lineno, line in enumerate(content.splitlines(), start=1)
            if contains_han(line)
        ]
        if not matches:
            continue

        seen_text.add(name)
        lines = sorted(line for _, line in matches)
        digest = hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode("utf-8")).hexdigest()
        expected = text_exceptions.get(name)
        if expected is None or (len(lines), digest) != (expected["lines"], expected["sha256"]):
            failures.append(f"{name}: {len(lines)} matching lines, SHA-256 {digest}")
            failures.extend(f"  {lineno}: {line.strip()}" for lineno, line in matches)

    stale = (text_exceptions.keys() - seen_text) | (binary_exceptions.keys() - seen_binary)
    failures.extend(f"{name}: remove stale audit exception" for name in sorted(stale))
    assert not failures, "English source audit failed:\n" + "\n".join(failures)
