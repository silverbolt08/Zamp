import ast
from pathlib import Path

VTE = Path(__file__).resolve().parents[1] / "vte"


def test_runtime_package_never_imports_scripts():
    offenders = []
    for path in VTE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            if any(n == "scripts" or n.startswith("scripts.") for n in names):
                offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, offenders
