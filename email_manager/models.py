from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Attachment:
    filename: str
    content_type: str
    size_bytes: int
    part_index: int
    content_id: str = ""


@dataclass
class EmailMessage:
    uid: str
    subject: str
    sender: str
    sender_name: str
    date: Optional[datetime]
    body_text: str
    body_html: str
    attachments: list[Attachment] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    raw_size: int = 0
    saved_paths: list[str] = field(default_factory=list)


@dataclass
class ScoringRule:
    name: str
    type: str
    match_field: str = ""
    score: float = 0.0
    required: bool = False
    config: dict = field(default_factory=dict)


@dataclass
class ScoredEmail:
    email: EmailMessage
    scores: dict[str, float] = field(default_factory=dict)
    total_score: float = 0.0
    details: dict[str, str] = field(default_factory=dict)
