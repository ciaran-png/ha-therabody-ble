#!/usr/bin/env python3
"""Pre-publish privacy and secret audit for ha-therabody-ble."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_SUFFIXES = {
    ".bin", ".elf", ".hex", ".pem", ".crt", ".key", ".der", ".p12", ".pfx",
    ".pklg", ".pcap", ".pcapng", ".btsnoop", ".token", ".nfc", ".jsonl", ".apk", ".iq",
}

ALLOWED_SYNTHETIC_MACS = {
    "00:00:00:00:00:00",
    "00:00:00:00:00:01",
}
ALLOWED_SYNTHETIC_MAC_PREFIXES = ("aa:bb:cc:",)
ALLOWED_PROTOCOL_HEX32 = {
    "00000000000000000000000000000000",
}

TEXT_PATTERNS = [
    ("Local user home path", re.compile(r"(/Users/[A-Za-z0-9._-]+|/home/[A-Za-z0-9._-]+|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+)")),
    ("PEM certificate or private key", re.compile(r"-----BEGIN [A-Z0-9 ]+-----")),
    ("Latitude/longitude pair", re.compile(r"[-+]?\d{1,2}\.\d{4,}\s*,\s*[-+]?\d{1,3}\.\d{4,}")),
    ("Private LAN or Tailscale IPv4 address", re.compile(r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})\b")),
    ("Local mDNS or Tailscale hostname", re.compile(r"\b[a-z0-9][a-z0-9-]{1,40}\.(?:local|ts\.net)\b", re.I)),
    ("AI attribution trailer", re.compile(r"(Co-Authored-By:|Generated with (Claude|Devin)|Claude-Session:)", re.I)),
]

MAC_RE = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)
HEX32_RE = re.compile(r"(?<![0-9a-fA-F-])(?:0x)?[0-9a-fA-F]{32}(?![0-9a-fA-F-])")
PNG_FORBIDDEN_CHUNKS = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME", b"iCCP"}
SKIPPED_DIRS = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "htmlcov"}
PRIVATE_VALUES: set[str] = set()


def check_png_clean(path: Path) -> list[str]:
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return [f"{path.relative_to(ROOT)}: invalid PNG header"]
    issues = []
    i = 8
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i : i + 4])[0]
        ctype = data[i + 4 : i + 8]
        if ctype in PNG_FORBIDDEN_CHUNKS:
            issues.append(f"{path.relative_to(ROOT)}: contains PNG {ctype.decode('ascii')} metadata chunk")
        i += 12 + length
        if ctype == b"IEND":
            break
    return issues


def check_text_file(path: Path, check_generic: bool = True) -> list[str]:
    issues = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for lineno, line in enumerate(text.splitlines(), start=1):
        if check_generic:
            for label, pat in TEXT_PATTERNS:
                if m := pat.search(line):
                    issues.append(f"{path.relative_to(ROOT)}:{lineno}: {label} -> '{m.group(0)}'")
            for mm in MAC_RE.finditer(line):
                mac_norm = re.sub(r"[- ]", ":", mm.group(0).lower())
                if mac_norm not in ALLOWED_SYNTHETIC_MACS and not mac_norm.startswith(ALLOWED_SYNTHETIC_MAC_PREFIXES):
                    issues.append(f"{path.relative_to(ROOT)}:{lineno}: Hardware MAC address -> '{mm.group(0)}'")
            for m32 in HEX32_RE.finditer(line):
                tok32 = m32.group(0).lower().removeprefix("0x")
                if tok32 not in ALLOWED_PROTOCOL_HEX32:
                    issues.append(f"{path.relative_to(ROOT)}:{lineno}: Potential 16-byte hex key -> '{m32.group(0)}'")
        low_line = line.lower()
        for value in PRIVATE_VALUES:
            if len(value) >= 6 and value in low_line:
                issues.append(f"{path.relative_to(ROOT)}:{lineno}: private value substring match")
                break
    return issues


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--private-values", default=os.environ.get("AUDIT_PRIVATE_VALUES"))
    args = ap.parse_args()
    if args.private_values:
        pv = Path(args.private_values).expanduser()
        if ROOT in pv.resolve().parents:
            return 2
        PRIVATE_VALUES.update(v.strip().lower() for v in pv.read_text().splitlines() if len(v.strip()) >= 4)

    failures: list[str] = []
    checked = 0
    for p in sorted(ROOT.rglob("*")):
        if p.is_dir() or p.name == ".DS_Store" or SKIPPED_DIRS & set(p.relative_to(ROOT).parts):
            continue
        checked += 1
        if p.name.startswith(".local-"):
            failures.append(f"{p.relative_to(ROOT)}: local bench scratch file")
            continue
        suf = p.suffix.lower()
        if suf in FORBIDDEN_SUFFIXES:
            failures.append(f"{p.relative_to(ROOT)}: forbidden extension '{suf}'")
            continue
        if suf == ".png":
            failures.extend(check_png_clean(p))
        else:
            failures.extend(check_text_file(p, check_generic=(p.resolve() != Path(__file__).resolve())))

    if failures:
        for item in failures:
            print(f"  [FAIL] {item}", file=sys.stderr)
        return 1
    print(f"AUDIT PASSED: {checked} files checked, 0 issues.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
