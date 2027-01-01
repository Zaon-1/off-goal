#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OFF GOAL — сервер комментариев и локальной статики (стандартная библиотека Python).

Что умеет:
  * отдаёт статический сайт из корня проекта (чистые URL /articles/<slug>/ и /news/<slug>/);
  * API обсуждений на SQLite (data/comments.sqlite3):
      GET  /api/comments?target=article:<slug>|news:<slug>
      POST /api/comments                — новый комментарий или ответ
      POST /api/comments/report         — жалоба на комментарий
      GET  /api/admin/comments?status=pending|approved|rejected|reported|all
      POST /api/admin/comments/<id>     — approve / reject / delete
      GET  /api/health
  * модерация: первый комментарий автора и любые сообщения со ссылками попадают
    в очередь «на проверке»; повторные чистые сообщения публикуются сразу;
  * защита от спама: honeypot-поле website, rate-limit по IP, ограничение длин,
    жалобы с уникальностью по IP.

Запуск:
  python server/app.py
  python server/app.py --host 0.0.0.0 --port 8000
  OFFGOAL_ADMIN_TOKEN=... python server/app.py

Переменные окружения:
  OFFGOAL_HOST            адрес (по умолчанию 127.0.0.1)
  OFFGOAL_PORT            порт (по умолчанию 8000)
  OFFGOAL_DB              путь к SQLite (по умолчанию data/comments.sqlite3)
  OFFGOAL_ADMIN_TOKEN     токен для /api/admin/* (без него админка отключена)
  OFFGOAL_COMMENTS_SALT   соль для хеширования IP (по умолчанию локальная константа)
  OFFGOAL_TRUST_PROXY=1   брать IP из X-Forwarded-For (только за своим reverse-proxy)
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "comments.sqlite3"
SITE_JSON = ROOT / "data" / "site.json"

TARGET_RE = re.compile(r"^(article|news):[a-z0-9][a-z0-9-]{0,79}$")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
LINK_RE = re.compile(r"(https?://|www\.|t\.me/|\b[a-z0-9-]+\.(?:ru|com|net|org|info|xyz|shop|top|site|online)\b|@[A-Za-z0-9_]{3,})", re.I)

DEFAULT_LIMITS = {
    "maxText": 1500,
    "maxName": 40,
    "minText": 2,
    "rateComments10m": 4,
    "rateReportsHour": 12,
    "pageSize": 200,
}

STATUSES = ("pending", "approved", "rejected")
ADMIN_ACTIONS = ("approve", "reject", "delete")


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: str):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


def load_limits() -> dict:
    limits = dict(DEFAULT_LIMITS)
    try:
        payload = json.loads(SITE_JSON.read_text(encoding="utf-8"))
        block = payload.get("comments") if isinstance(payload, dict) else None
        if isinstance(block, dict):
            if isinstance(block.get("maxLength"), int):
                limits["maxText"] = max(50, min(5000, block["maxLength"]))
            if isinstance(block.get("nameMaxLength"), int):
                limits["maxName"] = max(10, min(80, block["nameMaxLength"]))
    except (OSError, ValueError):
        pass
    return limits


LIMITS = load_limits()


class ApiError(Exception):
    def __init__(self, status: int, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra or {}


def normalize_text(value, *, multiline: bool, limit: int) -> str:
    text = str(value or "")
    text = ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not multiline:
        text = re.sub(r"[\n\t]+", " ", text)
        text = CONTROL_RE.sub("", text)
        return re.sub(r"\s+", " ", text).strip()[: limit + 1]
    text = CONTROL_RE.sub("", text)
    lines = [re.sub(r"[ \t]+", " ", line).rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[: limit + 1]


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=8)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 8000")
        return conn

    def _init_schema(self) -> None:
        conn = self.connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS comments (
                    id TEXT PRIMARY KEY,
                    target TEXT NOT NULL,
                    parent_id TEXT NULL,
                    name TEXT NOT NULL,
                    text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    ip_hash TEXT NOT NULL,
                    author_key TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    reports INTEGER NOT NULL DEFAULT 0,
                    moderation_note TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_comments_target_status
                    ON comments (target, status, created_at);
                CREATE INDEX IF NOT EXISTS idx_comments_ip_created
                    ON comments (ip_hash, created_at);
                CREATE TABLE IF NOT EXISTS reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    comment_id TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    ip_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE (comment_id, ip_hash)
                );
                CREATE INDEX IF NOT EXISTS idx_reports_comment ON reports (comment_id);
                """
            )
            conn.commit()
        finally:
            conn.close()

    # ---------- публичные операции ----------

    def list_approved(self, target: str, limit: int) -> list[dict]:
        conn = self.connect()
        try:
            rows = conn.execute(
                "SELECT id, parent_id, name, text, created_at FROM comments "
                "WHERE target = ? AND status = 'approved' "
                "ORDER BY created_at ASC, id ASC LIMIT ?",
                (target, limit),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()

    def _count_since(self, conn, ip_hash: str, since_iso: str, table: str = "comments") -> int:
        if table == "comments":
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM comments WHERE ip_hash = ? AND created_at >= ?",
                (ip_hash, since_iso),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM reports WHERE ip_hash = ? AND created_at >= ?",
                (ip_hash, since_iso),
            ).fetchone()
        return int(row["c"] if row else 0)

    def _author_has_approved(self, conn, author_key: str) -> bool:
        row = conn.execute(
            "SELECT 1 FROM comments WHERE author_key = ? AND status = 'approved' LIMIT 1",
            (author_key,),
        ).fetchone()
        return row is not None

    def add_comment(self, target: str, name: str, text: str, parent_id, ip_hash: str) -> dict:
        now = dt.datetime.now(dt.timezone.utc)
        since_10m = (now - dt.timedelta(minutes=10)).isoformat(timespec="seconds")
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if self._count_since(conn, ip_hash, since_10m) >= LIMITS["rateComments10m"]:
                raise ApiError(429, "Слишком много комментариев подряд. Попробуйте через 10 минут.")
            # защита от случайного дубля: тот же текст в тот же тред за последние 60 секунд
            since_1m = (now - dt.timedelta(seconds=60)).isoformat(timespec="seconds")
            dup = conn.execute(
                "SELECT 1 FROM comments WHERE ip_hash = ? AND target = ? AND text = ? AND created_at >= ? LIMIT 1",
                (ip_hash, target, text, since_1m),
            ).fetchone()
            if dup:
                raise ApiError(409, "Такой комментарий уже отправлен секунду назад.")

            if parent_id is not None:
                parent = conn.execute(
                    "SELECT id, target, status FROM comments WHERE id = ?", (parent_id,)
                ).fetchone()
                if not parent or parent["target"] != target:
                    raise ApiError(404, "Комментарий, на который вы отвечаете, не найден.")
                if parent["status"] != "approved":
                    raise ApiError(409, "Отвечать можно только на опубликованные комментарии.")

            author_key = hashlib.sha256((name.casefold() + "|" + ip_hash).encode("utf-8")).hexdigest()[:20]
            has_link = bool(LINK_RE.search(text))
            prior = self._author_has_approved(conn, author_key)
            # Первый комментарий автора и сообщения со ссылками — на проверку.
            status = "approved" if (prior and not has_link) else "pending"
            comment_id = "c_" + secrets.token_hex(6)
            conn.execute(
                "INSERT INTO comments (id, target, parent_id, name, text, status, ip_hash, author_key, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (comment_id, target, parent_id, name, text, status, ip_hash, author_key,
                 now.isoformat(timespec="seconds"), now.isoformat(timespec="seconds")),
            )
            conn.commit()
            return {
                "id": comment_id,
                "parent_id": parent_id,
                "name": name,
                "text": text,
                "status": status,
                "created_at": now.isoformat(timespec="seconds"),
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def report(self, comment_id: str, reason: str, ip_hash: str) -> bool:
        now = dt.datetime.now(dt.timezone.utc)
        since_hour = (now - dt.timedelta(hours=1)).isoformat(timespec="seconds")
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            comment = conn.execute(
                "SELECT id, status FROM comments WHERE id = ?", (comment_id,)
            ).fetchone()
            if not comment or comment["status"] not in ("approved", "pending"):
                raise ApiError(404, "Комментарий не найден.")
            if self._count_since(conn, ip_hash, since_hour, table="reports") >= LIMITS["rateReportsHour"]:
                raise ApiError(429, "Слишком много жалоб за час. Попробуйте позже.")
            cur = conn.execute(
                "INSERT OR IGNORE INTO reports (comment_id, reason, ip_hash, created_at) VALUES (?, ?, ?, ?)",
                (comment_id, reason, ip_hash, now.isoformat(timespec="seconds")),
            )
            added = cur.rowcount > 0
            if added:
                conn.execute(
                    "UPDATE comments SET reports = reports + 1, updated_at = ? WHERE id = ?",
                    (now.isoformat(timespec="seconds"), comment_id),
                )
            conn.commit()
            return added
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ---------- админка ----------

    @staticmethod
    def _admin_row(row) -> dict:
        item = dict(row)
        item.pop("ip_hash", None)
        item.pop("author_key", None)
        return item

    def admin_list(self, status: str, limit: int = 500) -> dict:
        conn = self.connect()
        try:
            counts_rows = conn.execute(
                "SELECT status, COUNT(*) AS c FROM comments GROUP BY status"
            ).fetchall()
            counts = {key: 0 for key in STATUSES}
            for row in counts_rows:
                counts[row["status"]] = int(row["c"])
            reported = conn.execute(
                "SELECT COUNT(*) AS c FROM comments WHERE reports > 0 AND status != 'rejected'"
            ).fetchone()
            counts["reported"] = int(reported["c"] if reported else 0)

            if status == "reported":
                rows = conn.execute(
                    "SELECT * FROM comments WHERE reports > 0 AND status != 'rejected' "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            elif status in STATUSES:
                rows = conn.execute(
                    "SELECT * FROM comments WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM comments ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return {"counts": counts, "items": [self._admin_row(row) for row in rows]}
        finally:
            conn.close()

    def admin_action(self, comment_id: str, action: str) -> dict:
        now = now_utc()
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM comments WHERE id = ?", (comment_id,)).fetchone()
            if not row:
                raise ApiError(404, "Комментарий не найден.")
            if action == "approve":
                conn.execute(
                    "UPDATE comments SET status = 'approved', updated_at = ? WHERE id = ?",
                    (now, comment_id),
                )
            elif action == "reject":
                conn.execute(
                    "UPDATE comments SET status = 'rejected', updated_at = ? WHERE id = ?",
                    (now, comment_id),
                )
            elif action == "delete":
                conn.execute("UPDATE comments SET parent_id = NULL WHERE parent_id = ?", (comment_id,))
                conn.execute("DELETE FROM reports WHERE comment_id = ?", (comment_id,))
                conn.execute("DELETE FROM comments WHERE id = ?", (comment_id,))
                conn.commit()
                return {"ok": True, "deleted": comment_id}
            else:
                raise ApiError(400, "Неизвестное действие. Доступны: approve, reject, delete.")
            conn.commit()
            updated = conn.execute("SELECT * FROM comments WHERE id = ?", (comment_id,)).fetchone()
            return {"ok": True, "comment": self._admin_row(updated)}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


# -------------------- HTTP --------------------

def client_ip(handler) -> str:
    if os.environ.get("OFFGOAL_TRUST_PROXY", "").strip() in ("1", "true", "yes"):
        forwarded = (handler.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return handler.client_address[0] if handler.client_address else "unknown"


def hash_ip(ip: str) -> str:
    salt = os.environ.get("OFFGOAL_COMMENTS_SALT") or "offgoal-local-salt"
    return hashlib.sha256((salt + "|" + ip).encode("utf-8")).hexdigest()[:24]


def static_allowed(path: str):
    """Возвращает (разрешено, причина). Скрывает исходники, данные и служебные файлы."""
    decoded = urllib.parse.unquote(path or "/")
    if "\x00" in decoded:
        return False, "bad"
    parts = [part for part in decoded.split("/") if part]
    for part in parts:
        if part.startswith("."):
            return False, "dot"
    lowered = decoded.lower()
    if lowered.startswith("/data/") or lowered == "/data":
        # Фронтенду нужен только data/news.json
        return (decoded in ("/data/news.json",), "data")
    if parts and parts[0].lower() in ("server", "scripts", "tests"):
        return False, "private"
    suffix = Path(decoded).suffix.lower()
    if suffix in (".py", ".pyc", ".md", ".sqlite3", ".sqlite", ".db", ".yml", ".yaml", ".log",
                  ".bak", ".env", ".ini", ".cfg", ".toml"):
        return False, "ext"
    return True, ""


class Handler(BaseHTTPRequestHandler):
    server_version = "OffGoal/1.0"
    protocol_version = "HTTP/1.1"
    store: Store | None = None

    # ---------- утилиты ответов ----------

    def log_message(self, fmt, *args):  # noqa: A003
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "SAMEORIGIN")

    def _send_json(self, status: int, payload: dict, extra_headers: dict | None = None):
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._common_headers()
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _api_error(self, status: int, message: str, extra: dict | None = None):
        payload = {"ok": False, "error": message}
        if extra:
            payload.update(extra)
        self._send_json(status, payload)

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise ApiError(400, "Некорректный Content-Length.")
        if length <= 0:
            raise ApiError(400, "Ожидается JSON в теле запроса.")
        if length > 32768:
            raise ApiError(413, "Слишком большой запрос.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ApiError(400, "Не удалось разобрать JSON.")
        if not isinstance(data, dict):
            raise ApiError(400, "Ожидается JSON-объект.")
        return data

    def _admin_authorized(self) -> bool:
        token = (os.environ.get("OFFGOAL_ADMIN_TOKEN") or "").strip()
        if not token:
            raise ApiError(503, "Админка отключена: не задан OFFGOAL_ADMIN_TOKEN.")
        supplied = (self.headers.get("X-Admin-Token") or "").strip()
        auth = (self.headers.get("Authorization") or "").strip()
        if not supplied and auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
        if not supplied or not hmac.compare_digest(supplied, token):
            raise ApiError(401, "Нужен корректный токен администратора.")
        return True

    # ---------- маршрутизация ----------

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_HEAD(self):  # noqa: N802
        self._dispatch("HEAD")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def _dispatch(self, method: str):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path or "/"
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                self._handle_api(method, path, query)
                return
            if method not in ("GET", "HEAD"):
                self._send_json(405, {"ok": False, "error": "Метод не поддерживается."},
                                {"Allow": "GET, HEAD"})
                return
            self._serve_static(method, urllib.parse.unquote(path))
        except ApiError as exc:
            self._api_error(exc.status, exc.message, exc.extra)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            self.log_message("internal error: %s: %s", type(exc).__name__, exc)
            if path.startswith("/api/"):
                self._api_error(500, "Внутренняя ошибка сервера.")
            else:
                self._send_text(500, "Внутренняя ошибка сервера")

    # ---------- API ----------

    def _handle_api(self, method: str, path: str, query: dict):
        store = self.store
        if store is None:
            raise ApiError(503, "Хранилище комментариев недоступно.")

        if path == "/api/health":
            if method not in ("GET", "HEAD"):
                raise ApiError(405, "Метод не поддерживается.")
            self._send_json(200, {
                "ok": True,
                "service": "offgoal-comments",
                "admin": bool((os.environ.get("OFFGOAL_ADMIN_TOKEN") or "").strip()),
                "limits": {"maxText": LIMITS["maxText"], "maxName": LIMITS["maxName"]},
            })
            return

        if path == "/api/comments":
            if method in ("GET", "HEAD"):
                raw_target = (query.get("target") or [""])[0].strip()
                if not TARGET_RE.match(raw_target):
                    raise ApiError(400, "Некорректный target. Пример: article:kak-my-rabotaem")
                try:
                    limit = int((query.get("limit") or [str(LIMITS["pageSize"])])[0])
                except ValueError:
                    limit = LIMITS["pageSize"]
                limit = max(1, min(LIMITS["pageSize"], limit))
                items = store.list_approved(raw_target, limit)
                self._send_json(200, {
                    "ok": True,
                    "target": raw_target,
                    "count": len(items),
                    "items": items,
                    "policy": "Первый комментарий автора и сообщения со ссылками публикуются после проверки.",
                })
                return
            if method == "POST":
                self._create_comment()
                return
            raise ApiError(405, "Метод не поддерживается.")

        if path == "/api/comments/report":
            if method != "POST":
                raise ApiError(405, "Метод не поддерживается.")
            data = self._read_json()
            comment_id = str(data.get("comment_id") or "").strip()
            if not re.match(r"^c_[a-f0-9]{8,32}$", comment_id):
                raise ApiError(400, "Некорректный идентификатор комментария.")
            reason = normalize_text(data.get("reason"), multiline=False, limit=200)
            added = store.report(comment_id, reason, hash_ip(client_ip(self)))
            self._send_json(200, {
                "ok": True,
                "added": added,
                "message": "Спасибо! Жалоба отправлена модератору.",
            })
            return

        if path == "/api/admin/comments":
            if method not in ("GET", "HEAD"):
                raise ApiError(405, "Метод не поддерживается.")
            self._admin_authorized()
            status = (query.get("status") or ["pending"])[0].strip().lower()
            if status not in ("pending", "approved", "rejected", "reported", "all"):
                raise ApiError(400, "status: pending | approved | rejected | reported | all")
            result = store.admin_list(status)
            self._send_json(200, {
                "ok": True,
                "status": status,
                "counts": result["counts"],
                "items": result["items"],
            })
            return

        admin_match = re.match(r"^/api/admin/comments/(c_[a-f0-9]{8,32})$", path)
        if admin_match:
            if method != "POST":
                raise ApiError(405, "Метод не поддерживается.")
            self._admin_authorized()
            data = self._read_json()
            action = str(data.get("action") or "").strip().lower()
            if action not in ADMIN_ACTIONS:
                raise ApiError(400, "action: approve | reject | delete")
            result = store.admin_action(admin_match.group(1), action)
            self._send_json(200, result)
            return

        raise ApiError(404, "Метод API не найден.")

    def _create_comment(self):
        store = self.store
        data = self._read_json()
        target = str(data.get("target") or "").strip()
        if not TARGET_RE.match(target):
            raise ApiError(400, "Некорректный target. Пример: article:kak-my-rabotaem")

        # Honeypot: скрытое поле website должны заполнять только боты. Отвечаем как обычно, но не сохраняем.
        if str(data.get("website") or data.get("hp") or "").strip():
            self._send_json(200, {
                "ok": True, "status": "pending", "comment": None,
                "message": "Спасибо! Комментарий отправлен на проверку.",
            })
            return

        ip_hash = hash_ip(client_ip(self))
        name = normalize_text(data.get("name"), multiline=False, limit=LIMITS["maxName"])
        if not name:
            name = "Гость"
        if len(name) < 2:
            raise ApiError(400, "Имя слишком короткое — минимум 2 символа.")
        if len(name) > LIMITS["maxName"]:
            raise ApiError(400, "Имя длиннее %d символов." % LIMITS["maxName"])

        text = normalize_text(data.get("text"), multiline=True, limit=LIMITS["maxText"])
        if len(text) < LIMITS["minText"]:
            raise ApiError(400, "Комментарий слишком короткий.")
        if len(text) > LIMITS["maxText"]:
            raise ApiError(400, "Комментарий длиннее %d символов." % LIMITS["maxText"])

        parent_id = data.get("parent_id")
        if parent_id is not None:
            parent_id = str(parent_id).strip() or None
            if parent_id and not re.match(r"^c_[a-f0-9]{8,32}$", parent_id):
                raise ApiError(400, "Некорректный parent_id.")

        comment = store.add_comment(target, name, text, parent_id, ip_hash)
        if comment["status"] == "approved":
            message = "Комментарий опубликован."
        else:
            message = "Спасибо! Комментарий отправлен на проверку — он появится после модерации."
        self._send_json(201, {"ok": True, "status": comment["status"],
                              "comment": comment, "message": message})

    # ---------- статика ----------

    def _send_text(self, status: int, text: str):
        raw = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._common_headers()
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _serve_static(self, method: str, path: str):
        allowed, _reason = static_allowed(path)
        if not allowed:
            self._send_not_found(method)
            return
        rel = path.lstrip("/") or "index.html"
        target = (ROOT / rel).resolve()
        try:
            target.relative_to(ROOT.resolve())
        except ValueError:
            self._send_not_found(method)
            return

        if target.is_dir():
            if not path.endswith("/"):
                location = path + "/"
                if self.path and "?" in self.path:
                    location += "?" + self.path.split("?", 1)[1]
                self.send_response(301)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self._common_headers()
                self.end_headers()
                return
            index = target / "index.html"
            if not index.is_file():
                self._send_not_found(method)
                return
            target = index

        if not target.is_file():
            self._send_not_found(method)
            return

        mime, _enc = mimetypes.guess_type(str(target))
        mime = mime or "application/octet-stream"
        if mime in ("text/html", "text/css", "text/javascript", "application/javascript",
                    "application/json", "application/xml", "text/xml", "image/svg+xml", "text/plain"):
            mime += "; charset=utf-8"
        try:
            size = target.stat().st_size
            handle = open(target, "rb")
        except OSError:
            self._send_not_found(method)
            return
        with handle:
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-cache")
            self._common_headers()
            self.end_headers()
            if method == "HEAD":
                return
            try:
                while True:
                    chunk = handle.read(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _send_not_found(self, method: str):
        page = ROOT / "404.html"
        body = b""
        try:
            if page.is_file():
                body = page.read_bytes()
        except OSError:
            body = b""
        if not body:
            body = "Страница не найдена — OFF GOAL".encode("utf-8")
            mime = "text/plain; charset=utf-8"
        else:
            mime = "text/html; charset=utf-8"
        self.send_response(404)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._common_headers()
        self.end_headers()
        if method != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass


def make_server(host: str, port: int, db_path: Path) -> ThreadingHTTPServer:
    Handler.store = Store(db_path)
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="OFF GOAL — сервер комментариев и статики")
    parser.add_argument("--host", default=os.environ.get("OFFGOAL_HOST") or "127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("OFFGOAL_PORT") or "8000"))
    parser.add_argument("--db", default=os.environ.get("OFFGOAL_DB") or str(DEFAULT_DB))
    args = parser.parse_args(argv)

    server = make_server(args.host, args.port, Path(args.db))
    admin_on = bool((os.environ.get("OFFGOAL_ADMIN_TOKEN") or "").strip())
    print("OFF GOAL server: http://%s:%d" % (args.host, server.server_address[1]))
    print("  Статика:  %s" % ROOT)
    print("  SQLite:   %s" % Path(args.db).resolve())
    print("  Админка:  %s" % ("включена (OFFGOAL_ADMIN_TOKEN задан)" if admin_on else "выключена (задайте OFFGOAL_ADMIN_TOKEN)"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановка сервера…")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
