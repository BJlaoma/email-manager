"""Email Manager - Batch email attachment download, filtering, scoring, and Excel export. Supports QQ, Gmail, 163, Outlook and more."""

from .models import EmailMessage, Attachment, ScoredEmail, ScoringRule
from .config import load_config, save_config
from .imap_client import IMAPClient
from .email_parser import parse_raw_email
from .filters import filter_emails
from .attachments import download_attachments
from .scoring import ScoringEngine
from .exporter import export_to_excel
