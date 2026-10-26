from autopilot.providers.base import LLMProvider
from autopilot.providers.capabilities import Capabilities
from autopilot.providers.openai import OpenAIProvider
from autopilot.providers.routed import RoutedProvider
from autopilot.settings import Config


def create_provider(config: Config) -> LLMProvider:
    return RoutedProvider(
        OpenAIProvider(config.endpoint, config.api_key),
        Capabilities(
            tools=config.native_tools,
            context_window=config.context_window,
        ),
    )
