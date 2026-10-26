import os

from dotenv import load_dotenv

load_dotenv()

# LLM API keys
openai_api_key = os.getenv("OPENAI_API_KEY")
tavily_api_key = os.getenv("TAVILY_API_KEY")

# Langfuse API keys
langfuse_public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
langfuse_secret_key = os.getenv("LANGFUSE_SECRET_KEY")
langfuse_host = os.getenv("LANGFUSE_HOST")

# Tracing is only enabled when Langfuse credentials are actually configured,
# so a bare `git clone && uv run` works without Langfuse ever being reachable.
tracing_enabled = bool(langfuse_public_key and langfuse_secret_key)
