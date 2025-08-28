from typing import Iterable, Sequence
from .db import session, q, ENGINE, now_jst
from . import models

# --- スキーマ作成 ---

def ensure_schema():
    with session() as con:
        cur = con.cursor()
        ddls = models.DDL_MYSQL if ENGINE == "mysql" else models.DDL_SQLITE
        for sql in ddls.values():
            cur.execute(sql)
        # 既存SQLiteに created_by が無ければ追加（後方互換）
        if ENGINE != "mysql":
            try:
                cur.execute("PRAGMA table_info(polls)")
                cols = {r[1] for r in cur.fetchall()}
                if "created_by" not in cols:
                    cur.execute("ALTER TABLE polls ADD COLUMN created_by INTEGER")
            except Exception:
                pass

# --- Polls ---

def insert_poll(guild_id: int, channel_id: int, question: str, options_csv: str, anonymous: bool, closes_at, created_by: int) -> int:
    with session() as con:
        cur = con.cursor()
        if ENGINE == "mysql":
            cur.execute(q("""
                INSERT INTO polls(guild_id, channel_id, question, options, anonymous, closes_at, closed, created_by)
                VALUES (?,?,?,?,?,?,0,?)
            """), (guild_id, channel_id, question, options_csv, int(anonymous), closes_at, created_by))
        else:
            cur.execute(q("""
                INSERT INTO polls(guild_id, channel_id, question, options, anonymous, closes_at, closed, created_by)
                VALUES (?,?,?,?,?,?,0,?)
            """), (guild_id, channel_id, question, options_csv, int(anonymous), closes_at.isoformat(), created_by))
        return cur.lastrowid if hasattr(cur, "lastrowid") else con.insert_id()

def save_message_id(poll_id: int, message_id: int):
    with session() as con:
        cur = con.cursor()
        cur.execute(q("UPDATE polls SET message_id=? WHERE id=?"), (message_id, poll_id))

def get_poll_header(poll_id: int):
    with session() as con:
        cur = con.cursor()
        cur.execute(q("SELECT question, options, anonymous FROM polls WHERE id=?"), (poll_id,))
        return cur.fetchone()

def mark_closed(poll_id: int) -> bool:
    with session() as con:
        cur = con.cursor()
        cur.execute(q("SELECT closed FROM polls WHERE id=?"), (poll_id,))
        row = cur.fetchone()
        if not row or row[0] == 1:
            return False
        cur.execute(q("UPDATE polls SET closed=1 WHERE id=?"), (poll_id,))
        return True

def is_poll_open(poll_id: int) -> bool:
    with session() as con:
        cur = con.cursor()
        cur.execute(q("SELECT closed FROM polls WHERE id=?"), (poll_id,))
        row = cur.fetchone()
    return bool(row and row[0] == 0)

def due_polls(now) -> Sequence[tuple[int, int]]:
    with session() as con:
        cur = con.cursor()
        if ENGINE == "mysql":
            cur.execute(q("SELECT id, channel_id FROM polls WHERE closed=0 AND closes_at <= ?"), (now,))
        else:
            cur.execute(q("SELECT id, channel_id FROM polls WHERE closed=0 AND closes_at <= ?"), (now.isoformat(),))
        return cur.fetchall()

def get_poll_meta(poll_id: int):
    with session() as con:
        cur = con.cursor()
        cur.execute(q("SELECT id, channel_id, message_id, created_by FROM polls WHERE id=?"), (poll_id,))
        return cur.fetchone()

def delete_poll(poll_id: int):
    with session() as con:
        cur = con.cursor()
        cur.execute(q("DELETE FROM votes WHERE poll_id=?"), (poll_id,))
        cur.execute(q("DELETE FROM polls WHERE id=?"), (poll_id,))

# --- Votes ---

def upsert_vote(poll_id: int, user_id: int, option_index: int):
    with session() as con:
        cur = con.cursor()
        if ENGINE == "mysql":
            cur.execute(q("""
                INSERT INTO votes(poll_id, user_id, option_index, created_at)
                VALUES (?,?,?,?)
                ON DUPLICATE KEY UPDATE option_index=VALUES(option_index), created_at=VALUES(created_at)
            """), (poll_id, user_id, option_index, now_jst()))
        else:
            cur.execute(q("""
                INSERT INTO votes(poll_id, user_id, option_index, created_at)
                VALUES (?,?,?,?)
                ON CONFLICT(poll_id, user_id) DO UPDATE SET option_index=excluded.option_index, created_at=excluded.created_at
            """), (poll_id, user_id, option_index, now_jst().isoformat()))

def count_by_option(poll_id: int) -> dict[int, int]:
    with session() as con:
        cur = con.cursor()
        cur.execute(q("SELECT option_index, COUNT(*) FROM votes WHERE poll_id=? GROUP BY option_index"), (poll_id,))
        return {idx: cnt for idx, cnt in cur.fetchall()}

# --- Guild settings ---

def get_close_role_ids(guild_id: int) -> set[int]:
    with session() as con:
        cur = con.cursor()
        cur.execute(q("SELECT close_role_ids FROM guild_settings WHERE guild_id=?"), (guild_id,))
        row = cur.fetchone()
    if not row or not row[0]:
        return set()
    return {int(x) for x in row[0].split(",") if x.strip().isdigit()}

def set_close_role_ids(guild_id: int, role_ids: Iterable[int]):
    csv = ",".join(str(r) for r in sorted(set(role_ids)))
    with session() as con:
        cur = con.cursor()
        cur.execute(q("""
            INSERT INTO guild_settings(guild_id, close_role_ids)
            VALUES(?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET close_role_ids=excluded.close_role_ids
        """), (guild_id, csv))
    
def list_recent_polls(guild_id: int, limit: int = 10):
    with session() as con:
        cur = con.cursor()
        cur.execute(q("""
            SELECT id, question, closed
            FROM polls
            WHERE guild_id=?
            ORDER BY id DESC
            LIMIT ?
        """), (guild_id, limit))
        return cur.fetchall()
    
def list_recent_polls(guild_id: int, limit: int = 10):
    """直近の投票を取得（ID/タイトル/締切済みフラグ）"""
    with session() as con:
        cur = con.cursor()
        cur.execute(q("""
            SELECT id, question, closed
            FROM polls
            WHERE guild_id=?
            ORDER BY id DESC
            LIMIT ?
        """), (guild_id, limit))
        return cur.fetchall()

def find_poll_id_by_exact_title(guild_id: int, title: str) -> int | None:
    """質問タイトルの完全一致で最新を1件返す（大小無視版にしたい場合は LOWER を使う）"""
    with session() as con:
        cur = con.cursor()
        cur.execute(q("""
            SELECT id
            FROM polls
            WHERE guild_id=? AND question = ?
            ORDER BY id DESC
            LIMIT 1
        """), (guild_id, title))
        row = cur.fetchone()
        return int(row[0]) if row else None

# 大小文字無視の完全一致にしたい場合はこちらに切替（上とどちらか一方を使う）
def find_poll_id_by_exact_title_ci(guild_id: int, title: str) -> int | None:
    with session() as con:
        cur = con.cursor()
        cur.execute(q("""
            SELECT id
            FROM polls
            WHERE guild_id=? AND LOWER(question) = LOWER(?)
            ORDER BY id DESC
            LIMIT 1
        """), (guild_id, title))
        row = cur.fetchone()
        return int(row[0]) if row else None