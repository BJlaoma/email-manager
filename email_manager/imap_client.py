import imaplib
import ssl
import time
import logging
from datetime import datetime, timedelta
from typing import Optional

# 增大 IMAP 行长度限制，支持超大附件（默认 1MB 不够用）
imaplib._MAXLINE = 10000000  # 10MB

logger = logging.getLogger(__name__)


class IMAPClient:
    def __init__(self, config: dict):
        imap_cfg = config["imap"]
        self.server = imap_cfg["server"]
        self.port = imap_cfg["port"]
        self.username = imap_cfg["username"]
        self.auth_code = imap_cfg["authorization_code"]
        self.timeout = imap_cfg.get("timeout_seconds", 30)
        self.max_retries = imap_cfg.get("max_retries", 3)
        self._conn: Optional[imaplib.IMAP4_SSL] = None

    def connect(self) -> imaplib.IMAP4_SSL:
        if self._conn:
            try:
                self._conn.noop()
                return self._conn
            except Exception:
                self._conn = None

        ctx = ssl.create_default_context()
        self._conn = imaplib.IMAP4_SSL(self.server, self.port, timeout=self.timeout, ssl_context=ctx)
        self._conn.login(self.username, self.auth_code)
        logger.info("Connected to %s:%d as %s", self.server, self.port, self.username)
        return self._conn

    def disconnect(self):
        if self._conn:
            try:
                self._conn.logout()
            except Exception:
                pass
            self._conn = None

    def search_uids(
        self,
        folder: str = "INBOX",
        subject_pattern: str = "",
        sender_pattern: str = "",
        since: Optional[datetime] = None,
        before: Optional[datetime] = None,
        unread_only: bool = False,
        limit: int = 500,
    ) -> list[str]:
        conn = self.connect()
        conn.select(f'"{folder}"', readonly=True)

        criteria = []
        if subject_pattern:
            criteria.append(f'SUBJECT "{subject_pattern}"')
        if sender_pattern:
            criteria.append(f'FROM "{sender_pattern}"')
        if unread_only:
            criteria.append("UNSEEN")
        if since:
            criteria.append(f'SINCE {since.strftime("%d-%b-%Y")}')
        if before:
            criteria.append(f'BEFORE {before.strftime("%d-%b-%Y")}')
        if not criteria:
            criteria.append("ALL")

        search_cmd = " ".join(criteria)
        logger.debug("IMAP SEARCH: %s", search_cmd)

        for attempt in range(self.max_retries):
            try:
                status, data = conn.uid("SEARCH", None, search_cmd)
                if status != "OK":
                    raise imaplib.IMAP4.error(f"SEARCH failed: {status}")
                uids = data[0].decode().split()
                if limit and len(uids) > limit:
                    uids = uids[-limit:]
                return uids
            except (imaplib.IMAP4.abort, imaplib.IMAP4.error, ConnectionError, OSError) as e:
                logger.warning("IMAP search attempt %d failed: %s", attempt + 1, e)
                if attempt < self.max_retries - 1:
                    time.sleep(2 ** attempt)
                    try:
                        self._conn = None
                        self.connect()
                        conn = self._conn
                        conn.select(f'"{folder}"', readonly=True)
                    except Exception:
                        pass
                else:
                    raise

    def fetch_raw(self, uid: str, folder: str = "INBOX") -> bytes:
        conn = self.connect()
        conn.select(f'"{folder}"', readonly=True)
        status, data = conn.uid("FETCH", uid, "(BODY.PEEK[])")
        if status != "OK" or not data[0]:
            raise ValueError(f"Failed to fetch UID {uid}: {status}")
        return data[0][1]

    def fetch_flags(self, uid: str, folder: str = "INBOX") -> list[str]:
        conn = self.connect()
        conn.select(f'"{folder}"', readonly=True)
        status, data = conn.uid("FETCH", uid, "(FLAGS)")
        if status != "OK" or not data[0]:
            return []
        raw = data[0].decode(errors="replace")
        flags = []
        for flag in raw.split():
            flag = flag.strip("()")
            if flag.startswith("\\"):
                flags.append(flag)
        return flags

    def get_folder_list(self) -> list[str]:
        conn = self.connect()
        status, data = conn.list()
        if status != "OK":
            return []
        folders = []
        for item in data:
            if isinstance(item, bytes):
                parts = item.decode(errors="replace").split(' "/" ')
                if len(parts) > 1:
                    folders.append(parts[-1].strip('"'))
        return folders
