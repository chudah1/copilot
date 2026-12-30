# Offline performance budgets

From `backend/`, with the project's development dependencies installed, run:

```sh
python -m tests.benchmark
```

The same command runs on backend pull requests and pushes to `main`. It sets
both database URLs to in-memory SQLite, clears provider keys, disables the
scheduler and first pulse, and rejects Python socket connections and DNS lookups.
There is no live mode. The tests are also part of ordinary pytest collection.

| Workload | Reference measurement | CI budget |
| --- | --- | --- |
| Dashboard, 1 / 10 / 50 holdings, no events | 18 / 18 / 18 reads | ≤20 each; no growth over 1 holding |
| Dashboard, one decision event per holding | 19 / 19 / 19 reads | Same |
| CSV import, 20 distinct GBP holdings | 3 reads, 20 lookups, peak 4 | ≤3 reads, exactly one lookup per ticker, peak 2–4 |
| Research, 29 fixed-evidence questions | 28 outline attempts; 4 bypasses | All correct, ≤28 attempts, ≥4 bypasses; per-question limits |

Dashboard measurements use the first authenticated overview request at each
portfolio size, with a fresh request session. This is a cold read of the new
portfolio, not a cold process or database restart. SQL counts include auth and
exclude fixture setup. `wall_ms` times the in-process HTTP request including
serialization; it is diagnostic only, never a pass/fail threshold. CSV provider
stubs yield to the event loop without simulating network latency. Research
counts replayed outline attempts, not real provider latency or billing.

If the replay corpus changes, review the question-specific budgets and case
count in `test_research_budget.py` together with the new measurement.
