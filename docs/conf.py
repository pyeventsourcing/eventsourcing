import importlib
import os
import re
import sys
import types
import typing
from importlib.metadata import version as get_version
from pathlib import Path
from typing import ParamSpec, TypeVar, TypeVarTuple

from docutils import nodes
from sphinx import addnodes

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


def _format_type_param(tp) -> str:
    if isinstance(tp, ParamSpec):
        return f"**{tp.__name__}"
    if isinstance(tp, TypeVarTuple):
        return f"*{tp.__name__}"
    if isinstance(tp, TypeVar):
        try:
            bound_obj = tp.__bound__
        except NameError:
            bound_obj = None
        if bound_obj is not None:
            bound = getattr(bound_obj, "__name__", None) or str(bound_obj)
            # Strip module prefixes to match python_use_unqualified_type_names = True
            bound = re.sub(r"\b(?:[a-zA-Z_]\w*\.)+([a-zA-Z_]\w*)", r"\1", bound)
            return f"{tp.__name__}: {bound}"
        try:
            constraints = tp.__constraints__
        except NameError:
            constraints = ()
        if constraints:
            parts = [
                getattr(c, "__name__", None) or str(c) for c in constraints
            ]
            return f"{tp.__name__}: ({', '.join(parts)})"
        return tp.__name__
    return str(tp)

def _add_type_params(doctree) -> None:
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

        obj = _resolve_py_obj(sigs[0].get("module", ""), sigs[0].get("fullname", ""))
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
                tp_node = addnodes.desc_type_parameter("", _format_type_param(tp))
                tp_list += tp_node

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
            "Projector",
            "Evolver",
            "eventsourcing.types.Projector",
            "eventsourcing.types.Evolver",
        }:
            node["reftype"] = "type"
    _add_type_params(doctree)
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
    "Projector": "eventsourcing.types.Projector",
    "Evolver": "eventsourcing.types.Evolver",
}

toc_object_entries = True
toc_object_entries_show_parents = "hide"

# -- HTML output -------------------------------------------------------------

html_theme = "furo"
html_title = "eventsourcing v10"

html_static_path = ["_static"]
html_css_files = ["custom.css"]
