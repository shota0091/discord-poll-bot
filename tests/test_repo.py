import pytest
from datetime import timedelta
from app import repo
from app.db import now_jst

def setup_function():
    repo.ensure_schema()

def test_insert_and_fetch_poll():
    closes_at = now_jst() + timedelta(minutes=10)
    pid = repo.insert_poll(1, 2, "テスト質問", "A,B,C", True, closes_at, 123)
    assert isinstance(pid, int)
    q, opts, anon = repo.get_poll_header(pid)
    assert q == "テスト質問"
    assert "A" in opts
    assert anon in (0, 1)

def test_vote_upsert_and_count():
    closes_at = now_jst() + timedelta(minutes=10)
    pid = repo.insert_poll(1, 2, "投票テスト", "X,Y", False, closes_at, 123)
    repo.upsert_vote(pid, user_id=111, option_index=0)
    repo.upsert_vote(pid, user_id=222, option_index=1)
    repo.upsert_vote(pid, user_id=111, option_index=1)  # 上書き

    counts = repo.count_by_option(pid)
    assert counts.get(0, 0) == 0
    assert counts.get(1, 0) == 2

def test_find_poll_by_title_and_close_delete():
    closes_at = now_jst() + timedelta(minutes=10)
    pid = repo.insert_poll(1, 2, "タイトル検索", "A,B", False, closes_at, 123)
    found = repo.find_poll_id_by_exact_title(1, "タイトル検索")
    assert found == pid

    ok = repo.mark_closed(pid)
    assert ok is True

    repo.delete_poll(pid)
    assert repo.get_poll_meta(pid) is None
