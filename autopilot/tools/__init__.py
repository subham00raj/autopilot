import pkgutil
import importlib
from tools.registry import registry


def load_all_tools():
    package = importlib.import_module("tools")
    for _, module_name, _ in pkgutil.iter_modules(package.__path__):
        if module_name not in ("registry", "base"):
            importlib.import_module(f"tools.{module_name}")
    return registry