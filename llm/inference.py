import settings
from typing import Type
from pydantic import BaseModel
from openai import OpenAI, AsyncOpenAI
from logger import get_logger
logger = get_logger("inference")


class ChatLLM:

    def __init__(self, model: str = "gpt-4o", timeout: int = 30, max_retries: int = 3):
        self.model = model
        self.client = OpenAI(api_key=settings.openai_api_key, timeout=timeout, max_retries=max_retries)
        self.async_client = AsyncOpenAI(api_key=settings.openai_api_key, timeout=timeout, max_retries=max_retries)

    # ------------------------------------------------------------------
    # Public APIs
    # ------------------------------------------------------------------

    def invoke(self, message: str, schema: Type[BaseModel] | None = None, raw: bool = False, **kwargs):
        response = self._sync_request(
            message=message,
            schema=schema,
            **kwargs,
        )
        return response if raw else self._extract(response, schema)

    async def ainvoke(self, message: str, schema: Type[BaseModel] | None = None, raw: bool = False, **kwargs):
        response = await self._async_request(
            message=message,
            schema=schema,
            **kwargs,
        )
        return response if raw else self._extract(response, schema)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------
    def _sync_request(self, message: str, schema: Type[BaseModel] | None, **kwargs):
        try:
            if schema:
                return self.client.responses.parse(
                    model=self.model,
                    input=message,
                    text_format=schema,
                    **kwargs,
                )
            return self.client.responses.create(
                model=self.model,
                input=message,
                **kwargs,
            )
        except Exception as e:
            self._handle_error(e)

    async def _async_request(self, message: str, schema: Type[BaseModel] | None, **kwargs):
        try:
            if schema:
                return await self.async_client.responses.parse(
                    model=self.model,
                    input=message,
                    text_format=schema,
                    **kwargs,
                )
            return await self.async_client.responses.create(
                model=self.model,
                input=message,
                **kwargs,
            )
        except Exception as e:
            self._handle_error(e)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract(response, schema):
        if schema:
            return response.output_parsed
        return response.output_text

    def _handle_error(self, error: Exception):
        logger.exception(
            "OpenAI request failed | model=%s | error=%s | message=%s",
            self.model,
            type(error).__name__,
            error,
        )
        raise


if __name__ == "__main__":
    llm = ChatLLM()
    response = llm.invoke("Hello, how are you?")
    print(response)