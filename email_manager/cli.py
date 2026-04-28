import json
import logging
import os
import sys
from datetime import datetime

import click
import yaml

from .config import load_config, save_config, init_config_interactive, get_default_config_path
from .imap_client import IMAPClient
from .email_parser import parse_raw_email
from .filters import filter_emails
from .attachments import download_attachments
from .scoring import ScoringEngine, load_rules_from_config
from .exporter import export_to_excel

logger = logging.getLogger("email_manager")


def _setup_logging(level: str, logfile: str = ""):
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(sys.stderr)] + ([logging.FileHandler(logfile)] if logfile else []),
    )


def _parse_date(s: str) -> datetime | None:
    if not s:
        return None
    for fmt in ["%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y/%m/%d", "%Y/%m/%d %H:%M"]:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise click.BadParameter(f"Cannot parse date: {s}")


@click.group()
@click.option("--config", "-c", "config_path", default=None, help="Config file path")
@click.option("--verbose", "-v", is_flag=True, help="Verbose output")
@click.pass_context
def cli(ctx, config_path, verbose):
    cfg = load_config(config_path)
    log_cfg = cfg.get("logging", {})
    if verbose:
        log_cfg["level"] = "DEBUG"
    _setup_logging(log_cfg.get("level", "INFO"), log_cfg.get("file", ""))
    ctx.ensure_object(dict)
    ctx.obj["config"] = cfg


@cli.command()
@click.pass_context
def config(ctx):
    """Initialize or show current configuration."""
    cfg = ctx.obj["config"]
    cfg_path = get_default_config_path()
    if cfg_path.exists():
        click.echo(f"Config file: {cfg_path}")
        click.echo(f"IMAP user: {cfg['imap']['username']}")
        auth = cfg["imap"].get("authorization_code", "")
        masked = auth[:4] + "****" + auth[-2:] if len(auth) > 6 else "***"
        click.echo(f"Auth code: {masked}")
    else:
        click.echo("No config found. Run 'email-manager config init' to set up.")
        cfg = init_config_interactive()
        save_config(cfg, str(cfg_path))
        click.echo(f"Config saved to {cfg_path}")


@cli.command()
@click.pass_context
def config_init(ctx):
    """Run interactive setup."""
    cfg = init_config_interactive()
    save_config(cfg, str(get_default_config_path()))
    click.echo(f"Config saved to {get_default_config_path()}")


@cli.command()
@click.option("--subject", "-s", default="", help="Regex for subject")
@click.option("--sender", "-f", default="", help="Regex for sender")
@click.option("--body", "-b", default="", help="Regex for body text")
@click.option("--since", default="", help="Start date (YYYY-MM-DD)")
@click.option("--before", default="", help="End date (YYYY-MM-DD)")
@click.option("--folder", default="INBOX", help="IMAP folder")
@click.option("--limit", default=100, type=int, help="Max emails to fetch")
@click.option("--unread/--all", "unread_only", default=False, help="Unread emails only")
@click.option("--output-json", "output_json", default="", help="Save results to JSON file")
@click.pass_context
def fetch(ctx, subject, sender, body, since, before, folder, limit, unread_only, output_json):
    """Search and list matching emails."""
    cfg = ctx.obj["config"]
    client = IMAPClient(cfg)

    try:
        uids = client.search_uids(
            folder=folder,
            subject_pattern=subject,
            sender_pattern=sender,
            since=_parse_date(since),
            before=_parse_date(before),
            unread_only=unread_only,
            limit=limit,
        )
        click.echo(f"Found {len(uids)} matching emails in {folder}")

        if not uids:
            client.disconnect()
            return

        emails = []
        with click.progressbar(uids, label="Fetching emails") as bar:
            for uid in bar:
                try:
                    raw = client.fetch_raw(uid, folder)
                    email = parse_raw_email(raw, uid)
                    emails.append(email)
                except Exception as e:
                    click.echo(f"Error fetching UID {uid}: {e}", err=True)

        # Apply client-side filters for body regex (not supported by IMAP)
        if body:
            emails = filter_emails(emails, body_pat=body, since=_parse_date(since),
                                   before=_parse_date(before))
        else:
            emails = filter_emails(emails, since=_parse_date(since),
                                   before=_parse_date(before))

        _print_email_list(emails)

        if output_json:
            _save_json(output_json, [_email_to_dict(e) for e in emails])
            click.echo(f"Saved {len(emails)} emails to {output_json}")

    finally:
        client.disconnect()


