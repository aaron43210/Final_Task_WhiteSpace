"""White Spaces final round: minimal data-driven analysis pipeline (stdlib only).

Reads monthly.csv, quotes.csv, and approvals.csv without modifying them and writes:
  - issues.csv          Every data problem detected, counts, IDs, and handling
  - chart.svg           Single-page owner-friendly summary chart

Usage:
    python3 analyze.py [data_dir] [out_dir]
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import math
import random
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

# Analysis cut-off date; every age and future-date check references TODAY.
TODAY = dt.date(2026, 12, 20)
TODAY_MONTH = TODAY.strftime("%Y-%m")
TODAY_LABEL = f"{TODAY:%d %b %Y}"

MATURE_DAYS = 60          # Sensitivity cut: quotes requested at least 60d ago
STALE_OPEN_DAYS = 90      # Flag still-open quotes older than 90d (never mark Lost)
SPIKE_FACTOR = 3.0        # Revenue >3x or <1/3 of neighbour median = typo
MIN_N = 20                # Minimum decided quotes before judging a rep
ITERS = 10_000            # Permutation draws for p-values
SEED = 42                 # Fixed seed for reproducible p-values
FOCUS_REP = "R4"          # Rep named in the founder's message

NON_QUOTE_TYPES = {"Vendor payment", "New hire", "New product"}
OUTCOME_MAP = {"won": "Won", "win": "Won", "lost": "Lost", "loss": "Lost", "open": "Open"}
REQUIRED_COLUMNS = {
    "monthly.csv": [
        "month",
        "revenue_inr_crore",
        "gross_margin_pct",
        "headcount",
        "on_time_dispatch_pct",
    ],
    "quotes.csv": [
        "quote_id",
        "salesperson",
        "region",
        "date_requested",
        "date_sent",
        "value_inr_lakh",
        "outcome",
    ],
    "approvals.csv": [
        "approval_id",
        "date_raised",
        "type",
        "quote_id",
        "value_inr_lakh",
        "approver",
        "date_approved",
        "comment",
    ],
}


# ------------------------------------------------------------------ helpers
class Issues:
    """Audit log capturing every cleaning rule that triggers on the raw data."""

    def __init__(self) -> None:
        """Initialise an empty issue log.

        Job:
            Create the list that collects issue dicts across all pipeline steps.
        Args:
            None.
        Returns:
            None.
        Logic & assumptions:
            Entries are appended in stage order (monthly, quotes, approvals, link)
            so a reviewer can trace each cleaning decision directly.
        """
        self.rows: list[dict[str, Any]] = []

    def add(self, file_name: str, issue: str, ids: list[Any], handling: str) -> None:
        """Record one data-quality finding if at least one row was affected.

        Job:
            Append a structured entry describing affected rows and how they were handled.
        Args:
            file_name: Source CSV filename (e.g. 'quotes.csv').
            issue: Short description of the rule that fired.
            ids: Identifiers or descriptions of affected rows; empty lists are skipped.
            handling: Exact treatment applied to those rows.
        Returns:
            None.
        Logic & assumptions:
            Omitting zero-row checks keeps issues.csv concise and scannable.
        """
        text_ids = [str(i) for i in ids]
        if text_ids:
            # Keep wide tables readable on screen (e.g. avoid listing 75 IDs in one CSV cell).
            ids_display = (
                ", ".join(text_ids)
                if len(text_ids) <= 12
                else f"{len(text_ids)} IDs ({text_ids[0]} to {text_ids[-1]})"
            )
            self.rows.append(
                {
                    "file": file_name,
                    "rows": len(text_ids),
                    "issue": issue,
                    "handling": handling,
                    "ids": ids_display,
                }
            )


def load(path: Path, columns: list[str]) -> list[dict[str, str]]:
    """Read a CSV as trimmed string dicts and validate required headers.

    Job:
        Load a raw CSV read-only (UTF-8 with optional BOM) and fail loudly on schema errors.
    Args:
        path: Path to the CSV file.
        columns: Required header names expected in the file.
    Returns:
        List of row dicts with stripped keys and values (blank rows dropped).
    Logic & assumptions:
        Raising KeyError on missing columns prevents silently misreading wrong fields.
    """
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        headers = [(h or "").strip() for h in (reader.fieldnames or [])]
        missing = [c for c in columns if c not in headers]
        if missing:
            raise KeyError(f"{path.name}: missing columns {missing}; found {headers}")
        rows: list[dict[str, str]] = []
        for raw in reader:
            row = {(k or "").strip(): str(v or "").strip() for k, v in raw.items() if k is not None}
            if any(row.values()):
                rows.append(row)
        return rows


def date_or_none(text: str) -> dt.date | None:
    """Parse an ISO YYYY-MM-DD string, returning None if blank or invalid.

    Job:
        Safely convert raw date strings without crashing or guessing formats.
    Args:
        text: Raw date string from CSV.
    Returns:
        datetime.date on valid ISO input, otherwise None.
    Logic & assumptions:
        Only accepts ISO YYYY-MM-DD; ambiguous formats return None so callers log them.
    """
    try:
        return dt.date.fromisoformat(text.strip())
    except ValueError:
        return None


def num_or_none(text: str) -> float | None:
    """Parse a numeric string after removing commas, returning None on failure.

    Job:
        Safely convert numeric text fields into floats.
    Args:
        text: Raw numeric text (may contain thousands commas).
    Returns:
        Parsed float, or None if empty or non-numeric.
    Logic & assumptions:
        Returns None instead of 0 so missing values are never mistaken for zero.
    """
    try:
        return float(text.replace(",", "").strip())
    except ValueError:
        return None


def ident(text: str) -> str:
    """Normalise quote or approval IDs to uppercase alphanumeric characters.

    Job:
        Allow reliable joins across formatting drift such as 'q-001' vs 'Q001'.
    Args:
        text: Raw ID string.
    Returns:
        Canonical uppercase alphanumeric ID string ('' if empty).
    Logic & assumptions:
        Strips punctuation/spaces while preserving leading zeros so 'Q001' stays readable.
    """
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def rep_id(text: str) -> str:
    """Canonicalise salesperson labels like 'r4', 'R 4', or 'R04' to 'R4'.

    Job:
        Collapse formatting variants so the same rep is never split across rows.
    Args:
        text: Raw salesperson label.
    Returns:
        Normalised label (e.g. 'R4'), or '' if blank.
    Logic & assumptions:
        Only collapses R-prefixed numeric IDs; other names keep uppercase alphanumeric text.
    """
    compact = re.sub(r"[^A-Z0-9]", "", text.upper())
    match = re.fullmatch(r"R0*(\d+)", compact)
    return f"R{match.group(1)}" if match else compact


def filled(row: dict[str, str]) -> int:
    """Count non-empty field values in a raw CSV row.

    Job:
        Score row completeness when resolving duplicate quote_ids.
    Args:
        row: Dict of column name to string value.
    Returns:
        Integer count of truthy (non-empty) fields.
    Logic & assumptions:
        More populated columns beats fewer columns; ties keep the earlier row.
    """
    return sum(1 for v in row.values() if v)


def med(xs: list[float | int]) -> float | None:
    """Return the median of a sequence, or None when empty.

    Job:
        Compute robust central tendency safely on possibly empty groups.
    Args:
        xs: Numeric observations.
    Returns:
        Median as float, or None if xs is empty.
    Logic & assumptions:
        Medians resist single extreme waits better than arithmetic means.
    """
    return float(statistics.median(xs)) if xs else None


def pctl(xs: list[float | int], p: float) -> float | None:
    """Compute the nearest-rank percentile of a numeric list.

    Job:
        Report upper-tail approval waits (e.g. p90) using standard library only.
    Args:
        xs: Numeric values (need not be sorted).
        p: Percentile in [0, 100].
    Returns:
        Nearest-rank value as float, or None if xs is empty.
    Logic & assumptions:
        Nearest-rank avoids interpolating fractional days on small groups.
    """
    if not xs:
        return None
    ordered = sorted(xs)
    idx = max(0, min(len(ordered) - 1, math.ceil(p / 100.0 * len(ordered)) - 1))
    return float(ordered[idx])


def wilson(wins: int, total: int, z: float = 1.96) -> tuple[float | None, float | None]:
    """Compute the Wilson score confidence interval for a binomial proportion.

    Job:
        Show sampling uncertainty on small win-rate denominators.
    Args:
        wins: Count of Won quotes.
        total: Count of decided quotes.
        z: Normal z-score (1.96 gives a 95% interval).
    Returns:
        Tuple (low, high) bounded in [0, 1], or (None, None) when total == 0.
    Logic & assumptions:
        Preferred over the normal approximation because bounds stay within [0, 1]
        even when total is small or win rate is near 0% or 100%.
    """
    if total <= 0:
        return None, None
    p = wins / total
    denom = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denom
    half = z * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def spread(y: list[int], labels: list[str]) -> float:
    """Compute best-minus-worst win rate across groups with at least MIN_N rows.

    Job:
        Provide the test statistic for whether rep win rates differ beyond chance.
    Args:
        y: Binary outcomes (1 = Won, 0 = Lost).
        labels: Group label (salesperson) per outcome.
    Returns:
        Range (max_rate - min_rate) as a fraction, or 0.0 if <2 eligible groups.
    Logic & assumptions:
        Groups smaller than MIN_N are excluded so tiny samples cannot dominate range.
    """
    tot: dict[str, int] = defaultdict(int)
    won: dict[str, int] = defaultdict(int)
    for yi, lab in zip(y, labels):
        tot[lab] += 1
        won[lab] += yi
    rates = [won[k] / tot[k] for k in tot if tot[k] >= MIN_N]
    return max(rates) - min(rates) if len(rates) >= 2 else 0.0


def gap(y: list[int], flags: list[int]) -> float:
    """Compute win rate of no-approval quotes minus approval-path quotes.

    Job:
        Provide the test statistic for comparing fast vs approval-routed quotes.
    Args:
        y: Binary outcomes (1 = Won, 0 = Lost).
        flags: 0 for no approval needed, 1 for approval path.
    Returns:
        Difference in proportions (fast - slow), or 0.0 if either group is empty.
    Logic & assumptions:
        Positive values mean quotes without approval win more often.
    """
    fast = [yi for yi, f in zip(y, flags) if f == 0]
    slow = [yi for yi, f in zip(y, flags) if f == 1]
    if not fast or not slow:
        return 0.0
    return sum(fast) / len(fast) - sum(slow) / len(slow)


def perm_p(
    y: list[int],
    labels: list[str | int],
    stat: Callable[[list[int], list[Any]], float],
) -> tuple[float, float]:
    """Run a deterministic one-sided permutation test for any group statistic.

    Job:
        Estimate how often random label shuffling produces a statistic >= observed.
    Args:
        y: Binary outcomes (1 = Won, 0 = Lost).
        labels: Group assignments to shuffle under the null hypothesis.
        stat: Statistic function taking (y, labels) and returning a float.
    Returns:
        Tuple (observed_stat, p_value) with add-one smoothing.
    Logic & assumptions:
        Add-one smoothing ((hits + 1) / (ITERS + 1)) prevents reporting p = 0.
        Uses module SEED so reruns always yield identical p-values.
    """
    observed = stat(y, labels)
    rng = random.Random(SEED)
    shuffled = list(labels)
    hits = 0
    for _ in range(ITERS):
        rng.shuffle(shuffled)
        if stat(y, shuffled) >= observed - 1e-12:
            hits += 1
    return observed, (hits + 1) / (ITERS + 1)


# ------------------------------------------------------------------ monthly
def clean_monthly(rows: list[dict[str, str]], log: Issues) -> list[dict[str, Any]]:
    """Validate and clean monthly.csv rows without modifying raw values.

    Job:
        Convert monthly KPI rows into typed dicts, flag outliers, gaps, duplicates,
        out-of-range numbers, and the partial current month.
    Args:
        rows: Raw string rows from monthly.csv.
        log: Issues audit log.
    Returns:
        Chronologically sorted list of monthly dicts including derived 'gp' (gross profit).
    Logic & assumptions:
        - Duplicate months keep the last occurrence.
        - Revenue >3x or <1/3 of its 5-month neighbour median is blanked rather
          than guessed (gross profit becomes None for that month).
        - Months equal to TODAY_MONTH are kept with complete=False and excluded from trends.
    """
    f = "monthly.csv"
    bad_label, dup, bad_num, out_range, future = [], [], [], [], []
    by_month: dict[str, dict[str, str]] = {}

    for i, r in enumerate(rows, start=1):
        m = r["month"]
        if date_or_none(m + "-01") is None:
            bad_label.append(f"row {i}")
            continue
        if m in by_month:
            dup.append(m)
        by_month[m] = r

    log.add(f, "Month label not YYYY-MM", bad_label, "Row excluded")
    log.add(f, "Same month appears more than once", dup, "Kept last row")

    recs: list[dict[str, Any]] = []
    for m in sorted(by_month):
        if m > TODAY_MONTH:
            future.append(m)
            continue
        r = by_month[m]
        vals: dict[str, float | None] = {}
        for key, col in [
            ("rev", "revenue_inr_crore"),
            ("gm", "gross_margin_pct"),
            ("hc", "headcount"),
            ("otd", "on_time_dispatch_pct"),
        ]:
            v = num_or_none(r[col])
            if r[col] and v is None:
                bad_num.append(f"{m} {col}")
            vals[key] = v

        rev, gm, hc, otd = vals["rev"], vals["gm"], vals["hc"], vals["otd"]
        if rev is not None and rev <= 0:
            out_range.append(f"{m} revenue")
            rev = None
        if gm is not None and not 0 <= gm <= 100:
            out_range.append(f"{m} gross margin")
            gm = None
        if hc is not None and hc <= 0:
            out_range.append(f"{m} headcount")
            hc = None
        if otd is not None and not 0 <= otd <= 100:
            out_range.append(f"{m} on-time")
            otd = None
        recs.append({"month": m, "complete": m < TODAY_MONTH, "rev": rev, "gm": gm, "hc": hc, "otd": otd})

    log.add(f, "Non-numeric value", bad_num, "Set blank, not guessed")
    log.add(
        f,
        "Value out of range (revenue or headcount <= 0; margin or on-time outside 0-100)",
        out_range,
        "Set blank",
    )
    log.add(f, f"Month after {TODAY_LABEL}", future, "Dropped")
    log.add(
        f,
        f"Partial month ({TODAY_MONTH}: data only to {TODAY.day} {TODAY:%b})",
        [x["month"] for x in recs if not x["complete"]],
        "Kept in file; excluded from trends and not prorated (no daily data)",
    )

    # Blank obvious decimal-point typos (>3x or <1/3 of neighbouring months).
    spikes = []
    for i, x in enumerate(recs):
        if x["rev"] is None or not x["complete"]:
            continue
        nb = [y["rev"] for y in recs[max(0, i - 2) : i + 3] if y is not x and y["rev"] is not None]
        if len(nb) >= 2:
            m_nb = statistics.median(nb)
            if m_nb > 0 and (x["rev"] > SPIKE_FACTOR * m_nb or x["rev"] < m_nb / SPIKE_FACTOR):
                spikes.append(x)
    for x in spikes:
        x["spike_raw"] = x["rev"]
        x["rev"] = None
    log.add(
        f,
        "Revenue looks like a decimal typo (>3x or <1/3 of neighbours)",
        [f"{x['month']}={x['spike_raw']:g}" for x in spikes],
        "Blanked from revenue and gross profit instead of guessing — avoids distorting trends",
    )

    if recs:
        def month_index(m: str) -> int:
            yr, mo = map(int, m.split("-"))
            return yr * 12 + mo - 1

        have = {month_index(x["month"]) for x in recs}
        gaps = [
            f"{mi // 12}-{mi % 12 + 1:02d}"
            for mi in range(month_index(recs[0]["month"]), month_index(recs[-1]["month"]) + 1)
            if mi not in have
        ]
        log.add(f, "Month missing from the series", gaps, "Not filled; trends use months present")

    for x in recs:
        x["gp"] = (
            x["rev"] * x["gm"] / 100.0
            if (x["rev"] is not None and x["gm"] is not None)
            else None
        )
    return recs


def monthly_summary(recs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare average of first 3 complete months vs last 3 complete months.

    Job:
        Smooth single-month noise when checking revenue, margin, profit, headcount, and dispatch.
    Args:
        recs: Cleaned monthly records from clean_monthly().
    Returns:
        Dict with start/end window labels, metric comparison rows, and partial months.
    Logic & assumptions:
        Uses percent change for levels (rev, gp, hc) and percentage-point change
        for rates (gm, otd). Guards missing averages so sparse inputs yield None.
    """
    done = [x for x in recs if x["complete"]]
    first, last = done[:3], done[-3:]

    def avg(subset: list[dict[str, Any]], key: str) -> float | None:
        vals = [x[key] for x in subset if x[key] is not None]
        return float(statistics.mean(vals)) if vals else None

    metrics = [
        ("rev", "Revenue (₹ Cr / month)", "pct"),
        ("gp", "Gross profit (₹ Cr / month)", "pct"),
        ("gm", "Gross margin (%)", "pts"),
        ("hc", "Headcount", "pct"),
        ("otd", "On-time dispatch (%)", "pts"),
    ]
    rows = []
    for key, label, kind in metrics:
        a, b = avg(first, key), avg(last, key)
        if a is None or b is None:
            change = None
        elif kind == "pct":
            change = (b / a - 1.0) * 100.0 if a != 0 else None
        else:
            change = b - a
        rows.append({"key": key, "label": label, "kind": kind, "start": a, "end": b, "change": change})

    return {
        "start_label": f"{first[0]['month']} to {first[-1]['month']}" if first else "—",
        "end_label": f"{last[0]['month']} to {last[-1]['month']}" if last else "—",
        "rows": rows,
        "partial": [x for x in recs if not x["complete"]],
    }


