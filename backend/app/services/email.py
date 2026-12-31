import asyncio
import logging
from html import escape

import resend
from app.config import settings
from app.services.evidence_alert import EvidenceAlert, evidence_review_path

logger = logging.getLogger(__name__)

# Set once at import time; key is read from env and does not change at runtime.
if settings.resend_api_key:
    resend.api_key = settings.resend_api_key

_SERIF = "Georgia,'Times New Roman',serif"
_MONO = "'SFMono-Regular',Consolas,'Liberation Mono',Menlo,monospace"

# Brand palette
_P = "#ECE7DB"   # parchment
_C = "#F5F0E8"   # card
_I = "#161510"   # ink
_B = "#C8BBA8"   # border
_M = "#1E5C3A"   # forest green (brand)
_R = "#C1492A"   # rust — warning/danger semantics
_T = "#4A3F35"   # body text
_F = "#9A8A78"   # faint


def _email_shell(badge: str, badge_color: str, rule_color: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:{_P};font-family:{_SERIF};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{_P};">
  <tr><td align="center" style="padding:48px 16px 64px;">
    <table role="presentation" width="100%" style="max-width:560px;" cellpadding="0" cellspacing="0" border="0">
      <tr><td style="background:{rule_color};height:3px;font-size:0;line-height:0;">&nbsp;</td></tr>
      <tr><td style="background:{_C};border-left:1px solid {_B};border-right:1px solid {_B};">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
          <tr><td style="padding:28px 36px 24px;border-bottom:1px solid {_B};">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
              <td><p style="margin:0;font-family:{_MONO};font-size:11px;letter-spacing:0.22em;text-transform:uppercase;color:{_M};">penKeep</p></td>
              <td align="right"><p style="margin:0;font-family:{_MONO};font-size:10px;letter-spacing:0.16em;text-transform:uppercase;color:{badge_color};">{badge}</p></td>
            </tr></table>
          </td></tr>
          <tr><td style="padding:36px 36px 40px;">{body_html}</td></tr>
        </table>
      </td></tr>
      <tr><td style="background:{_B};height:1px;font-size:0;line-height:0;">&nbsp;</td></tr>
      <tr><td style="padding:20px 36px 0;">
        <p style="margin:0;font-family:{_MONO};font-size:11px;line-height:1.6;color:{_F};">penKeep &middot; <a href="https://penkeep.io" style="color:{_F};text-decoration:none;">penkeep.io</a></p>
      </td></tr>
    </table>
  </td></tr>
</table>
</body></html>"""


def _btn(href: str, label: str) -> str:
    return (
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0">'
        f'<tr><td style="background:{_M};">'
        f'<a href="{escape(href)}" style="display:inline-block;padding:13px 28px;font-family:{_MONO};'
        f'font-size:11px;letter-spacing:0.18em;text-transform:uppercase;color:{_C};text-decoration:none;">'
        f'{label}</a></td></tr></table>'
    )


async def _send_email_via_resend(from_addr: str, to_email: str, subject: str, html: str, *, idempotency_key: str | None = None) -> bool:
    if not settings.resend_api_key:
        logger.warning("No Resend API key configured — skipping email send")
        return False
    try:
        message = {"from": from_addr, "to": [to_email], "subject": subject, "html": html}
        if idempotency_key:
            result = await asyncio.to_thread(resend.Emails.send, message, {"idempotency_key": idempotency_key})
        else:
            result = await asyncio.to_thread(resend.Emails.send, message)
    except Exception as e:
        # Provider messages can include the recipient or sensitive message content.
        logger.error("Resend request failed (%s)", type(e).__name__)
        return False
    message_id = result.get("id") if isinstance(result, dict) else None
    if not isinstance(message_id, str) or not message_id.strip():
        logger.error("Resend did not confirm acceptance with a message ID")
        return False
    return True


async def send_digest_email(
    to_email: str, subject: str, html_content: str, *, idempotency_key: str | None = None,
) -> bool:
    return await _send_email_via_resend(
        "penKeep <digest@penkeep.io>", to_email, subject, html_content, idempotency_key=idempotency_key,
    )


async def send_onboarding_email(
    to_email: str, subject: str, html_content: str, *, idempotency_key: str | None = None,
) -> bool:
    return await _send_email_via_resend(
        "penKeep <hello@penkeep.io>", to_email, subject, html_content, idempotency_key=idempotency_key,
    )


async def send_earnings_alert_email(
    to_email: str, subject: str, html_content: str, *, idempotency_key: str | None = None,
) -> bool:
    return await _send_email_via_resend(
        "penKeep <alerts@penkeep.io>", to_email, subject, html_content, idempotency_key=idempotency_key,
    )


async def send_account_email(to_email: str, subject: str, html_content: str) -> bool:
    return await _send_email_via_resend("penKeep <noreply@penkeep.io>", to_email, subject, html_content)


def render_alert_evidence(evidence: EvidenceAlert) -> str:
    def block(label: str, value: str) -> str:
        return (
            f'<p style="margin:0 0 5px;font-family:{_MONO};font-size:10px;text-transform:uppercase;color:{_F};">{label}</p>'
            f'<p style="margin:0 0 18px;font-size:14px;line-height:1.7;color:{_T};">{escape(value).replace(chr(10), "<br>")}</p>'
        )
    return (
        block("What you wrote", evidence.claim or "The original claim was not recorded with this evidence.")
        + block("Analyst forecast (not reported results)" if evidence.forecast else "What the source says", evidence.fact)
        + (block("penKeep’s read", evidence.analysis) if evidence.analysis and evidence.analysis != evidence.fact else "")
        + (f'<p style="margin:0 0 24px;"><a href="{escape(evidence.source_url)}" style="color:{_M};">Read the source &rarr;</a></p>' if evidence.source_url else "")
    )


def build_post_earnings_email(ticker: str, name: str | None, events_created: int, evidence: EvidenceAlert | None = None) -> str:
    company = name or ticker
    position_url = escape(f"{settings.frontend_url}{evidence.review_path if evidence else evidence_review_path(ticker)}")
    signal_word = f"{events_created} signal{'s' if events_created != 1 else ''}"
    return f"""
    <div style="font-family:Georgia,serif;max-width:600px;margin:0 auto;background:#faf8f5;padding:40px 32px;">
      <p style="font-size:11px;letter-spacing:0.2em;text-transform:uppercase;color:#8b7355;font-family:monospace;margin:0 0 28px;">penKeep &middot; Post-Earnings Review</p>
      <h1 style="font-size:26px;font-weight:400;color:#2d1f0e;margin:0 0 16px;font-style:italic;line-height:1.3;">{escape(ticker)} reported — {signal_word} touched your reason</h1>
      <p style="color:#5c4a2a;font-size:15px;line-height:1.7;margin:0 0 24px;">{escape(company)} has reported earnings. We evaluated the results against your reason and found {signal_word} worth reviewing.</p>
      {render_alert_evidence(evidence) if evidence else ""}
      <a href="{position_url}" style="display:inline-block;font-family:monospace;font-size:11px;letter-spacing:0.15em;text-transform:uppercase;color:#8b4513;text-decoration:none;border:1px solid #8b4513;padding:10px 20px;">Review what changed &rarr;</a>
      <p style="margin:40px 0 0;font-size:11px;color:#b8a89a;font-family:monospace;">You're receiving this because earnings alerts are enabled. <a href="{settings.frontend_url}/settings" style="color:#8b7355;">Manage preferences</a></p>
    </div>"""


async def send_thesis_break_email(
    to_email: str, ticker: str, summary: str, *, evidence: EvidenceAlert | None = None,
    idempotency_key: str | None = None,
) -> bool:
    review_url = f"{settings.frontend_url}{evidence.review_path if evidence else evidence_review_path(ticker)}"
    if evidence:
        body = (
            f'<h1 style="font-size:24px;font-weight:normal;color:{_I};">{escape(ticker)}: a reason may be at risk</h1>'
            + render_alert_evidence(evidence)
            + '<p>Read the evidence and decide whether your original reason still holds.</p>'
            + _btn(review_url, "Review this evidence")
        )
        return await _send_email_via_resend(
            "penKeep <alerts@penkeep.io>", to_email, f"{ticker}: your thesis may be breaking",
            _email_shell("Thesis alert", _R, _R, body), idempotency_key=idempotency_key,
        )
    body = (
        f'<p style="margin:0 0 10px;font-family:{_MONO};font-size:10px;letter-spacing:0.20em;text-transform:uppercase;color:{_F};">{escape(ticker)}</p>'
        f'<h1 style="margin:0 0 20px;font-size:24px;font-weight:normal;color:{_I};line-height:1.25;">Your thesis may be breaking</h1>'
        f'<p style="margin:0 0 20px;font-size:14px;line-height:1.75;color:{_T};">A monitoring signal just contradicted a core reason you wrote for owning <strong>{escape(ticker)}</strong>:</p>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 28px;">'
        f'<tr><td style="border-left:2px solid {_R};padding:14px 18px;background:#EDE5DB;">'
        f'<p style="margin:0;font-size:14px;line-height:1.7;color:{_T};font-style:italic;">{escape(summary)}</p>'
        f'</td></tr></table>'
        f'<p style="margin:0 0 32px;font-size:14px;line-height:1.75;color:{_T};">This is the kind of change you said would matter. Now decide whether your reason still holds.</p>'
        + _btn(review_url, "Review your reason")
    )
    html = _email_shell("Thesis alert", _R, _R, body)
    return await _send_email_via_resend(
        "penKeep <alerts@penkeep.io>", to_email, f"{ticker}: your thesis may be breaking", html,
        idempotency_key=idempotency_key,
    )


async def send_thesis_warning_email(
    to_email: str, ticker: str, summary: str, *, evidence: EvidenceAlert | None = None,
    idempotency_key: str | None = None,
) -> bool:
    review_url = f"{settings.frontend_url}{evidence.review_path if evidence else evidence_review_path(ticker)}"
    if evidence:
        body = (
            f'<h1 style="font-size:24px;font-weight:normal;color:{_I};">{escape(ticker)}: new evidence to review</h1>'
            + render_alert_evidence(evidence)
            + '<p>Does this change your view? Keep your decision on record.</p>'
            + _btn(review_url, "Review this evidence")
        )
        return await _send_email_via_resend(
            "penKeep <alerts@penkeep.io>", to_email, f"{ticker}: a reason is under pressure",
            _email_shell("Evidence alert", "#B07D3A", "#B07D3A", body), idempotency_key=idempotency_key,
        )
    body = (
        f'<p style="margin:0 0 10px;font-family:{_MONO};font-size:10px;letter-spacing:0.20em;text-transform:uppercase;color:{_F};">{escape(ticker)}</p>'
        f'<h1 style="margin:0 0 20px;font-size:24px;font-weight:normal;color:{_I};line-height:1.25;">One of your reasons is under pressure</h1>'
        f'<p style="margin:0 0 20px;font-size:14px;line-height:1.75;color:{_T};">New evidence is pushing against something you wrote about <strong>{escape(ticker)}</strong>:</p>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 28px;">'
        f'<tr><td style="border-left:2px solid #B07D3A;padding:14px 18px;background:#EDE5DB;">'
        f'<p style="margin:0;font-size:14px;line-height:1.7;color:{_T};font-style:italic;">{escape(summary)}</p>'
        f'</td></tr></table>'
        f'<p style="margin:0 0 32px;font-size:14px;line-height:1.75;color:{_T};">Read the evidence and decide whether it changes your view. If it does not, say so and keep the ruling on record.</p>'
        + _btn(review_url, "Review the evidence")
    )
    html = _email_shell("Evidence alert", "#B07D3A", "#B07D3A", body)
    return await _send_email_via_resend(
        "penKeep <alerts@penkeep.io>", to_email, f"{ticker}: a reason is under pressure", html,
        idempotency_key=idempotency_key,
    )


async def send_password_reset_email(to_email: str, reset_token: str) -> bool:
    reset_url = f"{settings.frontend_url}/reset-password?token={reset_token}"
    body = (
        f'<p style="margin:0 0 10px;font-family:{_MONO};font-size:10px;letter-spacing:0.20em;text-transform:uppercase;color:{_F};">Account</p>'
        f'<h1 style="margin:0 0 20px;font-size:24px;font-weight:normal;color:{_I};line-height:1.25;">Reset your password</h1>'
        f'<p style="margin:0 0 32px;font-size:14px;line-height:1.75;color:{_T};">Click below to reset your penKeep password. This link expires in one hour. If you didn\'t request a reset, you can safely ignore this.</p>'
        + _btn(reset_url, "Reset password")
        + f'<p style="margin:24px 0 0;font-family:{_MONO};font-size:12px;line-height:1.6;color:{_F};">Or copy this link into your browser:<br><span style="color:{_M};word-break:break-all;">{escape(reset_url)}</span></p>'
    )
    html = _email_shell("Account", _F, _M, body)
    return await send_account_email(to_email, "Reset your password", html)
