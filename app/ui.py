from typing import Optional
import discord
from discord.ui import View, Select, Button, Modal, TextInput
from .db import now_jst
from .repo import insert_poll, save_message_id, upsert_vote, is_poll_open

# --- Setup View (匿名/締切の必須選択) ---

class AnonSelect(Select):
    def __init__(self, parent_view: "PollSetupView"):
        super().__init__(placeholder="匿名にしますか？（必須）", min_values=1, max_values=1, options=[
            discord.SelectOption(label="匿名にする", value="true", description="投票者名は公開しません"),
            discord.SelectOption(label="匿名にしない", value="false", description="必要に応じて投票者一覧を拡張で実装可"),
        ])
        self.parent_view = parent_view

    async def callback(self, interaction: discord.Interaction):
        self.parent_view.anon = (self.values[0] == "true")
        await interaction.response.defer()

class DurationSelect(Select):
    def __init__(self, parent_view: "PollSetupView"):
        super().__init__(placeholder="締切を選択してください（必須）", min_values=1, max_values=1, options=[
            discord.SelectOption(label="10分", value="10m"),
            discord.SelectOption(label="30分", value="30m"),
            discord.SelectOption(label="2時間", value="2h"),
            discord.SelectOption(label="1日", value="1d"),
        ])
        self.parent_view = parent_view

    async def callback(self, interaction: discord.Interaction):
        self.parent_view.duration = self.values[0]
        await interaction.response.defer()

class OpenModalButton(Button):
    def __init__(self, parent_view: "PollSetupView"):
        super().__init__(label="次へ（質問と選択肢を入力）", style=discord.ButtonStyle.success)
        self.parent_view = parent_view

    async def callback(self, interaction: discord.Interaction):
        if self.parent_view.anon is None or not self.parent_view.duration:
            await interaction.response.send_message("⚠️ 「匿名」と「締切」を先に選んでください。", ephemeral=True)
            return
        await interaction.response.send_modal(
            PollCreateModal(interaction, anon=self.parent_view.anon, duration=self.parent_view.duration)
        )

class PollSetupView(View):
    def __init__(self, timeout: Optional[float] = 300):
        super().__init__(timeout=timeout)
        self.anon: Optional[bool] = None
        self.duration: Optional[str] = None
        self.add_item(AnonSelect(self))
        self.add_item(DurationSelect(self))
        self.add_item(OpenModalButton(self))

# --- 投票モーダル & ボタン View ---

class VoteButton(discord.ui.Button):
    def __init__(self, poll_id:int, option_index:int, label:str):
        super().__init__(style=discord.ButtonStyle.primary, label=label, custom_id=f"poll:{poll_id}:{option_index}")
        self.poll_id = poll_id
        self.option_index = option_index

    async def callback(self, interaction: discord.Interaction):
        if not is_poll_open(self.poll_id):
            await interaction.response.send_message("この投票はすでに終了しています。", ephemeral=True)
            return
        upsert_vote(self.poll_id, interaction.user.id, self.option_index)
        await interaction.response.send_message(f"あなたの投票を受け付けました：**{self.label}**", ephemeral=True)

class PollView(View):
    def __init__(self, poll_id: int, options: list[str]):
        super().__init__(timeout=None)
        for i, label in enumerate(options):
            self.add_item(VoteButton(poll_id, i, label))

class PollCreateModal(Modal, title="📊 投票の作成"):
    def __init__(self, interaction: discord.Interaction, *, anon: bool, duration: str):
        super().__init__(timeout=180)
        self._author = interaction.user
        self._anon = anon
        self._duration = duration
        self.question = TextInput(
            label="質問（例：好きな言語は？）",
            placeholder="好きな言語は？",
            required=True,
            max_length=200
        )
        self.options = TextInput(
            label="選択肢（改行 or , 区切りで2〜10個）",
            placeholder="Python\nJava\nGo",
            required=True,
            style=discord.TextStyle.paragraph,
            max_length=1000
        )
        self.add_item(self.question)
        self.add_item(self.options)

    def _parse_duration(self, s: str):
        from datetime import timedelta
        s = (s or "10m").strip().lower()
        if s.endswith("m"):
            return timedelta(minutes=int(s[:-1] or 10))
        if s.endswith("h"):
            return timedelta(hours=int(s[:-1] or 1))
        if s.endswith("d"):
            return timedelta(days=int(s[:-1] or 1))
        return timedelta(minutes=10)

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.options.value.replace("\r\n", "\n").split("\n")
        if len(raw) == 1 and "," in raw[0]:
            raw = [o.strip() for o in raw[0].split(",")]
        opts = [o.strip() for o in raw if o.strip()]
        if not (2 <= len(opts) <= 10):
            await interaction.response.send_message("選択肢は2〜10個で指定してください。", ephemeral=True)
            return

        from .db import JST
        closes_at = now_jst() + self._parse_duration(self._duration)
        poll_id = insert_poll(
            interaction.guild_id,
            interaction.channel_id,
            self.question.value.strip(),
            ",".join(opts),
            self._anon,
            closes_at,
            interaction.user.id,
        )

        embed = discord.Embed(
            title="📊 投票",
            description=self.question.value.strip(),
            timestamp=closes_at,
            color=0x2b90d9
        )
        embed.add_field(name="選択肢", value="\n".join(f"{i+1}. {o}" for i, o in enumerate(opts)), inline=False)
        embed.add_field(name="投票ID", value=str(poll_id), inline=True)
        embed.set_footer(text=f"締切：{closes_at.strftime('%Y-%m-%d %H:%M')}（JST） | 匿名：{'はい' if self._anon else 'いいえ'}")

        view = PollView(poll_id=poll_id, options=opts)
        await interaction.response.send_message(embed=embed, view=view)
        sent = await interaction.original_response()
        save_message_id(poll_id, sent.id)
