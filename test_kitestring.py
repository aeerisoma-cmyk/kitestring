#!/usr/bin/env python3
"""Tests for kitestring. Run with: python3 -m unittest -v"""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

import kitestring as k


SOURCE = (
    "Remote work survey, published in March 2024. We asked 1,200 employees at "
    "companies of every size. Adoption of hybrid schedules reached 42 percent "
    "of the teams we surveyed. The research was run by Delta Labs. "
    "One manager said \"we saw no drop in quality\" after the switch."
)


def verdicts(draft, source=SOURCE):
    index = k.SourceIndex.build([source])
    claims = k.extract_claims(draft)
    for claim in claims:
        claim.verdict = index.check(claim)
    return claims


class NumberTests(unittest.TestCase):
    def test_thousands_separator_matches(self):
        claims = verdicts("We surveyed 1,200 employees.")
        numbers = [c for c in claims if c.kind == "number"]
        self.assertEqual(len(numbers), 1)
        self.assertEqual(numbers[0].canon, "1200")
        self.assertEqual(numbers[0].verdict, k.SUPPORTED)

    def test_fabricated_number_is_flagged(self):
        claims = verdicts("We surveyed 9,400 employees.")
        numbers = [c for c in claims if c.kind == "number"]
        self.assertEqual(numbers[0].verdict, k.MISSING)

    def test_percent_word_and_sign_are_equivalent(self):
        claims = verdicts("Adoption reached 42% of teams.")
        numbers = [c for c in claims if c.kind == "number"]
        self.assertEqual(numbers[0].verdict, k.SUPPORTED)

    def test_percent_claim_needs_percent_in_source(self):
        claims = verdicts("Adoption reached 42 of teams.")
        self.assertEqual(claims[0].verdict, k.SUPPORTED)
        claims = verdicts("Adoption reached 1200% of teams.")
        number = [c for c in claims if c.kind == "number"][0]
        self.assertEqual(number.verdict, k.WEAK)

    def test_decimals_normalise(self):
        self.assertEqual(k.canon_number("2.50"), "2.5")
        self.assertEqual(k.canon_number("1,000.0"), "1000")


class QuoteTests(unittest.TestCase):
    def test_exact_quote_is_supported(self):
        claims = verdicts('A manager said "we saw no drop in quality".')
        quotes = [c for c in claims if c.kind == "quote"]
        self.assertEqual(quotes[0].verdict, k.SUPPORTED)

    def test_curly_quotes_are_understood(self):
        claims = verdicts("A manager said \u201cwe saw no drop in quality\u201d.")
        quotes = [c for c in claims if c.kind == "quote"]
        self.assertEqual(quotes[0].verdict, k.SUPPORTED)

    def test_invented_quote_is_flagged(self):
        claims = verdicts('A manager said "productivity doubled overnight".')
        quotes = [c for c in claims if c.kind == "quote"]
        self.assertEqual(quotes[0].verdict, k.MISSING)


class NameTests(unittest.TestCase):
    def test_known_name_is_supported(self):
        claims = verdicts("The research was run by Delta Labs.")
        names = [c for c in claims if c.kind == "name"]
        self.assertEqual(names[0].canon, "delta labs")
        self.assertEqual(names[0].verdict, k.SUPPORTED)

    def test_unknown_name_is_flagged(self):
        claims = verdicts("The research was run by Northwind Analytics.")
        names = [c for c in claims if c.kind == "name"]
        self.assertEqual(names[0].verdict, k.MISSING)

    def test_sentence_initial_word_is_not_a_name(self):
        claims = verdicts("Adoption grew quickly. Teams liked it.")
        names = [c for c in claims if c.kind == "name"]
        self.assertEqual(names, [])


class ScoringTests(unittest.TestCase):
    def test_score_is_percentage_of_supported(self):
        claims = verdicts("We surveyed 1,200 employees at Delta Labs. "
                          "The survey covered 9,400 interns.")
        self.assertEqual(len(claims), 3)
        self.assertEqual(k.score(claims), 67)

    def test_score_without_claims_is_one_hundred(self):
        self.assertEqual(k.score([]), 100)

    def test_report_shape(self):
        claims = verdicts("We surveyed 1,200 employees.")
        report = k.build_report("draft.txt", "We surveyed 1,200 employees.",
                                ["src.txt"], SOURCE, claims)
        self.assertEqual(report["score"], 100)
        self.assertEqual(report["counts"]["supported"], 1)
        self.assertEqual(report["claims"][0]["kind"], "number")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.source = os.path.join(self.dir, "source.txt")
        self.draft = os.path.join(self.dir, "draft.txt")
        with open(self.source, "w", encoding="utf-8") as handle:
            handle.write(SOURCE)
        with open(self.draft, "w", encoding="utf-8") as handle:
            handle.write("We surveyed 9,400 employees at Delta Labs.")

    def run_cli(self, *args):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = k.main(list(args))
        return code, buffer.getvalue()

    def test_text_output_names_the_missing_claim(self):
        code, out = self.run_cli(self.draft, "-s", self.source)
        self.assertEqual(code, 0)
        self.assertIn("TETHER SCORE", out)
        self.assertIn("9,400", out)
        self.assertIn("NO SUPPORT IN SOURCE (1)", out)

    def test_json_output(self):
        code, out = self.run_cli(self.draft, "-s", self.source, "--json")
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["counts"]["missing"], 1)
        self.assertEqual(report["draft"]["name"], self.draft)

    def test_fail_under_sets_exit_code(self):
        code, _ = self.run_cli(self.draft, "-s", self.source, "--fail-under", "90")
        self.assertEqual(code, 1)

    def test_quiet_prints_only_the_score(self):
        code, out = self.run_cli(self.draft, "-s", self.source, "--quiet")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "50")

    def test_missing_file_is_reported(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = k.main([os.path.join(self.dir, "nope.txt"), "-s", self.source])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
