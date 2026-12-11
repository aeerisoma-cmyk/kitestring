#!/usr/bin/env python3
"""kitestring - keep an AI answer tied to the text it came from.

Give it a draft (what the model wrote) and one or more sources (what the model
was supposed to be summarising). It pulls every checkable claim out of the
draft - numbers, quoted phrases, names - and checks whether each one actually
appears in the sources. Whatever does not appear gets flagged with the
sentence it came from.

No model, no API key, no network. Pure Python standard library.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field

__version__ = "1.0.0"

# --- extraction patterns -------------------------------------------------

SENTENCE_END = re.compile(r"(?<=[.!?])[ \t]+(?=[\"'(\[]?[A-Z0-9])")
NUMBER = re.compile(
    r"(?<![\w.,])(\d[\d,\u00a0\u2009 ]*(?:\.\d+)?)\s*(%|percent|per\s?cent)?",
    re.IGNORECASE,
)
QUOTED = re.compile(r"\"([^\"]{3,240})\"|\u201c([^\u201d]{3,240})\u201d")
PROPER = re.compile(
    r"\b[A-Z][A-Za-z0-9'\u2019\-]+(?:\s+(?:of|the|de|van|von|and|&)\s+|\s+)?"
    r"(?:[A-Z][A-Za-z0-9'\u2019\-]+)*"
)
WORD = re.compile(r"[a-z0-9']+")

# Capitalised words that are almost never the interesting part of a claim.
STOPWORDS = {
    "i", "a", "an", "the", "this", "that", "these", "those", "it", "its",
    "but", "and", "so", "however", "meanwhile", "also", "then", "yet",
    "still", "here", "there", "what", "why", "how", "who", "when", "where",
    "we", "you", "they", "he", "she", "our", "your", "their", "my", "his",
    "her", "if", "in", "on", "at", "for", "from", "with", "by", "as", "to",
    "after", "before", "because", "since", "while", "although", "though",
    "most", "many", "some", "one", "two", "three", "first", "second", "third",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
}

SUPPORTED, WEAK, MISSING = "supported", "weak", "missing"


# --- helpers -------------------------------------------------------------


def normalize(text: str) -> str:
    """Lowercase, unify quotes/dashes, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)
    text = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u00a0", " ")
        .replace("\u2009", " ")
    )
    return re.sub(r"\s+", " ", text).strip().lower()


def canon_number(raw: str) -> str | None:
    """'1,000' and '1000.0' both become '1000'; '2.50' becomes '2.5'."""
    cleaned = raw.replace(",", "").replace(" ", "").replace("\u00a0", "")
    cleaned = cleaned.replace("\u2009", "").rstrip(".")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if value == int(value):
        return str(int(value))
    return ("%.6f" % value).rstrip("0").rstrip(".")


def sentences(text: str) -> list[str]:
    parts = SENTENCE_END.split(text)
    return [p.strip() for p in parts if p.strip()]


# --- claims --------------------------------------------------------------


@dataclass
class Claim:
    kind: str
    text: str
    canon: str
    sentence: str
    percent: bool = False
    verdict: str = MISSING

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "text": self.text,
            "sentence": self.sentence,
            "verdict": self.verdict,
        }


def extract_claims(draft: str) -> list[Claim]:
    """Pull numbers, quoted phrases and proper names out of the draft."""
    found: list[Claim] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, text: str, canon: str, sentence: str, percent: bool = False) -> None:
        key = (kind, canon)
        if not canon or key in seen:
            return
        seen.add(key)
        found.append(Claim(kind, text, canon, sentence, percent))

    for sentence in sentences(draft):
        for match in NUMBER.finditer(sentence):
            canon = canon_number(match.group(1))
            if canon is None:
                continue
            add("number", match.group(0).strip(), canon, sentence,
                bool(match.group(2)))

        for match in QUOTED.finditer(sentence):
            quote = re.sub(r"\s+", " ", (match.group(1) or match.group(2) or "")).strip()
            add("quote", quote, normalize(quote), sentence)

        for match in PROPER.finditer(sentence):
            phrase = match.group(0).strip()
            if match.start() == 0:
                # Sentence-initial capital is grammar, not a name.
                words = phrase.split()
                if len(words) < 2:
                    continue
                phrase = " ".join(words[1:])
            words = phrase.split()
            if all(w.lower().strip(".,") in STOPWORDS for w in words):
                continue
            if len(phrase.strip(".,'")) < 2:
                continue
            add("name", phrase.strip(".,"), normalize(phrase.strip(".,")), sentence)

    return found


# --- source index --------------------------------------------------------


@dataclass
class SourceIndex:
    norm: str = ""
    tokens: set[str] = field(default_factory=set)
    numbers: dict[str, bool] = field(default_factory=dict)  # canon -> has %

    @classmethod
    def build(cls, texts: list[str]) -> "SourceIndex":
        joined = "\n".join(texts)
        index = cls()
        index.norm = normalize(joined)
        index.tokens = set(WORD.findall(index.norm))
        for match in NUMBER.finditer(joined):
            canon = canon_number(match.group(1))
            if canon is None:
                continue
            index.numbers.setdefault(canon, False)
            if match.group(2):
                index.numbers[canon] = True
        return index

    def check(self, claim: Claim) -> str:
        if claim.kind == "number":
            if claim.canon not in self.numbers:
                return MISSING
            if claim.percent and not self.numbers[claim.canon]:
                return WEAK
            return SUPPORTED

        if claim.kind == "quote":
            if claim.canon and claim.canon in self.norm:
                return SUPPORTED
            words = set(WORD.findall(claim.canon))
            if words and len(words & self.tokens) / len(words) >= 0.75:
                return WEAK
            return MISSING

        # name
        if claim.canon and claim.canon in self.norm:
            return SUPPORTED
        words = set(WORD.findall(claim.canon))
        if words and words <= self.tokens:
            return WEAK
        return MISSING


