#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import email
import email.header
import email.utils
import imaplib
import io
import json
import os
import re
import secrets
import ssl
import sqlite3
import sys
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse


SCRIPT_DIR = Path(__file__).resolve().parent
STATIC_DIR = SCRIPT_DIR / "gui"
DATA_DIR = SCRIPT_DIR / "data"
MANUAL_ROLE_TARGETS_PATH = SCRIPT_DIR / "manual_role_targets.json"
DB_PATH = Path(os.environ.get("JOB_AGENT_DB_PATH", str(DATA_DIR / "job_agent.db"))).expanduser()
HTTP_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/123.0.0.0 Safari/537.36"
)

DEFAULT_TARGET_ROLES = [
    "Growth",
    "Community",
    "Content",
    "Memes",
    "Business Development",
    "Account Management",
    "Partnerships",
]
TARGET_ROLE_KEYWORDS = [
    "growth",
    "community",
    "content",
    "social",
    "marketing",
    "acquisition",
    "lead generation",
    "demand gen",
    "performance marketing",
    "product marketing",
    "partnership",
    "business development",
    "bd",
    "account manager",
    "account executive",
    "customer success",
    "ecosystem",
    "memes",
    "copywriter",
    "communications",
    "creator",
    "operations support",
]
TARGET_ROLE_EXCLUDES = [
    "engineer",
    "developer",
    "designer",
    "accountant",
    "legal",
    "compliance",
    "security",
    "data scientist",
    "machine learning",
    "flutter",
    "rust",
]
GENERIC_LISTING_TITLES = {
    "join our community",
    "join our talent community",
    "join our talent network",
    "join our network",
    "general application",
    "open application",
    "careers",
}
GENERIC_LISTING_PHRASES = [
    "explore opportunities to join",
    "your next role may be waiting for you",
    "join our community",
    "join our talent community",
    "join our talent network",
    "general application",
    "open application",
]
DISCOVERY_ROLE_KEYWORDS = [
    "growth",
    "community",
    "content",
    "social",
    "marketing",
    "product marketing",
    "partnership",
    "business development",
    "bd",
    "ecosystem",
    "communications",
    "brand",
    "creator",
    "copywriter",
]
DISCOVERY_ROLE_EXCLUDES = [
    "account executive",
    "account manager",
    "customer success",
    "sales",
    "ambassador",
    "intern",
]
DISCOVERY_SOURCES = {"CryptoJobsList", "Solana Jobs", "Target Sheet"}

STAGE_TO_PHASE = {
    "sourced": "beginning",
    "shortlisted": "beginning",
    "connection": "beginning",
    "agent_applied": "intermediary",
    "applied": "intermediary",
    "follow_up": "intermediary",
    "response": "intermediary",
    "interview": "advanced",
    "final_round": "advanced",
    "offer": "advanced",
    "won": "closed",
    "lost": "closed",
}
DEFAULT_LOCATION_PREF = "Remote only"
DEFAULT_WORK_MODES = "Remote"
GMAIL_IMAP_HOST = "imap.gmail.com"
AUTH_USER = os.environ.get("JOB_AGENT_BASIC_AUTH_USER", "").strip()
AUTH_PASSWORD = os.environ.get("JOB_AGENT_BASIC_AUTH_PASSWORD", "").strip()
ROLE_SHEET_CSV_URL = os.environ.get("JOB_AGENT_ROLE_SHEET_CSV_URL", "").strip()


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def today_iso() -> str:
    return dt.date.today().isoformat()


def plus_days_iso(days: int) -> str:
    return (dt.date.today() + dt.timedelta(days=days)).isoformat()


def stage_to_phase(stage: str) -> str:
    return STAGE_TO_PHASE.get((stage or "").strip(), "beginning")


def tokens(text: str) -> List[str]:
    return re.findall(r"[a-z0-9][a-z0-9+#.-]*", (text or "").lower())


def strip_tags(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def split_pref_list(value: str) -> List[str]:
    return [item.strip().lower() for item in re.split(r"[,/|]+", value or "") if item.strip()]


def is_remote_text(value: str) -> bool:
    lowered = (value or "").lower()
    if "remote" in lowered or "work from home" in lowered or "distributed" in lowered:
        return True
    return False


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def sentence_chunks(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+", normalize_space(text))
    return [part.strip() for part in parts if part.strip()]


def dedupe_keep_order(items: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        key = item.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item.strip())
    return out


def split_tags(value: str) -> List[str]:
    return [item.strip() for item in re.split(r"[,|]+", value or "") if item.strip()]


def shorten(text: str, limit: int) -> str:
    text = normalize_space(text)
    if len(text) <= limit:
        return text
    trimmed = text[: max(0, limit - 1)].rsplit(" ", 1)[0].strip()
    return (trimmed or text[: limit - 1]).strip() + "…"


def prefer_richer_text(existing: str, incoming: str) -> str:
    existing = normalize_space(existing)
    incoming = normalize_space(incoming)
    return incoming if len(incoming) > len(existing) else existing


def role_focus_text(job: Dict[str, str]) -> str:
    lowered = " ".join(
        [
            str(job.get("title") or "").lower(),
            str(job.get("description") or "").lower(),
            str(job.get("notes") or "").lower(),
        ]
    )
    role_map = (
        ("community", ["community", "discord", "telegram"]),
        ("content", ["content", "copy", "storytelling", "social", "twitter", "x posts"]),
        ("partnerships", ["partnership", "ecosystem", "business development", "bd"]),
        ("growth", ["growth", "gtm", "acquisition", "retention", "marketing"]),
    )
    for label, keywords in role_map:
        if any(keyword in lowered for keyword in keywords):
            return label
    return "growth"


def match_terms(text: str, terms: List[str]) -> List[str]:
    lowered = (text or "").lower()
    return [term for term in terms if term in lowered]


def normalize_token_text(value: str) -> str:
    return " ".join(tokens(value or ""))


def decode_mime_header(value: str) -> str:
    if not value:
        return ""
    pieces = []
    for item, encoding in email.header.decode_header(value):
        if isinstance(item, bytes):
            pieces.append(item.decode(encoding or "utf-8", errors="replace"))
        else:
            pieces.append(str(item))
    return "".join(pieces)


def extract_email_text(message: email.message.Message) -> str:
    parts: List[str] = []
    if message.is_multipart():
        for part in message.walk():
            content_type = part.get_content_type()
            disposition = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disposition:
                continue
            if content_type == "text/plain":
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                charset = part.get_content_charset() or "utf-8"
                parts.append(payload.decode(charset, errors="replace"))
    else:
        payload = message.get_payload(decode=True)
        if payload is not None:
            charset = message.get_content_charset() or "utf-8"
            parts.append(payload.decode(charset, errors="replace"))
    return normalize_space(" ".join(parts))


def fetch_text(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": HTTP_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    context = ssl._create_unverified_context()
    with urllib.request.urlopen(req, timeout=25, context=context) as response:
        return response.read().decode("utf-8", errors="replace")


def fetch_bytes(url: str) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": HTTP_USER_AGENT,
            "Accept": "text/csv,text/plain,*/*",
        },
    )
    context = ssl._create_unverified_context()
    with urllib.request.urlopen(req, timeout=25, context=context) as response:
        return response.read()


def fetch_csv_rows(url: str) -> List[Dict[str, str]]:
    raw = fetch_bytes(url)
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    rows: List[Dict[str, str]] = []
    for row in reader:
        cleaned: Dict[str, str] = {}
        for key, value in (row or {}).items():
            if key is None:
                continue
            cleaned[str(key).strip()] = str(value or "").strip()
        if any(cleaned.values()):
            rows.append(cleaned)
    return rows


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: Dict[str, Any]) -> None:
    raw = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(raw)