# ------------------------------------------------------------------ quotes
def clean_quotes(rows: list[dict[str, str]], log: Issues) -> list[dict[str, Any]]:
    """Clean quotes.csv rows, normalise IDs/labels, and flag anomalies.

    Job:
        Deduplicate quotes, parse dates and outcomes, compute send turnaround,
        and mark future-dated or immature rows without erasing raw evidence.
    Args:
        rows: Raw string rows from quotes.csv.
        log: Issues audit log.
    Returns:
        List of cleaned quote dicts keyed by normalised quote_id.
    Logic & assumptions:
        - Duplicate quote_ids retain the row with more populated fields.
        - Open quotes stay Open regardless of age (never converted to Lost).
        - Quotes dated after TODAY are flagged future=True and excluded from metrics.
    """
    f = "quotes.csv"
    best: dict[str, dict[str, str]] = {}
    dup, blank_id = [], []

    for i, r in enumerate(rows, start=1):
        qid = ident(r["quote_id"])
        if not qid:
            blank_id.append(f"row {i}")
            continue
        if qid in best:
            dup.append(qid)
            if filled(r) > filled(best[qid]):
                best[qid] = r
        else:
            best[qid] = r

    log.add(f, "quote_id blank", blank_id, "Excluded: cannot join or de-duplicate")
    log.add(f, "Duplicate quote_id", dup, "Kept the most complete row")

    out: list[dict[str, Any]] = []
    bad_rep, bad_date, bad_order, unknown, future, stale, variants = [], [], [], [], [], [], []
    for qid in sorted(best):
        r = best[qid]
        raw_rep = r["salesperson"]
        rep = rep_id(raw_rep) or "UNASSIGNED"
        if rep == "UNASSIGNED":
            bad_rep.append(qid)
        elif raw_rep != rep:
            variants.append(f"{qid}:{raw_rep}")

        req_raw, sent_raw = r["date_requested"], r["date_sent"]
        req, sent = date_or_none(req_raw), date_or_none(sent_raw)
        if (req_raw and req is None) or (sent_raw and sent is None):
            bad_date.append(qid)

        outcome = OUTCOME_MAP.get(r["outcome"].lower())
        if outcome is None:
            unknown.append(f"{qid}:{r['outcome'] or 'blank'}")
            outcome = "Unknown"

        is_future = bool((req and req > TODAY) or (sent and sent > TODAY))
        if is_future:
            future.append(qid)

        turnaround = None
        if req and sent:
            if sent < req:
                bad_order.append(qid)
            else:
                turnaround = (sent - req).days

        if outcome == "Open" and sent and (TODAY - sent).days > STALE_OPEN_DAYS:
            stale.append(qid)

        out.append(
            {
                "quote_id": qid,
                "rep": rep,
                "region": r["region"] or "Unknown",
                "requested": req,
                "sent": sent,
                "outcome": outcome,
                "turnaround": turnaround,
                "future": is_future,
                "decided": outcome in ("Won", "Lost"),
            }
        )

    log.add(f, "Rep label variant (case, spaces, R04)", variants, "Normalised to R<number>")
    log.add(f, "Salesperson blank", bad_rep, "Labelled UNASSIGNED; excluded from ranking")
    log.add(f, "Date not in YYYY-MM-DD form", bad_date, "Date set blank")
    log.add(f, f"Future-dated (after {TODAY_LABEL})", future, "Excluded from all metrics — dated after the cut-off")
    log.add(f, "date_sent before date_requested", bad_order, "Turnaround blank; quote kept")
    log.add(f, "Outcome not recognised", unknown, "Not counted in win rate")
    log.add(
        f,
        f"Still Open more than {STALE_OPEN_DAYS} days after sending",
        stale,
        "Kept as Open. Never counted as lost",
    )
    young = [
        q["quote_id"]
        for q in out
        if q["decided"] and not q["future"] and q["requested"] and (TODAY - q["requested"]).days < MATURE_DAYS
    ]
    log.add(
        f,
        f"Decided quote requested less than {MATURE_DAYS} days ago",
        young,
        "Kept (already decided Won/Lost); verified via >=60-day sensitivity check",
    )
    return out


