# --- .env を最初に読む（CWDに依存しない） ---
import os
import discord
from discord.ui import View, Select, Button
from discord import app_commands
from discord.ext import tasks
from app.db import now_jst
from app.repo import (
    ensure_schema, upsert_vote, count_by_option, get_poll_header,
    due_polls, mark_closed, get_poll_meta, delete_poll,
    get_close_role_ids, set_close_role_ids,list_recent_polls,
    find_poll_id_by_exact_title,
)
from app.ui import PollView, PollSetupView
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env", override=True)
# --- 権限ユーティリティ ---

def can_close_poll(interaction: discord.Interaction, created_by: int) -> bool:
    if interaction.user.id == created_by:
        return True
    if isinstance(interaction.user, discord.Member):
        allowed = get_close_role_ids(interaction.guild_id)
        user_roles = {r.id for r in interaction.user.roles}
        if allowed & user_roles:
            return True
        if interaction.user.guild_permissions.manage_messages:
            return True
    return False

def can_delete_poll(interaction: discord.Interaction, created_by: int) -> bool:
    return interaction.user.id == created_by

# --- 結果埋め込み ---

def build_result_embed(poll_id: int):
    header = get_poll_header(poll_id)
    if not header:
        return None
    question, options_csv, anonymous = header
    options = [o.strip() for o in options_csv.split(",")]
    counts = count_by_option(poll_id)
    total = sum(counts.get(i, 0) for i in range(len(options))) or 1
    lines = []
    for i, opt in enumerate(options):
        c = counts.get(i, 0)
        pct = round(100 * c / total, 1)
        bar = "█" * max(1, int(pct // 5))
        lines.append(f"{i+1}. {opt} — {c}票（{pct}%） {bar}")
    embed = discord.Embed(title="📊 結果", description=question, color=0x43b581)
    embed.add_field(name="集計", value="\n".join(lines), inline=False)
    embed.add_field(name="投票ID", value=str(poll_id), inline=True)
    if not anonymous:
        embed.set_footer(text="非匿名投票")
    return embed

# --- Bot ---

class PollBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()
        ensure_schema()
        check_due_polls.start(self)


bot = PollBot()

# 締切時に元メッセージを編集（タイトル + 終了文言）＆ボタンを外す
async def _finalize_message(poll_id: int):
    meta = get_poll_meta(poll_id)          # (id, channel_id, message_id, created_by)
    header = get_poll_header(poll_id)      # (question, options, anonymous)
    if not meta or not header:
        return
    _, channel_id, message_id, _ = meta
    question, _, _ = header

    ch = bot.get_channel(channel_id)
    if ch and message_id:
        try:
            msg = await ch.fetch_message(message_id)
            await msg.edit(
                content=f"📊 {question}\n**投票は終了しました。ありがとうございます。**",
                embed=None,  # 既存の投票Embedを外す
                view=None    # ボタンを消して以降押せないように
            )
        except Exception:
            pass

# 投票作成（SetupView→Modal）
@bot.tree.command(name="poll", description="投票を作成（匿名/締切を選んでからモーダルで質問・選択肢を入力）")
async def poll(interaction: discord.Interaction):
    await interaction.response.send_message("投票の基本設定を選んでください👇", view=PollSetupView(), ephemeral=True)

# --- イベント ---
@bot.event
async def on_ready():
    print(f"Logged in as {bot.user}")

# --- コマンド ---

@bot.tree.command(name="poll_close", description="投票IDを指定して締切＆集計します")
@app_commands.describe(poll_id="投票ID（埋め込みに表示）")
async def poll_close_cmd(interaction: discord.Interaction, poll_id: int):
    row = get_poll_meta(poll_id)
    if not row:
        await interaction.response.send_message("投票が見つかりません。", ephemeral=True)
        return
    _, _, _, created_by = row
    if not can_close_poll(interaction, created_by):
        await interaction.response.send_message("この投票を締切る権限がありません。", ephemeral=True)
        return
    changed = mark_closed(poll_id)
    # 元メッセージを「終了」表示にしてボタンを除去
    await _finalize_message(poll_id)
    # 集計Embedを別メッセージで投稿
    embed = build_result_embed(poll_id)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="poll_delete", description="投票IDを指定して投票メッセージとデータを削除します")
@app_commands.describe(poll_id="投票ID（埋め込みに表示）")
async def poll_delete(interaction: discord.Interaction, poll_id: int):
    row = get_poll_meta(poll_id)
    if not row:
        await interaction.response.send_message("投票が見つかりません。", ephemeral=True)
        return
    _, channel_id, message_id, created_by = row
    if not can_delete_poll(interaction, created_by):
        await interaction.response.send_message("この投票を削除する権限がありません（作成者のみ）。", ephemeral=True)
        return
    try:
        ch = bot.get_channel(channel_id)
        if ch and message_id:
            msg = await ch.fetch_message(message_id)
            await msg.delete()
    except Exception:
        pass
    delete_poll(poll_id)
    await interaction.response.send_message(f"投票ID {poll_id} を削除しました。", ephemeral=True)

@bot.tree.command(name="poll_set_close_roles", description="締切を許可する運営ロールを設定（サーバーごと）")
@app_commands.describe(role1="必須", role2="任意", role3="任意", role4="任意", role5="任意")
async def poll_set_close_roles(
    interaction: discord.Interaction,
    role1: discord.Role,
    role2: discord.Role | None = None,
    role3: discord.Role | None = None,
    role4: discord.Role | None = None,
    role5: discord.Role | None = None,
):
    if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message("サーバー管理権限が必要です。", ephemeral=True)
        return
    roles = [r for r in (role1, role2, role3, role4, role5) if r is not None]
    set_close_role_ids(interaction.guild_id, [r.id for r in roles])
    await interaction.response.send_message("許可ロールを更新しました：" + ", ".join([r.name for r in roles]), ephemeral=True)

@bot.tree.command(name="poll_show_close_roles", description="締切を許可する運営ロールを表示します")
async def poll_show_close_roles(interaction: discord.Interaction):
    ids = get_close_role_ids(interaction.guild_id)
    if not ids:
        await interaction.response.send_message("許可ロールは未設定です。", ephemeral=True)
        return
    names = []
    for rid in ids:
        r = interaction.guild.get_role(rid)
        names.append(r.name if r else f"(削除済み:{rid})")
    await interaction.response.send_message("許可ロール： " + ", ".join(names), ephemeral=True)

@bot.tree.command(name="poll_delete_title", description="質問タイトルの完全一致で投票を削除します（作成者のみ）")
@app_commands.describe(title="質問タイトル（完全一致）")
async def poll_delete_title(interaction: discord.Interaction, title: str):
    pid = find_poll_id_by_exact_title(interaction.guild_id, title)
    if not pid:
        await interaction.response.send_message("完全一致する投票が見つかりません。", ephemeral=True); return
    meta = get_poll_meta(pid)
    if not meta:
        await interaction.response.send_message("投票が見つかりません。", ephemeral=True); return
    _, channel_id, message_id, created_by = meta
    if not can_delete_poll(interaction, created_by):
        await interaction.response.send_message("この投票を削除する権限がありません（作成者のみ）。", ephemeral=True); return
    try:
        ch = bot.get_channel(channel_id)
        if ch and message_id:
            msg = await ch.fetch_message(message_id)
            await msg.delete()
    except Exception:
        pass
    delete_poll(pid)
    await interaction.response.send_message(f"投票「{title}」を削除しました。", ephemeral=True)

class PollActionView(View):
    def __init__(self, poll_id: int, title: str):
        super().__init__(timeout=120)
        self.poll_id = poll_id
        self.title = title

    @discord.ui.button(label="締切", style=discord.ButtonStyle.primary)
    async def close_btn(self, interaction: discord.Interaction, button: Button):
        # 権限チェック
        meta = get_poll_meta(self.poll_id)
        if not meta:
            await interaction.response.send_message("投票が見つかりません。", ephemeral=True); return
        _, _, _, created_by = meta
        if not can_close_poll(interaction, created_by):
            await interaction.response.send_message("この投票を締切る権限がありません。", ephemeral=True); return
        mark_closed(self.poll_id)
        embed = build_result_embed(self.poll_id)
        await interaction.response.send_message(embed=embed)

    @discord.ui.button(label="削除", style=discord.ButtonStyle.danger)
    async def delete_btn(self, interaction: discord.Interaction, button: Button):
        # 権限チェック（作成者のみ）
        meta = get_poll_meta(self.poll_id)
        if not meta:
            await interaction.response.send_message("投票が見つかりません。", ephemeral=True); return
        _, channel_id, message_id, created_by = meta
        if not can_delete_poll(interaction, created_by):
            await interaction.response.send_message("この投票を削除する権限がありません（作成者のみ）。", ephemeral=True); return
        # メッセージ削除（存在しない場合は握りつぶし）
        try:
            ch = bot.get_channel(channel_id)
            if ch and message_id:
                msg = await ch.fetch_message(message_id)
                await msg.delete()
        except Exception:
            pass
        delete_poll(self.poll_id)
        await interaction.response.send_message(f"投票「{self.title}」（ID {self.poll_id}）を削除しました。", ephemeral=True)

class PollPickView(View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        rows = list_recent_polls(guild_id, limit=10)  # (id, question, closed)
        options = []
        for pid, q, closed in rows:
            status = "締切" if closed else "進行中"
            label = q if len(q) <= 80 else q[:77] + "..."
            options.append(discord.SelectOption(
                label=label, value=str(pid), description=f"ID {pid}｜{status}"
            ))
        if not options:
            # 空のときはダミーを1件
            options = [discord.SelectOption(label="（投票がありません）", value="0", description=" ")]
        self.add_item(PollPickSelect(options))

class PollPickSelect(Select):
    def __init__(self, options: list[discord.SelectOption]):
        super().__init__(placeholder="投票を選んでください（直近10件）", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        pid = int(self.values[0])
        if pid == 0:
            await interaction.response.send_message("投票が見つかりません。", ephemeral=True)
            return
        # タイトルを取得して、アクションボタンを表示
        header = get_poll_header(pid)
        title = header[0] if header else f"ID {pid}"
        await interaction.response.send_message(
            f"選択中：**{title}**（ID {pid}）\n実行する操作を選んでください。",
            view=PollActionView(pid, title),
            ephemeral=True
        )

# /poll_pick : A案UIの起点（プルダウン→締切/削除）
@bot.tree.command(name="poll_pick", description="最近の投票から選んで操作（A案：タイトル選択）")
async def poll_pick(interaction: discord.Interaction):
    await interaction.response.send_message(
        "操作する投票を選んでください👇", view=PollPickView(interaction.guild_id), ephemeral=True
    )

# （任意）完全一致で直接操作するコマンドも追加したい場合：
@bot.tree.command(name="poll_close_title", description="質問タイトルの完全一致で締切")
@app_commands.describe(title="質問タイトル（完全一致）")
async def poll_close_title(interaction: discord.Interaction, title: str):
    pid = find_poll_id_by_exact_title(interaction.guild_id, title)
    if not pid:
        await interaction.response.send_message("完全一致する投票が見つかりません。", ephemeral=True); return
    meta = get_poll_meta(pid)
    if not meta:
        await interaction.response.send_message("投票が見つかりません。", ephemeral=True); return
    _, _, _, created_by = meta
    if not can_close_poll(interaction, created_by):
        await interaction.response.send_message("この投票を締切る権限がありません。", ephemeral=True); return
    mark_closed(pid)
    embed = build_result_embed(pid)
    await interaction.response.send_message(embed=embed)

async def finalize_poll_message(poll_id: int):
    meta = get_poll_meta(poll_id)  # (id, channel_id, message_id, created_by)
    if not meta:
        return
    _, channel_id, message_id, _ = meta
    try:
        ch = bot.get_channel(channel_id)
        if ch and message_id:
            msg = await ch.fetch_message(message_id)
            # view=None でボタンを消し、内容を「締切済み」に更新
            embed = build_result_embed(poll_id)
            if embed:
                await msg.edit(content="（締切済み）", embed=embed, view=None)
            else:
                await msg.edit(content="（締切済み）", view=None)
    except Exception:
        # 取得できない場合は黙って無視
        pass

# --- 追記: A案 コマンド（タイトルの完全一致で操作） ---
@bot.tree.command(name="poll_close_by_title", description="質問タイトルの完全一致で締切＆集計します（A案）")
@app_commands.describe(title="質問タイトル（完全一致）")
async def poll_close_by_title(interaction: discord.Interaction, title: str):
    pid = find_poll_id_by_exact_title(interaction.guild_id, title)
    if not pid:
        await interaction.response.send_message("完全一致する投票が見つかりません。", ephemeral=True); return
    meta = get_poll_meta(pid)
    if not meta:
        await interaction.response.send_message("投票が見つかりません。", ephemeral=True); return
    _, _, _, created_by = meta
    if not can_close_poll(interaction, created_by):
        await interaction.response.send_message("この投票を締切る権限がありません。", ephemeral=True); return
    mark_closed(pid)
    await finalize_poll_message(pid)
    embed = build_result_embed(pid)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="poll_delete_by_title", description="質問タイトルの完全一致で削除します（作成者のみ｜A案）")
@app_commands.describe(title="質問タイトル（完全一致）")
async def poll_delete_by_title(interaction: discord.Interaction, title: str):
    pid = find_poll_id_by_exact_title(interaction.guild_id, title)
    if not pid:
        await interaction.response.send_message("完全一致する投票が見つかりません。", ephemeral=True); return
    meta = get_poll_meta(pid)
    if not meta:
        await interaction.response.send_message("投票が見つかりません。", ephemeral=True); return
    _, channel_id, message_id, created_by = meta
    if not can_delete_poll(interaction, created_by):
        await interaction.response.send_message("この投票を削除する権限がありません（作成者のみ）。", ephemeral=True); return
    # メッセージ削除
    try:
        ch = bot.get_channel(channel_id)
        if ch and message_id:
            msg = await ch.fetch_message(message_id)
            await msg.delete()
    except Exception:
        pass
    delete_poll(pid)
    await interaction.response.send_message(f"投票『{title}』を削除しました。", ephemeral=True)


# --- 自動締切 ---

@tasks.loop(seconds=60)
async def check_due_polls(bot: PollBot):
    now = now_jst()
    for pid, ch_id in due_polls(now):
        if mark_closed(pid):
            # 元メッセージを終了表示に
            await _finalize_message(pid)
            # 集計結果を新規メッセージで投稿
            embed = build_result_embed(pid)
            ch = bot.get_channel(ch_id)
            if ch and embed:
                await ch.send(embed=embed)

# --- 起動 ---

if __name__ == "__main__":
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        raise SystemExit("環境変数 DISCORD_BOT_TOKEN が未設定です。")
    bot.run(token)
