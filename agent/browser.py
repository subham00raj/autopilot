from agent.base import BaseAgent

class BrowserAgent(BaseAgent):

    planner_prompt = "browser-agent/planner.md"
    synthesizer_prompt = "browser-agent/synthesizer.md"
    
    def __init__(self, state: AgentState, llm: Any, tools: Optional[List[Any]] = None):
        super().__init__(state, llm, tools)