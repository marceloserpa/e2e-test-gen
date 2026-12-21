import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(dotenv_path=Path(__file__).resolve().parents[2] / ".env", override=True)

from langchain.chat_models import init_chat_model

model = init_chat_model("anthropic:claude-haiku-4-5", timeout=60, max_retries=2, streaming=True)

strong_model = init_chat_model(
    "anthropic:claude-sonnet-5-5", timeout=120, max_retries=2, streaming=True
)

# Cheaper, faster model for the explorer subagent: it mostly reads snapshots and clicks.
explorer_model = init_chat_model(
    "anthropic:claude-haiku-5-5", timeout=120, max_retries=2, streaming=True
)