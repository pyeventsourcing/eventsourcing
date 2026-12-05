import re
from typing import get_origin, TypeAliasType, get_args
from sphinx import addnodes
import os
import sys
from importlib.metadata import version as get_version
from pathlib import Path

os.environ["SPHINX_BUILD"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from docutils import nodes

UMADB_LINKS = {
    "umadb.Client": "https://umadb.io/clients/python.html",
}


def _resolve_external_refs(app, env, node, contnode):
    target = node.get("reftarget", "")
    if target in UMADB_LINKS:
        refnode = nodes.reference("", "", internal=False, refuri=UMADB_LINKS[target])
        refnode += contnode
        return refnode
    return None


def _clean_doctree(app, doctree, fromdocname=None):
    # 1. Resolve unqualified `type` references to `builtins.type`
    for node in doctree.findall(addnodes.pending_xref):
        if node.get("refdomain") == "py" and node.get("reftarget") == "type":
            node["reftarget"] = "builtins.type"
        elif node.get("refdomain") == "py" and node.get("reftarget") in {
            "Projector",
            "Evolver",
            "eventsourcing.types.Projector",
            "eventsourcing.types.Evolver",
        }:
            node["reftype"] = "type"

    # 2. Repair split `projector: Projector[Any, Any] = evolve_aggregate` parameter nodes
    for param_list in doctree.findall(addnodes.desc_parameterlist):
        params = list(param_list.children)
        for i, param in enumerate(params[:-1]):
            if param.astext().startswith("projector:") and "~typing.Any]" in params[i + 1].astext():
                new_param = addnodes.desc_parameter()
                new_param += addnodes.desc_sig_name("", "projector")
                new_param += addnodes.desc_sig_punctuation("", ":")
                new_param += addnodes.desc_sig_space()

                proj_xref = addnodes.pending_xref(
                    "",
                    nodes.Text("Projector"),
                    refdomain="py",
                    reftype="type",
                    reftarget="eventsourcing.types.Projector",
                )
                any_xref_1 = addnodes.pending_xref(
                    "",
                    nodes.Text("Any"),
                    refdomain="py",
                    reftype="data",
                    reftarget="typing.Any",
                )
                any_xref_2 = addnodes.pending_xref(
                    "",
                    nodes.Text("Any"),
                    refdomain="py",
                    reftype="data",
                    reftarget="typing.Any",
                )
                new_param += proj_xref
                new_param += addnodes.desc_sig_punctuation("", "[")
                new_param += any_xref_1
                new_param += addnodes.desc_sig_punctuation("", ",")
                new_param += addnodes.desc_sig_space()
                new_param += any_xref_2
                new_param += addnodes.desc_sig_punctuation("", "]")
                new_param += addnodes.desc_sig_space()
                new_param += addnodes.desc_sig_operator("", "=")
                new_param += addnodes.desc_sig_space()

                default_xref = addnodes.pending_xref(
                    "",
                    nodes.Text("evolve_aggregate"),
                    refdomain="py",
                    reftype="func",
                    reftarget="eventsourcing.domain.evolve_aggregate",
                )
                new_param += nodes.inline("", "", default_xref, classes=["default_value"])

                param_list.replace(param, new_param)
                param_list.remove(params[i + 1])
                break

def setup(app):
    app.connect("missing-reference", _resolve_external_refs)
    app.connect("doctree-read", _clean_doctree)

def typehints_formatter(annotation, config):
    if annotation is type:
        return ":py:class:`builtins.type`"
    return None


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
    "sphinx_autodoc_typehints",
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
}

# -- Autodoc & type hints ----------------------------------------------------

# autodoc_typehints = "description"
# python_use_unqualified_type_names = True
autodoc_default_options = {
    "members": True,
    "member-order": "bysource",
    "show-inheritance": True,
    "undoc-members": False,
}

autodoc_member_order = "bysource"

autodoc_type_aliases = {
    "Projector": "eventsourcing.types.Projector",
    "Evolver": "eventsourcing.types.Evolver",
}

typehints_use_signature = True
typehints_use_signature_return = True
typehints_document_rtype = False
# typehints_fully_qualified = False
always_use_bars_union = True

toc_object_entries = True
toc_object_entries_show_parents = "hide"

# -- HTML output -------------------------------------------------------------

html_theme = "furo"
html_title = "eventsourcing v10"

html_static_path = ["_static"]
html_css_files = ["custom.css"]
