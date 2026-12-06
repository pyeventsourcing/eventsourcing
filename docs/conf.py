import os
import sys
from importlib.metadata import version as get_version
from pathlib import Path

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