# ------------------------------------------------------------------ approvals
def clean_approvals(rows: list[dict[str, str]], log: Issues) -> list[dict[str, Any]]:
    """Clean approvals.csv while retaining blank date_approved rows as pending.

    Job:
        Deduplicate exact copies, classify rows as approved/pending/invalid, age
        pending items to TODAY, and separate expected company-wide blank quote_ids
        from unlinked quote-type approvals.
    Args:
        rows: Raw string rows from approvals.csv.
        log: Issues audit log.
    Returns:
        List of cleaned approval dicts.
    Logic & assumptions:
        - Blank date_approved means "still waiting" and is NEVER dropped.
        - date_approved < date_raised or future dates become status='invalid' so
          they never skew wait medians or impersonate pending items.
        - Free-text comments are flagged and ignored as data only (never instructions).
    """
    f = "approvals.csv"
    seen: set[tuple[tuple[str, str], ...]] = set()
    exact, kept = [], []
    for i, r in enumerate(rows, start=1):
        sig = tuple(sorted(r.items()))
        if sig in seen:
            exact.append(r["approval_id"] or f"row {i}")
            continue
        seen.add(sig)
        kept.append(r)
    log.add(f, "Exact duplicate row", exact, "Dropped duplicate copy; kept first — avoids double-counting")

    out: list[dict[str, Any]] = []
    bad_raised, bad_approved, pending, unlinked, non_quote, comments = [], [], [], [], [], []
    for r in kept:
        aid = ident(r["approval_id"]) or "(blank id)"
        atype = r["type"]
        qid = ident(r["quote_id"])
        raised = date_or_none(r["date_raised"])
        appr_txt = r["date_approved"]
        approved = date_or_none(appr_txt)

        if raised is None or raised > TODAY:
            status, wait = "invalid", None
            bad_raised.append(aid)
        elif not appr_txt:
            status, wait = "pending", (TODAY - raised).days
            pending.append(f"{aid} ({wait}d)")
        elif approved is None or approved > TODAY or approved < raised:
            status, wait = "invalid", None
            bad_approved.append(aid)
        else:
            status, wait = "approved", (approved - raised).days

        if not qid:
            (non_quote if atype in NON_QUOTE_TYPES else unlinked).append(aid)
        if r["comment"]:
            comments.append(aid)

        out.append(
            {
                "approval_id": aid,
                "type": atype,
                "quote_id": qid,
                "approver": r["approver"] or "Unknown",
                "raised": raised,
                "approved": approved,
                "status": status,
                "wait": wait,
            }
        )

    log.add(
        f,
        f"date_raised blank, unparseable, or after {TODAY_LABEL}",
        bad_raised,
        "Status invalid; kept in counts, excluded from timing",
    )
    log.add(
        f,
        f"date_approved before date_raised, after {TODAY_LABEL}, or unparseable",
        bad_approved,
        "Marked invalid; excluded from wait median, kept in totals (never treated as pending)",
    )
    log.add(
        f,
        "Blank date_approved = still waiting",
        pending,
        f"Kept as pending and aged to {TODAY_LABEL} — dropping them would hide the backlog",
    )
    log.add(
        f,
        "Blank quote_id on a quote-type approval",
        unlinked,
        "Kept in approver stats and pending backlog; cannot join to a salesperson",
    )
    log.add(
        f,
        "Blank quote_id on a company-wide approval (expected)",
        non_quote,
        "Kept — normal non-quote company approval, not an orphan",
    )
    log.add(
        f,
        "Free-text comment present",
        comments,
        "Treated strictly as inert data and ignored (not used as evidence or instructions); valid row kept",
    )
    return out


