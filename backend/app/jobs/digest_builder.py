import logging
import uuid
from datetime import datetime, timedelta, timezone
from html import escape
from textwrap import shorten
from urllib.parse import quote

from sqlalchemy import select

from app.database import async_session
from app.models.digest import Digest
from app.models.email_outbox import EmailOutbox
from app.models.earnings_calendar import EarningsCalendar
from app.models.holding import Holding
from app.models.monitoring_event import MonitoringEvent
from app.models.onboarding_draft import OnboardingDraft
from app.models.onboarding_state import OnboardingState
from app.models.research_follow import ResearchFollow
from app.models.saved_research_idea import SavedResearchIdea
from app.services.user_preferences import get_user_prefs
from app.services.digest_schedule import delivery_window
from app.services.digest_story import pick_digest_story
from app.services.following_email import check_unavailable, digest_receipt, idea_changed, render_following
from app.models.thesis import Thesis
from app.models.thesis_claim import ThesisClaim
from app.models.thesis_decomposition import ThesisDecomposition
from app.models.thesis_entity import ThesisEntity
from app.models.thesis_signal import ThesisSignal
from app.models.user import User
from app.services.adjacency import (
    curate_reviewed_but_dropped,
    load_reviewed_but_dropped,
    source_label_for_reader,
)
from app.services.coverage import coverage_status
from app.services.email_outbox import deliver_email, enqueue_email
from app.services.evidence_alert import evidence_review_path, safe_source_url
from app.services.monitoring_guard import on_current_case
from app.services.pulse import latest_live_pass, latest_live_passes
from app.services.trading212 import canonical_ticker
from app.services.work_lease import acquire_lease, release_lease
from app.config import settings

logger = logging.getLogger(__name__)
InvestorProfile = str | None

# --- Digest visual language (aligned with penKeep brand tokens) ---
_DZ = {
    "paper": "#ECE7DB",   # outer page — parchment
    "card": "#F5F0E8",    # the digest sheet
    "ink": "#161510",     # primary text — deep ink
    "muted": "#6B6258",   # secondary text
    "faint": "#9A8A78",   # labels / footer
    "line": "#C8BBA8",    # hairline
    "quote": "#EDE5DB",   # quote rule + soft fill
    "accent": "#1E5C3A",  # forest green (brand)
    "accent_deep": "#174D31",  # deep forest green
    "warning": "#C1492A",  # rust — reserved for danger/warning semantics
}
_SERIF = "Georgia, 'Times New Roman', serif"
_SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
_MONO = "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"

def _section_label(text: str) -> str:
    """A small uppercase mono section header — the editorial label used throughout."""
    return (
        f'<div style="font-family:{_MONO};font-size:10px;letter-spacing:0.18em;'
        f'text-transform:uppercase;color:{_DZ["accent"]};margin:26px 0 10px;">{escape(text)}</div>'
    )


def _story_html(story: dict | None) -> str:
    if not story:
        return ""
    href = settings.frontend_url.rstrip("/") + "/stories/" + story["slug"]
    return (
        _section_label("Business story")
        + f'<a style="font:600 18px/1.4 {_SANS};color:{_DZ["accent_deep"]}" href="{escape(href)}">'
        f'{escape(story["title"])} &rarr;</a>'
        f'<p style="margin:4px 0 20px;font-size:14px;color:{_DZ["muted"]}">{escape(story["reason"])}</p>'
    )


def _wrap_email_shell(body_html: str, *, headline: str, preheader: str = "") -> str:
    """Wrap the digest body in a centred, branded email frame. Applied only on the
    email send path so the in-app embed keeps using the bare body fragment."""
    pre = escape((preheader or headline) or "")[:140]
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light only">'
        f'</head><body style="margin:0;padding:0;background:{_DZ["paper"]};font-family:{_SERIF};">'
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{pre}&nbsp;</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
        f'style="background:{_DZ["paper"]};"><tr><td align="center" style="padding:48px 16px 64px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:600px;">'
        # Top brand rule
        f'<tr><td style="background-color:{_DZ["accent_deep"]};height:3px;font-size:0;line-height:0;">&nbsp;</td></tr>'
        # Card open
        f'<tr><td style="background:{_DZ["card"]};border-left:1px solid {_DZ["line"]};border-right:1px solid {_DZ["line"]};">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        # Masthead
        f'<tr><td style="padding:28px 36px 22px;border-bottom:1px solid {_DZ["line"]};">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td><p style="margin:0;font-family:{_MONO};font-size:11px;letter-spacing:0.22em;text-transform:uppercase;color:{_DZ["accent_deep"]};">penKeep</p></td>'
        f'<td align="right"><p style="margin:0;font-family:{_MONO};font-size:10px;letter-spacing:0.16em;text-transform:uppercase;color:{_DZ["faint"]};">Digest</p></td>'
        '</tr></table></td></tr>'
        # Body
        f'<tr><td style="padding:8px 36px 4px;font-family:{_SERIF};font-size:15px;line-height:1.62;color:{_DZ["ink"]};">{body_html}</td></tr>'
        # Footer
        f'<tr><td style="padding:22px 36px 28px;border-top:1px solid {_DZ["line"]};">'
        f'<p style="margin:0;font-family:{_MONO};font-size:11px;line-height:1.7;color:{_DZ["faint"]};">'
        f'penKeep &middot; <a href="https://penkeep.io" style="color:{_DZ["faint"]};text-decoration:none;">penkeep.io</a><br>'
        f'<a href="{settings.frontend_url}/settings" style="color:{_DZ["muted"]};text-decoration:underline;">Change digest schedule</a>'
        '</p></td></tr>'
        '</table></td></tr>'
        # Bottom hairline
        f'<tr><td style="background:{_DZ["line"]};height:1px;font-size:0;line-height:0;">&nbsp;</td></tr>'
        '</table></td></tr></table></body></html>'
    )


def _normalize_datetime(timestamp: datetime) -> datetime:
    return timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=timezone.utc)


def _age_in_days(timestamp: datetime, *, now: datetime) -> int:
    return (now - _normalize_datetime(timestamp)).days


def _digest_headline(
    reasons_flagged: int,
    stale_count: int,
    missing_count: int,
    stable_count: int,
    evidence_count: int = 0,
    period: str = "this week",
) -> str:
    # reasons_flagged counts holdings whose claim check-in is actually asking
    # for review (the same deterministic rules the app uses), so the email
    # never claims a review the app doesn't. evidence_count counts holdings
    # that saw alert-shaped events below that threshold.
    if reasons_flagged > 0:
        verb = "needs" if reasons_flagged == 1 else "need"
        return f"{reasons_flagged} of your reasons {verb} review {period}."
    if evidence_count > 0:
        return f"Evidence came in on {evidence_count} of your reasons — nothing needs a decision."
    if stale_count > 0:
        return "1 reason is over 90 days old." if stale_count == 1 else f"{stale_count} reasons are over 90 days old."
    if missing_count > 0:
        return "1 holding has no written reason." if missing_count == 1 else f"{missing_count} holdings have no written reason."
    if stable_count > 0:
        reason = "Your reason" if stable_count == 1 else f"{stable_count} of your reasons"
        return f"{reason} held up {period}."
    return f"Quiet {period.removeprefix('this ')} — nothing touched what you're watching."


