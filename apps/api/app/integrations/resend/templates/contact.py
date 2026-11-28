# ruff: noqa: E501
"""Public website contact-form enquiry, delivered to the team inbox.

Every visitor-supplied value is HTML-escaped before interpolation, and the
subject is collapsed to a single short line — the visitor controls all of
it, so none of it is trusted as markup or as a header.
"""

import html

from app.integrations.resend.templates.base import render_email

_SUBJECT_PART_MAX = 60


def _one_line(value: str, *, limit: int = _SUBJECT_PART_MAX) -> str:
    collapsed = " ".join(value.split())
    return collapsed if len(collapsed) <= limit else f"{collapsed[: limit - 1]}…"


def _esc(value: str | None) -> str:
    return html.escape(value) if value else "&mdash;"


def contact_inquiry_email(
    *,
    app_url: str,
    name: str,
    email: str,
    business: str | None,
    phone: str | None,
    business_type: str | None,
    message: str,
) -> tuple[str, str]:
    who = _one_line(name)
    if business:
        who = f"{who} ({_one_line(business, limit=40)})"
    subject = f"Website enquiry: {who}"

    rows = [
        ("Name", name),
        ("Email", email),
        ("Business / ISP", business),
        ("Phone", phone),
        ("Business Type", business_type),
    ]
    table_rows = "".join(
        f'<tr><td style="padding:6px 12px 6px 0;color:#64748b;white-space:nowrap;vertical-align:top;">{label}</td>'
        f'<td style="padding:6px 0;color:#0f172a;">{_esc(value)}</td></tr>'
        for label, value in rows
    )
    # Preserve the visitor's line breaks without trusting any of their markup.
    message_html = html.escape(message).replace("\n", "<br />")

    body = f"""\
<p style="margin-top:0;"><strong>New enquiry from the website contact form.</strong>
Reply to this email to answer {_esc(name)} directly.</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="font-size:14px;margin:12px 0 20px 0;">{table_rows}</table>
<div style="padding:16px;background-color:#f8fafc;border-radius:12px;border:1px solid #eef2f7;font-size:14px;line-height:1.6;">{message_html}</div>
"""
    return subject, render_email(app_url=app_url, preheader=subject, body_html=body)
