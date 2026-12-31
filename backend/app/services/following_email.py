"""Filing comparisons for Following emails. No price, thesis or AI inference."""
import json
from datetime import date, timedelta
from hashlib import sha256
from html import escape
from urllib.parse import quote

from app.config import settings
from app.models.research_follow import figures_cik
from app.models.saved_research_idea import IdeaTrack
from app.services.email import _email_shell, _send_email_via_resend
from app.services.evidence_alert import safe_source_url
from app.services.issuer_identity import normalize_cik
from app.services.work_lease import acquire_lease


async def claim_delivery(db, user_id, now):
    """The daily alert and digest may be sending the very same filing."""
    key = f"filing-mail:{user_id}"
    return key, await acquire_lease(db, key, now=now, ttl=timedelta(minutes=3))


def figure_key(ticker, figure) -> tuple:
    """One filing result, independent of the question, idea and refresh date."""
    return (ticker, figures_cik([figure]), figure["key"], figure["unit"], figure["period"],
            figure["period_end"], figure["value"])


def _verified_figure(track: IdeaTrack) -> bool:
    issuer = normalize_cik(track.cik)
    return bool(issuer and track.latest and figures_cik([track.reviewed, track.latest]) == issuer)


def idea_changed(track: IdeaTrack, *, alerts=False) -> bool:
    """New dates alone aren't changes. A gap doesn't erase an unread comparison."""
    if not _verified_figure(track) or track.latest["value"] == track.reviewed["value"]:
        return False
    return not alerts or (track.failed_at is None and track.latest["value"] != track.notified["value"])


def _same(left, right):
    return left and right and left["period_end"] == right["period_end"] and left["value"] == right["value"]


def changes(row, *, alerts=False):
    """Match the unread feed. A successful alert must not clear the user's review."""
    if row.failed_at is not None:
        return []
    cursor = row.notified or row.reviewed
    return [
        (old, new)
        for old, new, sent in zip(row.reviewed, row.verified_latest, cursor, strict=True)
        if new and not _same(old, new) and (not alerts or not _same(sent, new))
    ]


def delivery_keys(rows, ideas) -> set[tuple]:
    """Capture the exact updates in an outgoing message, not every tracked figure."""
    return {
        figure_key(row.ticker, latest) for row in rows for _, latest in changes(row, alerts=True)
    } | {
        figure_key(track.ticker, track.latest) for track, _ in ideas if idea_changed(track, alerts=True)
    }


def check_unavailable(row, now):
    """Match the app's 48-hour check window, including when a refresh never ran."""
    return row.failed_at is not None or (now is not None and (
        row.checked_at is None or now - row.checked_at > timedelta(hours=48)
    ))


def digest_receipt(rows, ideas, *, now):
    """Stable, JSON-safe scope and figures, without personal notes or question text."""
    # A quiet check has no delivery keys. Still invalidate its queued summary
    # after a failure, a replacement follow or a change of baseline.
    def signature(row):
        state = [row.created_at.isoformat(), row.issuer_cik, check_unavailable(row, now),
                 [figure_key(row.ticker, f) if f else None for f in row.verified_latest],
                 [figure_key(row.ticker, f) for f in row.reviewed]]
        return sha256(json.dumps(state).encode()).hexdigest()

    return {
        "companies": {row.ticker: [] if check_unavailable(row, now) else
                      [list(key) for key in sorted(delivery_keys([row], []))] for row in rows},
        "checks": {row.ticker: signature(row) for row in rows},
        "ideas": {f"{track.idea_id}:{track.ticker}": list(figure_key(track.ticker, track.latest))
                  for track, _ in ideas if not check_unavailable(track, now) and idea_changed(track, alerts=True)},
    }


def mark_delivered(rows, ideas, keys):
    """After acceptance, advance only matching opted-in figures, never in-app reviews."""
    for row in rows:
        matched = {figure_key(row.ticker, new) for _, new in changes(row, alerts=True)} & keys
        if matched:
            row.notified = [
                new if new and figure_key(row.ticker, new) in matched else sent
                for new, sent in zip(row.verified_latest, row.notified or row.reviewed, strict=True)
            ]
    for track, _ in ideas:
        if idea_changed(track, alerts=True) and figure_key(track.ticker, track.latest) in keys:
            track.notified = track.latest


