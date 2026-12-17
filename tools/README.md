# Export a guided notebook

`export_html.py` is the shared HTML exporter for every exercise. It writes one light or dark page and adds the Hub reading-width style, a column of 780 px. The style is applied when the page is exported. Notebooks, text cells and helpers do not carry it.

From the repository root, with `nbformat` and `nbconvert` installed:

Windows (PowerShell):

```
python -c "import sys; sys.path.insert(0, 'tools'); from export_html import export_html; export_html(r'rag\part2\part2_guided.ipynb', 'part2-light.html', 'light')"
python -c "import sys; sys.path.insert(0, 'tools'); from export_html import export_html; export_html(r'rag\part2\part2_guided.ipynb', 'part2-dark.html', 'dark')"
```

macOS and Linux:

```
python3 -c "import sys; sys.path.insert(0, 'tools'); from export_html import export_html; export_html('rag/part2/part2_guided.ipynb', 'part2-light.html', 'light')"
python3 -c "import sys; sys.path.insert(0, 'tools'); from export_html import export_html; export_html('rag/part2/part2_guided.ipynb', 'part2-dark.html', 'dark')"
```

`theme` is `light` or `dark`.
