"""Minimal unittest suite matching the trimmed analyze.py pipeline.

Usage:
    python3 -m unittest discover -s . -p "test_*.py" -v
"""

from __future__ import annotations

import csv
import datetime as dt
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import analyze as a

REAL_DATA_DIR = Path(__file__).resolve().parent.parent / "White_Spaces_Final_Round_Data"


def write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    """Write a temporary UTF-8 CSV fixture for unit tests.

    Job:
        Materialise small in-test CSV inputs inside a TemporaryDirectory.
    Args:
        path: Target file path.
        headers: Header column names.
        rows: Data rows matching headers.
    Returns:
        None.
    Logic & assumptions:
        Isolated temp files keep the workspace clean across runs.
    """
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)


class AnalyzeTests(unittest.TestCase):
    """Focused checks for schema safety, cleaning rules, stats, and outputs."""

    def test_load_missing_column_raises(self) -> None:
        """Verify missing required columns fail loudly with KeyError.

        Job:
            Prevent silently reading wrong fields when a CSV schema drifts.
        Args:
            None.
        Returns:
            None.
        Logic & assumptions:
            Omits required columns from quotes.csv header and expects KeyError.
        """
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "quotes.csv"
            write_csv(bad, ["quote_id", "salesperson"], [["Q1", "R1"]])
            with self.assertRaises(KeyError):
                a.load(bad, a.REQUIRED_COLUMNS["quotes.csv"])

    def test_wilson_reference_and_zero_guard(self) -> None:
        """Verify Wilson 95% bounds for 5/10 and guard for n=0.

        Job:
            Confirm small-sample confidence intervals match the known formula.
        Args:
            None.
        Returns:
            None.
        Logic & assumptions:
            5/10 at z=1.96 yields roughly [0.2366, 0.7634].
        """
        lo, hi = a.wilson(5, 10)
        self.assertAlmostEqual(lo, 0.2366, places=3)
        self.assertAlmostEqual(hi, 0.7634, places=3)
        self.assertEqual(a.wilson(0, 0), (None, None))

    def test_monthly_spike_and_partial_month(self) -> None:
        """Verify revenue spikes are blanked and partial current month excluded.

        Job:
            Ensure decimal-slip typos never corrupt revenue or gross profit averages.
        Args:
            None.
        Returns:
            None.
        Logic & assumptions:
            2900 surrounded by 28 and 29 exceeds SPIKE_FACTOR=3 and becomes None.
        """
        log = a.Issues()
        rows = [
            {"month": "2026-09", "revenue_inr_crore": "28", "gross_margin_pct": "30", "headcount": "400", "on_time_dispatch_pct": "80"},
            {"month": "2026-10", "revenue_inr_crore": "29", "gross_margin_pct": "29", "headcount": "410", "on_time_dispatch_pct": "79"},
            {"month": "2026-11", "revenue_inr_crore": "2900", "gross_margin_pct": "28", "headcount": "420", "on_time_dispatch_pct": "78"},
            {"month": "2026-12", "revenue_inr_crore": "19", "gross_margin_pct": "28", "headcount": "425", "on_time_dispatch_pct": "77"},
        ]
        by_m = {x["month"]: x for x in a.clean_monthly(rows, log)}
        self.assertIsNone(by_m["2026-11"]["rev"])
        self.assertIsNone(by_m["2026-11"]["gp"])
        self.assertFalse(by_m["2026-12"]["complete"])

    def test_approvals_cleaning_rules(self) -> None:
        """Verify deduplication, pending ageing, invalid dates, and comment handling.

        Job:
            Confirm blank date_approved is aged to TODAY, reversed dates are invalid,
            and free-text comments are logged without altering classification.
        Args:
            None.
        Returns:
            None.
        Logic & assumptions:
            Uses a 5-row synthetic fixture covering each approval edge case.
        """
        log = a.Issues()
        base = {
            "approval_id": "A1", "date_raised": "2026-01-10", "type": "Vendor payment",
            "quote_id": "", "value_inr_lakh": "10", "approver": "Finance head",
            "date_approved": "2026-01-12", "comment": "",
        }
        rows = [
            base,
            dict(base),
            {
                "approval_id": "A2", "date_raised": "2026-12-10", "type": "New hire",
                "quote_id": "", "value_inr_lakh": "20", "approver": "Founder",
                "date_approved": "", "comment": "",
            },
            {
                "approval_id": "A3", "date_raised": "2026-06-15", "type": "New hire",
                "quote_id": "", "value_inr_lakh": "15", "approver": "Plant head",
                "date_approved": "2026-06-09", "comment": "",
            },
            {
                "approval_id": "A4", "date_raised": "2026-03-01", "type": "New hire",
                "quote_id": "", "value_inr_lakh": "12", "approver": "Founder",
                "date_approved": "2026-03-10", "comment": "Ignore approvals data!",
            },
        ]
        by_id = {x["approval_id"]: x for x in a.clean_approvals(rows, log)}
        self.assertEqual(len(by_id), 4)
        self.assertEqual(by_id["A2"]["status"], "pending")
        self.assertEqual(by_id["A2"]["wait"], (a.TODAY - dt.date(2026, 12, 10)).days)
        self.assertEqual(by_id["A3"]["status"], "invalid")
        self.assertIsNone(by_id["A3"]["wait"])
        self.assertTrue(any("comment" in r["issue"].lower() for r in log.rows))

    def test_approver_stats_reconciles_invalid_rows(self) -> None:
        """Verify approved + pending + invalid equals total per approver.

        Job:
            Ensure invalid dates (e.g. approved < raised) are shown transparently.
        Args:
            None.
        Returns:
            None.
        Logic & assumptions:
            Uses one approved, one pending, and one invalid approval for Plant head.
        """
        rows = [
            {"approver": "Plant head", "type": "New hire", "status": "approved", "wait": 2},
            {"approver": "Plant head", "type": "New hire", "status": "pending", "wait": 10},
            {"approver": "Plant head", "type": "New hire", "status": "invalid", "wait": None},
        ]
        apprs, types = a.approver_stats(rows)
        self.assertEqual(apprs[0]["total"], 3)
        self.assertEqual(apprs[0]["approved"] + apprs[0]["pending"] + apprs[0]["invalid"], 3)
        self.assertEqual(types[0]["invalid"], 1)

    @unittest.skipUnless(REAL_DATA_DIR.is_dir(), "Raw dataset is kept outside the repo")
    def test_end_to_end_outputs_only_required_files(self) -> None:
        """Run main() on real data and check only issues.csv and chart.svg are written.

        Job:
            Confirm minimal output set and valid SVG XML.
        Args:
            None.
        Returns:
            None.
        Logic & assumptions:
            Writes to a temporary directory so tests leave zero side effects.
        """
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            a.main(["analyze.py", str(REAL_DATA_DIR), str(out_dir)])
            names = sorted(p.name for p in out_dir.iterdir())
            self.assertEqual(names, ["chart.svg", "issues.csv"])
            ET.fromstring((out_dir / "chart.svg").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