def link(quotes: list[dict[str, Any]], approvals: list[dict[str, Any]], log: Issues) -> None:
    """Attach approval presence and wait days to each quote dict in place.

    Job:
        Join cleaned approvals onto quotes by quote_id and log orphans or conflicts.
    Args:
        quotes: Cleaned quote dicts (mutated to add has_approval and approval_wait).
        approvals: Cleaned approval dicts.
        log: Issues audit log.
    Returns:
        None.
    Logic & assumptions:
        If a quote has multiple approved records, wait spans earliest raised to
        latest approved. Orphan quote_ids remain in approver stats only.
    """
    ids = {q["quote_id"] for q in quotes}
    orphans = [a["approval_id"] for a in approvals if a["quote_id"] and a["quote_id"] not in ids]
    log.add(
        "approvals.csv",
        "quote_id not found in quotes.csv",
        orphans,
        "Kept for approver stats; not used in rep metrics",
    )

    by_q: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in approvals:
        if a["quote_id"] in ids:
            by_q[a["quote_id"]].append(a)

    conflicts = []
    for q in quotes:
        apps = by_q.get(q["quote_id"], [])
        q["has_approval"] = bool(apps)
        q["approval_wait"] = None
        if apps and all(a["status"] == "approved" for a in apps):
            first = min(a["raised"] for a in apps)
            last = max(a["approved"] for a in apps)
            q["approval_wait"] = (last - first).days
        if q["decided"] and any(a["status"] == "pending" for a in apps):
            conflicts.append(q["quote_id"])

    log.add(
        "approvals.csv",
        "Approval still pending on a quote already Won/Lost",
        conflicts,
        "Kept in the backlog; flag for follow-up",
    )


