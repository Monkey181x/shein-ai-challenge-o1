"""AST gate for the files that make up the offline submission."""

import ast
from pathlib import Path

STANDARD = {
    "argparse", "bisect", "collections", "contextlib", "csv", "dataclasses", "enum",
    "functools", "hashlib", "heapq", "itertools", "json", "math", "operator",
    "os", "pathlib", "re", "statistics", "string", "sys", "typing", "unicodedata",
}
PACKAGES = {"numpy", "pandas", "scipy", "sklearn", "lightgbm", "xgboost"}
FORBIDDEN = {"hash", "eval", "exec", "__import__", "import_module", "__builtins__"}


def audit(root):
    tree_root = root / "src/o1"
    sources = [root / "predict.py", *sorted(tree_root.rglob("*.py"))]
    local = {"src.o1"}
    for path in sources[1:]:
        module = ".".join(path.relative_to(root).with_suffix("").parts)
        local.add(module.removesuffix(".__init__"))
    if len(sources) < 2 or not (tree_root / "__init__.py").is_file():
        raise ValueError("Missing offline src/o1 package")
    for path in sources:
        relative = path.relative_to(root)
        if any((root / item).is_symlink() for item in (relative, *relative.parents)):
            raise ValueError(f"Symlink in submission path: {relative}")
        content = path.read_text(encoding="utf-8")
        if len(content.splitlines()) > 400:
            raise ValueError(f"{relative}: exceeds 400 lines")
        tree = ast.parse(content, filename=str(relative))
        for node in ast.walk(tree):
            error = violation(node, relative, local)
            if error:
                raise ValueError(f"{relative}:{node.lineno}: {error}")
    return sources


def violation(node, relative: Path, local):
    if isinstance(node, ast.Name) and node.id in FORBIDDEN:
        return f"Forbidden name {node.id}"
    if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN:
        return f"Forbidden attribute {node.attr}"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "groupby":
        if not any(keyword.arg == "sort" and isinstance(keyword.value, ast.Constant)
                   and keyword.value.value is True for keyword in node.keywords):
            return "groupby requires sort=True"
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        if any(alias.name in FORBIDDEN or alias.name == "*" for alias in node.names):
            return "Forbidden import"
        if isinstance(node, ast.Import):
            imports = [alias.name for alias in node.names]
        elif node.level:
            package = relative.parent.parts
            depth = len(package) - node.level + 1
            if depth < 2:
                return "Relative import outside src/o1"
            base = ".".join(package[:depth])
            imports = [f"{base}.{node.module}"] if node.module else [
                f"{base}.{alias.name}" for alias in node.names
            ]
        else:
            imports = [node.module or ""]
        if any(name not in local and name.split(".")[0] not in STANDARD | PACKAGES
               for name in imports):
            return f"Non-whitelisted import: {', '.join(imports)}"
    return None