def _digest_subject(
    reasons_flagged: int,
    stable_count: int,
    *,
    upcoming_earnings: list[dict] | None = None,
    oldest_stale_name: str | None = None,
    oldest_stale_days: int | None = None,
    missing_count: int = 0,
    evidence_count: int = 0,
    period: str = "this week",
) -> str:
    if reasons_flagged > 0:
        verb = "needs" if reasons_flagged == 1 else "need"
        return f"{reasons_flagged} of your reasons {verb} review {period}"
    if evidence_count > 0:
        noun = "reason" if evidence_count == 1 else "reasons"
        return f"Evidence noted on {evidence_count} {noun} — no decisions needed"
    # Quiet week — lead with something worth opening for
    if upcoming_earnings:
        next_e = upcoming_earnings[0]
        days = next_e["days_until"]
        ticker = next_e["ticker"].replace("_US_EQ", "").replace("_EQ", "")
        if days == 0:
            return f"{ticker} reports today — here's what to watch"
        if days == 1:
            return f"{ticker} reports tomorrow — here's what to watch"
        return f"{ticker} reports in {days} days — here's what to watch"
    if oldest_stale_name and oldest_stale_days and oldest_stale_days >= 90:
        return f"You haven't revisited your {oldest_stale_name} thesis in {oldest_stale_days} days"
    if missing_count > 0:
        return "1 holding has no written reason" if missing_count == 1 else f"{missing_count} holdings have no written reason"
    if stable_count > 0:
        return f"Your portfolio held up {period} — {stable_count} reason{'s' if stable_count != 1 else ''} checked"
    return f"Portfolio check — nothing flagged {period}"


def _digest_summary_points(
    events_data: list[dict],
    observations: dict,
    next_earnings: dict | None = None,
    *,
    open_loops: list[dict] | None = None,
    investor_profile: InvestorProfile = None,
) -> list[str]:
    points: list[str] = []
    if events_data:
        first = events_data[0]
        clean = first["ticker"].replace("_US_EQ", "").replace("_EQ", "")
        points.append(f"{clean}: {_what_happened(first)}")
    if observations.get("coverage_note"):
        points.append(observations["coverage_note"])
    if open_loops:
        points.append(_open_loops_summary_point(open_loops))
    if observations.get("stale_theses"):
        points.append(f"Stale theses: {', '.join(observations['stale_theses'][:3])}")
    if observations.get("missing_theses"):
        points.append(f"Missing theses: {', '.join(observations['missing_theses'][:3])}")
    if observations.get("concentration_warnings"):
        points.append(f"Concentration: {observations['concentration_warnings']}")
    stable = observations.get("stable_holdings", [])
    if stable and not points:
        prefix = "Stable theses" if investor_profile == "thesis_driven" else "Stable reasons"
        points.append(f"{prefix}: {', '.join(item['ticker'] for item in stable[:3])}")
    if next_earnings and len(points) < 3:
        days = next_earnings["days_until"]
        if days == 0:
            points.append(f"Upcoming: {next_earnings['ticker']} reports today")
        elif days == 1:
            points.append(f"Upcoming: {next_earnings['ticker']} reports tomorrow")
        else:
            points.append(f"Upcoming: {next_earnings['ticker']} reports in {days} days")
    return points[:3]


def _event_rank(event: dict) -> tuple[int, int]:
    verdict_rank = {
        "threatens": 0,
        "review": 1,
        "supports": 2,
        "neutral": 3,
        None: 4,
    }
    severity_rank = {
        "thesis_breaking": 0,
        "warning": 1,
        "info": 2,
    }
    return (
        verdict_rank.get(event.get("verdict"), 4),
        severity_rank.get(event.get("severity"), 3),
    )


def _open_loops_summary_point(open_loops: list[dict]) -> str:
    if len(open_loops) == 1:
        return f"Still open: {open_loops[0]['title']}"
    return "Still open: " + ", ".join(loop["ticker"] for loop in open_loops) + "."


def _serialize_digest_open_loop(loop) -> dict:
    return {
        "loop_key": loop.loop_key,
        "loop_type": loop.loop_type,
        "holding_id": str(loop.holding_id),
        "thesis_id": str(loop.thesis_id) if loop.thesis_id else None,
        "ticker": loop.ticker,
        "name": loop.name,
        "title": loop.title,
        "detail": loop.detail,
        "opened_at": loop.opened_at.isoformat(),
        "age_days": loop.age_days,
        "priority": loop.priority,
        "cta_label": loop.cta_label,
        "cta_href": loop.cta_href,
    }


def _build_action_queue(
    *,
    open_loops: list[dict],
    missing_holdings: list[dict],
    investor_profile: InvestorProfile = None,
    period_start: datetime | None = None,
) -> list[dict]:
    """One next step per position. A raw event or old timestamp isn't a review."""
    actions: list[dict] = []
    covered: set[str] = set()
    for loop in sorted(open_loops, key=lambda item: (item["priority"], -item["age_days"])):
        ticker = canonical_ticker(loop["ticker"])
        if ticker in covered:
            continue
        covered.add(ticker)
        actions.append({
            "action_key": f"follow_up:{loop['loop_key']}",
            "kind": "follow_up",
            "ticker": ticker,
            "title": loop["title"],
            "detail": loop["detail"],
            "cta_label": loop["cta_label"],
            "cta_href": loop["cta_href"],
            "priority": loop["priority"],
            "carried_forward": (
                _normalize_datetime(datetime.fromisoformat(loop["opened_at"])) <= _normalize_datetime(period_start)
                if period_start is not None else loop["age_days"] >= 7
            ),
        })
        if len(actions) == 3:
            return actions

    noun = "thesis" if investor_profile == "thesis_driven" else "reason"
    for item in missing_holdings:
        ticker = canonical_ticker(item["ticker"])
        if ticker in covered:
            continue
        covered.add(ticker)
        actions.append({
            "action_key": f"write:{item['holding_id']}",
            "kind": "write",
            "ticker": ticker,
            "title": f"Why do you own {ticker}?",
            "detail": "Write down what you expect so we can check it against new evidence.",
            "cta_label": f"Write {noun}",
            "cta_href": f"/dashboard/positions/{quote(item['ticker'], safe='')}?setup=1",
            "priority": 30,
            "carried_forward": False,
        })
        if len(actions) == 3:
            break
    return actions


def _signal_status_text(intact_count: int, weakening_count: int) -> str:
    if intact_count == 0 and weakening_count == 0:
        return ""
    if weakening_count == 0:
        return f"All {intact_count} intact" if intact_count > 1 else "Signal intact"
    return f"{weakening_count} weakening, {intact_count} intact"


def _parse_evidence_parts(evidence_summary: str | None) -> dict[str, str]:
    """Extract keyed sections and trailing unlabeled lines from evidence summaries."""
    if not evidence_summary:
        return {}
    parts: dict[str, str] = {}
    body_lines: list[str] = []
    keyed_prefixes = (
        "You said",
        "We watched",
        "We were watching",
        "What happened",
        "Your reason",
        "Your thesis",
        "What the app was checking",
        "What changed",
        "Why this matters now",
        "Decision to consider",
    )
    for line in evidence_summary.split("\n"):
        matched = False
        for key in keyed_prefixes:
            prefix = f"{key}:"
            if line.startswith(prefix):
                parts[key] = line[len(prefix):].strip().strip('"')
                matched = True
                break
        if not matched and line.strip():
            body_lines.append(line.strip())
    if body_lines:
        parts["_body_0"] = body_lines[0]
        if len(body_lines) > 1:
            parts["_body_1"] = body_lines[1]
        if len(body_lines) > 2:
            parts["_body_2"] = body_lines[2]
    return parts


def _what_happened(event: dict) -> str:
    """One-line fact extracted from the event — suitable for TLDR or subject."""
    evidence = _parse_evidence_parts(event.get("evidence_summary"))
    return (
        evidence.get("What changed")
        or evidence.get("What happened")
        or evidence.get("_body_0")
        or event.get("summary", "")
    )


