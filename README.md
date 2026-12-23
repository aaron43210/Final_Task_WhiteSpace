# White Spaces Final Round — The Founder's Question

Analysis of a fictional bakery-products company (synthetic data as of **20 December 2026**) answering the founder's message about revenue, margin, dispatch, pending approvals, and whether to let salesperson **R4** go.

> Raw CSV files and the task brief PDF are intentionally excluded from this repository.

---

## TL;DR

- **Don't fire R4 on this data.** R4 ranks lowest raw (`23.3%`), but **80%** of R4's quotes went through approval vs **20–28%** for others. Adjusting for approval-route mix, R4 is `23.3%` vs `20.9%` expected (`+2.4 pts`), and the raw rep spread is not statistically distinguishable from chance (`p = 0.701`).
- **The approval desk concentrates on the Founder:** **73%** of all approvals (`95/131`), **13d median** vs **1–2d** for Finance/Plant heads (same-type work too), plus all **9 waiting approvals** (`5` new hires, `2` new products, `2` unlinked price exceptions; oldest `80d`).
- **Founder's other claims checked:** Sales rose **+35.5%** (not double; 3-month averages Jul–Sep 2025 vs Sep–Nov 2026), gross margin fell **−3.1 pts**, gross profit rose **+22.2%**, headcount rose **+32.0%**, and on-time dispatch fell **91.7% → 76.7%**.

---

## Visual Overview

![Before letting R4 go: full business picture](chart.png)

*(Vector version also available: [chart.svg](chart.svg))*

---

## Reply to the Founder (184 words)

*(Exact text of [founder_reply.txt](founder_reply.txt) — written without name, ≤200 words)*

> I wouldn’t rush to let R4 go yet — the bigger pattern sits in your approval queue.
>
> Ranked worst to best: R4 (23%), R5 (34%), R1 (37%), R2 (37%), R3 (40%). With ~30 quotes each, a few deals swing the order.
>
> On quick quotes (no approval), R4 won 3 of 6 (team: 45%, 2d median). On approval quotes, R4 won 4 of 24 (team: 15%, 12d wait). The difference is 80% of R4’s quotes needed approval vs 20–28% for others. Those were also discount requests, so we can’t separate delay from pricing yet.
>
> Your desk handles 73% of approvals (13d median vs 1–2d for Plant/Finance), with 9 still waiting (5 hires, 2 new products, 2 price exceptions; oldest 80d).
>
> On the business: sales grew 36% (not double). Margin fell 3.1 points, so gross profit grew 22% while staff grew 32%. On-time delivery dropped from 92% to 77%.
>
> For tomorrow:
> 1. Clear the 9 waiting approvals, oldest first.
> 2. Let managers handle routine hires and small discounts.
> 3. Find out why 80% of R4’s quotes need approval.
>
> Let’s fix these first before deciding on R4.

---

## Key Findings & Numbers

### 1. Monthly business check (3-month averages, complete months only)

Start: **2025-07 to 2025-09** · End: **2026-09 to 2026-11** *(partial month `2026-12` excluded, not prorated)*

| Metric | Start | End | Change |
|---|---:|---:|---:|
| Revenue (₹ Cr / month) | 21.50 | 29.13 | **+35.5%** *(not 2×)* |
| Gross profit (₹ Cr / month) | 6.70 | 8.19 | **+22.2%** |
| Gross margin (%) | 31.17 | 28.10 | **-3.1 pts** |
| Headcount | 325.33 | 429.33 | **+32.0%** |
| On-time dispatch (%) | 91.67 | 76.67 | **-15.0 pts** |

### 2. Salesperson ranking — raw vs approval-route mix *(149 decided quotes)*

| Rep | Won/n | Win rate | 95% Wilson CI | Via approval | Expected | Gap (pts) | Verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| R4 | 7/30 | 23.3% | 12–41% | **80%** | 20.9% | +2.4 | In line with expected |
| R5 | 10/29 | 34.5% | 20–53% | 28% | 36.9% | -2.4 | In line with expected |
| R1 | 11/30 | 36.7% | 22–54% | 27% | 37.1% | -0.5 | In line with expected |
| R2 | 11/30 | 36.7% | 22–54% | 27% | 37.1% | -0.5 | In line with expected |
| R3 | 12/30 | 40.0% | 25–58% | 20% | 39.2% | +0.8 | In line with expected |

