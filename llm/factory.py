from langchain_openai import ChatOpenAI
from langchain_anthropic import ChatAnthropic
from langchain_google_genai import ChatGoogleGenerativeAI

from llm.config import MODEL_CONFIG
from llm.config import Provider


PROVIDERS = {
    Provider.OPENAI: ChatOpenAI,
    Provider.ANTHROPIC: ChatAnthropic,
    Provider.GEMINI: ChatGoogleGenerativeAI,
}


def create_model(provider):
    cls = PROVIDERS[provider]
    return cls(**MODEL_CONFIG[provider])