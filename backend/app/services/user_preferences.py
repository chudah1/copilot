from typing import Literal, get_args

from pydantic import BaseModel, Field, field_validator

from app.models.user import User
from app.services.display_currency import (
    DEFAULT_PORTFOLIO_CURRENCY,
    normalize_portfolio_currency,
)

VALID_FREQUENCIES = {"weekly", "fortnightly", "monthly", "none"}
VALID_DAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
VALID_SENSITIVITIES = {"all", "thesis_breaking_only"}
StoryTopic = Literal["Subscriptions", "Retail", "Technology", "Payments"]
IdeaEmail = Literal["app", "changes", "digest"]


def _normalize_bool(value, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off", ""}:
            return False
    return default


class UserPreferences(BaseModel):
    display_name: str = ""
    story_topics: list[StoryTopic] = Field(default_factory=list, max_length=4)
    digest_frequency: str = "weekly"
    digest_day: str = "sunday"
    digest_time: str = "17:00"
    earnings_alerts: bool = True
    following_alerts: bool = False
    following_digest: bool = False
    idea_email: IdeaEmail = "app"
    quarterly_review_reminders: bool = True
    email_enabled: bool = True
    notification_sensitivity: str = "all"
    portfolio_currency: str = DEFAULT_PORTFOLIO_CURRENCY

    @property
    def idea_delivery(self) -> IdeaEmail:
        if not self.email_enabled or (self.idea_email == "digest" and self.digest_frequency == "none"):
            return "app"
        return self.idea_email

    @property
    def company_alerts_enabled(self) -> bool:
        return self.email_enabled and self.following_alerts

    @property
    def company_digest_enabled(self) -> bool:
        return self.email_enabled and self.following_digest and self.digest_frequency != "none"

    @field_validator("story_topics")
    @classmethod
    def unique_topics(cls, values: list[StoryTopic]) -> list[StoryTopic]:
        return list(dict.fromkeys(values))

    @field_validator("display_name")
    @classmethod
    def validate_display_name(cls, v: str) -> str:
        return v.strip()[:40]

    @field_validator("digest_frequency")
    @classmethod
    def validate_frequency(cls, v: str) -> str:
        return v if v in VALID_FREQUENCIES else "weekly"

    @field_validator("digest_day")
    @classmethod
    def validate_day(cls, v: str) -> str:
        return v.lower() if v.lower() in VALID_DAYS else "sunday"

    @field_validator("digest_time")
    @classmethod
    def validate_time(cls, v: str) -> str:
        parts = v.split(":")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            h, m = int(parts[0]), int(parts[1])
            if 0 <= h <= 23 and 0 <= m <= 59:
                return f"{h:02d}:{m:02d}"
        return "17:00"

    @field_validator("notification_sensitivity")
    @classmethod
    def validate_sensitivity(cls, v: str) -> str:
        return v if v in VALID_SENSITIVITIES else "all"

    @field_validator("portfolio_currency", mode="before")
    @classmethod
    def validate_portfolio_currency(cls, v: object) -> str:
        return normalize_portfolio_currency(v)


def get_user_prefs(user: User) -> UserPreferences:
    """Return normalized preferences for a user, applying defaults for missing keys."""
    raw = user.preferences or {}
    stored_name = raw.get("display_name")
    topics = raw.get("story_topics")
    alerts = _normalize_bool(raw.get("following_alerts"), default=False)
    # Only the original combined alert carried consent to email tracked ideas.
    idea_email = raw.get("idea_email", "changes" if alerts else "app")
    return UserPreferences(
        display_name=stored_name if isinstance(stored_name, str) else "",
        story_topics=[t for t in get_args(StoryTopic) if isinstance(topics, list) and t in topics],
        digest_frequency=raw.get("digest_frequency", "weekly"),
        digest_day=raw.get("digest_day", "sunday"),
        digest_time=raw.get("digest_time", "17:00"),
        earnings_alerts=_normalize_bool(raw.get("earnings_alerts"), default=True),
        following_alerts=alerts,
        following_digest=_normalize_bool(raw.get("following_digest"), default=False),
        idea_email=idea_email if idea_email in get_args(IdeaEmail) else "app",
        quarterly_review_reminders=_normalize_bool(raw.get("quarterly_review_reminders"), default=True),
        email_enabled=_normalize_bool(raw.get("email_enabled"), default=True),
        notification_sensitivity=raw.get("notification_sensitivity", "all"),
        portfolio_currency=raw.get("portfolio_currency", DEFAULT_PORTFOLIO_CURRENCY),
    )
