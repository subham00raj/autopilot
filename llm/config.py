import os
from enum import Enum
from dotenv import load_dotenv
load_dotenv()

class Provider(str, Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"


MODEL_CONFIG = {
    Provider.OPENAI: {
        "model": "gpt-4o",
        "temperature": 0,
        "timeout": 30,
        "api_key": os.getenv("OPENAI_API_KEY"),
    },
    Provider.ANTHROPIC: {
        "model": "claude-sonnet-4",
        "temperature": 0,
        "timeout": 30,
        "api_key": os.getenv("ANTHROPIC_API_KEY"),
    },
    Provider.GEMINI: {
        "model": "gemini-2.5-pro",
        "temperature": 0,
        "timeout": 30,
        "api_key": os.getenv("GEMINI_API_KEY"),
    },
}

TRACE_CONFIG = {
    "public_key": os.getenv("LANGFUSE_PUBLIC_KEY"),
    "secret_key": os.getenv("LANGFUSE_SECRET_KEY"),
    "host": os.getenv("LANGFUSE_HOST"),
}


DEFAULT_MAX_RETRIES = 3