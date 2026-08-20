from typing import Any, Callable
import inspect
from pydantic import create_model

def tool(name: str | None = None, defer_loading: bool = False, strict: bool = True):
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

        Model = create_model(f"{func.__name__}Input", **fields)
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
        return func
    return decorator