# --- scoring -------------------------------------------------------------


def score(claims: list[Claim]) -> int:
    if not claims:
        return 100
    points = sum(1.0 if c.verdict == SUPPORTED else 0.5 if c.verdict == WEAK else 0.0
                 for c in claims)
    return int(round(100 * points / len(claims)))


# --- output --------------------------------------------------------------

BOLD, DIM, GREEN, YELLOW, RED, RESET = (
    "\033[1m", "\033[2m", "\033[32m", "\033[33m", "\033[31m", "\033[0m"
)


def paint(text: str, colour: str, enabled: bool) -> str:
    return f"{colour}{text}{RESET}" if enabled else text


def render_text(draft_name: str, draft: str, source_names: list[str],
                source_text: str, claims: list[Claim], colour: bool) -> str:
    total = len(claims)
    sup = sum(1 for c in claims if c.verdict == SUPPORTED)
    weak = [c for c in claims if c.verdict == WEAK]
    missing = [c for c in claims if c.verdict == MISSING]
    value = score(claims)

    lines = []
    lines.append(paint(f"kitestring {__version__}", BOLD, colour))
    lines.append(
        f"draft: {draft_name} ({len(draft.split())} words)   "
        f"source: {', '.join(source_names)} ({len(source_text.split())} words)"
    )
    lines.append("")

    if total == 0:
        lines.append(paint("TETHER SCORE  100", BOLD, colour)
                     + "  (no checkable claims in the draft)")
        lines.append("")
        lines.append("Nothing in this draft can be checked: it has no numbers, quoted")
        lines.append("phrases or names. Rewrite it with specifics or check it by hand.")
        return "\n".join(lines)

    bar_len = 24
    filled = int(round(bar_len * value / 100))
    bar = "#" * filled + "." * (bar_len - filled)
    colour_for_score = GREEN if value >= 80 else YELLOW if value >= 50 else RED
    lines.append(
        paint("TETHER SCORE", BOLD, colour) + "  "
        + paint(f"{value:3d}", colour_for_score, colour) + f"  [{bar}]  "
        + f"{sup} of {total} checkable claims found in the source"
    )
    lines.append("")

    if missing:
        lines.append(paint(f"NO SUPPORT IN SOURCE ({len(missing)})", RED, colour))
        for claim in missing:
            lines.append(f"  {claim.kind:<7} {claim.text!r}")
            lines.append(paint(f"          in: {shorten(claim.sentence)}", DIM, colour))
        lines.append("")

    if weak:
        lines.append(paint(f"PARTIAL ({len(weak)})", YELLOW, colour))
        for claim in weak:
            reason = ("the words appear separately, not as one phrase"
                      if claim.kind == "name" else
                      "the value is in the source without the unit or wording")
            lines.append(f"  {claim.kind:<7} {claim.text!r}  - {reason}")
            lines.append(paint(f"          in: {shorten(claim.sentence)}", DIM, colour))
        lines.append("")

    if not missing and not weak:
        lines.append(paint("Every checkable claim in this draft is in the source.", GREEN, colour))

    return "\n".join(lines)


def shorten(text: str, limit: int = 110) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def build_report(draft_name: str, draft: str, source_names: list[str],
                 source_text: str, claims: list[Claim]) -> dict:
    return {
        "kitestring_version": __version__,
        "draft": {"name": draft_name, "words": len(draft.split())},
        "sources": [{"name": n, "words": len(source_text.split())} for n in source_names],
        "score": score(claims),
        "counts": {
            "claims": len(claims),
            "supported": sum(1 for c in claims if c.verdict == SUPPORTED),
            "weak": sum(1 for c in claims if c.verdict == WEAK),
            "missing": sum(1 for c in claims if c.verdict == MISSING),
        },
        "claims": [c.as_dict() for c in claims],
    }


# --- cli -----------------------------------------------------------------


def read_text(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kitestring",
        description="Check an AI-written draft against its source and flag claims "
                    "the source does not support.",
    )
    parser.add_argument("draft", help="file holding the draft (use - for stdin)")
    parser.add_argument("-s", "--source", action="append", required=True,
                        metavar="FILE", help="source document (repeatable)")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    parser.add_argument("--fail-under", type=int, default=0, metavar="N",
                        help="exit 1 when the score is below N (default 0: never fail)")
    parser.add_argument("--quiet", action="store_true",
                        help="print only the score")
    parser.add_argument("--no-colour", "--no-color", dest="no_colour",
                        action="store_true", help="never use terminal colours")
    parser.add_argument("--version", action="version",
                        version=f"kitestring {__version__}")
    args = parser.parse_args(argv)

    try:
        draft = read_text(args.draft)
        sources = [read_text(path) for path in args.source]
    except OSError as error:
        print(f"kitestring: {error}", file=sys.stderr)
        return 2

    index = SourceIndex.build(sources)
    claims = extract_claims(draft)
    for claim in claims:
        claim.verdict = index.check(claim)

    value = score(claims)

    if args.json:
        print(json.dumps(build_report(args.draft, draft, args.source,
                                      "\n".join(sources), claims), indent=2))
    elif args.quiet:
        print(value)
    else:
        colour = (not args.no_colour
                  and sys.stdout.isatty()
                  and not os.environ.get("NO_COLOR"))
        print(render_text(args.draft, draft, args.source,
                          "\n".join(sources), claims, colour))

    if args.fail_under and value < args.fail_under:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
