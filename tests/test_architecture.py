"""Dependencies point inwards: presentation/infrastructure -> application -> domain."""
import ast
from pathlib import Path

ROOT = Path(__file__).parent.parent / "x_panopticus"
ALLOWED = {
    "domain": {"domain"},
    "application": {"application", "domain"},
    "infrastructure": {"infrastructure", "application", "domain"},
    "presentation": {"presentation", "application", "domain"},
}
STDLIB_ONLY = ("domain", "application")


def imports(file: Path):
    package = file.relative_to(ROOT.parent).parent.parts
    for node in ast.walk(ast.parse(file.read_text())):
        if isinstance(node, ast.Import):
            yield from ((x.name.split(".")) for x in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = list(package[:len(package) - node.level + 1]) if node.level else []
            yield base + (node.module or "").split(".") if node.module else base


def test_layers_only_depend_inwards():
    import sys
    problems = []
    for layer, allowed in ALLOWED.items():
        for file in (ROOT / layer).rglob("*.py"):
            for name in imports(file):
                if name[0] == "x_panopticus":
                    if len(name) > 1 and name[1] not in allowed:
                        problems.append(f"{file.relative_to(ROOT)} -> {'.'.join(name)}")
                elif layer in STDLIB_ONLY and name[0] not in sys.stdlib_module_names:
                    problems.append(f"{file.relative_to(ROOT)} -> {name[0]}")
    assert not problems


def test_twscrape_is_known_by_one_module():
    users = [x.name for x in ROOT.rglob("*.py") if any(n[0] == "twscrape" for n in imports(x))]
    assert users == ["twscrape_gateway.py"]


def test_model_sdks_are_known_by_one_module():
    users = {x.name for x in ROOT.rglob("*.py") if any(n[0] in ("anthropic", "openai") for n in imports(x))}
    assert users == {"hosted.py"}
