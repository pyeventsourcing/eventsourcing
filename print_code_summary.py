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


def format_type_params(
    node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
) -> str:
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


def is_overload(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        ast.unparse(dec).split(".")[-1].split("(")[0] == "overload"
        for dec in node.decorator_list
    )


def format_docstring(
    node: ast.AST,
    *,
    indent: str,
    skip_missing: bool = False,
) -> list[str]:
    doc = ast.get_docstring(node)
    if not doc:
        return [] if skip_missing else [f"{indent}[no docstring]"]
    lines = doc.splitlines()
    if len(lines) == 1:
        return [f'{indent}"""{lines[0]}"""']
    return [f'{indent}"""'] + [f"{indent}{line}" for line in lines] + [f'{indent}"""']


def format_func_sig(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    is_method: bool = False,
) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    decs = format_decorators(node.decorator_list)
    tparams = format_type_params(node)
    args_str = ast.unparse(node.args)
    if is_method:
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
    include_docstrings: bool = False,
) -> list[str]:
    tparams = format_type_params(node)
    bases = [format_expr(b) for b in node.bases]
    keywords = [f"{kw.arg}={format_expr(kw.value)}" for kw in node.keywords if kw.arg]
    all_bases = bases + keywords
    base_str = f"({', '.join(all_bases)})" if all_bases else ""
    decs = format_decorators(node.decorator_list)

    lines = [f"  {decs}class {node.name}{tparams}{base_str}:"]
    member_lines: list[str] = []

    if include_docstrings:
        member_lines.extend(format_docstring(node, indent="    "))

    for item in node.body:
        if (
            include_fields
            and isinstance(item, ast.AnnAssign)
            and isinstance(item.target, ast.Name)
        ):
            fname = item.target.id
            if should_include_name(fname, include_private=include_private):
                ann = format_expr(item.annotation)
                member_lines.append(f"    {fname}: {ann}")
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if should_include_name(item.name, include_private=include_private):
                member_lines.append(f"    {format_func_sig(item, is_method=True)}")
                if include_docstrings:
                    member_lines.extend(
                        format_docstring(
                            item,
                            indent="      ",
                            skip_missing=is_overload(item),
                        )
                    )

    if not member_lines:
        lines[0] = lines[0][:-1]
    else:
        lines.extend(member_lines)
    return lines


def extract_all(tree: ast.Module) -> list[str] | None:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        return [
                            elt.value
                            for elt in node.value.elts
                            if isinstance(elt, ast.Constant)
                            and isinstance(elt.value, str)
                        ]
    return None


def path_to_module(path: Path, root_parent: Path) -> str:
    rel = path.relative_to(root_parent).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def resolve_import_module(
    current_mod: str,
    is_package: bool,
    level: int,
    module: str | None,
) -> str:
    if level == 0:
        return module or ""
    parts = current_mod.split(".")
    base = parts if is_package else parts[:-1]
    up = level - 1
    prefix = base[: len(base) - up] if up else base
    if module:
        return ".".join([*prefix, module])
    return ".".join(prefix)


def summarize_all_exports(
    root: Path,
    *,
    include_private: bool = False,
    include_fields: bool = True,
    include_docstrings: bool = True,
) -> None:
    trees: dict[str, tuple[Path, ast.Module, bool]] = {}
    defs: dict[str, dict[str, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    imports: dict[str, dict[str, tuple[str, str]]] = {}

    for path in sorted(root.rglob("*.py")):
        rel_path = path.relative_to(root.parent)
        if "tests" in rel_path.parts:
            continue
        mod_name = path_to_module(path, root.parent)
        is_pkg = path.name == "__init__.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        trees[mod_name] = (rel_path, tree, is_pkg)
        defs[mod_name] = {}
        imports[mod_name] = {}

        for node in tree.body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                defs[mod_name][node.name] = node
            elif isinstance(node, ast.ImportFrom):
                target_mod = resolve_import_module(
                    mod_name, is_pkg, node.level, node.module
                )
                for alias in node.names:
                    local_name = alias.asname or alias.name
                    imports[mod_name][local_name] = (target_mod, alias.name)

    def resolve_symbol(
        mod_name: str,
        symbol: str,
        seen: set[tuple[str, str]] | None = None,
    ) -> tuple[str, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef] | None:
        seen = seen or set()
        if (mod_name, symbol) in seen:
            return None
        seen.add((mod_name, symbol))
        if mod_name in defs and symbol in defs[mod_name]:
            return (mod_name, defs[mod_name][symbol])
        if mod_name in imports and symbol in imports[mod_name]:
            target_mod, orig_name = imports[mod_name][symbol]
            return resolve_symbol(target_mod, orig_name, seen)
        return None

    for mod_name, (rel_path, tree, _) in trees.items():
        all_exports = extract_all(tree)
        if not all_exports:
            continue

        print(f"=== {rel_path} (__all__) ===")
        for name in all_exports:
            resolved = resolve_symbol(mod_name, name)
            if resolved is None:
                print(f"  {name}: [unresolved]")
                continue
            def_mod, node = resolved
            origin = f"  # from {def_mod}" if def_mod != mod_name else ""
            if isinstance(node, ast.ClassDef):
                lines = summarize_class(
                    node,
                    include_private=include_private,
                    include_fields=include_fields,
                    include_docstrings=include_docstrings,
                )
                if origin:
                    lines[0] += origin
                for line in lines:
                    print(line)
            else:
                print(f"  {format_func_sig(node)}{origin}")
                if include_docstrings:
                    for line in format_docstring(
                        node,
                        indent="    ",
                        skip_missing=is_overload(node),
                    ):
                        print(line)
        print()


def summarize_package(
    root: Path,
    *,
    include_tests: bool = False,
    include_private: bool = False,
    include_fields: bool = True,
    include_docstrings: bool = False,
) -> None:
    for path in sorted(root.rglob("*.py")):
        rel_path = path.relative_to(root.parent)
        if not include_tests and "tests" in rel_path.parts:
            continue

        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        items: list[str] = []
        all_exports = extract_all(tree)
        reexports: list[str] = []

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                if should_include_name(node.name, include_private=include_private):
                    items.extend(
                        summarize_class(
                            node,
                            include_private=include_private,
                            include_fields=include_fields,
                            include_docstrings=include_docstrings,
                        )
                    )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if should_include_name(node.name, include_private=include_private):
                    items.append(f"  {format_func_sig(node)}")
                    if include_docstrings:
                        items.extend(
                            format_docstring(
                                node,
                                indent="    ",
                                skip_missing=is_overload(node),
                            )
                        )
            elif rel_path.name == "__init__.py" and isinstance(node, ast.ImportFrom):
                names = [a.asname or a.name for a in node.names]
                reexports.append(
                    f"  from {'.' * node.level}{node.module or ''} import {', '.join(names)}"
                )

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
    parser = argparse.ArgumentParser(
        description="Print API summary of eventsourcing package."
    )
    parser.add_argument("--root", type=Path, default=PACKAGE_DIR)
    parser.add_argument("--include-tests", action="store_true")
    parser.add_argument("--include-private", action="store_true")
    parser.add_argument("--no-fields", action="store_true")
    parser.add_argument("--docstrings", action="store_true")
    parser.add_argument("--all-only", action="store_true")
    args = parser.parse_args()

    if args.all_only:
        summarize_all_exports(
            args.root,
            include_private=args.include_private,
            include_fields=not args.no_fields,
            include_docstrings=True,
        )
    else:
        summarize_package(
            args.root,
            include_tests=args.include_tests,
            include_private=args.include_private,
            include_fields=not args.no_fields,
            include_docstrings=args.docstrings,
        )