def _monitoring_receipt(
    holdings_count: int,
    events_count: int,
    stable_count: int,
    supporting_count: int = 0,
    upcoming_earnings_count: int = 0,
    *,
    investor_profile: InvestorProfile = None,
) -> str:
    noun = "holding" if holdings_count == 1 else "holdings"
    if events_count > 0:
        flagged = f"{events_count} flagged"
        if investor_profile == "thesis_driven":
            base = f"Checked {holdings_count} {noun} against your written assumptions — {flagged}."
        elif investor_profile == "hearsay_driven":
            base = f"Checked {holdings_count} {noun} against your reasons — {flagged}."
        else:
            base = f"Checked {holdings_count} {noun} — {flagged}."
    else:
        support_note = ""
        if supporting_count > 0:
            support_note = (
                f" {supporting_count} supportive signal{'s' if supporting_count != 1 else ''} surfaced."
            )
        if investor_profile == "thesis_driven":
            base = f"Checked {holdings_count} {noun} against your written assumptions — all quiet.{support_note}"
        elif investor_profile == "hearsay_driven":
            base = f"Checked {holdings_count} {noun} against your reasons — all quiet.{support_note}"
        else:
            base = f"Checked {holdings_count} {noun} — all quiet.{support_note}"
    if upcoming_earnings_count > 0:
        enoun = "holding" if upcoming_earnings_count == 1 else "holdings"
        verb = "reports" if upcoming_earnings_count == 1 else "report"
        base += f" {upcoming_earnings_count} {enoun} {verb} earnings soon."
    return base


def _oldest_reason_nudge(theses: list[dict], *, investor_profile: InvestorProfile = None) -> str | None:
    candidates = [item for item in theses if item.get("why_own_it") and item.get("thesis_updated_at")]
    if not candidates:
        return None
    oldest = max(candidates, key=lambda item: item["reason_age_days"])
    if oldest["reason_age_days"] < 90:
        return None
    if investor_profile == "thesis_driven":
        return (
            f'You wrote your reason for holding {oldest["name"]} {oldest["reason_age_days"]} days ago. '
            f"Would you still own it today for the same core assumption?"
        )
    if investor_profile == "hearsay_driven":
        return (
            f'You wrote your reason for holding {oldest["name"]} {oldest["reason_age_days"]} days ago. '
            f"Would the same story still convince you today, or does it need a sharper reason?"
        )
    return (
        f'You wrote your reason for holding {oldest["name"]} {oldest["reason_age_days"]} days ago. '
        f'Would you still buy it today for the same reason?'
    )


def _stable_section_title(*, investor_profile: InvestorProfile = None) -> str:
    if investor_profile == "thesis_driven":
        return "Assumptions still holding"
    if investor_profile == "hearsay_driven":
        return "Reasons still holding up"
    return "Reasons holding up"


def _missing_section_label(*, investor_profile: InvestorProfile = None) -> str:
    if investor_profile == "thesis_driven":
        return "Missing theses"
    return "Missing reasons"


def _stale_section_label(*, investor_profile: InvestorProfile = None) -> str:
    if investor_profile == "thesis_driven":
        return "Stale theses"
    return "Stale reasons"


