import argparse
import ast
from pathlib import Path

PACKAGE_DIR = Path("eventsourcing")

IMPORTANT_DUNDERS = {
    "__init__",
    "__new__",
    "__call__",
    "__getitem__",
    "__setitem__",
    "__contains__",
    "__iter__",
    "__next__",
    "__enter__",
    "__exit__",
    "__len__",
}

INTERESTING_DECORATORS = {
    "abstractmethod",
    "classmethod",
    "staticmethod",
    "property",
    "overload",
    "dataclass",
}


def format_expr(node: ast.expr) -> str:
    return ast.unparse(node)


def format_type_params(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    type_params = getattr(node, "type_params", [])
    if not type_params:
        return ""
    return f"[{', '.join(ast.unparse(tp) for tp in type_params)}]"


def format_decorators(decorators: list[ast.expr]) -> str:
    names: list[str] = []
    for dec in decorators:
        raw = ast.unparse(dec)
        short = raw.split(".")[-1].split("(")[0]
        if short in INTERESTING_DECORATORS or raw.endswith(".setter"):
            names.append(f"@{raw}")
    return (" ".join(names) + " ") if names else ""


def format_func_sig(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    is_method: bool = False,
) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    decs = format_decorators(node.decorator_list)
    tparams = format_type_params(node)

    # Clone args without function body so ast.unparse renders exact signature
    args_str = ast.unparse(node.args)
    if is_method:
        # Collapse verbose `self: Self` if untouched, keep everything else readable
        pass

    ret = f" -> {format_expr(node.returns)}" if node.returns else ""
    return f"{decs}{prefix} {node.name}{tparams}({args_str}){ret}"


def should_include_name(name: str, *, include_private: bool) -> bool:
    if include_private:
        return True
    if name.startswith("__") and name.endswith("__"):
        return name in IMPORTANT_DUNDERS
    return not name.startswith("_")


def summarize_class(
    node: ast.ClassDef,
    *,
    include_private: bool,
    include_fields: bool,
) -> list[str]:
    tparams = format_type_params(node)
    bases = [format_expr(b) for b in node.bases]
    keywords = [f"{kw.arg}={format_expr(kw.value)}" for kw in node.keywords if kw.arg]
    all_bases = bases + keywords
    base_str = f"({', '.join(all_bases)})" if all_bases else ""
    decs = format_decorators(node.decorator_list)

    lines = [f"  {decs}class {node.name}{tparams}{base_str}:"]
    member_lines: list[str] = []

    for item in node.body:
        if include_fields and isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            fname = item.target.id
            if should_include_name(fname, include_private=include_private):
                ann = format_expr(item.annotation)
                member_lines.append(f"    {fname}: {ann}")
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if should_include_name(item.name, include_private=include_private):
                member_lines.append(f"    {format_func_sig(item, is_method=True)}")

    if not member_lines:
        lines[0] = lines[0][:-1]  # strip trailing colon if empty
    else:
        lines.extend(member_lines)
    return lines


def summarize_package(
    root: Path,
    *,
    include_tests: bool = False,
    include_private: bool = False,
    include_fields: bool = True,
) -> None:
    for path in sorted(root.rglob("*.py")):
        rel_path = path.relative_to(root.parent)
        if not include_tests and "tests" in rel_path.parts:
            continue

        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        items: list[str] = []
        all_exports: list[str] | None = None
        reexports: list[str] = []

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                if should_include_name(node.name, include_private=include_private):
                    items.extend(
                        summarize_class(
                            node,
                            include_private=include_private,
                            include_fields=include_fields,
                        )
                    )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if should_include_name(node.name, include_private=include_private):
                    items.append(f"  {format_func_sig(node)}")
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        if isinstance(node.value, (ast.List, ast.Tuple)):
                            all_exports = [
                                elt.value
                                for elt in node.value.elts
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            ]
            elif rel_path.name == "__init__.py" and isinstance(node, ast.ImportFrom):
                names = [a.asname or a.name for a in node.names]
                reexports.append(f"  from {'.' * node.level}{node.module or ''} import {', '.join(names)}")

        print(f"=== {rel_path} ===")
        if all_exports is not None:
            print(f"  __all__ = {all_exports}")
        if all_exports is None and reexports:
            for rex in reexports:
                print(rex)
        for line in items:
            print(line)
        if not items and all_exports is None and not reexports:
            print("  (empty / imports only)")
        print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Print API summary of eventsourcing package.")
    parser.add_argument("--root", type=Path, default=PACKAGE_DIR)
    parser.add_argument("--include-tests", action="store_true")
    parser.add_argument("--include-private", action="store_true")
    parser.add_argument("--no-fields", action="store_true")
    args = parser.parse_args()

    summarize_package(
        args.root,
        include_tests=args.include_tests,
        include_private=args.include_private,
        include_fields=not args.no_fields,
    )
