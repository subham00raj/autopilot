import pkgutil
import importlib
from autopilot.tools.registry import registry


def load_all_tools():
    package = importlib.import_module("autopilot.tools")
    for _, module_name, is_pkg in pkgutil.iter_modules(package.__path__):
        if module_name not in ("registry", "base"):
            importlib.import_module(f"autopilot.tools.{module_name}")
    return registry