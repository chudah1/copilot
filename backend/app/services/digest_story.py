"""Pick one public story using the same editorial groups as Research."""
import json
from datetime import date, timezone
from functools import cache
from pathlib import Path

from sqlalchemy import select

from app.models.digest import Digest


@cache
def _catalogue():
    return json.loads(Path(__file__).with_name("digest_stories.json").read_text(encoding="utf-8"))


def story_candidates(rows, topics, now):
    catalogue = _catalogue()
    tickers = {row.ticker for row in rows}
    familiar = {}
    for story in catalogue["stories"]:
        for company in (story, story.get("compare")):
            if company and company["ticker"] in tickers:
                familiar[story["ticker"]] = company["company"]
                break

    chosen, related, figures = [], [], []
    for story in catalogue["stories"]:
        ticker = story["ticker"]
        if story["topic"] in topics:
            chosen.append((story, "You chose " + story["topic"].lower()))
        elif ticker not in familiar:
            for a, b, angle in catalogue["connections"]:
                if ticker in (a, b):
                    name = familiar.get(b if ticker == a else a)
                    if name:
                        related.append((story, f"{angle} · You follow {name}"))
                        break
            else:
                for row in rows:
                    if any(q["key"] == story["metric"] for q in row.questions):
                        figures.append((story, f"You track {story['label'].lower()} at {row.ticker}"))
                        break

    # Same Monday boundary as weeklyChallenge(), even for Sunday deliveries.
    week = (now.astimezone(timezone.utc).date() - date(2026, 12, 14)).days // 7
    for group in (chosen, related, figures):
        if group:
            offset = week % len(group)
            for story, reason in group[offset:] + group[:offset]:
                yield {"slug": story["slug"], "title": story["title"], "reason": reason}


async def pick_digest_story(db, user_id, rows, topics, now):
    if not rows:
        return None
    candidates = story_candidates(rows, topics, now)
    first = next(candidates, None)
    if not first:
        return None
    # Fortnightly and monthly readers can otherwise see the same pick forever.
    # In-app previews and failed deliveries must not advance the rotation.
    previous = await db.scalar(
        select(Digest.content["story"]["slug"].as_string())
        .where(Digest.user_id == user_id, Digest.status == "sent")
        .order_by(Digest.period_end.desc()).limit(1)
    )
    return next(candidates, None) if first["slug"] == previous else first
