"""Multi-user chatbot: Agent + MCP + built-in tools + conversation memory."""

from autopilot.chatbot.bot import Chatbot, trim_history
from autopilot.chatbot.settings import ChatbotSettings

__all__ = ["Chatbot", "ChatbotSettings", "trim_history"]
