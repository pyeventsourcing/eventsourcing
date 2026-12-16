import ast
import importlib
import inspect
import os
import re
import sys
import types
import types as py_types
import typing
from importlib.metadata import version as get_version
from pathlib import Path
from typing import Any, ParamSpec, TypeVar, TypeVarTuple

from docutils import nodes
from sphinx import addnodes
from sphinx.domains.python._annotations import type_to_xref

try:
    import annotationlib  # Python 3.14+
except ImportError:
    annotationlib = None  # type: ignore[assignment]

_TYPE_CHECKING_NS_CACHE: dict[str, dict[str, Any]] = {}


os.environ["SPHINX_BUILD"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


EXTERNAL_LINKS = {
    "umadb.Client": "https://umadb.io/clients/python.html",
    # "msgspec.Struct": "https://msgspec.dev/structs.html#msgspec.Struct",
    "Connection": "https://www.psycopg.org/psycopg3/docs/api/connections.html#psycopg.Connection",
    "psycopg.Connection": "https://www.psycopg.org/psycopg3/docs/api/connections.html#psycopg.Connection",
    # "psycopg.connection.Connection": "https://www.psycopg.org/psycopg3/docs/api/connections.html#psycopg.Connection",
    "Cursor": "https://www.psycopg.org/psycopg3/docs/api/cursors.html#psycopg.Cursor",
    "psycopg.Cursor": "https://www.psycopg.org/psycopg3/docs/api/cursors.html#psycopg.Cursor",
    # "psycopg.cursor.Cursor": "https://www.psycopg.org/psycopg3/docs/api/cursors.html#psycopg.Cursor",
    "DictRow": "https://www.psycopg.org/psycopg3/docs/api/rows.html#psycopg.rows.DictRow",
    # "psycopg.rows.DictRow": "https://www.psycopg.org/psycopg3/docs/api/rows.html#psycopg.rows.DictRow",
    "Any": "https://docs.python.org/3/library/typing.html#typing.Any",
    "typing.Any": "https://docs.python.org/3/library/typing.html#typing.Any",
    "Callable": "https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable",
    # "collections.abc.Callable": "https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable",
    "Generator": "https://docs.python.org/3/library/collections.abc.html#collections.abc.Generator",
    # "collections.abc.Generator": "https://docs.python.org/3/library/collections.abc.html#collections.abc.Generator",
    "Sequence": "https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence",
    # "collections.abc.Sequence": "https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence",
    "UUID": "https://docs.python.org/3/library/uuid.html#uuid.UUID",
    # "uuid.UUID": "https://docs.python.org/3/library/uuid.html#uuid.UUID",
}

def _resolve_external_refs(app, env, node, contnode):
    target = node.get("reftarget", "")
    if target in EXTERNAL_LINKS:
        refnode = nodes.reference("", "", internal=False, refuri=EXTERNAL_LINKS[target])
        refnode += contnode
        return refnode
    return None


def _resolve_py_obj(module_name: str, fullname: str):
    if not module_name or not fullname:
        return None
    try:
        obj = importlib.import_module(module_name)
    except Exception:
        return None
    for part in fullname.split("."):
        obj = getattr(obj, part, None)
        if obj is None:
            return None
    return obj


def _annotation_to_nodes(tp_expr, env, module_name: str) -> list[nodes.Node]:
    """Convert a runtime type / annotation expression into docutils + pending_xref nodes."""
    if tp_expr is None or tp_expr is type(None):
        return [type_to_xref("None", env, suppress_prefix=True)]

    if isinstance(tp_expr, TypeVar):
        return [nodes.Text(tp_expr.__name__)]
    if isinstance(tp_expr, ParamSpec):
        return [nodes.Text(f"**{tp_expr.__name__}")]
    if isinstance(tp_expr, TypeVarTuple):
        return [nodes.Text(f"*{tp_expr.__name__}")]

    if isinstance(tp_expr, typing.ForwardRef):
        target = tp_expr.__forward_arg__
        xref = type_to_xref(target, env, suppress_prefix=True)
        if module_name:
            xref["py:module"] = module_name
        return [xref]

    if isinstance(tp_expr, str):
        xref = type_to_xref(tp_expr, env, suppress_prefix=True)
        if module_name:
            xref["py:module"] = module_name
        return [xref]

    origin = typing.get_origin(tp_expr)
    args = typing.get_args(tp_expr)

    # Handle PEP 604 unions (A | B) and typing.Union[A, B]
    if origin in (py_types.UnionType, typing.Union):
        result: list[nodes.Node] = []
        for i, arg in enumerate(args):
            if i > 0:
                result.append(nodes.Text(" | "))
            result.extend(_annotation_to_nodes(arg, env, module_name))
        return result

    # Handle parameterized generics, e.g. Sequence[Decision]
    if origin is not None:
        result = _annotation_to_nodes(origin, env, module_name)
        if args:
            result.append(addnodes.desc_sig_punctuation("", "["))
            for i, arg in enumerate(args):
                if i > 0:
                    result.append(addnodes.desc_sig_punctuation("", ","))
                    result.append(addnodes.desc_sig_space())
                result.extend(_annotation_to_nodes(arg, env, module_name))
            result.append(addnodes.desc_sig_punctuation("", "]"))
        return result

    # Concrete class or Protocol (e.g. EnvelopeProtocol)
    if isinstance(tp_expr, type):
        if tp_expr.__module__ == "builtins":
            target = tp_expr.__qualname__
        else:
            target = f"{tp_expr.__module__}.{tp_expr.__qualname__}"
        return [type_to_xref(target, env, suppress_prefix=True)]

    # TypeAliasType (PEP 695 `type Foo = ...`) or fallback
    name = getattr(tp_expr, "__name__", None)
    mod = getattr(tp_expr, "__module__", None)
    if name:
        target = f"{mod}.{name}" if mod and mod != "builtins" else name
        xref = type_to_xref(target, env, suppress_prefix=True)
        if isinstance(tp_expr, typing.TypeAliasType):
            xref["reftype"] = "type"
        return [xref]

    raw = re.sub(r"\b(?:[a-zA-Z_]\w*\.)+([a-zA-Z_]\w*)", r"\1", str(tp_expr))
    return [nodes.Text(raw)]



def _get_type_checking_namespace(module_name: str) -> dict[str, Any]:
    """Load symbols imported under `if TYPE_CHECKING:` in `module_name`."""
    if module_name in _TYPE_CHECKING_NS_CACHE:
        return _TYPE_CHECKING_NS_CACHE[module_name]

    ns: dict[str, Any] = {}
    _TYPE_CHECKING_NS_CACHE[module_name] = ns
    if not module_name:
        return ns

    try:
        mod = importlib.import_module(module_name)
        ns.update(vars(mod))
        source = inspect.getsource(mod)
        tree = ast.parse(source)
    except Exception:
        return ns

    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        # Match `if TYPE_CHECKING:` or `if typing.TYPE_CHECKING:`
        test = node.test
        is_tc = (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
            isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
        )
        if not is_tc:
            continue

        for stmt in node.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module:
                # Resolve relative imports if any
                target_mod_name = importlib.util.resolve_name(
                    "." * stmt.level + (stmt.module or ""),
                    mod.__package__ or module_name,
                ) if stmt.level else stmt.module
                try:
                    target_mod = importlib.import_module(target_mod_name)
                except Exception:
                    continue
                for alias in stmt.names:
                    asname = alias.asname or alias.name
                    if hasattr(target_mod, alias.name):
                        ns[asname] = getattr(target_mod, alias.name)
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    try:
                        imported = importlib.import_module(alias.name)
                    except Exception:
                        continue
                    if alias.asname:
                        ns[alias.asname] = imported
                    else:
                        top = alias.name.split(".")[0]
                        ns[top] = importlib.import_module(top)

    return ns


def _get_typevar_bound(tp: TypeVar, module_name: str) -> Any:
    try:
        return tp.__bound__
    except NameError as exc:
        tc_ns = _get_type_checking_namespace(module_name)
        # 1. Python 3.14+: evaluate_bound(FORWARDREF), then resolve ForwardRefs via tc_ns
        evaluate_bound = getattr(tp, "evaluate_bound", None)
        if annotationlib is not None and evaluate_bound is not None:
            fwd = evaluate_bound(annotationlib.Format.FORWARDREF)
            if isinstance(fwd, typing.ForwardRef) and fwd.__forward_arg__ in tc_ns:
                return tc_ns[fwd.__forward_arg__]
            return fwd
        # 2. Python 3.12 / 3.13: check if the missing name itself is in tc_ns,
        # or temporarily inject tc_ns into the module to evaluate tp.__bound__ cleanly
        mod = sys.modules.get(module_name)
        if mod is not None and tc_ns:
            added: list[str] = []
            try:
                for k, v in tc_ns.items():
                    if not hasattr(mod, k):
                        setattr(mod, k, v)
                        added.append(k)
                return tp.__bound__
            except Exception:
                return typing.ForwardRef(exc.name) if getattr(exc, "name", None) else None
            finally:
                for k in added:
                    delattr(mod, k)
        if getattr(exc, "name", None):
            return typing.ForwardRef(exc.name)
        return None


def _get_typevar_constraints(tp: TypeVar, module_name: str) -> tuple[Any, ...]:
    try:
        return tp.__constraints__
    except NameError:
        tc_ns = _get_type_checking_namespace(module_name)
        mod = sys.modules.get(module_name)
        if mod is not None and tc_ns:
            added: list[str] = []
            try:
                for k, v in tc_ns.items():
                    if not hasattr(mod, k):
                        setattr(mod, k, v)
                        added.append(k)
                return tp.__constraints__
            except Exception:
                return ()
            finally:
                for k in added:
                    delattr(mod, k)
        return ()

def _build_type_param_node(tp, env, module_name: str) -> addnodes.desc_type_parameter:
    tp_node = addnodes.desc_type_parameter()

    if isinstance(tp, ParamSpec):
        tp_node += addnodes.desc_sig_operator("", "**")
        tp_node += addnodes.desc_sig_name("", tp.__name__)
        return tp_node

    if isinstance(tp, TypeVarTuple):
        tp_node += addnodes.desc_sig_operator("", "*")
        tp_node += addnodes.desc_sig_name("", tp.__name__)
        return tp_node

    if isinstance(tp, TypeVar):
        tp_node += addnodes.desc_sig_name("", tp.__name__)

        bound_obj = _get_typevar_bound(tp, module_name)

        if bound_obj is not None:
            tp_node += addnodes.desc_sig_punctuation("", ":")
            tp_node += addnodes.desc_sig_space()
            for child in _annotation_to_nodes(bound_obj, env, module_name):
                tp_node += child
            return tp_node

        constraints = _get_typevar_constraints(tp, module_name)

        if constraints:
            tp_node += addnodes.desc_sig_punctuation("", ":")
            tp_node += addnodes.desc_sig_space()
            tp_node += addnodes.desc_sig_punctuation("", "(")
            for i, c in enumerate(constraints):
                if i > 0:
                    tp_node += addnodes.desc_sig_punctuation("", ",")
                    tp_node += addnodes.desc_sig_space()
                for child in _annotation_to_nodes(c, env, module_name):
                    tp_node += child
            tp_node += addnodes.desc_sig_punctuation("", ")")
        return tp_node

    tp_node += nodes.Text(str(tp))
    return tp_node


def _add_type_params(app, doctree) -> None:
    env = app.env
    for desc in doctree.findall(addnodes.desc):
        if desc.get("domain") != "py":
            continue
        if desc.get("objtype") not in {
            "class",
            "function",
            "method",
            "classmethod",
            "staticmethod",
        }:
            continue

        sigs = [n for n in desc.children if isinstance(n, addnodes.desc_signature)]
        if not sigs:
            continue

        module_name = sigs[0].get("module", "")
        obj = _resolve_py_obj(module_name, sigs[0].get("fullname", ""))
        if obj is None:
            continue

        overloads = typing.get_overloads(obj) if len(sigs) > 1 else []
        targets = overloads if len(overloads) == len(sigs) else [obj]

        for sig, target in zip(sigs, targets):
            if any(isinstance(c, addnodes.desc_type_parameter_list) for c in sig.children):
                continue
            type_params = getattr(target, "__type_params__", ())
            if not type_params:
                continue

            tp_list = addnodes.desc_type_parameter_list()
            for tp in type_params:
                tp_list += _build_type_param_node(tp, env, module_name)

            for idx, child in enumerate(sig.children):
                if isinstance(child, addnodes.desc_name):
                    sig.insert(idx + 1, tp_list)
                    break

def _format_type_arg(arg) -> str:
    if isinstance(arg, TypeVar):
        return arg.__name__
    if isinstance(arg, ParamSpec):
        return f"**{arg.__name__}"
    if isinstance(arg, TypeVarTuple):
        return f"*{arg.__name__}"
    origin = typing.get_origin(arg)
    if origin is not None:
        origin_name = getattr(origin, "__name__", None) or str(origin)
        origin_name = re.sub(r"\b(?:[a-zA-Z_]\w*\.)+([a-zA-Z_]\w*)", r"\1", origin_name)
        args = typing.get_args(arg)
        if args:
            return f"{origin_name}[{', '.join(_format_type_arg(a) for a in args)}]"
        return origin_name
    if isinstance(arg, type):
        return arg.__name__
    return re.sub(r"\b(?:[a-zA-Z_]\w*\.)+([a-zA-Z_]\w*)", r"\1", str(arg))


def _add_base_type_args(doctree) -> None:
    for desc in doctree.findall(addnodes.desc):
        if desc.get("domain") != "py" or desc.get("objtype") != "class":
            continue

        sigs = [n for n in desc.children if isinstance(n, addnodes.desc_signature)]
        if not sigs:
            continue

        obj = _resolve_py_obj(sigs[0].get("module", ""), sigs[0].get("fullname", ""))
        if not isinstance(obj, type):
            continue

        # Map each parameterized base class to its formatted type arguments
        base_args: dict[str, str] = {}
        for orig_base in types.get_original_bases(obj):
            origin = typing.get_origin(orig_base)
            args = typing.get_args(orig_base)
            if origin is None or not args or origin in (typing.Generic, typing.Protocol):
                continue
            formatted = f"[{', '.join(_format_type_arg(a) for a in args)}]"
            qual = f"{origin.__module__}.{origin.__qualname__}"
            base_args[qual] = formatted
            base_args[origin.__name__] = formatted

        if not base_args:
            continue

        content = next(
            (c for c in desc.children if isinstance(c, addnodes.desc_content)), None
        )
        if content is None:
            continue

        # Locate the "Bases: ..." paragraph
        bases_para = None
        for child in content.children:
            if isinstance(child, nodes.paragraph) and child.astext().startswith("Bases: "):
                bases_para = child
                break
        if bases_para is None:
            continue

        # Walk backwards so insertions don't shift indices
        for idx in range(len(bases_para.children) - 1, -1, -1):
            node = bases_para.children[idx]
            if not isinstance(node, addnodes.pending_xref):
                continue
            target = node.get("reftarget", "")
            args_str = base_args.get(target) or base_args.get(target.split(".")[-1])
            if not args_str:
                continue
            # Don't duplicate if Sphinx already rendered [...] for this base
            next_node = (
                bases_para.children[idx + 1]
                if idx + 1 < len(bases_para.children)
                else None
            )
            if next_node is not None and next_node.astext().lstrip().startswith("["):
                continue
            bases_para.insert(idx + 1, nodes.Text(args_str))

def _clean_doctree(app, doctree, fromdocname=None):
    _add_type_params(app, doctree)
    _add_base_type_args(doctree)

    for node in doctree.findall(addnodes.pending_xref):
        if node.get("refdomain") != "py":
            continue
        target = node.get("reftarget", "")
        if target == "type":
            node["reftarget"] = "builtins.type"
        elif target == "None":
            node["reftarget"] = "None"
            node["reftype"] = "data"
        # elif target.startswith(("typing.", "collections.abc.")):
        #     node["reftype"] = "obj"
        elif target in {
            "InitialStateFunc",
            "DeciderFunc",
            "EvolverFunc",
            "ProjectorFunc",
            "eventsourcing.types.InitialStateFunc",
            "eventsourcing.types.DeciderFunc",
            "eventsourcing.types.EvolverFunc",
            "eventsourcing.types.ProjectorFunc",
        }:
            node["reftype"] = "type"
    _add_base_type_args(doctree)

def setup(app):
    app.connect("missing-reference", _resolve_external_refs)
    app.connect("doctree-read", _clean_doctree)


# -- Project information -----------------------------------------------------

project = "eventsourcing"
author = "John Bywater"
copyright = "2026, John Bywater"
version = release = get_version(project)

# -- General configuration ---------------------------------------------------

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.napoleon",
    "sphinx.ext.intersphinx",
    "sphinx_copybutton",
]

