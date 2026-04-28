import email
import re
import logging
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from datetime import datetime
from html.parser import HTMLParser

from .models import EmailMessage, Attachment

logger = logging.getLogger(__name__)

_CHARSET_FALLBACKS = ["utf-8", "gbk", "gb2312", "gb18030", "big5", "latin-1"]


class _HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, data):
        self.text.append(data)

    def get_text(self) -> str:
        return " ".join(self.text)


def _strip_html(html: str) -> str:
    s = _HTMLStripper()
    s.feed(html)
    return s.get_text()


def _decode_str(value, default_charset="utf-8") -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, bytes):
        for charset in _CHARSET_FALLBACKS:
            try:
                return value.decode(charset)
            except (UnicodeDecodeError, LookupError):
                continue
        return value.decode("utf-8", errors="replace")
    return str(value)


def _decode_header_value(header_value) -> str:
    if header_value is None:
        return ""
    try:
        parts = decode_header(header_value)
        result = []
        for part, charset in parts:
            if isinstance(part, bytes):
                if charset:
                    try:
                        result.append(part.decode(charset))
                    except (UnicodeDecodeError, LookupError):
                        result.append(part.decode("utf-8", errors="replace"))
                else:
                    result.append(_decode_str(part))
            else:
                result.append(part)
        return " ".join(result)
    except Exception:
        if isinstance(header_value, bytes):
            return _decode_str(header_value)
        return str(header_value)


def _extract_sender_name(sender_full: str) -> tuple[str, str]:
    match = re.match(r'(?:"?([^"]*)"?\s*)?<?([^>]+)>?', sender_full.strip())
    if match:
        return match.group(2) or "", match.group(1) or ""
    return sender_full, ""


def _get_body(msg) -> tuple[str, str]:
    text_parts = []
    html_parts = []

    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            disp = part.get("Content-Disposition", "")
            if "attachment" in disp:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            text = _decode_str(payload, charset)
            if ct == "text/plain":
                text_parts.append(text)
            elif ct == "text/html":
                html_parts.append(text)
    else:
        ct = msg.get_content_type()
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            text = _decode_str(payload, charset)
            if ct == "text/plain":
                text_parts.append(text)
            elif ct == "text/html":
                html_parts.append(text)

    body_text = "\n".join(text_parts) if text_parts else _strip_html(" ".join(html_parts))
    body_html = " ".join(html_parts)
    return body_text, body_html


def _extract_attachments(msg) -> list[Attachment]:
    attachments = []
    for idx, part in enumerate(msg.walk()):
        disp = part.get("Content-Disposition", "")
        if "attachment" not in disp and not part.get_filename():
            continue
        filename = _decode_header_value(part.get_filename() or f"attachment_{idx}")
        attachments.append(Attachment(
            filename=filename,
            content_type=part.get_content_type(),
            size_bytes=len(part.get_payload(decode=True) or b""),
            part_index=idx,
            content_id=part.get("Content-ID", "").strip("<>"),
        ))
    return attachments


def parse_raw_email(raw_bytes: bytes, uid: str = "") -> EmailMessage:
    msg = email.message_from_bytes(raw_bytes, policy=email.policy.compat32)

    subject = _decode_header_value(msg.get("Subject", ""))
    sender_full = _decode_header_value(msg.get("From", ""))
    sender_email, sender_name = _extract_sender_name(sender_full)

    date_str = msg.get("Date")
    date = None
    if date_str:
        try:
            date = parsedate_to_datetime(date_str)
        except Exception:
            pass
    if date is None:
        date = datetime.now()

    body_text, body_html = _get_body(msg)
    attachments = _extract_attachments(msg)

    return EmailMessage(
        uid=uid,
        subject=subject,
        sender=sender_email or sender_full,
        sender_name=sender_name,
        date=date,
        body_text=body_text,
        body_html=body_html,
        attachments=attachments,
        raw_size=len(raw_bytes),
    )
