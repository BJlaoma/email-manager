import logging
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from .models import ScoredEmail

logger = logging.getLogger(__name__)

HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
HEADER_FONT = Font(name="Microsoft YaHei", bold=True, color="FFFFFF", size=11)
HIGH_FILL = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
LOW_FILL = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
NORMAL_FONT = Font(name="Microsoft YaHei", size=10)
THIN_BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)

_DEFAULT_COLUMNS = [
    ("date", "日期"),
    ("sender_name", "发件人"),
    ("sender", "邮箱地址"),
    ("subject", "主题"),
    ("body_preview", "正文摘要"),
    ("attachment_count", "附件数"),
    ("attachment_names", "附件名称"),
    ("total_score", "总分"),
    ("score_detail", "评分详情"),
]


def export_to_excel(
    scored_emails: list[ScoredEmail],
    output_path: str,
    columns: list[str] | None = None,
    threshold: float = 0,
) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "邮件报告"

    col_defs = _get_column_defs(columns)
    _write_header(ws, col_defs)
    _write_data(ws, scored_emails, col_defs, threshold)
    _auto_width(ws)
    ws.freeze_panes = ws.cell(2, 1)

    _add_summary_sheet(wb, scored_emails)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    logger.info("Exported %d emails to %s", len(scored_emails), output_path)


def _get_column_defs(columns: list[str] | None) -> list[tuple[str, str]]:
    if not columns:
        return _DEFAULT_COLUMNS
    result = []
    for c in columns:
        for key, name in _DEFAULT_COLUMNS:
            if key == c:
                result.append((key, name))
                break
    return result or _DEFAULT_COLUMNS


def _write_header(ws, col_defs: list[tuple[str, str]]):
    for c, (_, name) in enumerate(col_defs, 1):
        cell = ws.cell(row=1, column=c, value=name)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER
    ws.row_dimensions[1].height = 24


def _write_data(ws, scored_emails: list[ScoredEmail],
                col_defs: list[tuple[str, str]], threshold: float):
    for r, scored in enumerate(scored_emails, 2):
        email = scored.email
        for c, (key, _) in enumerate(col_defs, 1):
            value = _get_value(scored, key)
            cell = ws.cell(row=r, column=c, value=value)
            cell.font = NORMAL_FONT
            cell.border = THIN_BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=(key in ("body_preview", "score_detail", "attachment_names")))
            if key == "total_score" and isinstance(value, (int, float)):
                if value >= 0.7 * max(s.total_score for s in scored_emails) if scored_emails else True:
                    cell.fill = HIGH_FILL
                elif value < threshold:
                    cell.fill = LOW_FILL
        ws.row_dimensions[r].height = max(20, 15 * (len(email.attachments) or 1))


def _get_value(scored: ScoredEmail, key: str):
    email = scored.email
    mapping = {
        "date": email.date.strftime("%Y-%m-%d %H:%M") if email.date else "",
        "sender_name": email.sender_name,
        "sender": email.sender,
        "subject": email.subject,
        "body_preview": email.body_text[:200] if email.body_text else "",
        "attachment_count": len(email.attachments),
        "attachment_names": ", ".join(a.filename for a in email.attachments),
        "total_score": scored.total_score,
        "score_detail": _format_score_detail(scored),
    }
    return mapping.get(key, "")


def _format_score_detail(scored: ScoredEmail) -> str:
    parts = []
    for rule_name, score in scored.scores.items():
        detail = scored.details.get(rule_name, "")
        parts.append(f"{rule_name}: {score}分 ({detail})")
    return "\n".join(parts)


def _auto_width(ws):
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            if cell.value:
                lines = str(cell.value).split("\n")
                for line in lines:
                    length = sum(2 if ord(ch) > 127 else 1 for ch in line)
                    max_len = max(max_len, length)
        ws.column_dimensions[col_letter].width = min(max_len + 4, 60)


def _add_summary_sheet(wb: Workbook, scored_emails: list[ScoredEmail]):
    ws = wb.create_sheet("汇总统计")
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 30

    items = [
        ("邮件总数", len(scored_emails)),
        ("平均分", round(sum(s.total_score for s in scored_emails) / len(scored_emails), 1) if scored_emails else 0),
        ("最高分", max((s.total_score for s in scored_emails), default=0)),
        ("最低分", min((s.total_score for s in scored_emails), default=0)),
        ("及格数(>=60%)", sum(1 for s in scored_emails if s.total_score >= 60)),
        ("不及格数(<60%)", sum(1 for s in scored_emails if s.total_score < 60)),
    ]

    for r, (label, value) in enumerate(items, 1):
        a = ws.cell(row=r, column=1, value=label)
        a.font = Font(name="Microsoft YaHei", bold=True, size=11)
        b = ws.cell(row=r, column=2, value=value)
        b.font = Font(name="Microsoft YaHei", size=11)
        b.alignment = Alignment(horizontal="center")

    ws.cell(row=len(items) + 2, column=1, value="评分分布").font = Font(name="Microsoft YaHei", bold=True, size=12)
    ranges = [("优秀 (>=80)", 80, float("inf")), ("良好 (60-79)", 60, 79),
              ("不及格 (<60)", 0, 59)]
    row = len(items) + 3
    for label, lo, hi in ranges:
        count = sum(1 for s in scored_emails if lo <= s.total_score <= hi)
        ws.cell(row=row, column=1, value=label).font = Font(name="Microsoft YaHei", size=10)
        ws.cell(row=row, column=2, value=count).font = Font(name="Microsoft YaHei", size=10)
        row += 1