default_role = "py:obj"

myst_enable_extensions = [
    "colon_fence",
    "deflist",
]

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "psycopg": ("https://www.psycopg.org/psycopg3/docs", None),
    "pydantic": ("https://pydantic.dev/docs/validation/latest", None),
    "msgspec": ("https://msgspec.dev", None),
}

# -- Autodoc & type hints ----------------------------------------------------

autodoc_typehints = "description"
autodoc_typehints_description_target = "all"
autodoc_typehints_format = "short"
python_use_unqualified_type_names = True

autodoc_default_options = {
    "members": True,
    "member-order": "bysource",
    "show-inheritance": True,
    "undoc-members": True,
    "exclude-members": "model_config",
}

autodoc_member_order = "bysource"

autodoc_type_aliases = {
    "ProjectorFunc": "eventsourcing.types.ProjectorFunc",
    "EvolverFunc": "eventsourcing.types.EvolverFunc",
    "DeciderFunc": "eventsourcing.types.DeciderFunc",
    "InitialStateFunc": "eventsourcing.types.InitialStateFunc",
}

toc_object_entries = True
toc_object_entries_show_parents = "hide"

# -- HTML output -------------------------------------------------------------

html_theme = "furo"
html_title = "eventsourcing v10"

html_static_path = ["_static"]
html_css_files = ["custom.css"]
