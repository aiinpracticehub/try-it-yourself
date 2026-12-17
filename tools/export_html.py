# AI in Practice Hub | https://aiinpracticehub.com
"""Export a notebook to HTML with the reading-width style.

Hub Guided Notebook Standard v1.4, section 7. The style block is added
here, when the page is exported. It is not written into a notebook, a
text cell, or a helper. Exercises share this one file.
"""

import nbformat
from nbconvert import HTMLExporter
from pathlib import Path

STANDARD = "Hub Guided Notebook Standard v1.4"
STANDARD_SHA256 = "21345337cc9e3ce34ecaad6168373ebbba61213e20e26a5b79e3303dcb656326"

# Section 7, placed unchanged.
READING_WIDTH = """<style id="hub-reading-width">
body.jp-Notebook { margin: 0; }
body.jp-Notebook > main { box-sizing: border-box; width: 100%; max-width: 780px; min-width: 0; margin: 0 auto; }
body.jp-Notebook > main .jp-RenderedHTMLCommon { min-width: 0; overflow-x: auto; overflow-wrap: anywhere; }
body.jp-Notebook > main .jp-RenderedHTMLCommon table { margin-left: 0; margin-right: auto; max-width: 100%; }
body.jp-Notebook > main .jp-InputArea-editor,
body.jp-Notebook > main .jp-OutputArea-output { min-width: 0; overflow-x: auto; }
@media (max-width: 480px) {
  body.jp-Notebook { padding: 8px; }
  body.jp-Notebook > main { --jp-cell-prompt-width: 38px; }
}
</style>
"""


def export_html(notebook_path, html_path, theme):
    """Write one themed HTML page. theme is 'light' or 'dark'."""
    notebook = nbformat.read(str(notebook_path), as_version=4)
    exporter = HTMLExporter()
    exporter.theme = theme
    body, _resources = exporter.from_notebook_node(notebook)
    if "hub-reading-width" in body:
        raise RuntimeError("the notebook export already contains the reading-width style")
    if "</head>" not in body:
        raise RuntimeError("the exported page has no head element")
    body = body.replace("</head>", READING_WIDTH + "</head>", 1)
    path = Path(html_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path
