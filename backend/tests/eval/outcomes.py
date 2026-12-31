"""Score one fresh position, without connecting to an application database."""
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.models.holding import Holding
from app.models.thesis import Thesis
from app.models.user import User
from app.services import decomposition
from app.services.monitoring_pipeline import signal_search_descriptors_from_claims
from app.services.signal_matching import load_active_decomposition


@asynccontextmanager
async def position(inp):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            user = User(email="eval@example.invalid", password_hash="unused")
            db.add(user)
            await db.flush()
            holding = Holding(user_id=user.id, ticker=inp["ticker"],
                              name=inp.get("name") or inp.get("company_name") or inp["ticker"],
                              sector=inp.get("sector"), quantity=1, average_cost_basis=1)
            db.add(holding)
            await db.flush()
            thesis = Thesis(user_id=user.id, holding_id=holding.id, status="active",
                            why_own_it=inp["why_own_it"], must_remain_true=inp.get("must_remain_true"),
                            what_would_change_my_mind=inp.get("what_would_change_my_mind"),
                            ai_summary=inp.get("ai_summary"))
            db.add(thesis)
            await db.flush()
            yield db, thesis, holding
    finally:
        await engine.dispose()


async def saved_rating(inp, result):
    async with position(inp) as (db, thesis, holding):
        # Embedding generation is unrelated to signal activation and would be
        # a separate paid call. The runner serialises this persistence step.
        with patch.object(decomposition, "embed_text_map", new=AsyncMock(return_value={})):
            saved = await decomposition._persist_successful_decomposition(db, thesis, holding, result)
        await db.refresh(saved)
        await db.refresh(thesis)
        live = await load_active_decomposition(db, thesis.id)
        descriptors = signal_search_descriptors_from_claims(live.claims if live else [])
        active = await decomposition._load_active_signals_with_claims(db, saved.id)
        return {
            "model": result.model,
            "watch_review": result.watch_review,
            "raw_monitorability": result.raw_output.get("monitorability"),
            "gateway_monitorability": result.normalized_output.get("monitorability"),
            "actual_monitorability": saved.monitorability,
            "display_monitorability": (thesis.interpretation or {}).get("monitorability"),
            "status": saved.status,
            "active_signals": len(active),
            "live_watches": [
                {key: row[key] for key in ("signal_type", "label", "claim_text")}
                for row in descriptors if row.get("source") != "floor"
            ],
            "central_signals": [s.signal_label for s, _ in active
                                if (s.signal_config_json or {}).get("central_test")],
        }