@cli.command()
@click.option("--uids", "-u", default="", help="Comma-separated UIDs to download")
@click.option("--input-json", "input_json", default="", help="JSON from fetch command")
@click.option("--output-dir", "-o", default="", help="Attachment output directory")
@click.option("--extensions", "-e", default="", help="Allowed extensions (comma-sep, e.g. .pdf,.xlsx)")
@click.option("--no-dedup", is_flag=True, help="Disable deduplication")
@click.option("--flat", is_flag=True, help="Don't create date subdirectories")
@click.pass_context
def download(ctx, uids, input_json, output_dir, extensions, no_dedup, flat):
    """Download attachments from emails."""
    cfg = ctx.obj["config"]
    att_cfg = cfg.get("attachments", {})
    out = output_dir or att_cfg.get("output_dir", "./downloads")

    if input_json:
        emails = _load_emails_from_json(input_json)
    elif uids:
        client = IMAPClient(cfg)
        try:
            uid_list = [u.strip() for u in uids.split(",") if u.strip()]
            emails = []
            with click.progressbar(uid_list, label="Fetching emails") as bar:
                for uid in bar:
                    try:
                        raw = client.fetch_raw(uid)
                        emails.append(parse_raw_email(raw, uid))
                    except Exception as e:
                        click.echo(f"Error fetching UID {uid}: {e}", err=True)
        finally:
            client.disconnect()
    else:
        click.echo("Specify --uids or --input-json")
        return

    if not emails:
        click.echo("No emails to download.")
        return

    exts = None
    if extensions:
        exts = [e.strip().lower() for e in extensions.split(",") if e.strip()]
        exts = [e if e.startswith(".") else f".{e}" for e in exts]

    client = IMAPClient(cfg)
    try:
        download_attachments(
            client, emails,
            output_dir=out,
            allowed_extensions=exts,
            dedup_by_hash=not no_dedup,
            max_size_mb=att_cfg.get("max_size_mb", 50),
            subdir_by_date=not flat,
        )
    finally:
        client.disconnect()

    total = sum(len(e.saved_paths) for e in emails)
    click.echo(f"Downloaded {total} attachments to {out}")


@cli.command()
@click.option("--input-json", "input_json", required=True, help="JSON from fetch command")
@click.option("--rules", "rules_file", default="", help="Scoring rules YAML file")
@click.option("--threshold", "-t", default=0.0, type=float, help="Minimum total score")
@click.option("--output-json", "output_json", default="", help="Save scored results")
@click.pass_context
def score(ctx, input_json, rules_file, threshold, output_json):
    """Score emails using configurable rules."""
    cfg = ctx.obj["config"]

    if rules_file:
        with open(rules_file, "r", encoding="utf-8") as f:
            rules_config = yaml.safe_load(f)
        rules = rules_config.get("rules", [])
    else:
        rules = load_rules_from_config(cfg.get("scoring", {}))

    if not rules:
        click.echo("No scoring rules configured. Create rules in config.yaml or pass --rules.")
        return

    engine = ScoringEngine(rules)
    emails = _load_emails_from_json(input_json)
    scored = engine.score_all(emails, threshold)

    click.echo(f"Scored {len(scored)}/{len(emails)} emails (threshold: {threshold})")
    for s in scored[:20]:
        click.echo(f"  [{s.total_score:.0f}] {s.email.subject[:60]}")

    if output_json:
        _save_json(output_json, [_scored_to_dict(s) for s in scored])
        click.echo(f"Saved to {output_json}")


@cli.command()
@click.option("--input-json", "input_json", required=True, help="Scored JSON from score command")
@click.option("--output", "-o", "output_path", default="./output/report.xlsx", help="Output Excel path")
@click.option("--threshold", "-t", default=0.0, type=float, help="Minimum score to include")
@click.pass_context
def export(ctx, input_json, output_path, threshold):
    """Export scored emails to Excel."""
    scored = _load_scored_from_json(input_json)
    export_to_excel(scored, output_path, threshold=threshold)
    click.echo(f"Exported {len(scored)} entries to {output_path}")


