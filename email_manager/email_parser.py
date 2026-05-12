import email
import email.policy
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


# QQ 邮箱超大附件下载链接（新旧两种格式）
_QQ_FTN_LINK = re.compile(
    r"https?://(mail|exmail|wx\.mail)\.qq\.com/"
    r"(cgi-bin/ftnExs_download|ftn/download)\?[^\s\"'<>）)]+"
)
# 新版 QQ 邮箱 title 属性: 文件大小：3.3MB
_QQ_TITLE_ATTR = re.compile(
    r"title\s*=\s*[\"']([^\"']*文件大小[^\"']*)[\"']",
    re.IGNORECASE
)
# downloadlink 属性
_QQ_DOWNLOAD_LINK_ATTR = re.compile(
    r"downloadlink\s*=\s*[\"'](https?://[^\"']+)[\"']"
)
# 新版 QQ 邮箱 ftn/download 链接 (在 href 中)
_QQ_HREF_FTN = re.compile(
    r"href\s*=\s*[\"'](https?://wx\.mail\.qq\.com/ftn/download\?[^\"']+)[\"']"
)
# 文件大小提取
_QQ_SIZE_IN_TITLE = re.compile(r"文件大小[：:]\s*([\d.]+)\s*([KMGTkmgt])")
# 旧格式文件名行: "文件.zip (155.52M, ...到期)" 或 "文件.zip (155.52M)"
_QQ_LARGE_FILE_LINE = re.compile(
    r"([^\s()]{2,80})\s*[(（]\s*([\d.]+)\s*([KMGTkmgt])"
)


def _extract_qq_large_attachments(body: str) -> list[Attachment]:
    """从正文中提取 QQ 邮箱超大附件下载链接"""
    attachments = []
    seen_urls: set[str] = set()

    # 方法 1: 新版 QQ 邮箱 — 搜索 title 属性含"文件大小"的项
    for title_match in _QQ_TITLE_ATTR.finditer(body):
        title_text = title_match.group(1)
        # 解码 HTML 实体
        title_text = title_text.replace("&#10;", "\n").replace("&#13;", "\r")
        title_text = re.sub(r'&#\d+;', '', title_text)
        # 文件名 = title 开头直到换行符
        first_line = title_text.split("\n")[0].strip()
        filename = first_line if first_line else ""
        # 文件大小
        size_bytes = 0
        size_match = _QQ_SIZE_IN_TITLE.search(title_text)
        if size_match:
            size_val = float(size_match.group(1))
            size_unit = size_match.group(2).upper()
            multipliers = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}
            size_bytes = int(size_val * multipliers.get(size_unit, 1))

        # 在 title 附近 2000 字符范围内找下载链接
        ctx_start = max(0, title_match.start() - 2000)
        ctx_end = min(len(body), title_match.end() + 2000)
        context = body[ctx_start:ctx_end]

        url = ""
        # 优先 downloadlink 属性
        dl = _QQ_DOWNLOAD_LINK_ATTR.search(context)
        if dl:
            url = dl.group(1)
        else:
            # 其次 href 中的 ftn/download 链接
            href = _QQ_HREF_FTN.search(context)
            if href:
                url = href.group(1)

        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)

        if not filename:
            filename = f"超大附件_{len(seen_urls) + 1}"

        attachments.append(Attachment(
            filename=filename,
            content_type=_guess_mime(filename),
            size_bytes=size_bytes,
            part_index=-1,
            content_id=url,
        ))

    # 方法 2: 旧版 QQ 邮箱 — 搜索 ftnExs_download / ftn/download 链接
    for match in _QQ_FTN_LINK.finditer(body):
        url = match.group(0)
        url = re.sub(r'[）);;,.，。】]*$', '', url)

        if url in seen_urls:
            continue
        seen_urls.add(url)

        context_start = max(0, match.start() - 800)
        context_end = min(len(body), match.end() + 300)
        context = body[context_start:context_end]

        filename = ""
        size_bytes = 0

        file_matches = list(_QQ_LARGE_FILE_LINE.finditer(context))
        if file_matches:
            link_pos_in_ctx = match.start() - context_start
            nearest = min(file_matches, key=lambda m: abs(m.start() - link_pos_in_ctx))
            raw_name = nearest.group(1).strip()
            raw_name = re.sub(r'<[^>]+>', '', raw_name)
            raw_name = re.sub(r'&[a-z]+;', '', raw_name)
            if '/' in raw_name:
                raw_name = raw_name.rsplit('/', 1)[-1]
            if '\\' in raw_name:
                raw_name = raw_name.rsplit('\\', 1)[-1]
            filename = raw_name.strip()
            size_val = float(nearest.group(2))
            size_unit = nearest.group(3).upper()
            multipliers = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}
            size_bytes = int(size_val * multipliers.get(size_unit, 1))

        if not filename:
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(url)
            params = parse_qs(parsed.query)
            fid = params.get("fid", [""])[0]
            if fid:
                raw = fid.rsplit("/", 1)[-1] if "/" in fid else fid
                raw = re.sub(r'<[^>]+>', '', raw)
                filename = raw.strip()

        if not filename:
            filename = f"超大附件_{len(seen_urls)}"

        attachments.append(Attachment(
            filename=filename,
            content_type=_guess_mime(filename),
            size_bytes=size_bytes,
            part_index=-1,
            content_id=url,
        ))

    return attachments


def _guess_mime(filename: str) -> str:
    import mimetypes
    mime, _ = mimetypes.guess_type(filename)
    return mime or "application/octet-stream"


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
            if date and date.tzinfo is not None:
                date = date.replace(tzinfo=None)
        except Exception:
            pass
    if date is None:
        date = datetime.now()

    body_text, body_html = _get_body(msg)
    attachments = _extract_attachments(msg)
    # QQ 邮箱超大附件：正文中的下载链接（在 text + html 以及原始 MIME 中搜索）
    large_atts = _extract_qq_large_attachments(body_text + "\n" + body_html)
    if not large_atts:
        # 回退：在原始 MIME 字节中搜索（处理链接仅在 href 中的情况）
        large_atts = _extract_qq_large_attachments(raw_bytes.decode("utf-8", errors="replace"))
    attachments.extend(large_atts)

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
