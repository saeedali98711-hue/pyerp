"""Module loading system (Odoo-like addons).

Each module is a Python package under modules/ exposing:
  - a manifest dict via `manifest()` or a module-level `manifest`
  - model classes (subclasses of BaseModel) discovered automatically

Modules can declare dependencies; they are loaded in dependency order.
"""
import importlib
import pkgutil
from .orm import registry, BaseModel


def _load_manifest(mod):
    if hasattr(mod, "manifest"):
        return mod.manifest
    if hasattr(mod, "manifest_data"):
        return mod.manifest_data
    return {"name": mod.__name__}


def discover_modules():
    import modules
    found = {}
    for m in pkgutil.iter_modules(modules.__path__):
        found[m.name] = m.name
    return found


def load_modules(selected=None):
    """Load all modules (or the selected subset) in dependency order."""
    import modules
    available = discover_modules()
    manifests = {}
    for name in available:
        try:
            mod = importlib.import_module(f"modules.{name}")
            manifests[name] = _load_manifest(mod)
        except Exception as e:
            print(f"[!] Failed to import module {name}: {e}")

    # resolve dependency order
    loaded = set()
    order = []

    def load(name, stack):
        if name in loaded:
            return
        if name in stack:
            return
        if name not in manifests:
            return
        stack.add(name)
        for dep in manifests[name].get("depends", []):
            load(dep, stack)
        stack.discard(name)
        if name not in loaded:
            loaded.add(name)
            order.append(name)

    for name in manifests:
        load(name, set())

    if selected is not None:
        order = [n for n in order if n in selected]

    loaded_mods = []
    for name in order:
        mod = importlib.import_module(f"modules.{name}")
        info = manifests[name]
        info["loaded"] = True
        registry.register_module(name, info)
        loaded_mods.append(mod)

    # create all tables for every registered model before any setup() runs
    registry.create_tables()

    for mod in loaded_mods:
        if hasattr(mod, "setup"):
            mod.setup()

    return order


def create_all_tables():
    registry.create_tables()


def installed_modules():
    return [name for name, info in registry.modules.items() if info.get("loaded")]


def module_list():
    out = []
    for name, info in registry.modules.items():
        out.append({
            "name": name,
            "title": info.get("name", name),
            "depends": info.get("depends", []),
            "loaded": info.get("loaded", False),
        })
    return out