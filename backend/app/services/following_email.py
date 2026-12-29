"""Filing comparisons for Following emails. No price, thesis or AI inference."""
from datetime import date
from hashlib import sha256
from html import escape
from itertools import groupby
from urllib.parse import quote

from app.config import settings
from app.services.email import _email_shell, _send_email_via_resend
from app.services.evidence_alert import safe_source_url


def _same(left, right):
    return left and right and left["period_end"] == right["period_end"] and left["value"] == right["value"]


def changes(row, *, alerts=False):
    """Match the unread feed. A successful alert must not clear the user's review."""
    cursor = row.notified or row.reviewed
    return [
        (old, new)
        for old, new, sent in zip(row.reviewed, row.verified_latest, cursor, strict=True)
        if new and not _same(old, new) and (not alerts or not _same(sent, new))
    ]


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


def render_following(rows, *, alerts=False):
    """Use the same figures and company link in the alert, email digest and archive."""
    base = settings.frontend_url.rstrip("/")
    entries = [(row, changes(row, alerts=alerts)) for row in rows]
    entries.sort(key=lambda entry: not entry[1])
    updated = [row.ticker for row, pairs in entries if pairs]
    preview = None
    if updated:
        prior, latest = entries[0][1][0]
        value, period = _figure_text(latest, prior)
        preview = f"{updated[0]} · {value} ({period})"
    parts = []
    skipped = 0
    for index, (row, pairs) in enumerate(entries):
        if not pairs and alerts:
            continue
        # Don't bury changes under unchanged figures. Keep gaps in coverage visible.
        latest = row.verified_latest
        if not pairs and (updated or index >= 3) and all(latest):
            skipped += 1
            continue
        ticker = escape(row.ticker)
        href = escape(f"{base}/research?company={quote(row.ticker, safe='')}")
        parts.append(
            f'<div style="padding:16px 0;border-top:1px solid #C8BBA8">'
            f'<a style="color:#174D31;font-weight:600" href="{href}">{ticker} · {escape(row.company_name)} &rarr;</a>'
        )
        if pairs:
            parts.extend(_figure(new, old) for old, new in pairs)
        else:
            parts.extend(_figure(item) for item in latest if item)
        if not alerts:
            for question, item in zip(row.questions, latest, strict=True):
                if item is None:
                    parts.append(f'<p>No comparable figure for {escape(question["label"])}.</p>')
            parts.append(f'<small>Last checked {row.checked_at:%d %b %Y}</small>')
        parts.append("</div>")
    if skipped:
        noun = "company has" if skipped == 1 else "companies have"
        parts.append(f'<p>{skipped} other {noun} no unread updates. '
                     f'<a style="color:#174D31" href="{escape(base)}/research">View all figures</a></p>')
    return updated, preview, "".join(parts)


def _render_ideas(ideas):
    """The alert query orders comparisons by idea and ticker for stable retries."""
    base = settings.frontend_url.rstrip("/")
    parts = []
    for (idea_id, title), group in groupby(ideas, key=lambda pair: (pair[0].idea_id, pair[1])):
        href = escape(f"{base}/research/ideas?id={idea_id}")
        parts.append(
            '<div style="padding:16px 0;border-top:1px solid #C8BBA8">'
            f'<a style="color:#174D31;font-weight:600" href="{href}">Idea: {escape(title)} &rarr;</a>'
        )
        for track, _ in group:
            parts.append(f'<p><strong>{escape(track.ticker)}</strong></p>')
            parts.append(_figure(track.latest, track.reviewed))
        parts.append("</div>")
    return "".join(parts)


async def send_following_alert(user, rows, *, ideas=()):
    tickers, _, html = render_following(rows, alerts=True)
    if not tickers and not ideas:
        return False
    if ideas:
        html += _render_ideas(ideas)
        subject = "New filing figures for your companies and ideas" if tickers else "New filing figures for your tracked ideas"
    else:
        count = len(tickers)
        subject = f"{tickers[0]}: new filing figures" if count == 1 else f"New figures for {count} companies you follow"
    url = escape(settings.frontend_url.rstrip("/") + "/settings#following-emails")
    body = (f'<h2>{escape(subject)}</h2>{html}'
            f'<p><a href="{url}" style="color:#174D31">Manage Following emails</a></p>')
    message = _email_shell("Following", "#174D31", "#174D31", body)
    key = sha256(f"{user.id}:{message}".encode()).hexdigest()
    return await _send_email_via_resend(
        "penKeep <alerts@penkeep.io>", user.email, subject, message,
        idempotency_key="following/" + key,
    )
