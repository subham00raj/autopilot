import os, settings
from langfuse import Langfuse, get_client
from langfuse.langchain import CallbackHandler
from dotenv import load_dotenv
load_dotenv()

TRACE_CONFIG = {
    "public_key": settings.langfuse_public_key,
    "secret_key": settings.langfuse_secret_key,
    "host": settings.langfuse_host,
}

client = Langfuse(**TRACE_CONFIG)
langfuse = get_client()
langfuse_handler = CallbackHandler()