@cli.command()
@click.option("--subject", "-s", default="", help="Regex for subject")
@click.option("--sender", "-f", default="", help="Regex for sender")
@click.option("--body", "-b", default="", help="Regex for body text")
@click.option("--since", default="", help="Start date (YYYY-MM-DD)")
@click.option("--before", default="", help="End date (YYYY-MM-DD)")
@click.option("--folder", default="INBOX", help="IMAP folder")
@click.option("--limit", default=100, type=int, help="Max emails to fetch")
@click.option("--unread/--all", "unread_only", default=False)
@click.option("--rules", "rules_file", default="", help="Scoring rules YAML file")
@click.option("--threshold", "-t", default=0.0, type=float, help="Minimum score")
@click.option("--output", "-o", "output_path", default="./output/report.xlsx", help="Output Excel path")
@click.option("--extensions", "-e", default="", help="Allowed extensions (comma-sep)")
@click.option("--output-dir", default="", help="Attachment download directory")
@click.pass_context
def run(ctx, subject, sender, body, since, before, folder, limit, unread_only,
        rules_file, threshold, output_path, extensions, output_dir):
    """Full pipeline: fetch -> download -> score -> export."""
    cfg = ctx.obj["config"]
    client = IMAPClient(cfg)

    try:
        # Step 1: Fetch
        click.echo("=== Fetching emails ===")
        uids = client.search_uids(
            folder=folder, subject_pattern=subject, sender_pattern=sender,
            since=_parse_date(since), before=_parse_date(before),
            unread_only=unread_only, limit=limit,
        )
        click.echo(f"Found {len(uids)} emails")

        if not uids:
            click.echo("No emails found.")
            return

        emails = []
        with click.progressbar(uids, label="Fetching") as bar:
            for uid in bar:
                try:
                    raw = client.fetch_raw(uid, folder)
                    emails.append(parse_raw_email(raw, uid))
                except Exception as e:
                    click.echo(f"Error UID {uid}: {e}", err=True)

        emails = filter_emails(emails, subject_pat=subject if not subject else "",
                              sender_pat=sender if not sender else "",
                              body_pat=body,
                              since=_parse_date(since), before=_parse_date(before))
        click.echo(f"Filtered to {len(emails)} emails")

        # Step 2: Download attachments
        att_cfg = cfg.get("attachments", {})
        out = output_dir or att_cfg.get("output_dir", "./downloads")
        exts = None
        if extensions:
            exts = [e.strip().lower() for e in extensions.split(",") if e.strip()]
            exts = [e if e.startswith(".") else f".{e}" for e in exts]

        click.echo("=== Downloading attachments ===")
        download_attachments(client, emails, output_dir=out,
                            allowed_extensions=exts,
                            dedup_by_hash=att_cfg.get("dedup_by_hash", True),
                            max_size_mb=att_cfg.get("max_size_mb", 50),
                            subdir_by_date=att_cfg.get("subdir_by_date", True))
        saved = sum(len(e.saved_paths) for e in emails)
        click.echo(f"Downloaded {saved} attachments")

        # Step 3: Score
        click.echo("=== Scoring ===")
        if rules_file:
            with open(rules_file, "r", encoding="utf-8") as f:
                rules_config = yaml.safe_load(f)
            rules = rules_config.get("rules", [])
        else:
            rules = load_rules_from_config(cfg.get("scoring", {}))

        engine = ScoringEngine(rules)
        scored = engine.score_all(emails, threshold)
        click.echo(f"{len(scored)} emails passed threshold {threshold}")

        # Step 4: Export
        click.echo("=== Exporting ===")
        export_to_excel(scored, output_path, threshold=threshold)
        click.echo(f"Done. Report saved to {output_path}")

    finally:
        client.disconnect()


@cli.command()
@click.pass_context
def folders(ctx):
    """List available IMAP folders."""
    cfg = ctx.obj["config"]
    client = IMAPClient(cfg)
    try:
        folders = client.get_folder_list()
        for f in folders:
            click.echo(f"  {f}")
    finally:
        client.disconnect()


def _print_email_list(emails):
    for e in emails:
        date_str = e.date.strftime("%Y-%m-%d %H:%M") if e.date else "?"
        att_str = f" [{len(e.attachments)} att]" if e.attachments else ""
        click.echo(f"UID:{e.uid} | {date_str} | {e.sender_name:<20} | {e.subject[:60]}{att_str}")


def _email_to_dict(e):
    return {
        "uid": e.uid,
        "subject": e.subject,
        "sender": e.sender,
        "sender_name": e.sender_name,
        "date": e.date.isoformat() if e.date else None,
        "body_text": e.body_text,
        "attachments": [{"filename": a.filename, "content_type": a.content_type,
                         "size_bytes": a.size_bytes} for a in e.attachments],
        "flags": e.flags,
        "saved_paths": e.saved_paths,
    }


def _scored_to_dict(s):
    return {
        "email": _email_to_dict(s.email),
        "scores": s.scores,
        "total_score": s.total_score,
        "details": s.details,
    }


def _save_json(path: str, data):
    p = os.path.abspath(path)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _load_emails_from_json(path: str) -> list:
    from .models import EmailMessage, Attachment
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    emails = []
    for item in data:
        atts = [Attachment(**a) for a in item.get("attachments", [])]
        date = datetime.fromisoformat(item["date"]) if item.get("date") else None
        emails.append(EmailMessage(
            uid=item.get("uid", ""),
            subject=item.get("subject", ""),
            sender=item.get("sender", ""),
            sender_name=item.get("sender_name", ""),
            date=date,
            body_text=item.get("body_text", ""),
            body_html=item.get("body_html", ""),
            attachments=atts,
            flags=item.get("flags", []),
            raw_size=item.get("raw_size", 0),
            saved_paths=item.get("saved_paths", []),
        ))
    return emails


def _load_scored_from_json(path: str) -> list:
    from .models import ScoredEmail, EmailMessage, Attachment
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    results = []
    for item in data:
        e = item["email"]
        atts = [Attachment(**a) for a in e.get("attachments", [])]
        date = datetime.fromisoformat(e["date"]) if e.get("date") else None
        email = EmailMessage(
            uid=e.get("uid", ""),
            subject=e.get("subject", ""),
            sender=e.get("sender", ""),
            sender_name=e.get("sender_name", ""),
            date=date,
            body_text=e.get("body_text", ""),
            body_html=e.get("body_html", ""),
            attachments=atts,
            flags=e.get("flags", []),
            raw_size=e.get("raw_size", 0),
            saved_paths=e.get("saved_paths", []),
        )
        results.append(ScoredEmail(
            email=email,
            scores=item.get("scores", {}),
            total_score=item.get("total_score", 0),
            details=item.get("details", {}),
        ))
    return results
