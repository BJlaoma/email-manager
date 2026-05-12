import email
import email.policy
import hashlib
import logging
import os
import re
from pathlib import Path
from typing import Optional

from .imap_client import IMAPClient
from .models import EmailMessage

logger = logging.getLogger(__name__)


def _sanitize_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    return name.strip()


def _compute_hash(filepath: str, algorithm: str = "sha256") -> str:
    h = hashlib.new(algorithm)
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _get_output_dir(base_dir: str, email_date, subdir_by_date: bool) -> Path:
    if subdir_by_date and email_date:
        sub = email_date.strftime("%Y-%m")
        return Path(base_dir) / sub
    return Path(base_dir)


def download_attachments(
    client: IMAPClient,
    emails: list[EmailMessage],
    output_dir: str = "./downloads",
    allowed_extensions: list[str] | None = None,
    dedup_by_hash: bool = True,
    max_size_mb: float = 500,
    subdir_by_date: bool = True,
) -> list[EmailMessage]:
    seen_hashes: set[str] = set()
    max_bytes = int(max_size_mb * 1024 * 1024)

    for email_msg in emails:
        try:
            raw = client.fetch_raw(email_msg.uid)
            msg = email.message_from_bytes(raw, policy=email.policy.compat32)
            out_path = _get_output_dir(output_dir, email_msg.date, subdir_by_date)
            out_path.mkdir(parents=True, exist_ok=True)

            saved = []
            for att in email_msg.attachments:
                # QQ 超大附件是下载链接，不在 MIME 中，跳过 IMAP 下载
                if att.part_index == -1:
                    logger.debug("Skipping QQ large attachment: %s (web link)", att.filename)
                    continue
                if att.size_bytes > max_bytes:
                    logger.warning("Skipping %s: too large (%d bytes)", att.filename, att.size_bytes)
                    continue
                if allowed_extensions:
                    ext = os.path.splitext(att.filename)[1].lower()
                    if ext not in allowed_extensions:
                        logger.debug("Skipping %s: extension %s not allowed", att.filename, ext)
                        continue

                part = None
                for p in msg.walk():
                    if p.get_content_type() == att.content_type and p.get_filename() == att.filename:
                        part = p
                        break
                if part is None:
                    for p in msg.walk():
                        disp = p.get("Content-Disposition", "")
                        if "attachment" in disp:
                            fname = p.get_filename()
                            if fname == att.filename:
                                part = p
                                break

                if part is None:
                    logger.warning("Could not find MIME part for %s", att.filename)
                    continue

                payload = part.get_payload(decode=True)
                if not payload:
                    continue

                safe_name = _sanitize_filename(att.filename)
                filepath = out_path / safe_name
                counter = 1
                while filepath.exists():
                    stem, ext = os.path.splitext(safe_name)
                    filepath = out_path / f"{stem}_{counter}{ext}"
                    counter += 1

                with open(filepath, "wb") as f:
                    f.write(payload)

                if dedup_by_hash:
                    h = hashlib.sha256(payload).hexdigest()
                    if h in seen_hashes:
                        os.remove(filepath)
                        logger.debug("Dedup: removed duplicate %s", filepath)
                        continue
                    seen_hashes.add(h)

                saved.append(str(filepath))

            email_msg.saved_paths = saved
            if saved:
                logger.info("Downloaded %d attachments for UID %s to %s", len(saved), email_msg.uid, out_path)

        except Exception as e:
            logger.error("Failed to download attachments for UID %s: %s", email_msg.uid, e)

    return emails


def download_attachment_by_uid(
    client: IMAPClient,
    email_msg: EmailMessage,
    output_dir: str = "./downloads",
    allowed_extensions: list[str] | None = None,
    dedup_by_hash: bool = True,
    max_size_mb: float = 500,
    subdir_by_date: bool = True,
) -> EmailMessage:
    return download_attachments(
        client, [email_msg], output_dir, allowed_extensions,
        dedup_by_hash, max_size_mb, subdir_by_date
    )[0]
