import re
import logging
from datetime import datetime
from typing import Optional

from .models import EmailMessage

logger = logging.getLogger(__name__)


def match_regex(email: EmailMessage, subject_pat: str = "", sender_pat: str = "",
                body_pat: str = "") -> bool:
    if subject_pat:
        try:
            if not re.search(subject_pat, email.subject, re.IGNORECASE):
                return False
        except re.error as e:
            logger.warning("Invalid subject regex '%s': %s", subject_pat, e)
            return False
    if sender_pat:
        try:
            if not re.search(sender_pat, email.sender, re.IGNORECASE):
                return False
        except re.error as e:
            logger.warning("Invalid sender regex '%s': %s", sender_pat, e)
            return False
    if body_pat:
        try:
            if not re.search(body_pat, email.body_text, re.IGNORECASE):
                return False
        except re.error as e:
            logger.warning("Invalid body regex '%s': %s", body_pat, e)
            return False
    return True


def match_date_range(email: EmailMessage, since: Optional[datetime] = None,
                     before: Optional[datetime] = None) -> bool:
    if email.date is None:
        return True
    if since and email.date < since:
        return False
    if before and email.date > before:
        return False
    return True


def filter_emails(emails: list[EmailMessage],
                  subject_pat: str = "",
                  sender_pat: str = "",
                  body_pat: str = "",
                  since: Optional[datetime] = None,
                  before: Optional[datetime] = None,
                  ) -> list[EmailMessage]:
    result = []
    for email in emails:
        if not match_regex(email, subject_pat, sender_pat, body_pat):
            continue
        if not match_date_range(email, since, before):
            continue
        result.append(email)
    logger.info("Filtered %d -> %d emails", len(emails), len(result))
    return result
