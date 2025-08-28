## セットアップ
```bash
python -m venv .venv && source .venv/bin/activate
pip install -U pip
pip install discord.py==2.4.0
# Python 3.13 の場合のみ
pip install audioop-lts

export DISCORD_BOT_TOKEN="あなたのBotトークン"
python bot.py