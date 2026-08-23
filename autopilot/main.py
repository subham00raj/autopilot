"""
Minimal end-to-end example: builds a ReActAgent with OpenAI, full SQLite-backed
memory, and the demo tools, then runs one query - once blocking (`run`) and
once streamed (`astream`).

    uv run python -m autopilot.main
"""
import asyncio

import settings
from autopilot.agent.base import ReActAgent
from autopilot.agent.schema import AgentEventType
from autopilot.llm import ChatOpenAI
from autopilot.memory import create_default_memory
from autopilot.tools import load_all_tools

QUERY = "What is 42 * 17? Also, remember that I prefer concise answers."


def build_agent(session_id: str) -> ReActAgent:
    tools = load_all_tools()
    memory = create_default_memory(session_id=session_id)
    model = ChatOpenAI(model="gpt-5.1", api_key=settings.openai_api_key)
    return ReActAgent(model=model, tools=tools, memory=memory)


async def run_blocking() -> None:
    agent = build_agent(session_id="demo-blocking")
    result = await agent.run(QUERY, session_id="demo-blocking")

    print(f"\nStatus: {result.status.value}  (iterations: {result.iterations})")
    print(f"Answer: {result.answer}\n")
    for step in result.trace:
        print(f"[step {step.iteration}] {step.content}")
        for execution in step.tool_executions:
            outcome = execution.error or execution.output
            print(f"    -> {execution.call.name}({execution.call.arguments}) = {outcome}")


async def run_streamed() -> None:
    agent = build_agent(session_id="demo-stream")
    print("\n--- streaming ---")
    async for event in agent.astream(QUERY, session_id="demo-stream"):
        if event.type == AgentEventType.TOKEN:
            print(event.content, end="", flush=True)
        elif event.type == AgentEventType.TOOL_CALL:
            print(f"\n[tool call] {event.tool_call.name}({event.tool_call.arguments})")
        elif event.type == AgentEventType.TOOL_RESULT:
            outcome = event.tool_execution.error or event.tool_execution.output
            print(f"[tool result] {outcome}")
        elif event.type == AgentEventType.FINAL:
            print(f"\n[final] status={event.result.status.value} iterations={event.result.iterations}")


async def main() -> None:
    await run_blocking()
    await run_streamed()


if __name__ == "__main__":
    asyncio.run(main())