def _amount(item, *, precise=False):
    value = item["value"]
    if item["unit"] == "USD":
        if not precise:
            for divisor, suffix in [(1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")]:
                if abs(value) >= divisor:
                    return f"${value / divisor:,.2f}{suffix}"
        return f"${value:,}"
    number = str(value) if precise else f"{value:,.2f}"
    return number + ("%" if item["unit"] == "percent" else "×")


def _figure_text(item, prior=None):
    value = _amount(item)
    period = {"ttm": "12 months", "annual": "Year", "quarterly": "Quarter"}[item["period"]]
    if item["key"] in {"current_ratio", "deposits"}:
        period = "As of"
    else:
        period += " ended"
    end = date.fromisoformat(item["period_end"]).strftime("%d %b %Y")
    if prior:
        before = _amount(prior)
        if before == value and prior["value"] != item["value"]:
            before, value = _amount(prior, precise=True), _amount(item, precise=True)
        if prior["period_end"] == item["period_end"]:
            period = "Revised · " + period
        else:
            previous = date.fromisoformat(prior["period_end"]).strftime("%d %b %Y")
            period = f"{period} {previous} →"
        value = f"{before} → {value}" if prior["value"] != item["value"] else f"{value} (unchanged)"
    return f'{item["label"]}: {value}', f"{period} {end}"


def _figure(item, prior=None):
    value, period = _figure_text(item, prior)
    sources = sorted(item["sources"], key=lambda s: s["filed_at"], reverse=True)
    source = next((url for s in sources if (url := safe_source_url(s["url"]))), None)
    link = f' · <a href="{escape(source)}" style="color:#174D31">Filing</a>' if source else ""
    return (
        f'<p style="margin:10px 0;overflow-wrap:anywhere">{escape(item["question"])}<br>'
        f'<strong>{escape(value)}</strong><br>'
        f'<span style="color:#625b50;font-size:13px">{period}{link}</span></p>'
    )


def render_following(rows, *, alerts=False, ideas=(), delivery=True, now=None):
    """Render verified company/idea comparisons. In-app previews ignore the email cursor."""
    base = settings.frontend_url.rstrip("/")
    entries = [(row, [] if check_unavailable(row, now) else changes(row, alerts=alerts or delivery)) for row in rows]
    entries.sort(key=lambda entry: not entry[1])
    changed = {row.ticker: pairs[0] for row, pairs in entries if pairs}
    groups = {}
    for track, title in ideas:
        fresh = not check_unavailable(track, now) and idea_changed(track, alerts=alerts or delivery)
        if fresh:
            changed.setdefault(track.ticker, (track.reviewed, track.latest))
        if fresh or not alerts:
            groups.setdefault((track.idea_id, title), []).append((track, fresh))
    updated = list(changed)
    preview = None
    if updated:
        prior, latest = changed[updated[0]]
        value, period = _figure_text(latest, prior)
        preview = f"{updated[0]} · {value} ({period})"
    parts = []
    shown = set()

    def comparison(ticker, old, new):
        # Different starting dates or values are different comparisons, even
        # when the two research questions point to the same filing today.
        key = (figure_key(ticker, new), old["period_end"], old["value"])
        if key in shown:
            return f'<p>{escape(new["label"])} · See the comparison above.</p>'
        shown.add(key)
        return _figure(new, old)

    skipped = 0
    for index, (row, pairs) in enumerate(entries):
        if not pairs and alerts:
            continue
        # Don't bury changes under unchanged figures. Keep gaps in coverage visible.
        latest = row.verified_latest
        if not pairs and (updated or index >= 3) and all(latest) and not check_unavailable(row, now):
            skipped += 1
            continue
        ticker = escape(row.ticker)
        href = escape(f"{base}/research?company={quote(row.ticker, safe='')}")
        parts.append(
            f'<div style="padding:16px 0;border-top:1px solid #C8BBA8">'
            f'<a style="color:#174D31;font-weight:600" href="{href}">{ticker} · {escape(row.company_name)} &rarr;</a>'
        )
        if check_unavailable(row, now):
            parts.append(f'<p>We couldn’t check these figures. Last successful check: {row.checked_at:%d %b %Y}.</p></div>')
            continue
        if pairs:
            parts.extend(comparison(row.ticker, old, new) for old, new in pairs)
        elif delivery and changes(row):
            parts.append("<p>No new figures since your last update.</p>")
        else:
            parts.extend(_figure(item) for item in latest if item)
        if not alerts:
            for question, item in zip(row.questions, latest, strict=True):
                if item is None:
                    parts.append(f'<p>No comparable figure for {escape(question["label"])}.</p>')
            parts.append(f'<small>Last checked {row.checked_at:%d %b %Y}</small>')
        parts.append("</div>")
    for (idea_id, title), group in groups.items():
        href = escape(f"{base}/research/ideas?id={idea_id}")
        parts.append(
            '<div style="padding:16px 0;border-top:1px solid #C8BBA8">'
            f'<a style="color:#174D31;font-weight:600" href="{href}">Idea: {escape(title)} &rarr;</a>'
        )
        for track, fresh in group:
            parts.append(f'<p><strong>{escape(track.ticker)}</strong></p>')
            if fresh:
                parts.append(comparison(track.ticker, track.reviewed, track.latest))
            elif check_unavailable(track, now) or not _verified_figure(track):
                parts.append(f'<p>We couldn’t check this figure. Last successful check: {track.checked_at:%d %b %Y}.</p>')
            else:
                parts.append(f'<p>{escape(track.latest["label"])} · No new update.</p>')
        parts.append("</div>")
    if skipped:
        noun = "company has" if skipped == 1 else "companies have"
        parts.append(f'<p>{skipped} other {noun} no new updates. '
                     f'<a style="color:#174D31" href="{escape(base)}/research">View all figures</a></p>')
    return updated, preview, "".join(parts)


async def send_following_alert(user, rows, *, ideas=()):
    tickers, _, html = render_following(rows, alerts=True, ideas=ideas)
    if not tickers:
        return False
    if ideas:
        subject = "New filing figures for your companies and ideas" if rows else "New filing figures for your tracked ideas"
    else:
        count = len(tickers)
        subject = f"{tickers[0]}: new filing figures" if count == 1 else f"New figures for {count} companies you follow"
    section = "idea-emails" if ideas and not rows else "following-emails"
    url = escape(settings.frontend_url.rstrip("/") + f"/settings#{section}")
    link = "Manage idea emails" if ideas and not rows else "Manage Following emails"
    body = (f'<h2>{escape(subject)}</h2>{html}'
            f'<p><a href="{url}" style="color:#174D31">{link}</a></p>')
    message = _email_shell("Following", "#174D31", "#174D31", body)
    key = sha256(f"{user.id}:{message}".encode()).hexdigest()
    return await _send_email_via_resend(
        "penKeep <alerts@penkeep.io>", user.email, subject, message,
        idempotency_key="following/" + key,
    )
