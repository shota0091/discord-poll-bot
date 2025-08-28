from datetime import timedelta
from app import repo
from app.db import now_jst
from bot import build_result_embed

def setup_function():
    repo.ensure_schema()

def test_build_result_embed():
    closes_at = now_jst() + timedelta(minutes=10)
    pid = repo.insert_poll(1, 2, "Embedテスト", "A,B", True, closes_at, 999)
    repo.upsert_vote(pid, 111, 0)
    embed = build_result_embed(pid)

    assert embed.title == "📊 結果"
    assert "Embedテスト" in embed.description
    # 少なくとも 1 フィールドに A/B が含まれているはず
    assert any(("A" in f.value or "B" in f.value) for f in embed.fields)