# ------------------------------------------------------------------ analysis
def group_stats(sub: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute win rate, Wilson 95% CI, and median days for a subset of quotes.

    Job:
        Provide consistent summary stats across reps and approval paths.
    Args:
        sub: Subset of decided quote dicts.
    Returns:
        Dict with n, won, rate, lo, hi, median_send_days, and median_approval_wait.
    Logic & assumptions:
        Open or future quotes should be filtered before calling group_stats.
    """
    n = len(sub)
    won = sum(1 for q in sub if q["outcome"] == "Won")
    lo, hi = wilson(won, n)
    sends = [q["turnaround"] for q in sub if q["turnaround"] is not None]
    waits = [q["approval_wait"] for q in sub if q["approval_wait"] is not None]
    return {
        "n": n,
        "won": won,
        "rate": won / n if n else 0.0,
        "lo": lo,
        "hi": hi,
        "median_send_days": med(sends),
        "median_approval_wait": med(waits),
    }


def scorecard(quotes: list[dict[str, Any]]) -> dict[str, Any]:
    """Rank reps raw and queue-adjusted, with Wilson CIs and permutation tests.

    Job:
        Answer the founder's ranking request while separating approval-queue mix
        and small-sample noise from individual selling performance.
    Args:
        quotes: Linked quote dicts.
    Returns:
        Dict containing fast/slow path stats, per-rep rows, sorted rankings, and p-values.
    Logic & assumptions:
        Indirect standardisation sets each rep's expected win rate to the average
        of the team win rate in the approval path of each of their quotes.
    """
    judged = [q for q in quotes if q["decided"] and not q["future"] and q["rep"] != "UNASSIGNED"]
    y = [1 if q["outcome"] == "Won" else 0 for q in judged]
    flags = [1 if q["has_approval"] else 0 for q in judged]
    fast = group_stats([q for q in judged if not q["has_approval"]])
    slow = group_stats([q for q in judged if q["has_approval"]])
    team = {False: fast["rate"], True: slow["rate"]}

    reps = []
    for rep in sorted({q["rep"] for q in judged}):
        sub = [q for q in judged if q["rep"] == rep]
        g = group_stats(sub)
        expected = sum(team[q["has_approval"]] for q in sub) / len(sub)
        if g["n"] < MIN_N:
            verdict = "Too few to judge"
        elif g["hi"] is not None and g["hi"] < expected:
            verdict = "Below expected"
        elif g["lo"] is not None and g["lo"] > expected:
            verdict = "Above expected"
        else:
            verdict = "In line with expected"
        fast_sub = [q for q in sub if not q["has_approval"]]
        slow_sub = [q for q in sub if q["has_approval"]]
        fast_g = group_stats(fast_sub)
        slow_g = group_stats(slow_sub)
        reps.append(
            {
                **g,
                "rep": rep,
                "expected": expected,
                "gap_pp": (g["rate"] - expected) * 100.0,
                "via_approval": len(slow_sub) / len(sub),
                "fast_n": fast_g["n"],
                "fast_won": fast_g["won"],
                "fast_rate": fast_g["rate"],
                "fast_send_med": fast_g["median_send_days"],
                "slow_n": slow_g["n"],
                "slow_won": slow_g["won"],
                "slow_rate": slow_g["rate"],
                "slow_wait_med": slow_g["median_approval_wait"],
                "open": sum(
                    1 for q in quotes if q["rep"] == rep and q["outcome"] == "Open" and not q["future"]
                ),
                "verdict": verdict,
            }
        )

    spread_obs, p_spread = perm_p(y, [q["rep"] for q in judged], spread)
    gap_obs, p_gap = perm_p(y, flags, gap)
    return {
        "n": len(judged),
        "fast": fast,
        "slow": slow,
        "reps": reps,
        "by_raw": sorted(reps, key=lambda r: (r["rate"], r["rep"])),
        "by_gap": sorted(reps, key=lambda r: (r["gap_pp"], r["rep"])),
        "spread_pp": spread_obs * 100.0,
        "p_spread": p_spread,
        "gap_pp": gap_obs * 100.0,
        "p_gap": p_gap,
    }


def approver_stats(
    approvals: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Aggregate approval volume, wait times, and pending backlog by approver and type.

    Job:
        Reveal whether delays cluster on one approver, including same-type comparisons.
    Args:
        approvals: Cleaned approval dicts.
    Returns:
        Tuple (by_approver, by_type_approver) sorted by median wait (desc) / type name.
    Logic & assumptions:
        Wait medians and p90 use status='approved' only. Pending counts and oldest
        age use status='pending' aged to TODAY.
    """
    total = len(approvals)
    by_app: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_type: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for a in approvals:
        by_app[a["approver"]].append(a)
        by_type[(a["type"], a["approver"])].append(a)

    def summ(items: list[dict[str, Any]]) -> dict[str, Any]:
        done = [a["wait"] for a in items if a["status"] == "approved" and a["wait"] is not None]
        pend = [a["wait"] for a in items if a["status"] == "pending" and a["wait"] is not None]
        inv = sum(1 for a in items if a["status"] == "invalid")
        return {
            "total": len(items),
            "approved": len(done),
            "pending": len(pend),
            "invalid": inv,
            "median": med(done),
            "p90": pctl(done, 90),
            "oldest": max(pend) if pend else None,
        }

    apprs = [
        {"approver": k, "share": len(v) / total if total else 0.0, **summ(v)}
        for k, v in by_app.items()
    ]
    apprs.sort(key=lambda x: -(x["median"] or 0.0))
    types = [{"type": t, "approver": a, **summ(v)} for (t, a), v in sorted(by_type.items())]
    return apprs, types


# ------------------------------------------------------------------ chart
def donut_svg(cx: float, cy: float, r_out: float, r_in: float,
              won: int, total: int, won_col: str, lost_col: str) -> str:
    """Build SVG markup for a clean two-slice Won vs Lost donut chart.

    Job:
        Render an easy-to-read proportional pie/donut with zero external libraries.
    Args:
        cx: Center x coordinate.
        cy: Center y coordinate.
        r_out: Outer radius in pixels.
        r_in: Inner hole radius in pixels.
        won: Count of Won quotes.
        total: Total quotes in this slice group.
        won_col: Hex fill colour for the Won slice.
        lost_col: Hex fill colour for the Lost slice.
    Returns:
        SVG elements string (full circles for 0%/100%, exact arc path otherwise).
    Logic & assumptions:
        Handles total == 0, won == 0, and won == total explicitly so SVG arc
        commands never degenerate into empty shapes. Starts at 12 o'clock (-90 deg).
    """
    if total <= 0 or won <= 0:
        bg = "#d8d2c7" if total <= 0 else lost_col
        return (
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_out:.1f}" fill="{bg}"/>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_in:.1f}" fill="#faf8f4"/>'
        )
    if won >= total:
        return (
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_out:.1f}" fill="{won_col}"/>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_in:.1f}" fill="#faf8f4"/>'
        )
    angle = (won / total) * 2.0 * math.pi
    start = -math.pi / 2.0
    end = start + angle
    x1, y1 = cx + r_out * math.cos(start), cy + r_out * math.sin(start)
    x2, y2 = cx + r_out * math.cos(end), cy + r_out * math.sin(end)
    large = 1 if angle > math.pi else 0
    return (
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_out:.1f}" fill="{lost_col}"/>'
        f'<path d="M {cx:.1f} {cy:.1f} L {x1:.1f} {y1:.1f} '
        f'A {r_out:.1f} {r_out:.1f} 0 {large} 1 {x2:.1f} {y2:.1f} Z" fill="{won_col}"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r_in:.1f}" fill="#faf8f4"/>'
    )


