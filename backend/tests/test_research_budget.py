"""Cost guard for the fixed-evidence replay; no paid provider is used."""
from tests.eval.research_runner import run


async def test_offline_outline_budget():
    report = await run()
    rows = report["cases"]
    outline = report["outline"]
    print(f"research cases={len(rows)} attempts={outline['total_attempts']} "
          f"zero_call_cases={outline['zero_call_cases']}")
    # A failure or a removed question must not look like a cost improvement.
    assert report["overall"] == {"passed": 29, "total": 29}, [r for r in rows if r["errors"]]
    assert outline["total_attempts"] <= 28
    assert outline["zero_call_cases"] >= 4
    no_outline = {"direct-advice", "fast-ticker", "axon-sales", "explicit-class"}
    retry = {"earnings-wrong-outline", "mixed-advice", "wrong-issuer"}
    for row in rows:
        limit = 0 if row["id"] in no_outline else 2 if row["id"] in retry else 1
        assert row["attempts"] <= limit, row
