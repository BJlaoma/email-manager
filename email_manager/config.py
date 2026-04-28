import os
import re
from pathlib import Path
import yaml

DEFAULT_CONFIG = {
    "imap": {
        "server": "imap.qq.com",
        "port": 993,
        "username": "",
        "authorization_code": "",
        "ssl": True,
        "timeout_seconds": 30,
        "max_retries": 3,
    },
    "filters": {
        "default_sender_pattern": "",
        "default_subject_pattern": "",
        "default_folder": "INBOX",
        "default_days_back": 30,
        "max_fetch_count": 500,
    },
    "attachments": {
        "output_dir": "./downloads",
        "dedup_by_hash": True,
        "hash_algorithm": "sha256",
        "allowed_extensions": [],
        "max_size_mb": 50,
        "subdir_by_date": True,
    },
    "scoring": {
        "threshold": 0,
        "rules": [],
    },
    "export": {
        "default_format": "xlsx",
        "output_dir": "./output",
        "columns": ["date", "sender", "subject", "total_score", "attachment_count"],
    },
    "logging": {
        "level": "INFO",
        "file": "",
    },
}

_ENV_VAR_RE = re.compile(r"\$\{([^}]+)\}")


def _interpolate_env(value):
    if not isinstance(value, str):
        return value
    match = _ENV_VAR_RE.fullmatch(value.strip())
    if match:
        return os.environ.get(match.group(1), "")
    return _ENV_VAR_RE.sub(
        lambda m: os.environ.get(m.group(1), ""), value
    )


def _walk_and_interpolate(data):
    if isinstance(data, dict):
        return {k: _walk_and_interpolate(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_walk_and_interpolate(v) for v in data]
    return _interpolate_env(data)


def load_config(path: str | None = None) -> dict:
    search_paths = []
    if path:
        search_paths.append(Path(path))
    search_paths.extend([
        Path.cwd() / "config.yaml",
        Path.cwd() / "config.yml",
        Path(os.path.expanduser("~/.qqmail/config.yaml")),
        Path(os.path.expanduser("~/.qqmail/config.yml")),
    ])

    config = _deep_merge({}, DEFAULT_CONFIG)
    for p in search_paths:
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                user = yaml.safe_load(f) or {}
            config = _deep_merge(config, user)
            break

    return _walk_and_interpolate(config)


def save_config(config: dict, path: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, allow_unicode=True, default_flow_style=False)


def _deep_merge(base: dict, override: dict) -> dict:
    result = base.copy()
    for k, v in override.items():
        if k in result and isinstance(result[k], dict) and isinstance(v, dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def get_default_config_path() -> Path:
    return Path(os.path.expanduser("~/.qqmail/config.yaml"))


def get_config_dir() -> Path:
    return Path(os.path.expanduser("~/.qqmail"))


def init_config_interactive() -> dict:
    print("=== QQ Mail Manager Setup ===\n")
    username = input("QQ email address (e.g., 123456789@qq.com): ").strip()
    auth_code = input("IMAP authorization code (get from QQ Mail settings): ").strip()
    download_dir = input(f"Download directory [./downloads]: ").strip() or "./downloads"

    config = _deep_merge({}, DEFAULT_CONFIG)
    config["imap"]["username"] = username
    config["imap"]["authorization_code"] = auth_code
    config["attachments"]["output_dir"] = download_dir

    print(f"\nConfig will be saved to: {get_default_config_path()}")
    return config
