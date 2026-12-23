# Five Lines on AI

**Model used:** Gemini

| What AI helped with | Why |
|---|---|
| Understanding the assignment and planning the workflow | To structure the analysis |
| Writing and reviewing Python functions | To speed up implementation |
| Identifying edge cases | To improve reliability |
| Reviewing statistical interpretations | To avoid misleading conclusions |
| Reviewing the final report and wording | To make findings understandable to the founder |

## Summary (what AI got wrong or missed, and what I decided)

1. **Understanding the assignment and planning the workflow** — used Gemini to structure the analysis, and removed an over-engineered HTML dashboard it initially proposed.
2. **Writing and reviewing Python functions** — used Gemini to speed up implementation; caught that its first draft assumed wrong CSV headers and would have dropped blank-`quote_id` approvals (75 company-wide approvals + 2 pending price exceptions).
3. **Identifying edge cases** — flagged anomalies (`A002` duplicate, `A069` reversed date, `Q150` future date, `2026-01`/`2026-06` revenue typos, 9 blank `date_approved` rows, and the `A027` prompt-injection comment, which was treated strictly as inert data).
4. **Reviewing statistical interpretations** — caught early causal wording (*"bottleneck is approvals, not selling"*, *"lose 3x more often"*) and December prorating, and changed both to honest, non-causal language.
5. **Reviewing the final report and wording** — I decided myself not to fire R4, to keep the scope minimal, to fix overlapping labels on the first `chart.png` render, and to rewrite `founder_reply.txt` in plain language for a bakery owner (175 words).