def read_json(handler: BaseHTTPRequestHandler) -> Dict[str, Any]:
    try:
        length = int(handler.headers.get("content-length") or "0")
    except Exception:
        return {}
    if length <= 0:
        return {}
    body = handler.rfile.read(length)
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                create table if not exists profile (
                    id integer primary key check (id = 1),
                    full_name text default '',
                    headline text default '',
                    linkedin_url text default '',
                    twitter_url text default '',
                    location_pref text default '',
                    work_modes text default '',
                    target_roles text default '',
                    strengths text default '',
                    preferred_companies text default '',
                    resume_text text default '',
                    notes text default '',
                    role_targets text default '',
                    updated_at text not null
                );

                create table if not exists jobs (
                    id integer primary key autoincrement,
                    company text not null,
                    title text not null,
                    url text default '',
                    source text default '',
                    location text default '',
                    work_mode text default '',
                    compensation text default '',
                    description text default '',
                    notes text default '',
                    tags text default '',
                    stage text not null default 'sourced',
                    phase text not null default 'beginning',
                    fit_score integer not null default 0,
                    next_action_date text default '',
                    last_contact_date text default '',
                    applied_at text default '',
                    created_at text not null,
                    updated_at text not null
                );

                create table if not exists activities (
                    id integer primary key autoincrement,
                    job_id integer not null,
                    kind text not null,
                    note text not null,
                    created_at text not null,
                    foreign key(job_id) references jobs(id) on delete cascade
                );

                create table if not exists discovery_feed (
                    id integer primary key autoincrement,
                    job_id integer not null unique,
                    source text not null default '',
                    reason text not null default '',
                    seen_at text default '',
                    created_at text not null,
                    updated_at text not null,
                    foreign key(job_id) references jobs(id) on delete cascade
                );

                create table if not exists inbox_state (
                    id integer primary key check (id = 1),
                    provider text default 'gmail-imap',
                    email_address text default '',
                    last_uid integer default 0,
                    last_checked_at text default '',
                    last_error text default '',
                    updated_at text not null
                );
                """
            )
            self._ensure_column(conn, "profile", "linkedin_url", "text default ''")
            self._ensure_column(conn, "profile", "twitter_url", "text default ''")
            self._ensure_column(conn, "profile", "role_targets", "text default ''")
            self._ensure_column(conn, "jobs", "tags", "text default ''")
            existing = conn.execute("select 1 from profile where id = 1").fetchone()
            if not existing:
                conn.execute(
                    """
                    insert into profile (
                        id, full_name, headline, linkedin_url, twitter_url, location_pref, work_modes,
                        target_roles, strengths, preferred_companies, resume_text, notes, role_targets, updated_at
                    ) values (1, '', '', '', '', ?, ?, ?, '', '', '', '', '', ?)
                    """,
                    (DEFAULT_LOCATION_PREF, DEFAULT_WORK_MODES, ", ".join(DEFAULT_TARGET_ROLES), now_iso()),
                )
            else:
                conn.execute(
                    """
                    update profile
                    set location_pref = case when trim(location_pref) = '' then ? else location_pref end,
                        work_modes = case when trim(work_modes) = '' then ? else work_modes end
                    where id = 1
                    """,
                    (DEFAULT_LOCATION_PREF, DEFAULT_WORK_MODES),
                )
            inbox_existing = conn.execute("select 1 from inbox_state where id = 1").fetchone()
            if not inbox_existing:
                conn.execute(
                    """
                    insert into inbox_state (id, provider, email_address, last_uid, last_checked_at, last_error, updated_at)
                    values (1, 'gmail-imap', '', 0, '', '', ?)
                    """,
                    (now_iso(),),
                )

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        columns = {row["name"] for row in conn.execute(f"pragma table_info({table})").fetchall()}
        if column not in columns:
            conn.execute(f"alter table {table} add column {column} {definition}")

    def get_profile(self) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("select * from profile where id = 1").fetchone()
        profile = dict(row) if row else {}
        if not profile.get("location_pref"):
            profile["location_pref"] = DEFAULT_LOCATION_PREF
        if not profile.get("work_modes"):
            profile["work_modes"] = DEFAULT_WORK_MODES
        return profile

    def save_profile(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        fields = {
            "full_name": str(payload.get("full_name") or "").strip(),
            "headline": str(payload.get("headline") or "").strip(),
            "linkedin_url": str(payload.get("linkedin_url") or "").strip(),
            "twitter_url": str(payload.get("twitter_url") or "").strip(),
            "location_pref": str(payload.get("location_pref") or "").strip(),
            "work_modes": str(payload.get("work_modes") or "").strip(),
            "target_roles": str(payload.get("target_roles") or "").strip(),
            "strengths": str(payload.get("strengths") or "").strip(),
            "preferred_companies": str(payload.get("preferred_companies") or "").strip(),
            "resume_text": str(payload.get("resume_text") or "").strip(),
            "notes": str(payload.get("notes") or "").strip(),
            "updated_at": now_iso(),
        }
        with self.connect() as conn:
            conn.execute(
                """
                update profile
                set full_name = :full_name,
                    headline = :headline,
                    linkedin_url = :linkedin_url,
                    twitter_url = :twitter_url,
                    location_pref = :location_pref,
                    work_modes = :work_modes,
                    target_roles = :target_roles,
                    strengths = :strengths,
                    preferred_companies = :preferred_companies,
                    resume_text = :resume_text,
                    notes = :notes,
                    updated_at = :updated_at
                where id = 1
                """,
                fields,
            )
        return self.get_profile()

    def compute_fit_score(self, profile: Dict[str, Any], job: Dict[str, str]) -> int:
        profile_text = " ".join(
            [
                profile.get("headline", ""),
                profile.get("linkedin_url", ""),
                profile.get("twitter_url", ""),
                profile.get("target_roles", ""),
                profile.get("strengths", ""),
                profile.get("resume_text", ""),
                "crypto web3 growth community content memes business development account management partnerships trading twitter defi dex lending perp",
            ]
        )
        job_text = " ".join(
            [
                job.get("title", ""),
                job.get("company", ""),
                job.get("description", ""),
                job.get("notes", ""),
                job.get("source", ""),
                job.get("location", ""),
                job.get("work_mode", ""),
            ]
        )
        profile_terms = set(tokens(profile_text))
        job_terms = set(tokens(job_text))
        if not job_terms:
            return 0
        overlap = len(profile_terms.intersection(job_terms))
        base = min(100, overlap * 6)
        boost = 0
        lowered = job_text.lower()
        for phrase, points in (
            ("crypto", 14),
            ("web3", 14),
            ("community", 12),
            ("content", 10),
            ("growth", 12),
            ("business development", 12),
            ("partnership", 10),
            ("social", 8),
            ("twitter", 8),
            ("meme", 10),
            ("account", 8),
        ):
            if phrase in lowered:
                boost += points
        return max(0, min(100, base + boost))

    def import_role_targets(self) -> Dict[str, Any]:
        url = os.environ.get("JOB_AGENT_ROLE_SHEET_CSV_URL", "").strip()
        if not url:
            return {"ok": False, "enabled": False}
        try:
            rows = fetch_csv_rows(url)
        except Exception as exc:
            return {"ok": False, "enabled": True, "error": str(exc)}

        ai_roles: List[str] = []
        web2_roles: List[str] = []
        web3_roles: List[str] = []
        for row in rows:
            ai = (row.get("AI") or "").strip()
            web2 = (row.get("Web2") or "").strip()
            web3 = (row.get("Web3") or "").strip()
            if ai:
                ai_roles.append(ai)
            if web2:
                web2_roles.append(web2)
            if web3:
                web3_roles.append(web3)

        def uniq(items: List[str]) -> List[str]:
            seen = set()
            out: List[str] = []
            for item in items:
                key = item.strip().lower()
                if not key or key in seen:
                    continue
                seen.add(key)
                out.append(item.strip())
            return out

        ai_roles = uniq(ai_roles)
        web2_roles = uniq(web2_roles)
        web3_roles = uniq(web3_roles)

        core_terms = [
            "growth",
            "marketing",
            "acquisition",
            "community",
            "bd",
            "business development",
            "partnership",
            "lead generation",
            "content",
            "social",
            "product marketing",
            "performance marketing",
            "brand",
        ]
        trading_terms = [
            "trader",
            "market maker",
            "market-making",
            "quant trader",
        ]

        def matches_any(role: str, terms: List[str]) -> bool:
            lowered = role.lower()
            return any(term in lowered for term in terms)

        web3_core = [role for role in web3_roles if matches_any(role, core_terms)]
        adjacent = [role for role in (ai_roles + web2_roles) if matches_any(role, core_terms)]
        trading_optional = [role for role in (web3_roles + web2_roles) if matches_any(role, trading_terms)]

        payload = {
            "source_url": url,
            "updated_at": now_iso(),
            "web3_core": web3_core,
            "adjacent": adjacent,
            "trading_optional": trading_optional,
        }

        with self.connect() as conn:
            conn.execute(
                "update profile set role_targets = ?, updated_at = ? where id = 1",
                (json.dumps(payload, ensure_ascii=False), now_iso()),
            )
        return {
            "ok": True,
            "enabled": True,
            "counts": {
                "web3_total": len(web3_roles),
                "web3_core": len(web3_core),
                "adjacent": len(adjacent),
                "trading_optional": len(trading_optional),
            },
        }

    def load_manual_role_targets(self) -> List[Dict[str, str]]:
        if not MANUAL_ROLE_TARGETS_PATH.exists():
            return []
        raw = json.loads(MANUAL_ROLE_TARGETS_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError(f"Manual role targets must be a list: {MANUAL_ROLE_TARGETS_PATH}")
        items: List[Dict[str, str]] = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            items.append({str(key): str(value or "").strip() for key, value in entry.items() if key is not None})
        return items

    def is_target_job(self, job: Dict[str, str]) -> bool:
        title = (job.get("title") or "").lower()
        if any(bad in title for bad in TARGET_ROLE_EXCLUDES):
            return False
        return any(keyword in title for keyword in TARGET_ROLE_KEYWORDS)

    def is_generic_listing(self, job: Dict[str, Any]) -> bool:
        title = normalize_space(str(job.get("title") or "")).lower()
        description = normalize_space(str(job.get("description") or "")).lower()
        if title in GENERIC_LISTING_TITLES:
            return True
        if title.startswith("join our ") and any(term in title for term in ["community", "network", "talent"]):
            return True
        if any(phrase in description for phrase in GENERIC_LISTING_PHRASES):
            has_real_role_detail = any(term in description for term in ["responsibilities", "requirements", "what you'll do", "what you will do"])
            if not has_real_role_detail:
                return True
        return False

    def matches_profile_preferences(self, profile: Dict[str, Any], job: Dict[str, str]) -> bool:
        if str(job.get("source") or "").strip() == "Target Sheet":
            return True
        location_pref = str(profile.get("location_pref") or DEFAULT_LOCATION_PREF).strip()
        work_modes = str(profile.get("work_modes") or DEFAULT_WORK_MODES).strip()
        preferred_modes = split_pref_list(work_modes)
        remote_only = not preferred_modes or any(mode.startswith("remote") for mode in preferred_modes)
        if "onsite" in preferred_modes or "on-site" in preferred_modes:
            remote_only = False
        if "hybrid" in preferred_modes and not any(mode.startswith("remote") for mode in preferred_modes):
            remote_only = False

        job_location = str(job.get("location") or "")
        job_mode = str(job.get("work_mode") or "")
        job_description = str(job.get("description") or "")
        remote_match = any(is_remote_text(part) for part in (job_location, job_mode, job_description))

        if remote_only and not remote_match:
            return False

        location_pref_lower = location_pref.lower()
        if location_pref_lower and "remote" not in location_pref_lower:
            targets = split_pref_list(location_pref)
            haystack = " ".join([job_location.lower(), job_mode.lower(), job_description.lower()])
            if targets and not any(target in haystack for target in targets):
                return False

        return True

    def find_existing_job(self, conn: sqlite3.Connection, company: str, title: str, url: str) -> Optional[int]:
        if url:
            row = conn.execute("select id from jobs where url = ?", (url,)).fetchone()
            if row:
                return int(row["id"])
        row = conn.execute(
            "select id from jobs where lower(company) = lower(?) and lower(title) = lower(?)",
            (company, title),
        ).fetchone()
        return int(row["id"]) if row else None

    def should_track_in_discovery(self, job: Dict[str, Any]) -> bool:
        source = str(job.get("source") or "")
        title = str(job.get("title") or "").lower()
        stage = str(job.get("stage") or "")
        return (
            source in DISCOVERY_SOURCES
            and stage in {"sourced", "shortlisted", "connection"}
            and str(job.get("phase") or "") != "closed"
            and bool(job.get("url"))
            and (
                source == "Target Sheet"
                or (
                    any(keyword in title for keyword in DISCOVERY_ROLE_KEYWORDS)
                    and not any(blocker in title for blocker in DISCOVERY_ROLE_EXCLUDES)
                )
            )
        )

    def discovery_reason(self, profile: Dict[str, Any], job: Dict[str, Any]) -> str:
        if str(job.get("source") or "") == "Target Sheet":
            stage_hint = "Connection stage active." if str(job.get("stage") or "") == "connection" else ""
            location_hint = f" Location: {job.get('location')}." if job.get("location") else ""
            return shorten(
                f"Curated from your target sheet for direct tracking.{location_hint} Fit score {int(job.get('fit_score') or 0)}. {stage_hint}",
                220,
            )
        text = " ".join(
            [
                str(job.get("title") or ""),
                str(job.get("description") or ""),
                str(job.get("location") or ""),
                str(job.get("work_mode") or ""),
            ]
        ).lower()
        role_matches = match_terms(
            text,
            [
                "growth",
                "community",
                "content",
                "marketing",
                "product marketing",
                "social",
                "business development",
                "partnership",
                "ecosystem",
                "bd",
                "communications",
                "copywriter",
                "memes",
            ],
        )
        domain_matches = match_terms(
            text,
            [
                "crypto",
                "web3",
                "defi",
                "trading",
                "exchange",
                "perp",
                "lending",
                "dex",
                "on-chain",
            ],
        )
        profile_matches = match_terms(
            " ".join(
                [
                    str(profile.get("headline") or ""),
                    str(profile.get("target_roles") or ""),
                    str(profile.get("strengths") or ""),
                    str(profile.get("resume_text") or ""),
                ]
            ).lower(),
            role_matches[:3] + domain_matches[:3],
        )
        parts: List[str] = []
        if role_matches:
            parts.append(f"Role fit on {', '.join(dedupe_keep_order(role_matches)[:2])}")
        if domain_matches:
            parts.append(f"domain match on {', '.join(dedupe_keep_order(domain_matches)[:2])}")
        if not parts:
            role_focus = role_focus_text(job)
            parts.append(f"Matches your {role_focus} background")
        remote_hint = ""
        if is_remote_text(str(job.get("location") or "")) or is_remote_text(str(job.get("work_mode") or "")):
            remote_hint = " Remote-compatible."
        fit_score = int(job.get("fit_score") or 0)
        profile_hint = ""
        if profile_matches:
            profile_hint = f" Backed by your {', '.join(dedupe_keep_order(profile_matches)[:2])} experience."
        return shorten(f"{'; '.join(parts)}. Fit score {fit_score}.{profile_hint}{remote_hint}", 220)

    def ensure_discovery_item(self, conn: sqlite3.Connection, profile: Dict[str, Any], job: Dict[str, Any]) -> None:
        if not self.should_track_in_discovery(job):
            return
        job_id = int(job.get("id") or 0)
        if not job_id:
            return
        reason = self.discovery_reason(profile, job)
        existing = conn.execute("select id, seen_at from discovery_feed where job_id = ?", (job_id,)).fetchone()
        if existing:
            conn.execute(
                """
                update discovery_feed
                set reason = ?,
                    source = ?,
                    updated_at = ?
                where job_id = ?
                """,
                (reason, str(job.get("source") or ""), now_iso(), job_id),
            )
            return
        timestamp = now_iso()
        conn.execute(
            """
            insert into discovery_feed (job_id, source, reason, seen_at, created_at, updated_at)
            values (?, ?, ?, '', ?, ?)
            """,
            (job_id, str(job.get("source") or ""), reason, timestamp, timestamp),
        )

    def backfill_discovery_feed(self, jobs: List[Dict[str, Any]]) -> None:
        profile = self.get_profile()
        with self.connect() as conn:
            for job in jobs:
                self.ensure_discovery_item(conn, profile, job)

    def build_discovery_feed(self, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        self.backfill_discovery_feed(jobs)
        with self.connect() as conn:
            rows = conn.execute(
                """
                select
                    discovery_feed.id as feed_id,
                    discovery_feed.reason,
                    discovery_feed.source as feed_source,
                    discovery_feed.seen_at,
                    discovery_feed.created_at as discovered_at,
                    jobs.*
                from discovery_feed
                join jobs on jobs.id = discovery_feed.job_id
                where jobs.phase != 'closed'
                order by
                    case when coalesce(discovery_feed.seen_at, '') = '' then 0 else 1 end,
                    case when jobs.stage = 'connection' then 0 else 1 end,
                    jobs.fit_score desc,
                    discovery_feed.created_at desc
                limit 12
                """
            ).fetchall()
        items = [dict(row) for row in rows]
        filtered = [item for item in items if self.should_track_in_discovery(item)]
        return filtered[:12]

    def mark_discovery_seen(self, job_id: int) -> Dict[str, Any]:
        if not job_id:
            raise ValueError("job_id is required.")
        with self.connect() as conn:
            row = conn.execute("select * from discovery_feed where job_id = ?", (job_id,)).fetchone()
            if not row:
                job = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
                if not job:
                    raise ValueError("Job not found.")
                self.ensure_discovery_item(conn, self.get_profile(), dict(job))
            conn.execute(
                "update discovery_feed set seen_at = ?, updated_at = ? where job_id = ?",
                (now_iso(), now_iso(), job_id),
            )
            result = conn.execute(
                """
                select
                    discovery_feed.id as feed_id,
                    discovery_feed.reason,
                    discovery_feed.source as feed_source,
                    discovery_feed.seen_at,
                    discovery_feed.created_at as discovered_at,
                    jobs.*
                from discovery_feed
                join jobs on jobs.id = discovery_feed.job_id
                where jobs.id = ?
                """,
                (job_id,),
            ).fetchone()
        return dict(result) if result else {}

    def sync_manual_role_target(self, raw_job: Dict[str, str]) -> Optional[Dict[str, Any]]:
        profile = self.get_profile()
        stage = str(raw_job.get("stage") or "connection").strip() or "connection"
        data = {
            "company": str(raw_job.get("company") or "").strip(),
            "title": str(raw_job.get("title") or "").strip(),
            "url": str(raw_job.get("url") or "").strip(),
            "source": str(raw_job.get("source") or "Target Sheet").strip() or "Target Sheet",
            "location": str(raw_job.get("location") or "").strip(),
            "work_mode": str(raw_job.get("work_mode") or "").strip(),
            "compensation": str(raw_job.get("compensation") or "").strip(),
            "description": str(raw_job.get("description") or "").strip(),
            "notes": str(raw_job.get("notes") or "").strip(),
            "tags": str(raw_job.get("tags") or "").strip(),
            "stage": stage,
            "phase": stage_to_phase(stage),
            "next_action_date": str(raw_job.get("next_action_date") or "").strip() or (plus_days_iso(3) if stage == "connection" else ""),
            "last_contact_date": str(raw_job.get("last_contact_date") or "").strip() or (today_iso() if stage == "connection" else ""),
            "applied_at": str(raw_job.get("applied_at") or "").strip(),
            "updated_at": now_iso(),
        }
        if not data["company"] or not data["title"] or self.is_generic_listing(data):
            return None
        if not self.matches_profile_preferences(profile, data):
            return None
        data["fit_score"] = self.compute_fit_score(profile, data)

        with self.connect() as conn:
            existing_id = self.find_existing_job(conn, data["company"], data["title"], data["url"])
            if existing_id:
                row = conn.execute("select * from jobs where id = ?", (existing_id,)).fetchone()
                if not row:
                    return None
                current = dict(row)
                merged_tags = ", ".join(
                    dedupe_keep_order(split_tags(str(current.get("tags") or "")) + split_tags(data["tags"]))
                )
                current_stage = str(current.get("stage") or "").strip() or data["stage"]
                current_phase = str(current.get("phase") or "").strip() or stage_to_phase(current_stage)
                conn.execute(
                    """
                    update jobs
                    set url = ?,
                        source = ?,
                        location = ?,
                        work_mode = ?,
                        compensation = ?,
                        description = ?,
                        notes = ?,
                        tags = ?,
                        fit_score = ?,
                        stage = ?,
                        phase = ?,
                        next_action_date = ?,
                        last_contact_date = ?,
                        applied_at = ?,
                        updated_at = ?
                    where id = ?
                    """,
                    (
                        data["url"] or current.get("url") or "",
                        data["source"] or current.get("source") or "",
                        data["location"] or current.get("location") or "",
                        data["work_mode"] or current.get("work_mode") or "",
                        data["compensation"] or current.get("compensation") or "",
                        prefer_richer_text(str(current.get("description") or ""), data["description"]),
                        prefer_richer_text(str(current.get("notes") or ""), data["notes"]),
                        merged_tags,
                        max(int(current.get("fit_score") or 0), data["fit_score"]),
                        current_stage,
                        current_phase,
                        str(current.get("next_action_date") or "") or data["next_action_date"],
                        str(current.get("last_contact_date") or "") or data["last_contact_date"],
                        str(current.get("applied_at") or "") or data["applied_at"],
                        now_iso(),
                        existing_id,
                    ),
                )
                row = conn.execute("select * from jobs where id = ?", (existing_id,)).fetchone()
                job = dict(row) if row else None
                if job:
                    self.ensure_discovery_item(conn, profile, job)
                return job

            created_at = now_iso()
            cur = conn.execute(
                """
                insert into jobs (
                    company, title, url, source, location, work_mode, compensation,
                    description, notes, tags, stage, phase, fit_score, next_action_date,
                    last_contact_date, applied_at, created_at, updated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["company"],
                    data["title"],
                    data["url"],
                    data["source"],
                    data["location"],
                    data["work_mode"],
                    data["compensation"],
                    data["description"],
                    data["notes"],
                    data["tags"],
                    data["stage"],
                    data["phase"],
                    data["fit_score"],
                    data["next_action_date"],
                    data["last_contact_date"],
                    data["applied_at"],
                    created_at,
                    data["updated_at"],
                ),
            )
            new_id = int(cur.lastrowid)
            conn.execute(
                "insert into activities (job_id, kind, note, created_at) values (?, ?, ?, ?)",
                (new_id, "curated_import", f"Synced from {data['source']}", now_iso()),
            )
            row = conn.execute("select * from jobs where id = ?", (new_id,)).fetchone()
            job = dict(row) if row else None
            if job:
                self.ensure_discovery_item(conn, profile, job)
            return job

    def upsert_imported_job(self, raw_job: Dict[str, str]) -> Optional[Dict[str, Any]]:
        profile = self.get_profile()
        stage = "sourced"
        data = {
            "company": str(raw_job.get("company") or "").strip(),
            "title": str(raw_job.get("title") or "").strip(),
            "url": str(raw_job.get("url") or "").strip(),
            "source": str(raw_job.get("source") or "").strip(),
            "location": str(raw_job.get("location") or "").strip(),
            "work_mode": str(raw_job.get("work_mode") or "").strip(),
            "compensation": str(raw_job.get("compensation") or "").strip(),
            "description": str(raw_job.get("description") or "").strip(),
            "notes": str(raw_job.get("notes") or "").strip(),
            "tags": str(raw_job.get("tags") or "").strip(),
            "stage": stage,
            "phase": stage_to_phase(stage),
            "next_action_date": "",
            "last_contact_date": "",
            "applied_at": "",
            "updated_at": now_iso(),
        }
        if not data["company"] or not data["title"]:
            return None
        if not self.is_target_job(data):
            return None
        if self.is_generic_listing(data):
            return None
        if not self.matches_profile_preferences(profile, data):
            return None
        data["fit_score"] = self.compute_fit_score(profile, data)
        if data["fit_score"] < 34:
            return None

        with self.connect() as conn:
            existing_id = self.find_existing_job(conn, data["company"], data["title"], data["url"])
            if existing_id:
                data["job_id"] = existing_id
                conn.execute(
                    """
                    update jobs
                    set source = case when source = '' then :source else source end,
                        location = case when location = '' then :location else location end,
                        work_mode = case when work_mode = '' then :work_mode else work_mode end,
                        compensation = case when compensation = '' then :compensation else compensation end,
                        description = case when description = '' then :description else description end,
                        notes = case when notes = '' then :notes else notes end,
                        tags = case when tags = '' then :tags else tags end,
                        fit_score = case when :fit_score > fit_score then :fit_score else fit_score end,
                        updated_at = :updated_at
                    where id = :job_id
                    """,
                    data,
                )
                row = conn.execute("select * from jobs where id = ?", (existing_id,)).fetchone()
                job = dict(row) if row else None
                if job:
                    self.ensure_discovery_item(conn, profile, job)
                return job

            created_at = now_iso()
            cur = conn.execute(
                """
                insert into jobs (
                    company, title, url, source, location, work_mode, compensation,
                    description, notes, tags, stage, phase, fit_score, next_action_date,
                    last_contact_date, applied_at, created_at, updated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["company"],
                    data["title"],
                    data["url"],
                    data["source"],
                    data["location"],
                    data["work_mode"],
                    data["compensation"],
                    data["description"],
                    data["notes"],
                    data["tags"],
                    data["stage"],
                    data["phase"],
                    data["fit_score"],
                    data["next_action_date"],
                    data["last_contact_date"],
                    data["applied_at"],
                    created_at,
                    data["updated_at"],
                ),
            )
            new_id = int(cur.lastrowid)
            conn.execute(
                "insert into activities (job_id, kind, note, created_at) values (?, ?, ?, ?)",
                (new_id, "import", f"Imported from {data['source']}", now_iso()),
            )
            row = conn.execute("select * from jobs where id = ?", (new_id,)).fetchone()
            job = dict(row) if row else None
            if job:
                self.ensure_discovery_item(conn, profile, job)
            return job

    def _import_cryptojobslist(self) -> List[Dict[str, Any]]:
        xml_text = fetch_text("https://api.cryptojobslist.com/jobs.rss")
        root = ET.fromstring(xml_text)
        namespaces = {
            "dc": "http://purl.org/dc/elements/1.1/",
            "media": "http://search.yahoo.com/mrss/",
        }
        imported: List[Dict[str, Any]] = []
        for item in root.findall("./channel/item"):
            title_text = strip_tags(item.findtext("title") or "")
            link = strip_tags(item.findtext("link") or "")
            description = strip_tags(item.findtext("description") or "")
            company = strip_tags(item.findtext("{http://purl.org/dc/elements/1.1/}creator") or "")
            location = strip_tags(item.findtext("{http://search.yahoo.com/mrss/}location") or "")
            title = title_text
            if " at " in title_text and not company:
                title, company = title_text.split(" at ", 1)
            if not company:
                company = "Unknown"
            match = re.search(r"(remote|hybrid|onsite|on-site)", description, flags=re.I)
            work_mode = match.group(1) if match else ""
            imported_job = self.upsert_imported_job(
                {
                    "company": company.strip(),
                    "title": title.strip(),
                    "url": link,
                    "source": "CryptoJobsList",
                    "location": location,
                    "work_mode": work_mode,
                    "compensation": "",
                    "description": description,
                    "notes": "",
                }
            )
            if imported_job:
                imported.append(imported_job)
        return imported

    def _extract_script_json(self, html: str, script_id: str = "__NEXT_DATA__") -> Optional[Dict[str, Any]]:
        pattern = rf'<script[^>]+id="{re.escape(script_id)}"[^>]*>(.*?)</script>'
        match = re.search(pattern, html, flags=re.S)
        if not match:
            return None
        try:
            return json.loads(match.group(1))
        except Exception:
            return None

    def _extract_json_array(self, html: str, marker: str) -> List[Dict[str, Any]]:
        start = html.find(marker)
        if start < 0:
            return []
        bracket_start = html.find("[", start)
        if bracket_start < 0:
            return []
        depth = 0
        in_string = False
        escaped = False
        for index in range(bracket_start, len(html)):
            char = html[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "[":
                depth += 1
            elif char == "]":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(html[bracket_start : index + 1])
                    except Exception:
                        return []
                    return parsed if isinstance(parsed, list) else []
        return []

    def _walk(self, node: Any) -> List[Any]:
        out: List[Any] = []
        stack = [node]
        while stack:
            current = stack.pop()
            out.append(current)
            if isinstance(current, dict):
                stack.extend(current.values())
            elif isinstance(current, list):
                stack.extend(current)
        return out

    def _import_solana_jobs(self) -> List[Dict[str, Any]]:
        html = fetch_text("https://jobs.solana.com/jobs")
        imported: List[Dict[str, Any]] = []
        anchor = html.rfind('],"currentJob"')
        candidates: List[Dict[str, Any]] = []
        if anchor > 0:
            positions = [match.start() for match in re.finditer(r'"jobs":\[', html[:anchor])]
            for position in reversed(positions):
                parsed = self._extract_json_array(html[position:], '"jobs":[')
                if parsed and isinstance(parsed[0], dict) and parsed[0].get("title") and parsed[0].get("url"):
                    candidates = parsed
                    break
        if not candidates:
            for match in re.finditer(
                r'href="(?P<href>/companies/(?P<company>[^/]+)/jobs/[^"#]+)#content"[^>]*data-testid="job-title"[^>]*>(?P<title>.*?)</a>',
                html,
                flags=re.S,
            ):
                candidates.append(
                    {
                        "title": strip_tags(match.group("title")),
                        "url": "https://jobs.solana.com" + match.group("href"),
                        "organization": {"name": match.group("company").replace("-", " ").title()},
                        "workMode": "",
                        "locations": [],
                        "compensationAmountMinCents": None,
                        "compensationAmountMaxCents": None,
                        "compensationCurrency": "",
                    }
                )
        for node in candidates:
            title = str(node.get("title") or "").strip()
            url = str(node.get("url") or "").strip()
            organization = node.get("organization") if isinstance(node.get("organization"), dict) else {}
            company = str(organization.get("name") or "").strip()
            if not title or not url or not company:
                continue
            work_mode = str(node.get("workMode") or "").strip().replace("_", "-")
            locations = node.get("locations") if isinstance(node.get("locations"), list) else []
            location = "; ".join(str(x).strip() for x in locations if str(x).strip())
            compensation = ""
            min_cents = node.get("compensationAmountMinCents")
            max_cents = node.get("compensationAmountMaxCents")
            currency = str(node.get("compensationCurrency") or "").strip()
            if min_cents or max_cents:
                parts = []
                if min_cents:
                    parts.append(f"{currency} {int(min_cents) / 100:,.0f}")
                if max_cents:
                    parts.append(f"{currency} {int(max_cents) / 100:,.0f}")
                compensation = " - ".join(parts).strip()

            imported_job = self.upsert_imported_job(
                {
                    "company": company,
                    "title": title,
                    "url": url,
                    "source": "Solana Jobs",
                    "location": location,
                    "work_mode": work_mode,
                    "compensation": compensation,
                    "description": "",
                    "notes": "",
                }
            )
            if imported_job:
                imported.append(imported_job)
        return imported

    def import_jobs(self) -> Dict[str, Any]:
        role_targets: Dict[str, Any] = {}
        try:
            role_targets = self.import_role_targets()
        except Exception as exc:
            role_targets = {"ok": False, "enabled": bool(ROLE_SHEET_CSV_URL), "error": str(exc)}
        manual_roles: List[Dict[str, Any]] = []
        manual_error = ""
        try:
            manual_roles = [
                job
                for job in (self.sync_manual_role_target(item) for item in self.load_manual_role_targets())
                if job
            ]
        except Exception as exc:
            manual_error = str(exc)
        cryptojobs = self._import_cryptojobslist()
        solana = self._import_solana_jobs()
        imported = manual_roles + cryptojobs + solana
        imported.sort(key=lambda item: (item.get("fit_score") or 0, item.get("updated_at") or ""), reverse=True)
        result = {
            "imported": imported[:50],
            "count": len(imported),
            "sources": {
                "Target Sheet": len(manual_roles),
                "CryptoJobsList": len(cryptojobs),
                "Solana Jobs": len(solana),
            },
            "role_targets": role_targets,
        }
        if manual_error:
            result["manual_error"] = manual_error
        return result

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                select
                    jobs.*,
                    count(activities.id) as activity_count,
                    max(activities.created_at) as latest_activity_at
                from jobs
                left join activities on activities.job_id = jobs.id
                group by jobs.id
                order by
                    case jobs.phase
                        when 'advanced' then 1
                        when 'intermediary' then 2
                        when 'beginning' then 3
                        else 4
                    end,
                    jobs.fit_score desc,
                    jobs.updated_at desc
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def get_job(self, job_id: int) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        return dict(row) if row else {}

    def recent_activity(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                select activities.*, jobs.company, jobs.title
                from activities
                join jobs on jobs.id = activities.job_id
                order by activities.created_at desc
                limit ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_inbox_state(self) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("select * from inbox_state where id = 1").fetchone()
        state = dict(row) if row else {}
        env_email = os.environ.get("JOB_AGENT_GMAIL_EMAIL", "").strip()
        app_password = os.environ.get("JOB_AGENT_GMAIL_APP_PASSWORD", "").strip()
        profile = self.get_profile()
        configured_email = env_email or state.get("email_address") or profile.get("notes", "")
        return {
            "provider": state.get("provider", "gmail-imap"),
            "email_address": env_email or state.get("email_address", ""),
            "connected": bool((env_email or state.get("email_address")) and app_password),
            "needs_app_password": not bool(app_password),
            "last_uid": int(state.get("last_uid") or 0),
            "last_checked_at": state.get("last_checked_at", ""),
            "last_error": state.get("last_error", ""),
        }

    def _save_inbox_state(
        self,
        *,
        email_address: Optional[str] = None,
        last_uid: Optional[int] = None,
        last_checked_at: Optional[str] = None,
        last_error: Optional[str] = None,
    ) -> None:
        with self.connect() as conn:
            current = conn.execute("select * from inbox_state where id = 1").fetchone()
            base = dict(current) if current else {}
            conn.execute(
                """
                update inbox_state
                set email_address = ?,
                    last_uid = ?,
                    last_checked_at = ?,
                    last_error = ?,
                    updated_at = ?
                where id = 1
                """,
                (
                    email_address if email_address is not None else base.get("email_address", ""),
                    int(last_uid if last_uid is not None else base.get("last_uid", 0) or 0),
                    last_checked_at if last_checked_at is not None else base.get("last_checked_at", ""),
                    last_error if last_error is not None else base.get("last_error", ""),
                    now_iso(),
                ),
            )

    def _gmail_credentials(self) -> Tuple[str, str]:
        email_address = os.environ.get("JOB_AGENT_GMAIL_EMAIL", "").strip()
        app_password = os.environ.get("JOB_AGENT_GMAIL_APP_PASSWORD", "").strip()
        if not email_address or not app_password:
            raise ValueError("Gmail watcher needs JOB_AGENT_GMAIL_EMAIL and JOB_AGENT_GMAIL_APP_PASSWORD.")
        return email_address, app_password

    def _match_email_to_job(self, jobs: List[Dict[str, Any]], text: str, sender: str, subject: str) -> Optional[Dict[str, Any]]:
        haystack = normalize_token_text(" ".join([text, sender, subject]))
        best_job: Optional[Dict[str, Any]] = None
        best_score = 0
        for job in jobs:
            score = 0
            company = str(job.get("company") or "")
            title = str(job.get("title") or "")
            company_norm = normalize_token_text(company)
            title_norm = normalize_token_text(title)
            company_tokens = [token for token in tokens(company) if len(token) > 2]
            title_tokens = [token for token in tokens(title) if len(token) > 2]
            if company_norm and company_norm in haystack:
                score += 10
            score += sum(2 for token in company_tokens if token in haystack)
            if title_norm and title_norm in haystack:
                score += 6
            title_overlap = sum(1 for token in title_tokens if token in haystack)
            score += min(4, title_overlap)
            if score > best_score:
                best_score = score
                best_job = job
        return best_job if best_job and best_score >= 6 else None

    def _classify_email_update(self, sender: str, subject: str, body: str) -> Tuple[str, str, str]:
        text = normalize_space(" ".join([sender, subject, body])).lower()
        if any(term in text for term in ["offer letter", "job offer", "offer for", "we are pleased to offer"]):
            return ("offer", "email_offer", "Offer-related email detected.")
        if any(term in text for term in ["interview", "schedule a call", "book a time", "meet with", "speaking with the team", "recruiter call", "final round"]):
            return ("interview", "email_interview", "Interview-related email detected.")
        if any(term in text for term in ["unfortunately", "not moving forward", "we regret", "rejection", "not selected"]):
            return ("lost", "email_rejection", "Rejection email detected.")
        if any(term in text for term in ["application received", "thank you for applying", "received your application", "we have received"]) and not any(
            term in text for term in ["interview", "schedule", "call", "next step", "assessment"]
        ):
            return ("", "email_ack", "Application acknowledgment detected.")
        if any(term in text for term in ["next step", "assignment", "assessment", "question for you", "would love to chat", "reply with", "availability"]):
            return ("response", "email_response", "Recruiter response detected.")
        return ("response", "email_response", "Job-related email detected.")

    def sync_gmail(self) -> Dict[str, Any]:
        email_address, app_password = self._gmail_credentials()
        state = self.get_inbox_state()
        last_uid = int(state.get("last_uid") or 0)
        jobs = self.list_jobs()
        processed = 0
        matched = 0
        updates: List[Dict[str, Any]] = []
        highest_uid = last_uid
        try:
            client = imaplib.IMAP4_SSL(GMAIL_IMAP_HOST)
            client.login(email_address, app_password)
            client.select("INBOX")
            criteria = f"(UID {last_uid + 1}:*)"
            status, data = client.uid("search", None, criteria)
            if status != "OK":
                raise RuntimeError("Unable to search Gmail inbox.")
            uids = [item for item in (data[0] or b"").split() if item]
            for uid_bytes in uids[-50:]:
                uid = int(uid_bytes.decode("utf-8", errors="replace") or "0")
                highest_uid = max(highest_uid, uid)
                status, fetched = client.uid("fetch", uid_bytes, "(RFC822)")
                if status != "OK" or not fetched or not fetched[0]:
                    continue
                raw_message = fetched[0][1]
                if not raw_message:
                    continue
                message = email.message_from_bytes(raw_message)
                sender = decode_mime_header(message.get("From", ""))
                subject = decode_mime_header(message.get("Subject", ""))
                body = extract_email_text(message)
                processed += 1
                matched_job = self._match_email_to_job(jobs, body, sender, subject)
                if not matched_job:
                    continue
                matched += 1
                stage, kind, classifier_note = self._classify_email_update(sender, subject, body)
                summary_bits = [classifier_note, f"From: {sender}", f"Subject: {subject}"]
                note = shorten(" | ".join(bit for bit in summary_bits if bit), 600)
                current = self.get_job(int(matched_job["id"]))
                update_payload: Dict[str, Any] = {**current}
                update_payload["id"] = current["id"]
                update_payload["last_contact_date"] = today_iso()
                update_payload["activity_kind"] = kind
                update_payload["activity_note"] = note
                if stage:
                    update_payload["stage"] = stage
                    if stage in {"response", "interview", "offer"}:
                        update_payload["next_action_date"] = today_iso()
                    elif stage == "lost":
                        update_payload["next_action_date"] = ""
                saved = self.save_job(update_payload)
                updates.append(
                    {
                        "job_id": saved.get("id"),
                        "company": saved.get("company"),
                        "title": saved.get("title"),
                        "stage": saved.get("stage"),
                        "subject": subject,
                    }
                )
            client.logout()
            self._save_inbox_state(
                email_address=email_address,
                last_uid=highest_uid,
                last_checked_at=now_iso(),
                last_error="",
            )
            return {
                "connected": True,
                "processed": processed,
                "matched": matched,
                "updates": updates[:20],
                "last_uid": highest_uid,
            }
        except Exception as exc:
            self._save_inbox_state(
                email_address=email_address,
                last_uid=highest_uid,
                last_checked_at=now_iso(),
                last_error=str(exc),
            )
            raise

    def metric_highlights(self, profile: Dict[str, Any], role_focus: str = "") -> List[str]:
        resume_text = str(profile.get("resume_text") or "")
        strengths = str(profile.get("strengths") or "")
        raw_lines = [normalize_space(line) for line in re.split(r"[\n•]+", resume_text) if normalize_space(line)]
        priority_terms = {
            "growth": ["growth", "tvl", "followers", "volume", "campaign", "users"],
            "community": ["community", "discord", "telegram", "followers", "retention"],
            "content": ["content", "twitter", "followers", "brand", "educational"],
            "partnerships": ["partnership", "ecosystem", "liquidity", "onboarding", "whales"],
        }.get(role_focus or "growth", [])
        scored: List[tuple[int, str]] = []
        for line in raw_lines:
            score = 0
            if re.search(r"[$~]?\d[\d,+.%]*", line):
                score += 3
            if any(term in line.lower() for term in priority_terms):
                score += 3
            if "fusionx" in line.lower() or "timeswap" in line.lower():
                score += 1
            if score:
                scored.append((score, shorten(line, 190)))
        scored.sort(key=lambda item: item[0], reverse=True)
        picks = dedupe_keep_order([line for _, line in scored])[:4]
        if picks:
            return picks
        fallback = sentence_chunks(strengths)[:3]
        return fallback if fallback else ["5 years of deep on-chain experience across DeFi growth, community, BD, and user retention."]

    def lore_points(self, profile: Dict[str, Any], role_focus: str = "") -> List[str]:
        base = [
            "I use the crypto products I help grow, so my feedback is grounded in real user behavior rather than theory.",
            "I bridge product, community, content, and partnerships rather than operating as a narrow channel specialist.",
            "I spend time in the market every day, which helps me spot what narratives, flows, and incentives actually move users.",
        ]
        if role_focus == "community":
            base.insert(1, "I build retention loops inside Discord, Telegram, and social channels instead of chasing empty vanity metrics.")
        elif role_focus == "content":
            base.insert(1, "I translate complex DeFi mechanics into copy and campaigns that normal users can actually act on.")
        elif role_focus == "partnerships":
            base.insert(1, "I can move from relationship-building to execution, co-marketing, and liquidity/user onboarding without hand-holding.")
        elif role_focus == "growth":
            base.insert(1, "I think in funnels, activation, retention, and GTM sequencing, not just posting volume.")
        strengths = sentence_chunks(str(profile.get("strengths") or ""))
        notes = sentence_chunks(str(profile.get("notes") or ""))
        return dedupe_keep_order(base + strengths[:2] + notes[:2])[:4]

    def profile_completeness(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        checks = [
            ("full_name", "full name", 1.0),
            ("headline", "headline", 1.2),
            ("target_roles", "target roles", 1.3),
            ("strengths", "strengths", 1.3),
            ("resume_text", "resume text", 1.5),
            ("preferred_companies", "preferred companies", 0.8),
            ("linkedin_url", "LinkedIn", 0.8),
            ("twitter_url", "X/Twitter", 0.5),
            ("location_pref", "location preference", 0.7),
            ("work_modes", "work modes", 0.7),
        ]
        total_weight = sum(weight for _, _, weight in checks)
        filled_weight = 0.0
        missing: List[str] = []
        for key, label, weight in checks:
            if str(profile.get(key) or "").strip():
                filled_weight += weight
            else:
                missing.append(label)
        score = int(round((filled_weight / total_weight) * 100)) if total_weight else 0
        return {
            "score": max(0, min(100, score)),
            "missing": missing[:4],
            "status": "ready" if score >= 80 else "needs_work" if score >= 55 else "thin",
        }

    def candidate_focus(self, profile: Dict[str, Any]) -> Dict[str, Any]:
        roles = dedupe_keep_order(
            [
                item.strip()
                for item in re.split(r"[,/|]+", str(profile.get("target_roles") or ""))
                if item.strip()
            ]
        )
        preferred_companies = dedupe_keep_order(
            [
                item.strip()
                for item in re.split(r"[,/|]+", str(profile.get("preferred_companies") or ""))
                if item.strip()
            ]
        )
        role_targets: Dict[str, Any] = {}
        try:
            loaded = json.loads(str(profile.get("role_targets") or ""))
            if isinstance(loaded, dict):
                role_targets = loaded
        except Exception:
            role_targets = {}
        target_sheet_counts = {
            "web3_core": len(role_targets.get("web3_core") or []),
            "adjacent": len(role_targets.get("adjacent") or []),
            "trading_optional": len(role_targets.get("trading_optional") or []),
        }
        return {
            "headline": str(profile.get("headline") or "").strip(),
            "roles": roles[:6],
            "location_pref": str(profile.get("location_pref") or DEFAULT_LOCATION_PREF).strip(),
            "work_modes": str(profile.get("work_modes") or DEFAULT_WORK_MODES).strip(),
            "preferred_companies": preferred_companies[:6],
            "target_sheet_counts": target_sheet_counts,
        }

    def job_match_diagnostics(self, profile: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
        stage = str(job.get("stage") or "sourced")
        fit_score = int(job.get("fit_score") or 0)
        job_text = " ".join(
            [
                str(job.get("title") or ""),
                str(job.get("company") or ""),
                str(job.get("description") or ""),
                str(job.get("notes") or ""),
                str(job.get("location") or ""),
                str(job.get("work_mode") or ""),
            ]
        ).lower()
        profile_text = " ".join(
            [
                str(profile.get("headline") or ""),
                str(profile.get("target_roles") or ""),
                str(profile.get("strengths") or ""),
                str(profile.get("resume_text") or ""),
                str(profile.get("notes") or ""),
            ]
        ).lower()
        role_hits = dedupe_keep_order(
            match_terms(
                job_text,
                [
                    "growth",
                    "community",
                    "content",
                    "marketing",
                    "product marketing",
                    "business development",
                    "bd",
                    "partnership",
                    "ecosystem",
                    "social",
                    "copywriter",
                    "communications",
                    "creator",
                ],
            )
        )
        domain_hits = dedupe_keep_order(
            match_terms(
                job_text,
                ["crypto", "web3", "defi", "exchange", "dex", "trading", "perp", "on-chain", "wallet", "community"],
            )
        )
        profile_hits = dedupe_keep_order(match_terms(profile_text, role_hits[:3] + domain_hits[:3]))
        remote_ready = any(
            is_remote_text(part)
            for part in (str(job.get("location") or ""), str(job.get("work_mode") or ""), str(job.get("description") or ""))
        )
        blockers: List[str] = []
        if self.is_generic_listing(job):
            blockers.append("generic listing with limited role detail")
        if "remote" in str(profile.get("work_modes") or DEFAULT_WORK_MODES).lower() and not remote_ready:
            blockers.append("not clearly remote yet")
        if fit_score < 55:
            blockers.append("fit score is still light")
        if not str(job.get("description") or "").strip():
            blockers.append("role description is thin")

        strengths: List[str] = []
        if role_hits:
            strengths.append(f"Role match on {', '.join(role_hits[:2])}")
        if domain_hits:
            strengths.append(f"Domain match on {', '.join(domain_hits[:2])}")
        if profile_hits:
            strengths.append(f"Backed by your {', '.join(profile_hits[:2])} experience")
        if remote_ready:
            strengths.append("Remote-compatible setup")
        if not strengths:
            strengths.append("Worth a manual look for adjacent fit")

        readiness_score = fit_score
        readiness_score += min(10, len(role_hits) * 4)
        readiness_score += min(8, len(domain_hits) * 3)
        readiness_score += 6 if remote_ready else -4
        readiness_score -= min(18, len(blockers) * 6)
        if stage == "connection":
            readiness_score += 12
        elif stage in {"response", "interview", "final_round", "offer"}:
            readiness_score += 16
        elif stage in {"agent_applied", "applied", "follow_up"}:
            readiness_score += 10
        readiness_score = max(0, min(100, readiness_score))

        if stage == "connection":
            bucket = "warm_network"
            action_label = "Reconnect and convert"
            action_reason = "Relationship already exists, so a warm conversion matters more than cold applying."
        elif stage in {"agent_applied", "applied", "follow_up", "response", "interview", "final_round", "offer"}:
            bucket = "active_process"
            action_label = "Keep momentum"
            action_reason = "This role is already live in your pipeline and needs fast, clean follow-through."
        elif readiness_score >= 76 and not blockers:
            bucket = "apply_now"
            action_label = "Apply now"
            action_reason = "This one is aligned enough to ship with light tailoring."
        elif readiness_score >= 60 and not self.is_generic_listing(job):
            bucket = "tailor_next"
            action_label = "Research and tailor"
            action_reason = "The match is promising, but the packet should be sharpened before submission."
        else:
            bucket = "deprioritize"
            action_label = "Keep in backlog"
            action_reason = "Don’t force this one unless new information improves the case."

        summary_bits = [strengths[0]]
        if blockers:
            summary_bits.append(f"Main gap: {blockers[0]}")
        summary_bits.append(action_reason)
        summary = shorten(" ".join(summary_bits), 240)

        return {
            "readiness_score": readiness_score,
            "bucket": bucket,
            "action_label": action_label,
            "action_reason": action_reason,
            "summary": summary,
            "signals": strengths[:4],
            "gaps": blockers[:4],
            "role_hits": role_hits[:4],
            "domain_hits": domain_hits[:4],
            "remote_ready": remote_ready,
            "fit_label": "strong" if readiness_score >= 76 else "promising" if readiness_score >= 60 else "speculative",
        }

    def build_candidate_cockpit(
        self,
        profile: Dict[str, Any],
        jobs: List[Dict[str, Any]],
        discovery_feed: List[Dict[str, Any]],
        connection_jobs: List[Dict[str, Any]],
        apply_queue: List[Dict[str, Any]],
        applied_jobs: List[Dict[str, Any]],
        agent_applied_jobs: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        completeness = self.profile_completeness(profile)
        focus = self.candidate_focus(profile)
        apply_now = [job for job in jobs if str(job.get("readiness_bucket") or "") == "apply_now"]
        tailor_next = [job for job in jobs if str(job.get("readiness_bucket") or "") == "tailor_next"]
        active_process = [job for job in jobs if str(job.get("readiness_bucket") or "") == "active_process"]
        warm_network = [job for job in jobs if str(job.get("readiness_bucket") or "") == "warm_network"]
        headline = (
            f"{len(apply_now)} ready-to-push roles, {len(active_process)} active processes, and "
            f"{len([item for item in discovery_feed if not item.get('seen_at')])} fresh leads."
        )
        if apply_now:
            next_best = f"Push {apply_now[0].get('company')} - {apply_now[0].get('title')} first."
        elif tailor_next:
            next_best = f"Research and tailor {tailor_next[0].get('company')} next."
        elif warm_network:
            next_best = f"Reconnect with {warm_network[0].get('company')} before going cold elsewhere."
        else:
            next_best = "Review the discovery feed and tighten the profile where needed."
        return {
            "headline": headline,
            "next_best_action": next_best,
            "profile_completeness": completeness,
            "focus": focus,
            "counts": {
                "apply_now": len(apply_now),
                "tailor_next": len(tailor_next),
                "warm_network": len(warm_network),
                "active_process": len(active_process),
                "agent_applied": len(agent_applied_jobs),
                "self_applied": len([job for job in applied_jobs if "self-applied" in {tag.lower() for tag in split_tags(str(job.get("tags") or ""))}]),
                "connections": len(connection_jobs),
            },
        }

    def build_opportunity_lanes(self, jobs: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        lanes = {
            "apply_now": [],
            "tailor_next": [],
            "warm_network": [],
            "active_process": [],
        }
        lane_order = ["apply_now", "tailor_next", "warm_network", "active_process"]
        for lane in lane_order:
            lane_jobs = [job for job in jobs if str(job.get("readiness_bucket") or "") == lane]
            lane_jobs.sort(
                key=lambda job: (
                    -(int(job.get("readiness_score") or 0)),
                    -(int(job.get("fit_score") or 0)),
                    str(job.get("updated_at") or ""),
                )
            )
            lanes[lane] = lane_jobs[:5]
        return lanes

    def build_alerts(
        self,
        jobs: List[Dict[str, Any]],
        activity: List[Dict[str, Any]],
        discovery_feed: List[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        alerts: List[Dict[str, str]] = []
        today = today_iso()
        for job in jobs:
            stage = str(job.get("stage") or "")
            if stage == "interview":
                alerts.append(
                    {
                        "level": "high",
                        "title": f"Interview active: {job.get('company')} - {job.get('title')}",
                        "detail": "Prioritize prep and same-day response handling.",
                    }
                )
            elif stage == "connection" and job.get("next_action_date") and job["next_action_date"] <= today:
                alerts.append(
                    {
                        "level": "medium",
                        "title": f"Connection follow-up due: {job.get('company')} - {job.get('title')}",
                        "detail": f"Reconnect with the relevant person by {job.get('next_action_date')}.",
                    }
                )
            elif job.get("next_action_date") and job["next_action_date"] <= today and job.get("phase") != "closed":
                alerts.append(
                    {
                        "level": "medium",
                        "title": f"Follow-up due: {job.get('company')} - {job.get('title')}",
                        "detail": f"Next action date is {job.get('next_action_date')}.",
                    }
                )
            elif stage in {"response", "final_round", "offer"}:
                alerts.append(
                    {
                        "level": "high",
                        "title": f"Momentum detected: {job.get('company')} - {job.get('title')}",
                        "detail": f"Current stage: {stage.replace('_', ' ')}.",
                    }
                )
        unread_feed = [item for item in discovery_feed if not item.get("seen_at")]
        if unread_feed:
            top_item = unread_feed[0]
            alerts.append(
                {
                    "level": "medium",
                    "title": f"{len(unread_feed)} new discovery leads need review",
                    "detail": f"Top lead: {top_item.get('company')} - {top_item.get('title')}.",
                }
            )
        for item in activity[:5]:
            if item.get("kind") in {"agent_apply", "response", "interview"}:
                alerts.append(
                    {
                        "level": "low",
                        "title": f"Recent update: {item.get('company')} - {item.get('title')}",
                        "detail": normalize_space(str(item.get("note") or "")),
                    }
                )
        return alerts[:8]

    def build_application_pack(self, job_id: int) -> Dict[str, Any]:
        profile = self.get_profile()
        job = self.get_job(job_id)
        if not job:
            raise ValueError("Job not found.")

        role_focus = role_focus_text(job)
        diagnostics = self.job_match_diagnostics(profile, job)
        metrics = self.metric_highlights(profile, role_focus)
        lore = self.lore_points(profile, role_focus)
        company = str(job.get("company") or "the team")
        title = str(job.get("title") or "the role")
        description = normalize_space(str(job.get("description") or ""))
        description_sentences = sentence_chunks(description)
        company_angle = description_sentences[0] if description_sentences else f"{company} is hiring for a role that sits at the intersection of crypto growth, product understanding, and user traction."
        role_needs = description_sentences[1] if len(description_sentences) > 1 else "The role needs someone who can turn crypto-native context into growth, retention, and clear market-facing execution."

        intro = shorten(
            f"I am a crypto-native growth, community, and BD operator with 5 years of deep on-chain experience. I have led go-to-market, community growth, and partnerships at FusionX and Timeswap, and I use the products I help grow every day.",
            320,
        )
        why_fit = shorten(
            f"{company} is looking for a {title.lower()} who can connect product, users, and market narrative. My edge is that I combine operator execution with real DeFi user intuition: I have scaled communities, partnerships, social reach, and on-chain growth loops while feeding UX insight back into the product.",
            420,
        )
        why_company = shorten(
            f"I am interested in {company} because {company_angle.lower()} {role_needs.lower()} That matches how I work: I build traction by understanding what users actually do on-chain, then turning that into content, community systems, partnerships, and sharper product journeys.",
            520,
        )
        question_answers = [
            {
                "question": "Why are you interested in this role?",
                "answer": why_company,
            },
            {
                "question": "Why are you a strong fit?",
                "answer": why_fit,
            },
            {
                "question": "Tell us about your most relevant experience.",
                "answer": shorten(" ".join(metrics[:2]) + " " + lore[0], 520),
            },
            {
                "question": "What is your edge in crypto/web3?",
                "answer": shorten(" ".join(lore[:2]) + " " + metrics[0], 520),
            },
        ]
        outreach_dm = shorten(
            f"Hi {company} team — I am a crypto-native growth / community / BD operator with 5 years of deep on-chain experience across FusionX and Timeswap. I have scaled user communities, social reach, partnerships, and GTM loops, and I would be a strong fit for the {title} role. Happy to share specifics if useful.",
            320,
        )
        email_intro = shorten(
            f"Subject: Application for {title}\n\nHi {company} team,\n\nI am applying for the {title} role. I have led growth, community, BD, and user-facing GTM work in DeFi across FusionX and Timeswap, with hands-on experience scaling communities, content systems, partnerships, and product-informed user journeys. I also use the products I help grow, which gives me stronger market and UX intuition than a purely top-down marketer.\n\nKey proof points: {'; '.join(metrics[:3])}\n\nBest,\nManvinder Arora",
            1100,
        )
        recommended_steps = [
            diagnostics["action_reason"],
            f"Use the {role_focus} lens in the packet and keep the proof points concrete.",
            "Move the role stage immediately after any application, reply, or interview update.",
        ]
        if diagnostics["gaps"]:
            recommended_steps.insert(1, f"Watch-out: {diagnostics['gaps'][0]}.")
        return {
            "job": job,
            "role_focus": role_focus,
            "diagnostics": diagnostics,
            "decision_brief": diagnostics["summary"],
            "fit_signals": diagnostics["signals"],
            "fit_gaps": diagnostics["gaps"],
            "recommended_steps": recommended_steps[:4],
            "intro": intro,
            "why_fit": why_fit,
            "why_company": why_company,
            "metrics": metrics,
            "lore": lore,
            "question_answers": question_answers,
            "outreach_dm": outreach_dm,
            "email_intro": email_intro,
        }

    def mark_agent_applied(self, job_id: int, note: str = "") -> Dict[str, Any]:
        if not job_id:
            raise ValueError("job_id is required.")
        activity_note = note.strip() or "Moved into the agent-managed application queue."
        with self.connect() as conn:
            row = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
            if not row:
                raise ValueError("Job not found.")
            current = dict(row)
            applied_at = current.get("applied_at") or today_iso()
            next_action_date = current.get("next_action_date") or plus_days_iso(5)
            updated_at = now_iso()
            conn.execute(
                """
                update jobs
                set stage = ?,
                    phase = ?,
                    applied_at = ?,
                    next_action_date = ?,
                    updated_at = ?
                where id = ?
                """,
                ("agent_applied", stage_to_phase("agent_applied"), applied_at, next_action_date, updated_at, job_id),
            )
            conn.execute(
                "insert into activities (job_id, kind, note, created_at) values (?, ?, ?, ?)",
                (job_id, "agent_apply", activity_note, updated_at),
            )
            row = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        return dict(row) if row else {}

    def save_job(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        profile = self.get_profile()
        stage = str(payload.get("stage") or "sourced").strip()
        data = {
            "company": str(payload.get("company") or "").strip(),
            "title": str(payload.get("title") or "").strip(),
            "url": str(payload.get("url") or "").strip(),
            "source": str(payload.get("source") or "").strip(),
            "location": str(payload.get("location") or "").strip(),
            "work_mode": str(payload.get("work_mode") or "").strip(),
            "compensation": str(payload.get("compensation") or "").strip(),
            "description": str(payload.get("description") or "").strip(),
            "notes": str(payload.get("notes") or "").strip(),
            "tags": str(payload.get("tags") or "").strip(),
            "stage": stage,
            "phase": stage_to_phase(stage),
            "next_action_date": str(payload.get("next_action_date") or "").strip(),
            "last_contact_date": str(payload.get("last_contact_date") or "").strip(),
            "applied_at": str(payload.get("applied_at") or "").strip(),
            "updated_at": now_iso(),
        }
        if stage == "agent_applied":
            if not data["applied_at"]:
                data["applied_at"] = today_iso()
            if not data["next_action_date"]:
                data["next_action_date"] = plus_days_iso(5)
        if stage == "applied":
            if not data["applied_at"]:
                data["applied_at"] = today_iso()
            if not data["next_action_date"]:
                data["next_action_date"] = plus_days_iso(5)
        if stage == "connection":
            if not data["last_contact_date"]:
                data["last_contact_date"] = today_iso()
            if not data["next_action_date"]:
                data["next_action_date"] = plus_days_iso(3)
        data["fit_score"] = self.compute_fit_score(profile, data)

        if not data["company"] or not data["title"]:
            raise ValueError("Company and title are required.")

        note = str(payload.get("activity_note") or "").strip()
        activity_kind = str(payload.get("activity_kind") or "note").strip() or "note"
        if stage == "agent_applied" and activity_kind == "note":
            activity_kind = "agent_apply"
            if not note:
                note = "Moved into the agent-managed application queue."
        job_id = payload.get("id")

        with self.connect() as conn:
            if job_id:
                data["job_id"] = int(job_id)
                conn.execute(
                    """
                    update jobs
                    set company = :company,
                        title = :title,
                        url = :url,
                        source = :source,
                        location = :location,
                        work_mode = :work_mode,
                        compensation = :compensation,
                        description = :description,
                        notes = :notes,
                        tags = :tags,
                        stage = :stage,
                        phase = :phase,
                        fit_score = :fit_score,
                        next_action_date = :next_action_date,
                        last_contact_date = :last_contact_date,
                        applied_at = :applied_at,
                        updated_at = :updated_at
                    where id = :job_id
                    """,
                    data,
                )
                target_id = int(job_id)
            else:
                created_at = now_iso()
                cur = conn.execute(
                    """
                    insert into jobs (
                        company, title, url, source, location, work_mode, compensation,
                        description, notes, tags, stage, phase, fit_score, next_action_date,
                        last_contact_date, applied_at, created_at, updated_at
                    ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        data["company"],
                        data["title"],
                        data["url"],
                        data["source"],
                        data["location"],
                        data["work_mode"],
                        data["compensation"],
                        data["description"],
                        data["notes"],
                        data["tags"],
                        data["stage"],
                        data["phase"],
                        data["fit_score"],
                        data["next_action_date"],
                        data["last_contact_date"],
                        data["applied_at"],
                        created_at,
                        data["updated_at"],
                    ),
                )
                target_id = int(cur.lastrowid)

            if note:
                conn.execute(
                    "insert into activities (job_id, kind, note, created_at) values (?, ?, ?, ?)",
                    (target_id, activity_kind, note, now_iso()),
                )

            row = conn.execute("select * from jobs where id = ?", (target_id,)).fetchone()
        return dict(row) if row else {}

    def add_activity(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        job_id = int(payload.get("job_id") or 0)
        note = str(payload.get("note") or "").strip()
        kind = str(payload.get("kind") or "note").strip() or "note"
        if not job_id or not note:
            raise ValueError("job_id and note are required.")

        with self.connect() as conn:
            conn.execute(
                "insert into activities (job_id, kind, note, created_at) values (?, ?, ?, ?)",
                (job_id, kind, note, now_iso()),
            )
            next_action_date = str(payload.get("next_action_date") or "").strip()
            if next_action_date:
                conn.execute(
                    "update jobs set next_action_date = ?, updated_at = ? where id = ?",
                    (next_action_date, now_iso(), job_id),
                )
            row = conn.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        return dict(row) if row else {}

    def build_apply_queue(self, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        queued = [
            job
            for job in jobs
            if job.get("phase") in {"beginning", "intermediary"}
            and job.get("stage") in {"sourced", "shortlisted"}
            and job.get("url")
            and str(job.get("readiness_bucket") or "") in {"apply_now", "tailor_next"}
        ]
        queued.sort(
            key=lambda job: (
                0 if str(job.get("readiness_bucket") or "") == "apply_now" else 1,
                -(job.get("readiness_score") or 0),
                -(job.get("fit_score") or 0),
                job.get("updated_at") or "",
            )
        )
        return queued[:8]

    def build_connection_list(self, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        connection_jobs = [job for job in jobs if job.get("stage") == "connection" and job.get("phase") != "closed"]
        connection_jobs.sort(
            key=lambda job: (
                job.get("next_action_date") or "9999-12-31",
                -(job.get("fit_score") or 0),
                job.get("updated_at") or "",
            )
        )
        return connection_jobs[:10]

    def build_applied_list(self, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        applied = [
            job
            for job in jobs
            if job.get("stage") in {"applied", "follow_up", "response", "interview", "final_round", "offer"}
        ]
        applied.sort(
            key=lambda job: (
                0 if job.get("stage") in {"response", "interview", "final_round", "offer"} else 1,
                job.get("next_action_date") or "9999-12-31",
                -(job.get("fit_score") or 0),
            )
        )
        return applied[:12]

    def build_agent_applied_list(self, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        applied = [job for job in jobs if job.get("stage") == "agent_applied"]
        applied.sort(
            key=lambda job: (
                job.get("next_action_date") or "9999-12-31",
                -(job.get("fit_score") or 0),
            )
        )
        return applied[:12]

    def dashboard(self) -> Dict[str, Any]:
        profile = self.get_profile()
        jobs = [
            job
            for job in self.list_jobs()
            if self.matches_profile_preferences(profile, job) and not self.is_generic_listing(job)
        ]
        for job in jobs:
            diagnostics = self.job_match_diagnostics(profile, job)
            job["diagnostics"] = diagnostics
            job["readiness_bucket"] = diagnostics["bucket"]
            job["readiness_score"] = diagnostics["readiness_score"]
            job["recommended_action"] = diagnostics["action_label"]
            job["decision_reason"] = diagnostics["summary"]
            job["fit_signals"] = diagnostics["signals"]
            job["fit_gaps"] = diagnostics["gaps"]
        discovery_feed = self.build_discovery_feed(jobs)
        activity = self.recent_activity()
        today = dt.date.today().isoformat()
        connection_jobs = self.build_connection_list(jobs) or []
        applied_jobs = self.build_applied_list(jobs) or []
        agent_applied_jobs = self.build_agent_applied_list(jobs) or []
        self_applied_jobs = [
            job
            for job in applied_jobs
            if "self-applied" in {tag.lower() for tag in split_tags(str(job.get("tags") or ""))}
        ]
        due = [
            job
            for job in jobs
            if job.get("next_action_date")
            and job["next_action_date"] <= today
            and job.get("phase") != "closed"
        ]
        alerts = self.build_alerts(jobs, activity, discovery_feed)
        apply_queue = self.build_apply_queue(jobs) or []
        cockpit = self.build_candidate_cockpit(
            profile,
            jobs,
            discovery_feed,
            connection_jobs,
            apply_queue,
            applied_jobs,
            agent_applied_jobs,
        )
        opportunity_lanes = self.build_opportunity_lanes(jobs)
        stats = {
            "total_jobs": len(jobs),
            "due_today": len(due),
            "connection": len(connection_jobs),
            "apply_queue": len(apply_queue),
            "applied": len(applied_jobs),
            "self_applied": len(self_applied_jobs),
            "agent_applied": len(agent_applied_jobs),
            "alerts": len(alerts),
            "beginning": len([job for job in jobs if job.get("phase") == "beginning"]),
            "intermediary": len([job for job in jobs if job.get("phase") == "intermediary"]),
            "advanced": len([job for job in jobs if job.get("phase") == "advanced"]),
            "closed": len([job for job in jobs if job.get("phase") == "closed"]),
            "unread_feed": len([item for item in discovery_feed if not item.get("seen_at")]),
        }
        return {
            "profile": profile,
            "jobs": jobs,
            "due_jobs": due,
            "follow_ups_due": due,
            "discovery_feed": discovery_feed,
            "discovery_matches": discovery_feed,
            "connection_jobs": connection_jobs,
            "connection_stage": connection_jobs,
            "apply_queue": apply_queue,
            "agent_applied_jobs": agent_applied_jobs,
            "agent_applied": agent_applied_jobs,
            "applied_jobs": applied_jobs,
            "self_applied_jobs": self_applied_jobs,
            "self_applied": self_applied_jobs,
            "candidate_cockpit": cockpit,
            "opportunity_lanes": opportunity_lanes,
            "alerts": alerts,
            "recent_activity": activity,
            "stats": stats,
            "recommended_roles": [role.strip() for role in (profile.get("target_roles") or "").split(",") if role.strip()],
        }


class Handler(BaseHTTPRequestHandler):
    server_version = "job-agent/1.0"

    @property
    def store(self) -> Store:
        return self.server.store  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - - [%s] %s\n" % (self.client_address[0], self.log_date_time_string(), fmt % args))

    def require_auth(self) -> bool:
        if not AUTH_USER or not AUTH_PASSWORD:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            self.send_auth_challenge()
            return False
        try:
            decoded = base64.b64decode(header.split(" ", 1)[1]).decode("utf-8")
            username, password = decoded.split(":", 1)
        except Exception:
            self.send_auth_challenge()
            return False
        if not secrets.compare_digest(username, AUTH_USER) or not secrets.compare_digest(password, AUTH_PASSWORD):
            self.send_auth_challenge()
            return False
        return True

    def send_auth_challenge(self) -> None:
        payload = b"Authentication required"
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Job Agent"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def serve_static(self, path: str) -> None:
        rel = path.lstrip("/") or "index.html"
        target = (STATIC_DIR / rel).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.exists():
            self.send_error(404)
            return
        content_type = "text/plain; charset=utf-8"
        if target.suffix == ".html":
            content_type = "text/html; charset=utf-8"
        elif target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif target.suffix == ".js":
            content_type = "application/javascript; charset=utf-8"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/healthz":
            json_response(self, 200, {"ok": True})
            return
        if not self.require_auth():
            return
        if parsed.path == "/api/dashboard":
            json_response(self, 200, {"ok": True, **self.store.dashboard()})
            return
        if parsed.path == "/api/jobs":
            json_response(self, 200, {"ok": True, "jobs": self.store.list_jobs()})
            return
        if parsed.path == "/api/jobs/application-pack":
            job_id = int((parse_qs(parsed.query or "").get("job_id") or ["0"])[0])
            json_response(self, 200, {"ok": True, "pack": self.store.build_application_pack(job_id)})
            return
        if parsed.path == "/api/inbox/status":
            json_response(self, 200, {"ok": True, "inbox": self.store.get_inbox_state()})
            return
        if parsed.path == "/api/profile":
            json_response(self, 200, {"ok": True, "profile": self.store.get_profile()})
            return
        if parsed.path == "/api/activity":
            limit = int((parse_qs(parsed.query or "").get("limit") or ["20"])[0])
            json_response(self, 200, {"ok": True, "activity": self.store.recent_activity(limit=limit)})
            return
        if parsed.path == "/api/sources":
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "sources": [
                        {"name": "Target Sheet", "url": "manual_role_targets.json", "mode": "curated"},
                        {"name": "CryptoJobsList", "url": "https://cryptojobslist.com/", "mode": "rss"},
                        {"name": "Solana Jobs", "url": "https://jobs.solana.com/jobs", "mode": "html"},
                        {"name": "Base Hirechain", "url": "https://base.hirechain.io/", "mode": "next"},
                    ],
                },
            )
            return
        if parsed.path.startswith("/api/"):
            json_response(self, 404, {"ok": False, "error": "Unknown endpoint"})
            return
        self.serve_static("/index.html" if parsed.path == "/" else parsed.path)

    def do_POST(self) -> None:
        try:
            if not self.require_auth():
                return
            if self.path == "/api/profile":
                payload = self.store.save_profile(read_json(self))
                json_response(self, 200, {"ok": True, "profile": payload})
                return
            if self.path == "/api/jobs/save":
                payload = self.store.save_job(read_json(self))
                json_response(self, 200, {"ok": True, "job": payload})
                return
            if self.path == "/api/jobs/agent-apply":
                body = read_json(self)
                payload = self.store.mark_agent_applied(int(body.get("job_id") or 0), str(body.get("note") or ""))
                json_response(self, 200, {"ok": True, "job": payload})
                return
            if self.path == "/api/feed/seen":
                body = read_json(self)
                payload = self.store.mark_discovery_seen(int(body.get("job_id") or 0))
                json_response(self, 200, {"ok": True, "item": payload})
                return
            if self.path == "/api/activity/add":
                payload = self.store.add_activity(read_json(self))
                json_response(self, 200, {"ok": True, "job": payload})
                return
            if self.path == "/api/import/jobs":
                payload = self.store.import_jobs()
                json_response(self, 200, {"ok": True, **payload})
                return
            if self.path == "/api/inbox/sync":
                payload = self.store.sync_gmail()
                json_response(self, 200, {"ok": True, **payload})
                return
            json_response(self, 404, {"ok": False, "error": "Unknown endpoint"})
        except ValueError as exc:
            json_response(self, 400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            json_response(self, 500, {"ok": False, "error": str(exc)})


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="Local job hunt agent")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"), help="Host to bind")
    parser.add_argument("--port", default=int(os.environ.get("PORT", "8890")), type=int, help="Port to bind")
    parser.add_argument("--import-now", action="store_true", help="Run portal imports once and exit")
    parser.add_argument("--sync-email", action="store_true", help="Poll Gmail for recruiter responses and exit")
    parser.add_argument("--hourly-sync", action="store_true", help="Run job import and Gmail sync once and exit")
    args = parser.parse_args(argv)

    if not STATIC_DIR.exists():
        print(f"Missing static dir: {STATIC_DIR}", file=sys.stderr)
        return 2

    store = Store(DB_PATH)
    if args.import_now:
        result = store.import_jobs()
        print(json.dumps(result, indent=2))
        return 0
    if args.sync_email:
        result = store.sync_gmail()
        print(json.dumps(result, indent=2))
        return 0
    if args.hourly_sync:
        output: Dict[str, Any] = {"import": store.import_jobs()}
        try:
            output["gmail"] = store.sync_gmail()
        except Exception as exc:
            output["gmail"] = {"ok": False, "error": str(exc)}
        print(json.dumps(output, indent=2))
        return 0

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.store = store  # type: ignore[attr-defined]

    print(f"Job agent running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
