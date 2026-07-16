class BaseAgent:

    def __init__(self, llm):
        self.llm = llm

    def plan(self, task):
        planning_prompt = f"""you are an expert agent in {task.task_type}. 
        Your goal is to {task.objective}.
        Here is the task breakdown: {task.task_breakdown}
        
        Steps you need to perform:
        {task.steps}
        
        
        
        Output the response in JSON format: {JSONSchema(steps)}"""
        return self.llm.invoke(planning_prompt)
