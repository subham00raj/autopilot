import inspect
from typing import Any, Callable
from pydantic import create_model
from tools.registry import registry

def tool(
        func: Callable | None = None,
        *,
        name: str | None = None, 
        defer_loading: bool = False, 
        strict: bool = True,
    ):

    def decorator(func: Callable):
        description = inspect.getdoc(func)
        if not description:
            raise ValueError(f"{func.__name__} must have a docstring")

        fields = {}
        signature = inspect.signature(func)
        for param_name, param in signature.parameters.items():
            annotation = (param.annotation if param.annotation is not inspect.Parameter.empty else Any)
            default = (... if param.default is inspect.Parameter.empty else param.default)
            fields[param_name] = (annotation, default)

        Model = create_model(f"{func.__name__}", **fields)
        schema = Model.model_json_schema()
        schema.setdefault("additionalProperties", False)

        func._tool_meta = {
            "type": "function",
            "name": name or func.__name__,
            "description": description,
            "parameters": schema,
            "defer_loading": defer_loading,
            "strict": strict,
        }
        func._tool_args_model = Model
        registry.register(func)
        return func

    if func is not None:
        return decorator(func)
    return decorator


if __name__ == "__main__":
    @tool(name="weather")
    def get_weather(city: str) -> str:
        """Get weather for a city."""
        return f"It's always sunny in {city}!"

    @tool
    def calculator(expr: str):
        """Evaluates math expression"""
        return eval(expr)

    import pprint
    pprint.pprint(registry.as_list())