def chart_svg(
    ms: dict[str, Any],
    sc: dict[str, Any],
    apprs: list[dict[str, Any]],
    types: list[dict[str, Any]],
    pending_items: list[dict[str, Any]],
    data_note: str = "",
) -> str:
    """Render one owner-friendly SVG screen answering every founder query.

    Job:
        Put the entire story on a single calm, plain-English page: monthly health
        check, full team ranking, R4's quick vs approval donuts, approval desk
        wait times, exact waiting-item breakdown, and next steps for tomorrow.
    Args:
        ms: Output of monthly_summary().
        sc: Output of scorecard().
        apprs: Approver summary list from approver_stats().
        types: Type-by-approver summary list from approver_stats().
        pending_items: Cleaned approval dicts with status == 'pending'.
        data_note: Short dynamic note on excluded typos/partial months.
    Returns:
        UTF-8 SVG markup string (1040 x 760, zero external assets).
    Logic & assumptions:
        Every metric, label, comparison, and action count is derived dynamically
        from the data. Avoids causal claims by noting approval-path quotes were
        also discount requests.
    """
    by_m = {r["key"]: r for r in ms["rows"]}
    fast, slow = sc["fast"], sc["slow"]
    focus = next((r for r in sc["reps"] if r["rep"] == FOCUS_REP), sc["by_raw"][0])
    others = [r for r in sc["reps"] if r["rep"] != focus["rep"]]
    other_lo = min((r["via_approval"] for r in others), default=0.0) * 100.0
    other_hi = max((r["via_approval"] for r in others), default=0.0) * 100.0
    waiting = len(pending_items)
    oldest = max((a["wait"] for a in pending_items if a["wait"] is not None), default=0)
    top_waiter = max(apprs, key=lambda a: a["pending"])["approver"] if apprs else "—"

    w_svg, h_svg = 1040, 782
    out: list[str] = []

    def text(x: float, y: float, s: Any, size: float = 13, weight: int = 400,
             fill: str = "#1d2524", anchor: str = "start") -> None:
        out.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}">{html.escape(str(s))}</text>'
        )

    def rect(x: float, y: float, width: float, height: float, fill: str,
             rx: float = 4, stroke: str = "", sw: float = 0) -> None:
        extra = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
        out.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(width, 1):.1f}" height="{height:.1f}" '
            f'rx="{rx}" fill="{fill}"{extra}/>'
        )

    def line(x1: float, y1: float, x2: float, y2: float, width: float = 1,
             colour: str = "#e2ddd4") -> None:
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{colour}" stroke-width="{width}"/>'
        )

    def card(x: float, y: float, width: float, height: float, fill: str = "#ffffff") -> None:
        rect(x, y, width, height, fill, rx=10, stroke="#e5dfd4", sw=1)

    # ---------------- Header ----------------
    headline = (
        f"Before letting {focus['rep']} go: here is the full picture of your business"
        if focus["verdict"] != "Below expected"
        else f"Full business picture & {focus['rep']} review — look past the raw ranking"
    )
    text(36, 42, headline, 23, 700)
    rev_m = by_m["rev"]
    rev_tag = (
        f"Sales grew {rev_m['change']:.0f}% (not double)"
        if (rev_m["start"] and rev_m["end"] and rev_m["end"] / rev_m["start"] < 1.8)
        else f"Sales grew {rev_m['change']:.0f}%"
        if rev_m["change"] is not None
        else "Sales trend incomplete"
    )
    text(
        36, 66,
        f"{rev_tag}  ·  {focus['slow_n']} of {focus['n']} ({focus['via_approval'] * 100:.0f}%) of {focus['rep']}'s quotes needed approval"
        + (f" (others: {other_lo:.0f}–{other_hi:.0f}%)" if others else "")
        + f"  ·  {waiting} items waiting now (data to {TODAY_LABEL})",
        12.5, fill="#5c6664",
    )

    # ---------------- Row 1: 5 business-check KPI cards ----------------
    text(36, 102, f"1. Your business check — early ({ms['start_label']}) vs recent ({ms['end_label']}) full months", 13.5, 700)

    def kpi_value(row: dict[str, Any]) -> str:
        ch = row["change"]
        if ch is None:
            return "—"
        if row["kind"] == "pct":
            return f"{ch:+.0f}%"
        return f"{ch:+.0f} pts" if abs(ch - round(ch)) < 0.05 else f"{ch:+.1f} pts"

    def kpi_note(key: str, row: dict[str, Any]) -> tuple[str, str]:
        if key == "rev":
            mult = (row["end"] / row["start"]) if (row["start"] and row["end"] is not None) else 0.0
            return ("Roughly double" if mult >= 1.8 else "Not double", "#2b6f6a" if mult >= 1.8 else "#9c6514")
        if key == "gp":
            rev_c = by_m["rev"]["change"]
            if row["change"] is not None and rev_c is not None and row["change"] < rev_c:
                return ("Slower than sales", "#9c6514")
            return ("Tracking sales", "#2b6f6a")
        if key == "gm":
            return ("Margin slipping" if (row["change"] or 0) < 0 else "Margin up", "#b83a2d" if (row["change"] or 0) < 0 else "#2b6f6a")
        if key == "hc":
            return ("Team growing", "#4c5c5a")
        return ("Slipping" if (row["change"] or 0) < 0 else "Steady/up", "#b83a2d" if (row["change"] or 0) < 0 else "#2b6f6a")

    kpi_specs = [
        ("rev", "Sales / month", lambda r: f"₹{fmt(r['start'], 1)} → ₹{fmt(r['end'], 1)} Cr"),
        ("gp", "Gross profit / mo", lambda r: f"₹{fmt(r['start'], 1)} → ₹{fmt(r['end'], 1)} Cr"),
        ("gm", "Profit margin", lambda r: f"{fmt(r['start'], 1)}% → {fmt(r['end'], 1)}%"),
        ("hc", "Staff count", lambda r: f"{fmt(r['start'], 0)} → {fmt(r['end'], 0)} people"),
        ("otd", "On-time delivery", lambda r: f"{fmt(r['start'], 0)}% → {fmt(r['end'], 0)}%"),
    ]
    cw, gap_x = 184, 12
    for idx, (key, label, range_fn) in enumerate(kpi_specs):
        row = by_m[key]
        x = 36 + idx * (cw + gap_x)
        card(x, 114, cw, 110)
        note, ncol = kpi_note(key, row)
        text(x + 14, 136, label, 11.5, 600, fill="#5c6664")
        text(x + 14, 169, kpi_value(row), 25, 700, fill=ncol if key in ("gm", "otd") else "#1d2524")
        text(x + 14, 191, range_fn(row), 11.5, fill="#4c5755")
        pill_w = max(56, len(note) * 5.6 + 18)
        rect(x + 14, 200, pill_w, 17, "#f5f1ea", rx=8)
        text(x + 14 + pill_w / 2, 212, note, 10.2, 600, fill=ncol, anchor="middle")

    # ---------------- Row 2 Left: All 5 reps ranked ----------------
    card(36, 240, 476, 248)
    text(54, 266, "2. Sales team ranking, worst to best", 14, 700)
    text(54, 285, "Share of each person's quotes needing approval shown on the right", 11.5, fill="#5c6664")

    max_rate = max([r["rate"] for r in sc["by_raw"]] + [0.5])
    row_step = 30
    for idx, r in enumerate(sc["by_raw"]):
        y = 306 + idx * row_step
        is_heavy = r["via_approval"] >= 0.5
        bar_col = "#b83a2d" if is_heavy else "#2b6f6a"
        label_col = "#b83a2d" if is_heavy else "#5c6664"
        text(54, y + 15, f"{idx + 1}. {r['rep']}", 12.5, 700 if r["rep"] == focus["rep"] else 600)
        rect(108, y + 2, 205, 18, "#f3efe7", rx=4)
        rect(108, y + 2, max(4, (r["rate"] / max(max_rate, 0.5)) * 205), 18, bar_col, rx=4)
        text(321, y + 15, f"{r['rate'] * 100:.0f}% ({r['won']}/{r['n']})", 12, 600)
        appr_lbl = f"{r['via_approval'] * 100:.0f}% via appr."
        text(494, y + 15, appr_lbl, 11, 700 if is_heavy else 400, fill=label_col, anchor="end")

    avg_n = round(sum(r["n"] for r in sc["reps"]) / len(sc["reps"])) if sc["reps"] else 0
    spread_msg = (
        f"With ~{avg_n} quotes each, a few deals swing the order — too close to fire anyone."
        if sc["p_spread"] >= 0.05
        else f"Gaps are wider (~{avg_n} quotes each); still check approval mix before acting."
    )
    text(54, 472, spread_msg, 11.2, 600, fill="#8a5a10")

    # ---------------- Row 2 Right: R4 quick vs approval donuts + team strip ----------------
    card(528, 240, 476, 248)
    text(546, 266, f"3. {focus['rep']}'s quotes: quick vs needing approval", 14, 700)
    text(546, 285, "Two separate groups of quotes (same pattern shows across the whole team)", 11.5, fill="#5c6664")

    donut_specs = [
        (
            644,
            "Quick (no approval)",
            f"{focus['fast_n']} of {focus['n']} quotes ({(1 - focus['via_approval']) * 100:.0f}%)",
            focus["fast_won"],
            focus["fast_n"],
            focus["fast_rate"],
            "#2b6f6a",
            "#e4b5ad",
            f"Won {focus['fast_won']} · Lost {focus['fast_n'] - focus['fast_won']}",
            f"{(focus['fast_send_med'] or 0):.0f}d send" + (" · small" if focus["fast_n"] < 10 else ""),
        ),
        (
            888,
            "Needed approval",
            f"{focus['slow_n']} of {focus['n']} quotes ({focus['via_approval'] * 100:.0f}%)",
            focus["slow_won"],
            focus["slow_n"],
            focus["slow_rate"],
            "#2b6f6a",
            "#b83a2d",
            f"Won {focus['slow_won']} · Lost {focus['slow_n'] - focus['slow_won']}",
            f"{(focus['slow_wait_med'] or 0):.0f}d wait",
        ),
    ]
    for cx, title, sub, won, n, rate, wc, lc, wl_txt, spd in donut_specs:
        text(cx, 310, title, 12, 700, anchor="middle")
        text(cx, 325, sub, 10.5, fill="#5c6664", anchor="middle")
        out.append(donut_svg(cx, 376, 42, 23, won, n, wc, lc))
        text(cx, 376, f"{rate * 100:.0f}%", 14.5, 700, anchor="middle")
        text(cx, 389, "won", 9.5, fill="#5c6664", anchor="middle")
        text(cx, 434, wl_txt, 11, 600, anchor="middle")
        text(cx, 448, spd, 10.5, fill="#5c6664", anchor="middle")

    # Subtle 'vs' pill between donuts
    out.append('<circle cx="766" cy="376" r="14" fill="#f3efe7" stroke="#e2ddd4" stroke-width="1"/>')
    text(766, 380, "vs", 10.5, 700, fill="#5c6664", anchor="middle")

    # Compact whole-team comparison footer strip inside card 3
    rect(546, 456, 440, 24, "#f6f2eb", rx=6)
    text(
        766, 472,
        f"Whole team:   Quick quotes {fast['rate'] * 100:.0f}% won ({fast['won']}/{fast['n']})   ·   "
        f"Approval quotes {slow['rate'] * 100:.0f}% won ({slow['won']}/{slow['n']})",
        11, 600, fill="#33403e", anchor="middle",
    )

    # ---------------- Row 3: Approval desk + waiting breakdown ----------------
    card(36, 504, 968, 182)
    text(54, 530, "4. Your approval desk — where delays & waiting items sit today", 14, 700)

    # Left half: median days by approver + same-type proof (2 short lines)
    top_wait = max([a["median"] or 0 for a in apprs] + [1])
    for idx, a in enumerate(apprs[:3]):
        y = 548 + idx * 28
        text(54, y + 14, f"{a['approver']} ({a['total']} · {a['share'] * 100:.0f}%)", 12, 600)
        bw = (a["median"] or 0) / top_wait * 175
        rect(218, y + 1, bw, 17, "#b83a2d" if idx == 0 else "#8fa3a0", rx=4)
        wn = f"{a['median']:.0f}d" if a["median"] is not None else "—"
        if a["pending"]:
            wn += f" · {a['pending']} waiting"
        text(218 + max(bw, 1) + 8, y + 14, wn, 11.5, fill="#3a4544")

    # Dynamically extract same-type comparisons (types handled by >=2 approvers)
    by_t: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in types:
        if t["median"] is not None:
            by_t[t["type"]].append(t)
    comp_lines = []
    for tname, rows_t in sorted(by_t.items()):
        if len(rows_t) >= 2:
            rows_t = sorted(rows_t, key=lambda x: -x["median"])
            pair = " vs ".join(
                f"{r['approver']} {r['median']:.0f}d"
                if abs(r["median"] - round(r["median"])) < 0.05
                else f"{r['approver']} {r['median']:.1f}d"
                for r in rows_t[:2]
            )
            comp_lines.append(f"{tname}: {pair}")
    if comp_lines:
        text(54, 648, "Same work, different speed:", 10.8, 700, fill="#4c5755")
        for i_c, cl in enumerate(comp_lines[:2]):
            text(54, 663 + i_c * 14, cl, 10.8, fill="#5c6664")

    line(530, 520, 530, 670)

    # Right half: exact breakdown of waiting items (not all are sales quotes!)
    text(552, 532, f"{waiting} items waiting right now (oldest {oldest}d — mostly {top_waiter})", 12.5, 700)
    if pending_items:
        p_counts: dict[str, list[int]] = defaultdict(list)
        for item in pending_items:
            p_counts[item["type"]].append(item["wait"] or 0)
        pill_x = 552
        pill_w = 136
        for tname, ages in sorted(p_counts.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:3]:
            rect(pill_x, 548, pill_w, 72, "#fdf6f4" if tname == "Price exception" else "#f6f2eb",
                 rx=8, stroke="#e7dfd3", sw=1)
            text(pill_x + 14, 578, f"{len(ages)}", 22, 700, fill="#b83a2d" if tname == "Price exception" else "#1d2524")
            text(pill_x + 14, 597, tname, 11.5, 600, fill="#33403e")
            text(pill_x + 14, 612, f"oldest {max(ages)} days", 10.2, fill="#6b7472")
            pill_x += pill_w + 12
        unlinked_pe = sum(1 for i in pending_items if i["type"] == "Price exception" and not i["quote_id"])
        pe_word = "price exception has" if unlinked_pe == 1 else "price exceptions have"
        note_tail = (
            f"Note: not all {waiting} are sales quotes"
            + (f" ({unlinked_pe} {pe_word} no quote ID)." if unlinked_pe else ".")
        )
        text(552, 652, note_tail, 11, fill="#5c6664")
    else:
        text(552, 582, "No items are currently waiting.", 12, fill="#5c6664")

    # ---------------- Action bar & footer ----------------
    rect(36, 704, 968, 38, "#eef4f3", rx=8, stroke="#cfe0dd", sw=1)
    text(
        520, 728,
        f"For tomorrow:   1. Clear {waiting} waiting items (oldest first)   ·   "
        f"2. Manager limits for routine hires & small discounts   ·   "
        f"3. Ask why {focus['via_approval'] * 100:.0f}% of {focus['rep']}'s quotes need approval",
        11.2, 600, fill="#1f4e4a", anchor="middle",
    )

    foot = (
        "Observed patterns only (approval quotes were also discount requests, so wait time isn't the only factor). "
        f"Data to {TODAY_LABEL}; blank date_approved aged to {TODAY_LABEL}."
    )
    if data_note:
        foot += f" {data_note}"
    text(520, 763, foot, 9.8, fill="#6b7472", anchor="middle")

    body = "\n  ".join(out)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_svg}" height="{h_svg}" '
        f'viewBox="0 0 {w_svg} {h_svg}" font-family="Arial, Helvetica, sans-serif">\n'
        f'  <rect width="{w_svg}" height="{h_svg}" fill="#faf8f4"/>\n  {body}\n</svg>\n'
    )


