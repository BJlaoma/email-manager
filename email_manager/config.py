import os
import re
from pathlib import Path
import yaml

PROVIDER_PRESETS = {
    "qq": {
        "name": "QQ 邮箱",
        "imap_server": "imap.qq.com",
        "imap_port": 993,
        "smtp_server": "smtp.qq.com",
        "smtp_port": 465,
        "auth_type": "authorization_code",
        "auth_label": "授权码",
        "auth_hint": "QQ邮箱设置 → 账户 → POP3/IMAP/SMTP 服务 → 生成授权码",
        "charset_hint": "UTF-8 / GBK",
    },
    "163": {
        "name": "网易 163 邮箱",
        "imap_server": "imap.163.com",
        "imap_port": 993,
        "smtp_server": "smtp.163.com",
        "smtp_port": 465,
        "auth_type": "authorization_code",
        "auth_label": "授权码",
        "auth_hint": "163邮箱设置 → POP3/SMTP/IMAP → 开启IMAP → 新增授权码",
        "charset_hint": "UTF-8 / GBK",
    },
    "126": {
        "name": "网易 126 邮箱",
        "imap_server": "imap.126.com",
        "imap_port": 993,
        "smtp_server": "smtp.126.com",
        "smtp_port": 465,
        "auth_type": "authorization_code",
        "auth_label": "授权码",
        "auth_hint": "126邮箱设置 → POP3/SMTP/IMAP → 开启IMAP → 新增授权码",
        "charset_hint": "UTF-8 / GBK",
    },
    "gmail": {
        "name": "Gmail",
        "imap_server": "imap.gmail.com",
        "imap_port": 993,
        "smtp_server": "smtp.gmail.com",
        "smtp_port": 465,
        "auth_type": "app_password",
        "auth_label": "应用专用密码",
        "auth_hint": "Google 账号 → 安全性 → 两步验证 → 应用专用密码",
        "charset_hint": "UTF-8",
    },
    "outlook": {
        "name": "Outlook / Hotmail",
        "imap_server": "outlook.office365.com",
        "imap_port": 993,
        "smtp_server": "smtp.office365.com",
        "smtp_port": 587,
        "auth_type": "password",
        "auth_label": "密码 / 应用密码",
        "auth_hint": "Microsoft 账号 → 安全性 → 应用密码 (需开启两步验证)",
        "charset_hint": "UTF-8",
    },
    "aliyun": {
        "name": "阿里云邮箱",
        "imap_server": "imap.aliyun.com",
        "imap_port": 993,
        "smtp_server": "smtp.aliyun.com",
        "smtp_port": 465,
        "auth_type": "password",
        "auth_label": "密码",
        "auth_hint": "使用邮箱密码 (非阿里云账号密码)",
        "charset_hint": "UTF-8 / GBK",
    },
    "sina": {
        "name": "新浪邮箱",
        "imap_server": "imap.sina.com",
        "imap_port": 993,
        "smtp_server": "smtp.sina.com",
        "smtp_port": 465,
        "auth_type": "authorization_code",
        "auth_label": "授权码",
        "auth_hint": "新浪邮箱设置 → 客户端pop/imap/smtp → 开启并获取授权码",
        "charset_hint": "UTF-8 / GBK",
    },
    "sohu": {
        "name": "搜狐邮箱",
        "imap_server": "imap.sohu.com",
        "imap_port": 993,
        "smtp_server": "smtp.sohu.com",
        "smtp_port": 465,
        "auth_type": "password",
        "auth_label": "独立密码",
        "auth_hint": "搜狐邮箱设置 → 账户 → 独立密码 (不同于登录密码)",
        "charset_hint": "UTF-8 / GBK",
    },
    "other": {
        "name": "其他 IMAP 邮箱",
        "imap_server": "",
        "imap_port": 993,
        "smtp_server": "",
        "smtp_port": 465,
        "auth_type": "password",
        "auth_label": "密码/授权码",
        "auth_hint": "请查阅邮箱提供商的 IMAP 设置文档",
        "charset_hint": "UTF-8",
    },
}

DEFAULT_CONFIG = {
    "provider": "qq",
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
        "max_size_mb": 500,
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
        Path(os.path.expanduser("~/.email-manager/config.yaml")),
        Path(os.path.expanduser("~/.email-manager/config.yml")),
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
    return Path(os.path.expanduser("~/.email-manager/config.yaml"))


def get_config_dir() -> Path:
    return Path(os.path.expanduser("~/.email-manager"))


def init_config_interactive() -> dict:
    print("=== Email Manager Setup ===\n")
    print("支持的邮箱提供商:")
    for key, info in PROVIDER_PRESETS.items():
        print(f"  [{key}] {info['name']}")
    provider = input("\n请选择邮箱提供商 [qq]: ").strip() or "qq"
    preset = PROVIDER_PRESETS.get(provider, PROVIDER_PRESETS["other"])

    username = input(f"邮箱地址: ").strip()
    auth_label = preset.get("auth_label", "授权码")
    auth_hint = preset.get("auth_hint", "")
    auth_code = input(f"{auth_label} ({auth_hint}): ").strip()
    download_dir = input(f"下载目录 [./downloads]: ").strip() or "./downloads"

    config = _deep_merge({}, DEFAULT_CONFIG)
    config["provider"] = provider
    config["imap"]["server"] = preset["imap_server"]
    config["imap"]["port"] = preset["imap_port"]
    config["imap"]["username"] = username
    config["imap"]["authorization_code"] = auth_code
    config["attachments"]["output_dir"] = download_dir

    print(f"\n配置文件将保存到: {get_default_config_path()}")
    return config
