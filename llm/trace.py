from llm.config import TRACE_CONFIG
from langfuse import Langfuse, get_client
from langfuse.langchain import CallbackHandler

client = Langfuse(**TRACE_CONFIG)
langfuse = get_client()
langfuse_handler = CallbackHandler()