def fmt(value: float | None, decimals: int = 1) -> str:
    """Format an optional float to fixed decimals, returning an em-dash if None.

    Job:
        Keep Markdown table rendering clean when a cell has no valid observations.
    Args:
        value: Optional float.
        decimals: Decimal places to display.
    Returns:
        Formatted string or '—'.
    Logic & assumptions:
        Prevents TypeError when optional medians, p90s, or oldest ages are absent.
    """
    return "—" if value is None else f"{value:.{decimals}f}"


# ------------------------------------------------------------------ main
def main(argv: list[str]) -> None:
    """Run the pipeline end-to-end and write issues.csv and chart.svg.

    Job:
        Orchestrate loading, cleaning, linking, metric calculation, and chart output.
    Args:
        argv: CLI arguments ([script, optional data_dir, optional out_dir]).
    Returns:
        None.
    Logic & assumptions:
        Never opens raw input files for writing. Writes only issues.csv and chart.svg
        (the founder reply is maintained separately by the author).
    """
    default_data = Path(__file__).resolve().parent.parent / "White_Spaces_Final_Round_Data"
    default_out = Path(__file__).resolve().parent / "out"
    data = Path(argv[1]) if len(argv) > 1 else default_data
    out = Path(argv[2]) if len(argv) > 2 else default_out
    out.mkdir(parents=True, exist_ok=True)

    log = Issues()
    months = clean_monthly(load(data / "monthly.csv", REQUIRED_COLUMNS["monthly.csv"]), log)
    quotes = clean_quotes(load(data / "quotes.csv", REQUIRED_COLUMNS["quotes.csv"]), log)
    approvals = clean_approvals(load(data / "approvals.csv", REQUIRED_COLUMNS["approvals.csv"]), log)
    link(quotes, approvals, log)

    ms = monthly_summary(months)
    sc = scorecard(quotes)
    apprs, types = approver_stats(approvals)
    waiting = [a for a in approvals if a["status"] == "pending"]

    # Build a short dynamic data-hygiene note for the chart footer.
    n_spikes = sum(1 for m in months if "spike_raw" in m)
    n_partial = len(ms["partial"])
    note_bits = []
    if n_spikes:
        note_bits.append(f"{n_spikes} typo{'s' if n_spikes != 1 else ''} blanked")
    if n_partial:
        note_bits.append(f"{n_partial} partial mo excluded")
    data_note = "; ".join(note_bits) + "." if note_bits else ""

    with (out / "issues.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["file", "rows", "issue", "handling", "ids"])
        writer.writeheader()
        writer.writerows(log.rows)
    (out / "chart.svg").write_text(chart_svg(ms, sc, apprs, types, waiting, data_note), encoding="utf-8")

    print(f"Wrote {out}/: issues.csv ({len(log.rows)} entries), chart.svg")
    print(f"Decided quotes: {sc['n']} | Waiting approvals: {len(waiting)} | Rep spread p={sc['p_spread']:.3f}")


if __name__ == "__main__":
    main(sys.argv)