async def _load_investor_profile(db, user_id: uuid.UUID) -> InvestorProfile:
    result = await db.execute(
        select(OnboardingState.investor_profile).where(OnboardingState.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def _load_user_holdings(db, user_id: uuid.UUID) -> list[Holding]:
    holdings_result = await db.execute(
        select(Holding).where(Holding.user_id == user_id)
        .order_by(Holding.current_value.desc().nulls_last(), Holding.ticker)
    )
    return list(holdings_result.scalars().all())


async def _load_latest_theses_by_holding(db, holding_ids: list[uuid.UUID]) -> dict[str, Thesis]:
    if not holding_ids:
        return {}

    all_theses_result = await db.execute(
        select(Thesis)
        .where(
            Thesis.holding_id.in_(holding_ids),
            Thesis.status.in_(["draft", "active", "needs_review"]),
        )
        .order_by(Thesis.created_at.desc())
    )

    thesis_by_holding: dict[str, Thesis] = {}
    for thesis in all_theses_result.scalars().all():
        thesis_by_holding.setdefault(str(thesis.holding_id), thesis)
    # Never fall back to an older case when the current one has no reason.
    return {key: thesis for key, thesis in thesis_by_holding.items() if (thesis.why_own_it or "").strip()}


def _build_holding_snapshots(
    holdings: list[Holding],
    thesis_by_holding: dict[str, Thesis],
    *,
    now: datetime,
) -> tuple[list[dict], list[str], list[str], list[uuid.UUID], dict[str, dict]]:
    snapshots: list[dict] = []
    missing_theses: list[str] = []
    stale_theses: list[str] = []
    thesis_ids: list[uuid.UUID] = []

    for holding in holdings:
        thesis = thesis_by_holding.get(str(holding.id))
        snapshot = {
            "ticker": holding.ticker,
            "name": holding.name,
            "holding_id": str(holding.id),
        }
        if thesis:
            reason_age_days = _age_in_days(thesis.updated_at, now=now)
            snapshot.update(
                {
                    "thesis_id": str(thesis.id),
                    "why_own_it": thesis.why_own_it,
                    "must_remain_true": thesis.must_remain_true,
                    "what_would_change_my_mind": thesis.what_would_change_my_mind,
                    "ai_summary": thesis.ai_summary,
                    "thesis_status": thesis.status,
                    "thesis_updated_at": thesis.updated_at,
                    "reason_age_days": reason_age_days,
                }
            )
            if reason_age_days > 90:
                stale_theses.append(holding.ticker)
            thesis_ids.append(thesis.id)
        else:
            missing_theses.append(holding.ticker)

        snapshots.append(snapshot)

    snapshot_by_holding_id = {snapshot["holding_id"]: snapshot for snapshot in snapshots}
    return snapshots, missing_theses, stale_theses, thesis_ids, snapshot_by_holding_id


async def _load_events_data(
    db,
    *,
    user_id: uuid.UUID,
    thesis_ids: list[uuid.UUID],
    holdings_by_id: dict[uuid.UUID, Holding],
    snapshot_by_holding_id: dict[str, dict],
    signal_counts: dict[str, tuple[int, int]],
    period_start: datetime,
    period_end: datetime,
) -> tuple[list[MonitoringEvent], list[dict], set[str]]:
    if not thesis_ids:
        return [], [], set()

    events_result = await db.execute(
        select(MonitoringEvent)
        .join(Holding, Holding.id == MonitoringEvent.holding_id)
        .join(Thesis, Thesis.id == MonitoringEvent.thesis_id)
        .where(
            Holding.user_id == user_id,
            MonitoringEvent.thesis_id.in_(thesis_ids),
            on_current_case(MonitoringEvent.created_at),
            MonitoringEvent.created_at > period_start,
            MonitoringEvent.created_at <= period_end,
            ~MonitoringEvent.reviews.any(),
        )
        .order_by(MonitoringEvent.created_at.desc())
    )
    events = list(events_result.scalars().all())
    signal_ids = {event.signal_id for event in events if event.signal_id is not None}
    signal_label_by_id: dict[uuid.UUID, str] = {}
    if signal_ids:
        signal_result = await db.execute(
            select(ThesisSignal.id, ThesisSignal.signal_label).where(ThesisSignal.id.in_(signal_ids))
        )
        signal_label_by_id = {
            signal_id: signal_label
            for signal_id, signal_label in signal_result.all()
            if signal_label
        }
    event_holding_ids: set[str] = set()
    events_data: list[dict] = []

    for event in events:
        holding = holdings_by_id.get(event.holding_id)
        holding_id_str = str(event.holding_id)
        event_holding_ids.add(holding_id_str)
        snapshot = snapshot_by_holding_id.get(holding_id_str, {})
        thesis_id_str = snapshot.get("thesis_id")
        intact, weakening = signal_counts.get(str(thesis_id_str or ""), (0, 0))

        events_data.append(
            {
                "id": str(event.id),
                "source_url": event.source_url,
                "ticker": holding.ticker if holding else "Unknown",
                "name": holding.name if holding else "Unknown",
                "severity": event.severity,
                "event_type": event.event_type,
                "title": event.title,
                "summary": event.summary,
                "ai_analysis": event.ai_analysis,
                "why_own_it": snapshot.get("why_own_it"),
                "verdict": event.verdict,
                "evidence_summary": event.evidence_summary,
                "created_at": event.created_at,
                "claim_id": event.claim_id,
                "signal_id": event.signal_id,
                "signal_label": signal_label_by_id.get(event.signal_id) if event.signal_id else None,
                "signal_status_text": _signal_status_text(intact, weakening),
            }
        )

    return events, events_data, event_holding_ids


async def _incomplete_checks(
    db,
    thesis_by_holding: dict[str, Thesis],
    snapshots: dict[str, dict],
    *,
    now: datetime,
    period_start: datetime,
    period_end: datetime,
) -> tuple[set[str], str]:
    """Only a recent, completed live check can establish a quiet week."""
    if not thesis_by_holding:
        return set(), "No written reasons to check."
    passes = await latest_live_passes(db, [thesis.id for thesis in thesis_by_holding.values()])
    now = _normalize_datetime(now)
    start = max(_normalize_datetime(period_start) + datetime.resolution, now - timedelta(hours=48))
    end = min(_normalize_datetime(period_end), now)
    incomplete = set()
    tickers = {"missing": set(), "unavailable": set(), "partial": set()}
    for holding_id, thesis in thesis_by_holding.items():
        latest = latest_live_pass(passes.get(thesis.id, {}))
        status = "missing"
        if latest and start <= _normalize_datetime(latest.finished_at) <= end:
            status = coverage_status(latest.payload) or "unavailable"
        if status != "complete":
            incomplete.add(holding_id)
            tickers[status].add(canonical_ticker(snapshots[holding_id]["ticker"]))

    notes = []
    for status, message in (
        ("missing", "No recent check for"),
        ("unavailable", "We couldn’t check"),
        ("partial", "We couldn’t finish checking"),
    ):
        names = sorted(tickers[status])
        if names:
            more = f" and {len(names) - 3} more" if len(names) > 3 else ""
            notes.append(f"{message} {', '.join(names[:3])}{more}.")
    return incomplete, " ".join(notes)


def _build_stable_holdings(
    holdings_with_theses: list[dict],
    *,
    event_holding_ids: set[str],
    stale_tickers: set[str],
) -> list[dict]:
    stable_holdings: list[dict] = []
    for snapshot in holdings_with_theses:
        if snapshot["holding_id"] in event_holding_ids or not snapshot.get("why_own_it"):
            continue
        stable_holdings.append(
            {
                "ticker": snapshot["ticker"],
                "name": snapshot["name"],
                "thesis_status": snapshot.get("thesis_status", "draft"),
                "stale": snapshot["ticker"] in stale_tickers,
                "why_own_it": snapshot["why_own_it"],
            }
        )
    return stable_holdings


async def _load_upcoming_earnings(
    db,
    *,
    tickers: list[str],
    now: datetime,
    upcoming_window: datetime,
) -> list[dict]:
    if not tickers:
        return []

    earnings_result = await db.execute(
        select(EarningsCalendar)
        .where(
            EarningsCalendar.ticker.in_(tickers),
            EarningsCalendar.report_date >= now,
            EarningsCalendar.report_date <= upcoming_window,
        )
        .order_by(EarningsCalendar.report_date)
    )

    upcoming_earnings: list[dict] = []
    for earnings in earnings_result.scalars().all():
        report_date = _normalize_datetime(earnings.report_date)
        days_until = (report_date - now).days
        upcoming_earnings.append(
            {
                "ticker": earnings.ticker,
                "report_date": report_date.isoformat(),
                "days_until": max(0, days_until),
            }
        )
    return upcoming_earnings


def _concentration_warning(holdings: list[Holding]) -> str:
    total_value = sum(float(holding.current_value or 0) for holding in holdings)
    if total_value <= 0:
        return ""

    sector_pcts: dict[str, float] = {}
    for holding in holdings:
        sector = holding.sector or "Unknown"
        sector_pcts[sector] = sector_pcts.get(sector, 0.0) + float(holding.current_value or 0) / total_value * 100

    high_conc = {sector: round(pct, 1) for sector, pct in sector_pcts.items() if pct > 30}
    if not high_conc:
        return ""
    return ", ".join(f"{sector}: {pct}%" for sector, pct in high_conc.items())


def _update_quiet_streak(user: User, *, has_events: bool) -> int:
    prefs = dict(user.preferences) if user.preferences else {}
    quiet_streak = prefs.get("consecutive_quiet_weeks", 0)
    quiet_streak = 0 if has_events else quiet_streak + 1
    if prefs.get("consecutive_quiet_weeks") != quiet_streak:
        prefs["consecutive_quiet_weeks"] = quiet_streak
        user.preferences = prefs
    return quiet_streak


def _render_digest_html(
    *,
    holdings_with_theses: list[dict],
    events_data: list[dict],
    open_loops: list[dict],
    action_queue: list[dict] | None = None,
    observations: dict,
    headline: str,
    monitoring_receipt: str,
    quiet_nudge: str | None,
    upcoming_earnings: list[dict] | None = None,
    investor_profile: InvestorProfile = None,
    mirror: dict | None = None,
    reviewed_but_dropped: list[dict] | None = None,
    now: datetime | None = None,
    filing_updates: str = "",
    review_first: bool = False,
    period: str = "this week",
) -> str:
    # Supporting events are pulled out and rendered in a distinct 'Held up
    # this week' section instead of mixed into the ranked alerts — a
    # positive event styled like a threat card reads as "another thing to
    # deal with" instead of "your thesis was validated."
    held_up_events = _pick_held_up_events(events_data)
    queued_paths = {action["cta_href"] for action in action_queue or []}
    alert_events = [
        event for event in events_data
        if event.get("verdict") != "supports"
        and evidence_review_path(event["ticker"], event.get("id")) not in queued_paths
    ]
    ranked_events = sorted(alert_events, key=_event_rank)[:3]
    has_supporting_only = bool(held_up_events) and not ranked_events and not review_first
    stable_holdings = observations.get("stable_holdings", [])[:3]
    coverage_note = observations.get("coverage_note")

    parts = [
        f'<h2 style="font-family:{_SERIF};font-weight:400;font-size:24px;'
        f'line-height:1.25;color:{_DZ["ink"]};margin:18px 0 2px;">{escape(headline)}</h2>',
    ]
    if filing_updates and not review_first:
        parts.append(filing_updates)
        parts.append(_section_label("Your portfolio"))
    if action_queue:
        parts.append(_render_action_queue(action_queue))

    if filing_updates and review_first:
        parts.append(filing_updates)

    if ranked_events:
        # Unqueued items are background, not extra requests for a decision.
        parts.append(_section_label("Other evidence" if action_queue else f"Evidence {period}"))
        for event in ranked_events:
            reason = event.get("why_own_it")
            fact = _what_happened(event) or event.get("title") or "New evidence"
            link = evidence_review_path(event["ticker"], event.get("id"))
            parts.append(
                f'<p style="margin:12px 0 4px;"><strong>{escape(canonical_ticker(event["ticker"]))}</strong>'
                f' &mdash; {escape(shorten(fact, width=200, placeholder="…"))}</p>'
            )
            if reason:
                parts.append(f'<p style="margin:4px 0;color:{_DZ["muted"]};">Your reason: '
                             f'{escape(shorten(reason, width=160, placeholder="…"))}</p>')
            source_url = safe_source_url(event.get("source_url"))
            parts.append(f'<a href="{escape(settings.frontend_url + link)}" style="color:{_DZ["accent"]};">View evidence</a>')
            if source_url:
                parts.append(f' &middot; <a href="{escape(source_url)}" style="color:{_DZ["accent"]};">Read the source</a>')

        if stable_holdings:
            parts.append(f'<hr style="border:none;border-top:1px solid {_DZ["line"]};margin:22px 0;">')
            parts.append(_section_label(_stable_section_title(investor_profile=investor_profile)))
            for stable in stable_holdings:
                parts.append(
                    f'<p style="margin:6px 0;"><strong style="color:{_DZ["ink"]};">{escape(stable["ticker"])}</strong>'
                    f'<span style="color:{_DZ["muted"]};">: {escape(stable["why_own_it"])}</span></p>'
                )
    else:
        if has_supporting_only and not coverage_note:
            parts.append(
                f'<p style="color:{_DZ["muted"]};margin:14px 0;">'
                f"Nothing challenged what you&apos;re watching {period}. Some evidence reinforced it."
                "</p>"
            )
        elif not coverage_note and not review_first and not observations.get("missing_theses"):
            parts.append(f'<p style="color:{_DZ["muted"]};margin:14px 0;">Your holdings were quiet {period}. '
                         'Nothing landed that touched what you&apos;re watching.</p>')
        if stable_holdings:
            parts.append(_section_label(_stable_section_title(investor_profile=investor_profile)))
            for stable in stable_holdings:
                parts.append(
                    f"<p><strong>{escape(stable['ticker'])}</strong>: {escape(stable['why_own_it'])}</p>"
                )

        if upcoming_earnings:
            earnings_parts = []
            for e in upcoming_earnings[:3]:
                days = e["days_until"]
                ticker = e["ticker"]
                if days == 0:
                    earnings_parts.append(f"{ticker} reports today")
                elif days == 1:
                    earnings_parts.append(f"{ticker} reports tomorrow")
                else:
                    earnings_parts.append(f"{ticker} reports in {days} days")
            parts.append(f"<p>Upcoming: {escape(', '.join(earnings_parts))}.</p>")

        if quiet_nudge:
            parts.append(_section_label("Quick thought"))
            parts.append(f'<p style="margin:6px 0;">{escape(quiet_nudge)}</p>')

    # Held up this week — supporting evidence pulled out of the ranked-events
    # feed and rendered with distinct positive framing so users emotionally
    # register "my thesis was validated" instead of "another card to read."
    # Capped hard at one per position so it stays occasional; the goal is
    # balance, not a highlight reel.
    held_up_section = _render_held_up_section(
        held_up_events, investor_profile=investor_profile, incomplete=bool(coverage_note or review_first),
        period=period,
    )
    if held_up_section:
        parts.append(held_up_section)

    if monitoring_receipt != headline:
        parts.append(_section_label("Monitoring receipt"))
        parts.append(f'<p style="color:{_DZ["muted"]};margin:6px 0;">{escape(monitoring_receipt)}</p>')

    # Reviewed-this-week block — the "we looked at these edge cases for you"
    # receipt. Sits right after the monitoring receipt so both quiet-work
    # proofs land together instead of getting scattered across the email.
    reviewed_section = _render_reviewed_but_dropped_section(
        reviewed_but_dropped or [],
        now=now or datetime.now(timezone.utc),
        period=period,
    )
    if reviewed_section:
        parts.append(reviewed_section)

    if observations.get("missing_theses"):
        parts.append(
            f'<p style="margin:6px 0;"><strong style="color:{_DZ["ink"]};">{_missing_section_label(investor_profile=investor_profile)}:</strong> '
            f'<span style="color:{_DZ["muted"]};">{escape(", ".join(observations["missing_theses"]))}</span></p>'
        )
    if observations.get("stale_theses"):
        parts.append(
            f'<p style="margin:6px 0;"><strong style="color:{_DZ["ink"]};">{_stale_section_label(investor_profile=investor_profile)}:</strong> '
            f'<span style="color:{_DZ["muted"]};">{escape(", ".join(observations["stale_theses"]))}</span></p>'
        )
    if observations.get("concentration_warnings"):
        parts.append(
            f'<p style="margin:6px 0;"><strong style="color:{_DZ["ink"]};">Concentration:</strong> '
            f'<span style="color:{_DZ["muted"]};">{escape(observations["concentration_warnings"])}</span></p>'
        )

    # How your calls are playing out — the mirror's weekly payoff, the thing that
    # turns "what changed" into "how your decisions are holding up".
    if mirror:
        reads = mirror.get("reads") or []
        open_bets = mirror.get("open_bets") or []
        if reads or open_bets:
            parts.append(_section_label("How your calls are playing out"))
            for r in reads:
                parts.append(f'<p style="margin:6px 0;">{escape(r["read"])}</p>')
            if open_bets:
                items = []
                for b in open_bets:
                    days = b.get("days_until")
                    when = f"next test in {days}d" if isinstance(days, int) and days >= 0 else "no test scheduled yet"
                    items.append(f"{escape(b['ticker'])} ({escape(when)})")
                parts.append(
                    f'<p style="margin:6px 0;"><strong style="color:{_DZ["ink"]};">Open bets:</strong> '
                    f'<span style="color:{_DZ["muted"]};">{", ".join(items)}</span></p>'
                )

    parts.append(
        f'<p style="margin:24px 0 4px;"><a href="{settings.frontend_url}/dashboard" '
        f'style="color:{_DZ["accent"]};text-decoration:none;font-weight:600;">Open dashboard &rarr;</a></p>'
    )
    return "".join(parts)


def _pick_held_up_events(events_data: list[dict], *, max_per_position: int = 1, max_total: int = 3) -> list[dict]:
    """Extract supporting-verdict events for the 'Held up this week' section.

    Same intent as the API's curate_supporting_items — caps per-position and
    total so the digest never turns into a green highlight reel. Prefers
    stronger severity + claim/signal-bound events."""
    supports = [event for event in events_data if event.get("verdict") == "supports"]
    if not supports:
        return []

    def _score(event: dict) -> tuple[int, int, float]:
        severity_rank = {"thesis_breaking": 3, "warning": 2, "info": 1}.get(event.get("severity") or "info", 0)
        bound = 1 if (event.get("claim_id") or event.get("signal_id")) else 0
        created = event.get("created_at")
        if isinstance(created, datetime):
            created_score = _normalize_datetime(created).timestamp()
        else:
            created_score = 0.0
        return (severity_rank, bound, created_score)

    ordered = sorted(supports, key=_score, reverse=True)
    per_position: dict[str, int] = {}
    picked: list[dict] = []
    for event in ordered:
        if len(picked) >= max_total:
            break
        ticker = event.get("ticker") or ""
        if per_position.get(ticker, 0) >= max_per_position:
            continue
        picked.append(event)
        per_position[ticker] = per_position.get(ticker, 0) + 1
    return picked


def _render_held_up_section(
    items: list[dict], *, investor_profile: InvestorProfile = None, incomplete: bool = False,
    period: str = "this week",
) -> str:
    """Render the 'Held up this week' block. Distinctly positive framing —
    small green accent, no threatening border, no 'Review this reason' CTA."""
    if not items:
        return ""
    noun = "reason" if investor_profile == "hearsay_driven" else "thesis"
    header_copy = f"{period.capitalize()} your {noun} was reinforced by:"
    parts: list[str] = []
    parts.append(_section_label("Supporting evidence" if incomplete else f"Held up {period}"))
    if not incomplete:
        parts.append(f'<p style="color:{_DZ["muted"]};margin:6px 0 12px;">{header_copy}</p>')
    positive_border = "#3D6B41"
    positive_soft = "#E3EDE4"
    for event in items:
        ticker = event["ticker"].replace("_US_EQ", "").replace("_EQ", "")
        assumption = event.get("signal_label") or ""
        what_happened = event.get("evidence_summary") or event.get("ai_analysis") or event.get("summary") or event.get("title") or ""
        parts.append(
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="margin:10px 0;background:{positive_soft};'
            f'border-left:3px solid {positive_border};">'
            '<tr><td style="padding:12px 14px;">'
        )
        parts.append(
            f'<div style="font-family:{_SERIF};font-size:15px;color:{_DZ["ink"]};margin:0 0 4px;">'
            f'<strong>{escape(ticker)}</strong>'
            f' &mdash; {escape(event.get("title") or "").strip() or "your thesis was reinforced"}'
            f'</div>'
        )
        if what_happened:
            parts.append(
                f'<p style="margin:2px 0 0;color:{_DZ["muted"]};font-size:13px;line-height:1.5;">'
                f'{escape(str(what_happened)[:280])}'
                f'</p>'
            )
        if assumption:
            parts.append(
                f'<p style="margin:6px 0 0;font-family:{_MONO};font-size:10px;letter-spacing:0.1em;'
                f'text-transform:uppercase;color:{_DZ["faint"]};">{escape(str(assumption))}</p>'
            )
        parts.append('</td></tr></table>')
    return "".join(parts)


def _render_reviewed_but_dropped_section(
    items: list[dict],
    *,
    now: datetime,
    period: str = "this week",
) -> str:
    """Render the 'reviewed this week' block. Kept intentionally short and
    quiet so it reads as a receipt, not a to-do list. Source labels come
    from services.adjacency.source_label_for_reader so we never leak the
    raw event_type enum (e.g. 'gemini_news') into the email body."""
    if not items:
        return ""
    parts: list[str] = []
    parts.append(_section_label(f"Reviewed {period}"))
    parts.append(
        f'<p style="color:{_DZ["muted"]};margin:6px 0 12px;">'
        "We looked at these against your thesis and decided they didn&apos;t rise to an alert:"
        "</p>"
    )
    for item in items:
        ticker = item["ticker"].replace("_US_EQ", "").replace("_EQ", "")
        published = item.get("published_at")
        when_txt = ""
        if isinstance(published, str) and published:
            try:
                published_dt = datetime.fromisoformat(published.replace("Z", "+00:00"))
                if published_dt.tzinfo is None:
                    published_dt = published_dt.replace(tzinfo=timezone.utc)
                delta = now - published_dt
                days = delta.days
                if days <= 0:
                    when_txt = "today"
                elif days == 1:
                    when_txt = "yesterday"
                else:
                    when_txt = f"{days}d ago"
            except ValueError:
                when_txt = ""
        source_label = item.get("source_label") or source_label_for_reader(
            item.get("source"), item.get("url"),
        )
        meta_line = source_label + (f" &middot; {when_txt}" if when_txt else "")
        headline_html = f'<span style="color:{_DZ["ink"]};">{escape(item["headline"])}</span>'
        parts.append(
            f'<div style="margin:12px 0 14px;">'
            f'<p style="margin:0 0 3px;font-family:{_SERIF};font-size:14px;">'
            f'<strong>{escape(ticker)}</strong> &mdash; {headline_html}'
            f'</p>'
            f'<p style="margin:0 0 6px;font-family:{_MONO};font-size:10px;letter-spacing:0.1em;'
            f'text-transform:uppercase;color:{_DZ["faint"]};">{escape(meta_line)}</p>'
            f'<p style="margin:0;color:{_DZ["muted"]};font-style:italic;">&ldquo;{escape(item["reason"])}&rdquo;</p>'
            f'</div>'
        )
    return "".join(parts)


def _render_action_queue(actions: list[dict]) -> str:
    parts = ['<div class="digest-email-actions">', _section_label("Still open")]
    for index, action in enumerate(actions[:3]):
        accent = _DZ["accent"] if index == 0 else _DZ["line"]
        label = "Start here" if index == 0 else "Next"
        if action["carried_forward"]:
            label += " · Carried forward"
        parts.append(
            f'<div style="margin:12px 0;padding:12px 14px;border-left:3px solid {accent};background:{_DZ["card"]};">'
            f'<p style="margin:0 0 5px;font-size:12px;color:{_DZ["muted"]};">{escape(action["ticker"])} · {label}</p>'
            f'<p style="margin:0 0 4px;color:{_DZ["ink"]};"><strong>{escape(action["title"])}</strong></p>'
            f'<p style="margin:0;color:{_DZ["muted"]};line-height:1.55;">{escape(action["detail"])}</p>'
            f'<p style="margin:10px 0 0;"><a href="{escape(settings.frontend_url + action["cta_href"])}" '
            f'style="color:{_DZ["accent_deep"]};font-weight:600;">{escape(action["cta_label"])} &rarr;</a></p>'
            '</div>'
        )
    return "".join(parts) + "</div>"


async def _load_signal_counts(db, thesis_ids: list[uuid.UUID]) -> dict[str, tuple[int, int]]:
    """Returns {thesis_id_str: (intact_count, weakening_count)} for confirmed decompositions."""
    if not thesis_ids:
        return {}

    result = await db.execute(
        select(
            ThesisDecomposition.thesis_id,
            ThesisSignal.active,
            ThesisSignal.consecutive_ignores,
        )
        .select_from(ThesisSignal)
        .join(ThesisEntity, ThesisSignal.entity_id == ThesisEntity.id)
        .join(ThesisClaim, ThesisEntity.claim_id == ThesisClaim.id)
        .join(ThesisDecomposition, ThesisClaim.decomposition_id == ThesisDecomposition.id)
        .where(
            ThesisDecomposition.thesis_id.in_(thesis_ids),
            ThesisDecomposition.status.in_(["confirmed", "partially_confirmed"]),
            ThesisSignal.user_confirmed == True,
        )
    )
    rows = result.all()

    counts: dict[str, tuple[int, int]] = {}
    for row in rows:
        key = str(row.thesis_id)
        intact, weakening = counts.get(key, (0, 0))
        if row.active:
            if row.consecutive_ignores > 0:
                counts[key] = (intact, weakening + 1)
            else:
                counts[key] = (intact + 1, weakening)
    return counts


async def build_and_persist_user_digest(
    db,
    user: User,
    *,
    now: datetime,
    period_start: datetime,
    period_end: datetime,
    send_email: bool = True,
    update_streak: bool = True,
) -> "Digest | None":
    """Build a digest and optionally queue its email in the same transaction.

    Shared by the weekly job and the on-demand first digest after onboarding.
    Returns the Digest (added + flushed to the session) or None if the user has
    no holdings or eligible follows. The caller owns commit/rollback and can
    attempt immediate delivery only after the commit succeeds.

    update_streak should be left True only for the weekly cadence run, which owns
    the consecutive-quiet-weeks counter; on-demand/first builds pass False so they
    don't inflate it.
    """
    user_id = user.id
    upcoming_window = now + timedelta(days=14)
    duration = _normalize_datetime(period_end) - _normalize_datetime(period_start)
    period = "this week" if timedelta(days=6) <= duration < timedelta(days=8) else "this period"

    holdings = await _load_user_holdings(db, user_id)
    prefs = get_user_prefs(user)
    if send_email and (not prefs.email_enabled or prefs.digest_frequency == "none"):
        return None
    follows = []
    if not send_email or prefs.company_digest_enabled:
        follows = list(await db.scalars(select(ResearchFollow).where(
            ResearchFollow.user_id == user_id
        ).order_by(ResearchFollow.ticker)))
    ideas = []
    # The first portfolio email is not the scheduled digest a follower selected.
    if not send_email or (update_streak and prefs.idea_delivery == "digest"):
        saved = await db.scalars(select(SavedResearchIdea).where(
            SavedResearchIdea.user_id == user_id, SavedResearchIdea.tracks.any(),
        ).order_by(SavedResearchIdea.id))
        ideas = [
            (track, row.idea["title"]) for row in saved for track in row.verified_tracks
            if not send_email or (not check_unavailable(track, now) and idea_changed(track, alerts=True))
        ]
    if not holdings and (not (follows or ideas) or (send_email and not update_streak)):
        return None
    tickers, preview, research_html = render_following(follows, ideas=ideas, delivery=send_email, now=now)
    updated = len(tickers)
    story = await pick_digest_story(db, user_id, follows, prefs.story_topics, now)
    symbols = sorted({row.ticker for row in follows} | {track.ticker for track, _ in ideas})
    research_content = {
        "following_count": len(symbols), "following_updated_count": updated, "story": story,
        "company_count": len(follows), "idea_count": len({track.idea_id for track, _ in ideas}),
    }
    section = "Research you follow" if ideas else "Companies you follow"
    research_summary = "No new filing updates."
    has_gap = any(check_unavailable(row, now) or not all(row.verified_latest) for row in follows)
    has_gap |= any(check_unavailable(track, now) or not track.latest for track, _ in ideas)
    if has_gap:
        research_summary = "We couldn’t check all the figures you follow."
    if updated:
        names = ", ".join(tickers[:3])
        if updated > 3:
            names += f" and {updated - 3} more"
        research_summary = f"Unread filing updates: {names}"
    if not holdings:
        subject = research_summary if updated else f"Following: {', '.join(symbols[:3])}"
        if not updated and len(symbols) > 3:
            subject += f" and {len(symbols) - 3} more"
        body = f"<h2>{escape(research_summary)}</h2>"
        story_html = _story_html(story)
        body += (research_html + story_html if updated
                 else story_html + _section_label(section if has_gap else "Latest figures") + research_html)
        summary = preview or (story["title"] if story else subject)
        digest = Digest(
            user_id=user.id, period_start=period_start, period_end=period_end,
            content={
                **research_content, "digest_mode": "following", "subject_line": subject,
                "headline": research_summary, "summary_points": [summary],
                "html": body,
                "events_count": 0, "holdings_count": 0,
            }, status="pending",
        )
        db.add(digest)
        await db.flush()
        return await _queue_digest(db, user, digest, send_email=send_email, follows=follows, ideas=ideas)

    holdings_by_id = {holding.id: holding for holding in holdings}
    thesis_by_holding = await _load_latest_theses_by_holding(db, list(holdings_by_id))
    holdings_with_theses, missing_theses, stale_theses, thesis_ids, snapshot_by_holding_id = _build_holding_snapshots(
        holdings,
        thesis_by_holding,
        now=now,
    )
    signal_counts = await _load_signal_counts(db, thesis_ids)
    investor_profile = await _load_investor_profile(db, user_id)
    events, events_data, event_holding_ids = await _load_events_data(
        db,
        user_id=user_id,
        thesis_ids=thesis_ids,
        holdings_by_id=holdings_by_id,
        snapshot_by_holding_id=snapshot_by_holding_id,
        signal_counts=signal_counts,
        period_start=period_start,
        period_end=period_end,
    )
    incomplete, coverage_note = await _incomplete_checks(
        db, thesis_by_holding, snapshot_by_holding_id, now=now, period_start=period_start, period_end=period_end,
    )
    # A prior week's review stays open until the user acts or snoozes it.
    # Reuse the dashboard's actual review thresholds and dismissal keys.
    from app.services.open_loops import list_open_loops

    open_loops = await list_open_loops(db, user=user, now=now)
    flagged_ids = {str(loop.holding_id) for loop in open_loops if loop.loop_type == "claim_review"}
    reasons_flagged = len(flagged_ids)
    serialized = [_serialize_digest_open_loop(loop) for loop in open_loops]
    missing_holdings = [item for item in holdings_with_theses if not item.get("thesis_id")]
    if missing_holdings:
        # A hidden draft must not come straight back as a "write" prompt.
        drafts = set(await db.scalars(select(OnboardingDraft.holding_id).where(
            OnboardingDraft.user_id == user_id, OnboardingDraft.status == "ready",
        )))
        missing_holdings = [item for item in missing_holdings if uuid.UUID(item["holding_id"]) not in drafts]
    action_queue = _build_action_queue(
        open_loops=serialized, missing_holdings=missing_holdings, investor_profile=investor_profile,
        period_start=period_start,
    )
    loops_by_key = {f"follow_up:{loop['loop_key']}": loop for loop in serialized}
    digest_open_loops = [
        loops_by_key[action["action_key"]] for action in action_queue if action["kind"] == "follow_up"
    ]

    stable_holdings = _build_stable_holdings(
        [item for item in holdings_with_theses if item["holding_id"] not in incomplete],
        event_holding_ids=event_holding_ids | flagged_ids,
        stale_tickers=set(stale_theses),
    )

    upcoming_earnings = []
    if not events_data:
        upcoming_earnings = await _load_upcoming_earnings(
            db,
            tickers=[holding.ticker for holding in holdings],
            now=now,
            upcoming_window=upcoming_window,
        )

    concentration_warnings = _concentration_warning(holdings)

    observations = {
        "concentration_warnings": concentration_warnings,
        "stale_theses": stale_theses,
        "missing_theses": missing_theses,
        "stable_holdings": stable_holdings,
        "coverage_note": coverage_note,
    }
    alert_events_data = [event for event in events_data if event.get("verdict") != "supports"]
    supporting_events_data = [event for event in events_data if event.get("verdict") == "supports"]
    # Distinct holdings with alert-shaped events — rendered as "evidence came
    # in", never as "needs review" on its own.
    evidence_holdings = len({
        e.get("holding_id") or e.get("ticker")
        for e in alert_events_data
    })
    headline = _digest_headline(
        reasons_flagged,
        len(stale_theses),
        len(missing_theses),
        len(stable_holdings),
        evidence_count=evidence_holdings,
        period=period,
    )
    _stale_nudge_item = max(
        [item for item in holdings_with_theses if item.get("why_own_it") and item.get("reason_age_days", 0) >= 90],
        key=lambda item: item["reason_age_days"],
        default=None,
    )
    subject = _digest_subject(
        reasons_flagged,
        len(stable_holdings),
        upcoming_earnings=upcoming_earnings or None,
        oldest_stale_name=_stale_nudge_item["name"] if _stale_nudge_item else None,
        oldest_stale_days=_stale_nudge_item["reason_age_days"] if _stale_nudge_item else None,
        missing_count=len(missing_theses),
        evidence_count=evidence_holdings,
        period=period,
    )
    receipt = coverage_note or _monitoring_receipt(
        len(thesis_by_holding),
        len(alert_events_data),
        len(stable_holdings),
        supporting_count=len(supporting_events_data),
        upcoming_earnings_count=len(upcoming_earnings),
        investor_profile=investor_profile,
    )
    quiet_nudge = None
    if not coverage_note and reasons_flagged and not alert_events_data:
        receipt = f"No new warnings {period}. Earlier evidence still needs a decision."
    elif not events_data and not coverage_note:
        quiet_nudge = _oldest_reason_nudge(holdings_with_theses, investor_profile=investor_profile)
    next_earnings = upcoming_earnings[0] if upcoming_earnings else None

    # Reviewed-this-week block: items the LLM relevance filter looked at and
    # ruled out. Only meaningful with claims/decompositions, so silently absent
    # when the pipeline hasn't produced any drops. Curation dedupes and picks
    # the strongest 1-2 items, one per holding, skipping tickers already
    # covered by a live alert.
    ticker_by_thesis = {
        str(item["thesis_id"]): item["ticker"]
        for item in holdings_with_theses
        if item.get("thesis_id") and item.get("ticker")
    }
    holding_id_by_thesis = {
        str(item["thesis_id"]): uuid.UUID(item["holding_id"])
        for item in holdings_with_theses
        if item.get("thesis_id") and item.get("holding_id")
    }
    # These two shared readers use closed intervals. Pass the first timestamp
    # after the prior cutoff so their windows also implement (start, end].
    first_included = period_start + datetime.resolution
    raw_reviewed_drops = await load_reviewed_but_dropped(
        db,
        thesis_ids=thesis_ids,
        ticker_by_thesis=ticker_by_thesis,
        holding_id_by_thesis=holding_id_by_thesis,
        period_start=first_included,
        period_end=period_end,
    )
    reviewed_drops = curate_reviewed_but_dropped(
        raw_reviewed_drops,
        holdings_covered={e["ticker"] for e in events_data},
    )

    if send_email and update_streak and (alert_events_data or reasons_flagged or not coverage_note):
        quiet_streak = _update_quiet_streak(user, has_events=bool(alert_events_data or reasons_flagged))
    else:
        prefs = user.preferences or {}
        quiet_streak = prefs.get("consecutive_quiet_weeks", 0)

    # Decision mirror — the week's reads + open conviction bets.
    from app.services.decision_mirror import get_mirror_for_digest

    mirror = await get_mirror_for_digest(
        db, user_id, period_start=first_included, period_end=period_end, now=now
    )

    if updated and not reasons_flagged:
        headline = research_summary
        subject = research_summary
    elif incomplete and not reasons_flagged:
        headline = coverage_note
        subject = coverage_note.removesuffix(".")

    summary_points = _digest_summary_points(
        events_data, observations, next_earnings, open_loops=digest_open_loops, investor_profile=investor_profile,
    )
    if preview:
        summary_points.insert(1 if reasons_flagged else 0, preview)

    html_content = _render_digest_html(
        holdings_with_theses=holdings_with_theses,
        events_data=events_data,
        open_loops=digest_open_loops,
        action_queue=action_queue,
        observations=observations,
        headline=headline,
        monitoring_receipt=receipt,
        quiet_nudge=quiet_nudge,
        upcoming_earnings=upcoming_earnings if not events_data else None,
        investor_profile=investor_profile,
        mirror=mirror,
        reviewed_but_dropped=reviewed_drops,
        now=now,
        filing_updates=(_section_label(research_summary if reasons_flagged else section) + research_html)
        if updated else "",
        review_first=bool(reasons_flagged),
        period=period,
    )

    html_content += _story_html(story)
    if (follows or ideas) and not updated:
        html_content += _section_label(section) + f"<p>{research_summary}</p>" + research_html

    digest = Digest(
        user_id=user.id,
        period_start=period_start,
        period_end=period_end,
        content={
            **research_content,
            "html": html_content,
            "digest_mode": (
                "events" if alert_events_data or reasons_flagged else "filing_updates" if updated
                else "incomplete_check" if coverage_note else "quiet_week"
            ),
            "subject_line": subject,
            "events_count": len(events_data),
            "holdings_count": len(holdings),
            "stable_holdings_count": len(stable_holdings),
            "headline": headline,
            "summary_points": summary_points,
            "missing_theses_count": len(missing_theses),
            "stale_theses_count": len(stale_theses),
            "open_loops_count": len(open_loops),
            "open_loops": digest_open_loops,
            "action_queue": action_queue,
            "next_action": action_queue[0] if action_queue else None,
            "concentration_warning": concentration_warnings,
            "monitoring_receipt": receipt,
            "quiet_nudge": quiet_nudge,
            "consecutive_quiet_weeks": quiet_streak,
            "next_earnings": next_earnings,
            "investor_profile": investor_profile,
            "decision_mirror": mirror,
            "reviewed_but_dropped": reviewed_drops,
            "held_up_events": [
                {
                    "ticker": event.get("ticker"),
                    "title": event.get("title"),
                    "evidence_summary": event.get("evidence_summary"),
                    "ai_analysis": event.get("ai_analysis"),
                    "severity": event.get("severity"),
                    "event_type": event.get("event_type"),
                    "signal_status_text": event.get("signal_status_text"),
                }
                for event in _pick_held_up_events(events_data)
            ],
        },
        status="pending",
    )
    db.add(digest)
    await db.flush()

    # A preview must not replace the event links of a queued or sent digest.
    if send_email:
        for event in events:
            event.included_in_digest_id = digest.id

    return await _queue_digest(db, user, digest, send_email=send_email, follows=follows, ideas=ideas)


async def _queue_digest(db, user, digest, *, send_email, follows, ideas):
    html_content = digest.content["html"]
    subject = digest.content["subject_line"]
    headline = digest.content["headline"]

    if html_content and send_email:
        if digest.content.get("action_queue") and any(
            loop["loop_type"] == "claim_review" for loop in digest.content["open_loops"]
        ):
            # Keep the decision first. Only include comparisons that will
            # count as delivered, not the rest of the weekly report.
            report = f"{settings.frontend_url.rstrip('/')}/digests/{digest.id}"
            filing_count = digest.content["following_updated_count"]
            filing_note = f" · {filing_count} filing update{'s' if filing_count != 1 else ''}" if filing_count else ""
            comparisons = ""
            if filing_count:
                _, _, comparisons = render_following(follows, ideas=ideas, alerts=True, now=digest.period_end)
            html_content = (
                f'<h2>{escape(headline)}</h2>'
                + _render_action_queue(digest.content["action_queue"])
                + f'<p>{escape(digest.content["monitoring_receipt"])}</p>'
                + f'<a href="{escape(report)}" style="color:{_DZ["accent_deep"]};">'
                + f'Open the full report{filing_note} &rarr;</a>'
                + comparisons
            )
        await enqueue_email(
            db, kind="digest", user_id=user.id, key=f"digest:{digest.id}", digest_id=digest.id,
            payload={
                "subject": subject,
                "research": digest_receipt(follows, ideas, now=digest.period_end),
                "html": _wrap_email_shell(html_content, headline=headline, preheader=subject),
            },
        )
    elif html_content:
        # Persisted for in-app viewing without sending an email.
        digest.status = "ready"
    else:
        digest.status = "failed"

    return digest


async def _build_and_send(user_id: uuid.UUID, *, now: datetime, first: bool = False, session_factory=None) -> bool | None:
    """Return None when skipped, otherwise the result of the first delivery attempt."""
    factory = session_factory or async_session
    async with factory() as db:
        # Both entry points serialize the eligibility check and insert. There is
        # no network I/O inside this transaction; rollback also releases the claim.
        key = f"digest:{user_id}"
        token = await acquire_lease(db, key, now=now, ttl=timedelta(minutes=5))
        if token is None:
            return None
        user = await db.get(User, user_id)
        if user is None:
            return None
        window = await delivery_window(db, user, now)
        if window is None or (not first and window.eligible_at > now):
            return None
        if first:
            existing = await db.scalar(select(Digest.id).where(
                Digest.user_id == user_id,
                Digest.status == "sent",
                Digest.content["digest_mode"].as_string().is_distinct_from("following"),
            ).limit(1))
            if existing is not None:
                return None

        digest = await build_and_persist_user_digest(
            db, user, now=now, period_start=window.period_start, period_end=now,
            send_email=True, update_streak=not first,
        )
        if digest is None:
            return None
        outbox_id = await db.scalar(select(EmailOutbox.id).where(EmailOutbox.key == f"digest:{digest.id}"))
        await release_lease(db, key, token)
        await db.commit()

    return outbox_id is not None and await deliver_email(factory, outbox_id)


async def run_digest_builder(*, now: datetime | None = None) -> dict:
    now = _normalize_datetime(now or datetime.now(timezone.utc))
    async with async_session() as db:
        user_ids = list(await db.scalars(select(User.id)))

    sent = skipped = failed = 0
    for user_id in user_ids:
        try:
            delivered = await _build_and_send(user_id, now=now)
            if delivered is None:
                skipped += 1
            elif delivered:
                sent += 1
            else:
                failed += 1
        except Exception:
            failed += 1
            logger.exception("Digest build or delivery failed for user %s", user_id)

    status = "ok" if not failed else "partial" if sent else "error"
    logger.info("Digest builder %s: %d sent, %d skipped, %d failed", status, sent, skipped, failed)
    return {"status": status, "sent": sent, "skipped": skipped, "failed": failed}


async def build_first_digest_for_user(user_id: uuid.UUID, *, session_factory=None) -> None:
    """Queue the first portfolio digest after onboarding's first monitoring pulse."""
    try:
        await _build_and_send(user_id, now=datetime.now(timezone.utc), first=True, session_factory=session_factory)
    except Exception:
        if session_factory is not None:
            raise
        logger.exception("First digest build failed for user %s", user_id)
