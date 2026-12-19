import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

LLM_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
LLM_API_KEY = os.getenv("OPENAI_API_KEY")
LLM_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
MAX_REPAIR_RETRIES = 3


def get_llm_client() -> OpenAI:
    if not LLM_API_KEY or "你的OpenAI金鑰" in LLM_API_KEY:
        raise ValueError("找不到有效的 OPENAI_API_KEY，請先在 .env 檔案中填入你的 OpenAI API Key。")
    return OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)