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

def setup(app):
    app.connect("missing-reference", _resolve_external_refs)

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

autodoc_member_order = "bysource"
# autodoc_typehints = "description"
# python_use_unqualified_type_names = True
autodoc_default_options = {
    "members": True,
    "show-inheritance": True,
    "undoc-members": False,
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
