import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine, AsyncSession

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import *  # noqa: F403
from app.services.auth import create_access_token

TEST_DB_URL = settings.test_database_url
engine = create_async_engine(TEST_DB_URL, echo=False)
TestSession = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture(autouse=True)
def _stub_analyst_consensus(request, monkeypatch):
    """shortlist_qualitative_candidates fetches live yfinance analyst data when
    given a ticker; without this stub every candidate-count assertion depends on
    the network and on real tickers' current rating momentum. Tests that exercise
    the fetch itself opt out with @pytest.mark.real_analyst_fetch."""
    if request.node.get_closest_marker("real_analyst_fetch"):
        return
    from app.services import market_data

    monkeypatch.setattr(
        market_data,
        "_fetch_analyst_consensus_sync",
        lambda ticker, previous_target=None, *, now=None: None,
    )


@pytest.fixture(autouse=True)
async def setup_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


async def override_get_db():
    async with TestSession() as session:
        yield session


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture
async def client(monkeypatch):
    # Most route tests create a holding as setup. Give these fixtures a known
    # trading currency and no live price, independent of Yahoo availability.
    # Provider and sync tests supply their own data at the relevant boundary.
    async def fixture_overview(ticker):
        return {"name": ticker, "sector": "Unknown", "country": "Unknown", "currency": "GBP"}

    monkeypatch.setattr("app.services.market_data._fetch_yfinance_overview", fixture_overview)
    monkeypatch.setattr("app.services.market_data._yfinance_fast_quote_sync", lambda ticker: None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def db():
    async with TestSession() as session:
        yield session


@pytest.fixture
async def async_session():
    async with TestSession() as session:
        yield session


@pytest.fixture
def job_session_factory():
    return TestSession


@pytest.fixture
async def test_user(db: AsyncSession):
    from app.models.user import User
    from app.services.auth import hash_password

    user = User(email="test@example.com", password_hash=hash_password("testpass123"))
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@pytest.fixture
async def auth_headers(test_user):
    token = create_access_token(str(test_user.id))
    return {"Authorization": f"Bearer {token}"}
