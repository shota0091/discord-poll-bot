# requirements:
#   - python 3.11+
#   - discord.py==2.4.0
#
# 環境変数: DISCORD_BOT_TOKEN
# 使い方:
#   /poll_create で投票作成
#   /poll_close   で手動締切＆集計

import os
import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
import discord
from discord import app_commands
from discord.ui import View, Button

JST = timezone(timedelta(hours=9))

DB_PATH = "polls.db"

def ensure_db():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS polls (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      guild_id INTEGER NOT NULL,
      channel_id INTEGER NOT NULL,
      message_id INTEGER,
      question TEXT NOT NULL,
      options TEXT NOT NULL,           -- "A,B,C"
      anonymous INTEGER NOT NULL,      -- 0/1
      closes_at TEXT NOT NULL,         -- ISO8601
      closed INTEGER NOT NULL DEFAULT 0
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS votes (
      poll_id INTEGER NOT NULL,
      user_id INTEGER NOT NULL,
      option_index INTEGER NOT NULL,
      created_at TEXT NOT NULL,
      PRIMARY KEY (poll_id, user_id)
    )
    """)
    con.commit()
    con.close()

def now_iso():
    return datetime.now(JST).isoformat()

def parse_duration(s: str) -> timedelta:
    # "10m", "2h", "1d" を想定
    s = s.strip().lower()
    if s.endswith("m"):
        return timedelta(minutes=int(s[:-1]))
    if s.endswith("h"):
        return timedelta(hours=int(s[:-1]))
    if s.endswith("d"):
        return timedelta(days=int(s[:-1]))
    # デフォルト10分
    return timedelta(minutes=10)

class PollView(View):
    def __init__(self, poll_id: int, options: list[str]):
        super().__init__(timeout=None)  # メッセージが残る限り有効
        self.poll_id = poll_id
        for idx, label in enumerate(options):
            self.add_item(VoteButton(poll_id=poll_id, option_index=idx, label=label))

class VoteButton(Button):
    def __init__(self, poll_id: int, option_index: int, label: str):
        super().__init__(style=discord.ButtonStyle.primary, label=label, custom_id=f"poll:{poll_id}:{option_index}")
        self.poll_id = poll_id
        self.option_index = option_index

    async def callback(self, interaction: discord.Interaction):
        ensure_db()
        con = sqlite3.connect(DB_PATH)
        cur = con.cursor()
        # pollが締切済みか確認
        cur.execute("SELECT closed FROM polls WHERE id=?", (self.poll_id,))
        row = cur.fetchone()
        if not row:
            await interaction.response.send_message("この投票は見つかりません。", ephemeral=True)
            con.close()
            return
        if row[0] == 1:
            await interaction.response.send_message("この投票は締め切られています。", ephemeral=True)
            con.close()
            return

        try:
            cur.execute("""
                INSERT INTO votes(poll_id, user_id, option_index, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(poll_id, user_id) DO UPDATE SET option_index=excluded.option_index, created_at=excluded.created_at
            """, (self.poll_id, interaction.user.id, self.option_index, now_iso()))
            con.commit()
            await interaction.response.send_message(f"あなたの投票を受け付けました：**{self.label}**", ephemeral=True)
        finally:
            con.close()

class PollBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()

bot = PollBot()

@bot.tree.command(name="poll_create", description="投票を作成します")
@app_commands.describe(
    question="質問文",
    options="選択肢（カンマ区切り：例 A,B,C）",
    duration="締切（例 10m, 2h, 1d）",
    anonymous="匿名投票にするか（true/false）"
)
async def poll_create(interaction: discord.Interaction, question: str, options: str, duration: str="10m", anonymous: bool=True):
    ensure_db()
    opts = [o.strip() for o in options.split(",") if o.strip()]
    if not (2 <= len(opts) <= 10):
        await interaction.response.send_message("選択肢は2〜10個で指定してください。", ephemeral=True)
        return

    closes_at = datetime.now(JST) + parse_duration(duration)

    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""
      INSERT INTO polls(guild_id, channel_id, question, options, anonymous, closes_at, closed)
      VALUES(?,?,?,?,?,?,0)
    """, (interaction.guild_id, interaction.channel_id, question, ",".join(opts), 1 if anonymous else 0, closes_at.isoformat()))
    poll_id = cur.lastrowid
    con.commit()
    con.close()

    embed = discord.Embed(title="📊 投票", description=question, timestamp=closes_at, color=0x2b90d9)
    embed.add_field(name="選択肢", value="\n".join(f"{i+1}. {o}" for i, o in enumerate(opts)), inline=False)
    embed.set_footer(text=f"締切：{closes_at.strftime('%Y-%m-%d %H:%M')}（JST） | 匿名：{'はい' if anonymous else 'いいえ'}")

    view = PollView(poll_id=poll_id, options=opts)
    await interaction.response.send_message(embed=embed, view=view)
    sent = await interaction.original_response()

    # message_id を保存
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("UPDATE polls SET message_id=? WHERE id=?", (sent.id, poll_id))
    con.commit()
    con.close()

@bot.tree.command(name="poll_close", description="投票を締め切って集計します")
@app_commands.describe(poll_id="投票ID（/poll_create実行時の内部ID）")
async def poll_close(interaction: discord.Interaction, poll_id: int):
    ensure_db()
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("SELECT question, options, anonymous, closed FROM polls WHERE id=?", (poll_id,))
    row = cur.fetchone()
    if not row:
        await interaction.response.send_message("投票が見つかりません。", ephemeral=True)
        con.close()
        return
    question, options_csv, anonymous, closed = row
    if closed == 1:
        await interaction.response.send_message("すでに締め切られています。", ephemeral=True)
        con.close()
        return

    options = [o.strip() for o in options_csv.split(",")]
    cur.execute("UPDATE polls SET closed=1 WHERE id=?", (poll_id,))
    con.commit()

    cur.execute("SELECT option_index, COUNT(*) FROM votes WHERE poll_id=? GROUP BY option_index", (poll_id,))
    counts = {idx: cnt for idx, cnt in cur.fetchall()}
    con.close()

    total = sum(counts.get(i, 0) for i in range(len(options))) or 1
    lines = []
    for i, opt in enumerate(options):
        c = counts.get(i, 0)
        pct = round(100 * c / total, 1)
        bar = "█" * max(1, int(pct // 5))
        lines.append(f"{i+1}. {opt} — {c}票（{pct}%） {bar}")

    embed = discord.Embed(title="📊 結果", description=question, color=0x43b581)
    embed.add_field(name="集計", value="\n".join(lines), inline=False)
    if not anonymous:
        embed.set_footer(text="非匿名投票：必要なら投票者一覧機能を追加可能")

    await interaction.response.send_message(embed=embed)
    
if __name__ == "__main__":
    ensure_db()
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        raise SystemExit("環境変数 DISCORD_BOT_TOKEN が未設定です。")
    bot.run(token)
