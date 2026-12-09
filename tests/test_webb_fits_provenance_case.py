"""Structural FITS-reader tests only; downloaded originals are exercised separately."""

from pathlib import Path
import tempfile
import unittest

from scripts import webb_fits_provenance_case as case


def structural_cards(fields):
    cards = ["SIMPLE  =                    T"]
    cards += [f"{name:<8}= '{value}'" for name, value in fields]
    cards.append("END")
    header = "".join(card.ljust(case.CARD) for card in cards)
    return header.ljust(case.BLOCK).encode() + b"\0" * case.BLOCK


class WebbHeaderStructureTests(unittest.TestCase):
    def test_required_cards_and_exact_target_filter(self):
        expected = case.expected_header(case.VISITS["2025_f1140c"])
        self.assertEqual(case.primary_header(structural_cards(expected.items())), expected)
        self.assertEqual(case.mismatches(dict(expected, TARGNAME="V* DI Tuc"), expected), ["TARGNAME"])
        with self.assertRaisesRegex(ValueError, "Incomplete primary"):
            case.primary_header(structural_cards([(k, v) for k, v in expected.items() if k != "FILTER"]))

    def test_reject_duplicate_cards_and_header_without_data(self):
        expected = case.expected_header(case.VISITS["2025_f1140c"])
        with self.assertRaisesRegex(ValueError, "ambiguous FITS keyword"):
            case.primary_header(structural_cards([*expected.items(), ("PROGRAM", expected["PROGRAM"])]))
        with self.assertRaisesRegex(ValueError, "missing image bytes"):
            case.primary_header(structural_cards(expected.items())[:case.BLOCK])

    def test_reject_non_aligned_or_oversize_downloads(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.fits"
            for length in (2 * case.BLOCK - 1, case.LIMIT + 1):
                path.write_bytes(b"\0" * length)
                with self.assertRaisesRegex(ValueError, "bounded, block-aligned"):
                    case.read_original(path)
