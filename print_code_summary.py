import ast
from pathlib import Path

PACKAGE_DIR = Path("eventsourcing")  # adjust if your source lives under src/eventsourcing


def format_expr(node: ast.expr) -> str:
    return ast.unparse(node)


def summarize_package(root: Path) -> None:
    for path in sorted(root.rglob("*.py")):
        rel_path = path.relative_to(root.parent)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        classes: list[str] = []
        functions: list[str] = []
        all_exports: list[str] | None = None

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                bases = [format_expr(b) for b in node.bases]
                base_str = f"({', '.join(bases)})" if bases else ""
                classes.append(f"class {node.name}{base_str}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(f"def {node.name}()")
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        if isinstance(node.value, (ast.List, ast.Tuple)):
                            all_exports = [
                                elt.value
                                for elt in node.value.elts
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            ]

        print(f"=== {rel_path} ===")
        if all_exports is not None:
            print(f"  __all__ = {all_exports}")
        for cls in classes:
            print(f"  {cls}")
        for fn in functions:
            print(f"  {fn}")
        if not classes and not functions and all_exports is None:
            print("  (empty / imports only)")
        print()


if __name__ == "__main__":
    summarize_package(PACKAGE_DIR)
