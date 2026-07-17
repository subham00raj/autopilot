from pydantic import BaseModel
from typing import Type, List
from llm.config import Provider
from llm.factory import create_model
from llm.trace import langfuse_handler
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from logger import get_logger

logger = get_logger("inference")

class LLM:

    def __init__(self, provider: Provider, **kwargs):
        self.llm = create_model(provider, **kwargs)
        self.config = {"callbacks": [langfuse_handler]}
    
    async def ainvoke(self, prompt: List[BaseMessage], schema: Type[BaseModel] | None = None) -> AIMessage | BaseModel:
        try:
            if schema:
                return await self.llm.with_structured_output(schema).ainvoke(prompt, config = self.config)
            return await self.llm.ainvoke(prompt, config = self.config)
        except Exception as e:
            logger.error(f"Error in LLM response: {e}")
            raise
    

if __name__ == "__main__":
    import asyncio

    llm = LLM(provider=Provider.GEMINI)
    prompt = "Hello, how are you?"
    response = llm.ainvoke([HumanMessage(content=prompt)])
    print(asyncio.run(response))