- **By approval path:** No approval **43/95 = 45.3%** (95% CI 36–55%, 2d median) vs Needed approval **8/54 = 14.8%** (95% CI 8–27%, 14d median send / 12d approval wait). One-sided permutation `p = 0.0002`.
- **Rep spread:** 16.7 pts, permutation `p = 0.701` — *not statistically distinguishable from chance* at `n=29–30` per rep (does **not** prove reps are equal, only that this sample isn't strong enough to fire anyone).
- **Confounding caveat:** approval delay, price-exception requests, and customer mix occur on the exact same 54 quotes, so this shows **observed association**, not proof of cause.
- **Adjustment note:** `Expected` adjusts for the **approval-route mix** (whether approval was required), not actual wait days.
- **Sensitivity (≥60 days before 20 Dec, `n=137`):** R4 moves to `7/28 = 25.0%` (`+3.2 pts` vs expected); conclusion unchanged.

### 3. Approval desk & waiting backlog (`Total = Done + Waiting + Invalid`)

| Approver | Total | Share | Done | Waiting now | Invalid | Median days | p90 | Oldest waiting |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Founder | 95 | 73% | 86 | 9 | 0 | 13.0 | 19.0 | 80.0 |
| Plant head | 8 | 6% | 7 | 0 | 1 | 2.0 | 3.0 | — |
| Finance head | 28 | 21% | 28 | 0 | 0 | 1.0 | 3.0 | — |

Same work, different speed:
- **New hire:** Founder **16.0d** (5 waiting) vs Plant head **2.0d** (0 waiting)
- **Vendor payment:** Founder **11.5d** (0 waiting) vs Finance head **1.0d** (0 waiting)

The **9 waiting approvals** (blank `date_approved`, aged to **20 Dec 2026**) are **not all sales quotes**:
- **5 New hire** (`A104` 80d, `A109` 70d, `A119` 55d, `A125` 45d, `A128` 40d)
- **2 New product** (`A115` 60d, `A121` 50d)
- **2 Price exception** without `quote_id` (`A107` 75d, `A112` 65d)

---

## Data Problems Found & Handling

Full audit log: [issues.csv](issues.csv) (raw CSVs were never modified).

| File | Rows | Issue | IDs | Handling |
|---|---:|---|---|---|
| `monthly.csv` | 2 | Revenue outlier (>3× neighbour median; likely 100× decimal slip) | `2026-01=2370`, `2026-06=2650` | Blanked from revenue and gross profit; not guessed |
| `monthly.csv` | 1 | Partial month (data only to 20 Dec 2026) | `2026-12` | Kept, excluded from trends, not prorated |
| `quotes.csv` | 1 | Future-dated (after 20 Dec 2026) | `Q150` | Excluded from all metrics |
| `quotes.csv` | 12 | Decided quote requested <60 days ago | `Q027–Q030`, `Q057–Q060`, `Q089–Q090`, `Q119–Q120` | Kept; ≥60d sensitivity checked in notebook |
| `approvals.csv` | 1 | Exact duplicate row | `A002` | Dropped copy; kept first |
| `approvals.csv` | 1 | `date_approved` earlier than `date_raised` | `A069` | Marked invalid; excluded from wait times, kept in totals |
| `approvals.csv` | 9 | Blank `date_approved` = still waiting | `A104`, `A107`, `A109`, `A112`, `A115`, `A119`, `A121`, `A125`, `A128` | Kept as pending, aged to 20 Dec 2026 (never dropped) |
| `approvals.csv` | 2 | Blank `quote_id` on a quote-type approval | `A107`, `A112` | Kept in approver/pending totals; cannot join to a rep |
| `approvals.csv` | 75 | Blank `quote_id` on company-wide approvals (expected) | `Vendor payment`, `New hire`, `New product` | Kept; not orphans |
| `approvals.csv` | 1 | Free-text comment with instruction-like text | `A027` | Read strictly as inert data; ignored |

---

## Repository Files

| File | Purpose |
|---|---|
| [README.md](README.md) | Visual overview, founder reply, findings, and data-issue table |
| [chart.png](chart.png) / [chart.svg](chart.svg) | Single-page overview chart |
| [founder_reply.txt](founder_reply.txt) | 184-word plain-English reply to the founder |
| [walkthrough.ipynb](walkthrough.ipynb) | Step-by-step pre-executed notebook (pure Python 3 stdlib) |
| [analyze.py](analyze.py) | Clean, documented analysis script (zero external dependencies) |
| [test_analyze.py](test_analyze.py) | Unit tests for schema checks, cleaning rules, stats, and outputs |
| [issues.csv](issues.csv) | Complete data-quality audit log |
| [ai_log.md](ai_log.md) | Five lines on AI (model: Gemini) — what helped, mistakes caught, and decisions made |

---

## What I Would Check Next

1. Why **80%** of R4's North quotes require price-exception approval vs **27%** for R1 in the same **North** region (customer/order mix vs discounting habit).
2. Gross margin loss split by customer, SKU, and price-exception band.
3. Root operational cause of the on-time dispatch slip (`91.7% → 76.7%`): plant capacity, vendor-payment timing, or the **5** pending new hires.

---

## How to Run

Requires Python 3.10+ (standard library only — no `pip install` needed).

```bash
# Run pipeline (writes issues.csv and chart.svg to out/)
python3 analyze.py /path/to/White_Spaces_Final_Round_Data out

# Run unit tests (real-data end-to-end test skips automatically if raw CSVs aren't beside the repo)
python3 -m unittest discover -s . -p "test_*.py" -v
```
