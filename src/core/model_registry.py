import importlib
import importlib.util

MODULE_NAMES = (
    "identity",
    "wallet",
    "biller_catalog",
    "biller_integration",
    "payment",
    "fees",
    "fraud",
    "notifications",
    "reconciliation",
    "shared",
)


def load_models() -> None:
    for module_name in MODULE_NAMES:
        models_module = f"src.{module_name}.models"
        if importlib.util.find_spec(models_module) is not None:
            importlib.import_module(models_module)
