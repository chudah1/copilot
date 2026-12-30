import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import event

from app.models.claim_review import ClaimReview
from app.models.thesis_claim import ThesisClaim
from app.models.thesis_decomposition import ThesisDecomposition
from app.models.thesis_review import ThesisReview
from app.services.claim_review import compute_check_in, compute_check_ins
from tests.test_claim_review_service import _event, _make_thesis


async def test_check_ins_use_a_bounded_number_of_selects(db, test_user):
    cases = [await _make_thesis(db, test_user) for _ in range(4)]
    for holding, thesis, _, signal in cases:
        db.add(_event(thesis, holding, signal_id=signal.id, severity="thesis_breaking"))
    await db.flush()
    connection = (await db.connection()).sync_connection
    selects = []

    def record_select(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(connection, "before_cursor_execute", record_select)
    try:
        assert await compute_check_ins(db, []) == {}
        assert not selects
        await compute_check_in(db, cases[0][1])
        single_count = len(selects)
        selects.clear()
        states = await compute_check_ins(db, (thesis for _, thesis, _, _ in cases))
    finally:
        event.remove(connection, "before_cursor_execute", record_select)

    assert 0 < len(selects) <= single_count <= 3
    for _, thesis, claim, _ in cases:
        specific, general = states[thesis.id]
        assert specific.claim_id == claim.id
        assert specific.needs_review
        assert not general.needs_review


async def test_each_case_uses_its_latest_live_claims_and_own_signal_map(db, test_user):
    holding, first, old_claim, old_signal = await _make_thesis(db, test_user)
    other_holding, second, other_claim, other_signal = await _make_thesis(db, test_user)
    live = ThesisDecomposition(thesis_id=first.id, version=2, status="partially_confirmed")
    draft = ThesisDecomposition(thesis_id=first.id, version=3, status="draft")
    db.add_all([live, draft])
    await db.flush()
    later = ThesisClaim(decomposition_id=live.id, position=1, claim_text="Later")
    earlier = ThesisClaim(decomposition_id=live.id, position=0, claim_text="Earlier")
    stale = _event(first, holding, claim_id=old_claim.id, signal_id=old_signal.id)
    foreign = _event(first, holding, claim_id=other_claim.id, signal_id=other_signal.id)
    matched = _event(second, other_holding, signal_id=other_signal.id)
    db.add_all([later, earlier, stale, foreign, matched])
    await db.flush()

    states = await compute_check_ins(db, [first, second])
    assert [state.claim_id for state in states[first.id]] == [earlier.id, later.id, None]
    assert {e.id for e in states[first.id][-1].threatens_events} == {stale.id, foreign.id}
    specific, general = states[second.id]
    assert specific.claim_id == other_claim.id
    assert specific.threatens_events == [matched]
    assert general.threatens_events == []


async def test_general_buckets_keep_independent_rewrite_and_review_cutoffs(db, test_user):
    h1, rewritten, _, _ = await _make_thesis(db, test_user, with_decomposition=False)
    h2, reviewed, _, _ = await _make_thesis(db, test_user, with_decomposition=False)
    now = datetime.now(timezone.utc)
    before = now - timedelta(days=2)
    cutoff = now - timedelta(days=1)
    rewritten.case_changed_at = cutoff
    at_rewrite = _event(rewritten, h1, created_at=cutoff)
    fresh = _event(reviewed, h2, created_at=now)
    dismissed = _event(reviewed, h2, created_at=now, severity="thesis_breaking")
    db.add_all([
        ClaimReview(thesis_id=rewritten.id, session_id=uuid.uuid4(), status="broken", created_at=before),
        ClaimReview(thesis_id=reviewed.id, session_id=uuid.uuid4(), status="holds", created_at=before),
        ClaimReview(thesis_id=reviewed.id, session_id=uuid.uuid4(), status="weakened", created_at=cutoff),
        _event(rewritten, h1, created_at=before),
        _event(reviewed, h2, created_at=cutoff),
        at_rewrite, fresh, dismissed,
    ])
    await db.flush()
    db.add(ThesisReview(thesis_id=reviewed.id, monitoring_event_id=dismissed.id, action="not_relevant"))

    states = await compute_check_ins(db, [rewritten, reviewed])
    first, = states[rewritten.id]
    second, = states[reviewed.id]
    assert first.status == "holds"
    assert first.last_reviewed_at is None
    assert first.threatens_events == [at_rewrite]
    assert second.status == "weakened"
    assert second.threatens_events == [fresh]
    assert not second.needs_review
