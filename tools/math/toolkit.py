from pydantic import BaseModel, Field
from tools.base import tool

class CalculateDeltaInput(BaseModel):
    current_value: float = Field(description="The current measured value of the asset or metric.")
    baseline_value: float = Field(description="The original benchmark or baseline value to compare against.")

class MultiMathTools:
    """
    A single unified class containing multiple analytical calculations.
    """

    @tool(
        name="calculate_percentage_delta",
        description="Calculates the percentage change between a baseline value and a current value. Useful for tracking financial growth, traffic fluctuations, or metrics variations.",
        schema=CalculateDeltaInput
    )
    async def calculate_delta(self, inputs: CalculateDeltaInput) -> dict:
        if inputs.baseline_value == 0:
            return {"error": "Cannot calculate percentage shift from a baseline of zero."}
            
        diff = inputs.current_value - inputs.baseline_value
        percentage = (diff / inputs.baseline_value) * 100
        return {
            "absolute_difference": diff,
            "percentage_change": round(percentage, 2)
        }

    @tool(
        name="verify_even_distribution",
        description="Checks if a set value can be cleanly divided among a specific count of parts without a remainder.",
        schema=CalculateDeltaInput # Reusing schema structure for demonstration
    )
    async def check_even(self, inputs: CalculateDeltaInput) -> bool:
        return (inputs.current_value % inputs.baseline_value) == 0