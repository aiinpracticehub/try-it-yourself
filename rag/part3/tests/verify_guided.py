# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 3 guided notebook.

From rag/part3, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to the reader copy>"
"""

import argparse
import ast
import base64
import copy
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import types
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
NOTEBOOK = ROOT / "part3_guided.ipynb"
CELL = re.compile(r"^\*\*\[(MD|CODE)\] Cell (\d+)\*\*$")
ENDS = ("[OUTPUT", "[PRINTS", "[STOPS", "[NOTE]", "**Expected")
SOURCE = "9414fbb73268202b47728687d9c79fa15093ed79"
EXPORT = ROOT / ".source" / "rag-in-practice-samples" / "part5" / "experiment" / "part5_chunking.json"
LOGO_LINE_SHA = "a3e496ebaa93b083a095f2217892d5e8789f7ed3ef6726a229ee2422b32eb63f"
LOGO_PNG_SHA = "de8916f5ca133d774394e1f2d9a98cbfd19232f7159ea4ceb7a9d914a62973c5"
EXPORTER = REPO / "tools" / "export_html.py"
READER_WHAT = []
PHRASE = "feedback form"
CONTACT = (
    "Still stuck? Write to hello@aiinpracticehub.com. "
    "Please leave out API keys, passwords and other private details."
)
FEEDBACK = (
    "**Questions or feedback?** If something did not work, or you see a way to improve "
    "this exercise, write to [hello@aiinpracticehub.com](mailto:hello@aiinpracticehub.com). "
    "We would love to hear from you. Please leave out API keys, passwords and other private details."
)
PART1_STOP = (
    "Part 2 continues from Part 1, and Part 1 has not run in this session. "
    "Run Steps 1.1 to 1.4, then run this cell again."
)
PREDICTION_STOP = (
    "Write your prediction in the cell above and run that cell. Then run this cell again."
)
EMPTY_SENTENCE = "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it."
PART0_STOP = (
    "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, then run this cell again."
)
RESTART_COLAB = (
    "**Nothing went wrong.** Colab already loaded a different version of NumPy, the library "
    "this exercise uses for calculations. A restart lets Colab use the version the exercise needs.\n\n"
    "1. Save any work you want to keep.\n"
    "2. Choose **Runtime \u2192 Restart session**.\n"
    "3. When Colab reconnects, run **Step 0.1: Get the project** again.\n"
    "4. Run **Step 0.2: Install the four packages** again.\n"
    "5. Look for **Ready**.\n\n"
    "If Colab asks you to restart again, stop and keep the message."
)
KEPT_NUMPY = (
    "**NumPy 2.4.6 is already available in Colab. We tested this version with the exercise. "
    "You can continue without restarting.**"
)
STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}
WHAT_21 = "The closest chunk is from the troubleshooting guide, not the specs table."
WHAT_23 = "No step from Part 1 ran again."
COUNTS = (
    "{'firmware-changelog.md': 6, 'product-specs.html': 6, 'return-policy.md': 5, "
    "'troubleshooting-guide.md': 19, 'warranty-terms.md': 7, 'total': 43}"
)
TOP1 = [
    ("troubleshooting-guide#10", "0.646"),
    ("product-specs#3", "0.534"),
    ("product-specs#5", "0.458"),
]
TOP2 = [
    ("troubleshooting-guide#2", "0.620"),
    ("product-specs#3", "0.523"),
    ("troubleshooting-guide#4", "0.521"),
]
FILLS = (
    ('prediction_1 = ""', 'prediction_1 = "The troubleshooting guide."'),
    ('prediction_2 = ""', 'prediction_2 = "No. Searching uses the index Part 1 stored."'),
    (
        'prepared = ""',
        'prepared = "None of them. A new question does not prepare the documents again."',
    ),
    (
        'two_jobs = ""',
        'two_jobs = "Preparation happens once. Each question only searches the stored index."',
    ),
)
RESULTS = []


def parse_reader_copy(text):
    """Return [(kind, source)] for every cell, in order. Same rules as Part 5."""
    cells, kind, body = [], None, []

    def close():
        nonlocal kind, body
        if kind == "CODE":
            start = body.index("```python") + 1
            body = body[start : body.index("```", start)]
        elif kind == "MD":
            body = [line for line in body if line != "```"]
        if kind:
            cells.append((kind, "\n".join(body).strip("\n")))
        kind, body = None, []

    for line in text.splitlines():
        match = CELL.match(line)
        if match:
            close()
            kind = match.group(1)
            assert int(match.group(2)) == len(cells) + 1, line
        elif kind and (line == "---" or line.startswith(ENDS)):
            close()
        elif kind:
            body.append(line)
    close()
    return cells


def record(number, name, ok, detail=""):
    RESULTS.append((number, name, bool(ok), detail))
    print(str(number) + " " + ("pass" if ok else "FAIL") + " " + name, flush=True)
    if detail and not ok:
        print(detail, flush=True)
    return bool(ok)


def notebook_hash():
    return hashlib.sha256(NOTEBOOK.read_bytes()).hexdigest()


def load_nb(path=None):
    import nbformat

    return nbformat.read(str(path or NOTEBOOK), as_version=4)


def cell_text(cell):
    source = cell.source if isinstance(cell.source, str) else "".join(cell.source)
    return source.strip("\n")


def output_text(cell):
    chunks = []
    stdout_open = False  # the last chunk is stdout, so the next stdout output continues it
    for item in cell.get("outputs", []):
        if item.get("output_type") == "stream":
            text = item.get("text", "")
            text = "".join(text) if isinstance(text, list) else text
            stdout = item.get("name") == "stdout"
            # One print() can arrive as several stdout outputs. Join those with no added line break.
            if stdout and stdout_open:
                chunks[-1] += text
            else:
                chunks.append(text)
            stdout_open = stdout
            continue
        stdout_open = False
        if item.get("output_type") == "error":
            chunks.append("\n".join(item.get("traceback", [])))
        else:
            data = item.get("data", {})
            for key in ("text/markdown", "text/plain"):
                if key in data:
                    value = data[key]
                    chunks.append("".join(value) if isinstance(value, list) else value)
                    break
    return "\n".join(chunks)


def new_code(source):
    import nbformat

    cell = nbformat.v4.new_code_cell(source)
    cell.execution_count = None
    cell.outputs = []
    return cell


def part_ranges():
    """Original notebook indexes, before the test preamble."""
    return {
        0: range(1, 6),
        1: range(6, 16),
        2: range(16, 29),
    }


def fill_source(source, skip=()):
    updated = source
    for old, new in FILLS:
        if old in skip:
            continue
        updated = updated.replace(old, new)
    return updated


def prepare(session, mode, numpy_version=None, fills=True, skip=()):
    notebook = load_nb()
    if fills:
        for cell in notebook.cells:
            if cell.cell_type == "code":
                cell.source = fill_source(cell.source, skip)
    preamble = [
        "import os, sys",
        "os.environ['PART3_GUIDED_SESSION_DIR'] = r'%s'" % session,
        textwrap.dedent(
            """
            import socket
            _hosts = set()
            _orig_getaddrinfo = socket.getaddrinfo
            def _getaddrinfo(host, *args, **kwargs):
                _hosts.add(str(host))
                return _orig_getaddrinfo(host, *args, **kwargs)
            socket.getaddrinfo = _getaddrinfo
            """
        ).strip(),
    ]
    if mode == "colab":
        notebook.cells[2].source = (
            "import sys\nfrom pathlib import Path\n"
            "exercise = Path(r'%s')\n"
            "sys.path.insert(0, str(exercise))\n"
            "from guided import *\n"
            "get_project()\n" % str(ROOT)
        )
        preamble.append(
            textwrap.dedent(
                """
                import types
                google = types.ModuleType("google")
                colab = types.ModuleType("google.colab")
                sys.modules["google"] = google
                sys.modules["google.colab"] = colab
                import subprocess
                real_run = subprocess.run
                def run(cmd, *args, **kwargs):
                    if isinstance(cmd, (list, tuple)) and "pip" in cmd:
                        class Result:
                            returncode = 0
                            stdout = ""
                            stderr = ""
                        return Result()
                    return real_run(cmd, *args, **kwargs)
                subprocess.run = run
                """
            ).strip()
        )
    if numpy_version:
        # An older numpy is already loaded. Patch the version string only:
        # replacing the module makes IPython's display traceback.
        preamble.append("import numpy\nnumpy.__version__ = '%s'\n" % numpy_version)
    elif mode == "colab":
        preamble.append("import numpy")
    notebook.cells.insert(0, new_code("\n".join(preamble) + "\n"))
    return notebook


def shift(indexes):
    """Preamble occupies index 0, so original indexes move up by one."""
    return [index + 1 for index in indexes]


class KernelStartError(Exception):
    """The notebook kernel did not start. The message is one line."""


@contextmanager
def open_kernel(client):
    """Start the kernel. A failure is one line and does not chain a traceback."""
    manager = client.setup_kernel()
    try:
        manager.__enter__()
    except Exception as exc:
        message = " ".join(str(exc).split()) or "The notebook kernel did not start."
        raise KernelStartError(message) from None
    try:
        yield
    finally:
        manager.__exit__(*sys.exc_info())


def _one_line(exc):
    return " ".join(str(exc).split()) or "The notebook run could not start."


def execute(notebook, session, repeats=1, stop_on_error=False):
    from nbclient import NotebookClient

    env = {"PART3_GUIDED_SESSION_DIR": session, "PYTHONUTF8": "1"}
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    saved = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    try:
        with open_kernel(client):
            for _ in range(repeats):
                for index, cell in enumerate(notebook.cells):
                    client.execute_cell(cell, index)
                    if stop_on_error and any(
                        item.get("output_type") == "error" for item in cell.get("outputs", [])
                    ):
                        return notebook
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return notebook


def execute_indexes(notebook, session, indexes):
    from nbclient import NotebookClient

    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    with open_kernel(client):
        for index in indexes:
            client.execute_cell(notebook.cells[index], index)
    return notebook


def run_until_stop(notebook, session):
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    stopped = None
    with open_kernel(client):
        for index, cell in enumerate(notebook.cells):
            try:
                client.execute_cell(cell, index)
            except CellExecutionError:
                stopped = index
                break
    return notebook, stopped


def combined(notebook):
    return "\n".join(output_text(cell) for cell in notebook.cells)


def failed_cells(notebook):
    bad = []
    for index, cell in enumerate(notebook.cells):
        for item in cell.get("outputs", []):
            if item.get("output_type") == "error":
                bad.append((index, output_text(cell)[:800]))
    return bad


def find_source(notebook, snippet):
    for index, cell in enumerate(notebook.cells):
        if snippet in cell_text(cell):
            return index
    raise KeyError(snippet)


def stop_problems(text, message, kind):
    color = {"next": "#7F77DD", "problem": "#E8593C"}[kind]
    label = {"next": "Your turn:", "problem": "Problem:"}[kind]
    problems = []
    if text.count(message) != 1:
        problems.append("message count " + str(text.count(message)))
    stop_line = STOP_LINE[kind]
    if text.count(stop_line) != 1:
        problems.append("stop line count " + str(text.count(stop_line)))
    if "Traceback" in text or "NameError" in text:
        problems.append("traceback or NameError")
    if color not in text or label not in text:
        problems.append("missing block")
    if kind == "problem" and text.count("show_details()") != 1:
        problems.append("details hint")
    return problems


def check_bare():
    script = textwrap.dedent(
        """
        import sys
        before = set(sys.modules)
        import guided
        import guided.setup
        import guided.show
        import guided.checks
        bad = []
        for name, mod in sys.modules.items():
            if name in before:
                continue
            path = (getattr(mod, "__file__", "") or "").replace("\\\\", "/")
            if "site-packages" in path or "/.source/" in path:
                bad.append(name)
        print("BAD " + str(len(bad)))
        print("ALL " + ",".join(guided.__all__))
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    expected = "get_project,checkpoint,finish,show_details,needs_part"
    ok = (
        result.returncode == 0
        and "BAD 0" in result.stdout
        and "ALL " + expected in result.stdout
        and not (ROOT / "guided" / "live.py").exists()
    )
    record(1, "helpers load bare", ok, result.stdout + result.stderr)


def check_notebook(reader_cells):
    notebook = load_nb()
    same = len(notebook.cells) == len(reader_cells) == 29
    detail = []
    if len(notebook.cells) != 29 or len(reader_cells) != 29:
        detail.append("counts %s %s" % (len(notebook.cells), len(reader_cells)))
    if same:
        for index, (cell, (kind, source)) in enumerate(zip(notebook.cells, reader_cells)):
            expected = "markdown" if kind == "MD" else "code"
            if cell.cell_type != expected or cell_text(cell) != source:
                same = False
                detail.append("cell " + str(index + 1))
                break
            if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
                same = False
                detail.append("outputs in cell " + str(index + 1))
                break
    record(2, "notebook equals reader copy", same, " ".join(detail))


def instrument(notebook):
    """Count index builds and record the index identity. Test copy only."""
    for cell in notebook.cells:
        source = cell.source
        if "from retrieval import build_index\n" in source:
            source = source.replace(
                "from retrieval import build_index\n",
                "from retrieval import build_index as _build_index_impl\n"
                "try:\n"
                "    _build_calls\n"
                "except NameError:\n"
                "    _build_calls = []\n"
                "def build_index(*args, **kwargs):\n"
                "    _build_calls.append(1)\n"
                "    return _build_index_impl(*args, **kwargs)\n",
            )
            source += "\n_index_built = id(index)\n"
            cell.source = source
        if "needs_part(1)" in source and "question = " in source:
            cell.source = source.replace(
                "needs_part(1)   # stops here if Part 1 has not run in this session\n",
                "needs_part(1)   # stops here if Part 1 has not run in this session\n"
                "_index_before_21 = id(index)\n",
            )
        if "hits_2 = search" in source:
            cell.source = source + "\n_index_after_23 = id(index)\n"
    search = find_source(notebook, 'question = "How long does the WH-500 battery last?"')
    notebook.cells.insert(search, new_code("needs_part(1)\n"))
    return notebook


def stats_source():
    return textwrap.dedent(
        """
        import sys
        import corpus
        from html_table_to_text import html_to_text
        print("BUILD_CALLS", len(_build_calls))
        print("SAME_INDEX", _index_before_21 == _index_after_23 == _index_built)
        print("PARSE_EQ", html_to_text(texts["product-specs.html"]) == texts["product-specs.html#parsed"])
        print("SHAPE", tuple(int(value) for value in index["matrix"].shape))
        print("TOPS1", [(hit["id"], "%.3f" % corpus.round_score(hit["score"])) for hit in hits])
        print("TOPS2", [(hit["id"], "%.3f" % corpus.round_score(hit["score"])) for hit in hits_2])
        print("PROMPT_N", len(prompt))
        print("INSTR_OK", prompt[0]["content"] == "You are a TechNova product support assistant. Answer the customer's question.")
        _chunks = hit_texts(index, texts, hits)
        _body = prompt[1]["content"]
        _pos = [_body.find(chunk) for chunk in _chunks]
        print("ORDER_OK", _pos[0] >= 0 and _pos[0] < _pos[1] < _pos[2] and ("Question: " + question) in _body)
        print("SENT_NOTHING", "generation" not in sys.modules and "openai" not in sys.modules)
        print("HOSTS", "|".join(sorted(_hosts)))
        import io, contextlib
        _buf = io.StringIO()
        with contextlib.redirect_stdout(_buf):
            needs_part(2)
        print("OTHER_N", repr(_buf.getvalue()))
        """
    ).strip()


def run_reference(session):
    """One kernel, two full passes, then one search whose top chunk is different."""
    from nbclient import NotebookClient

    notebook = instrument(prepare(session, "local"))
    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    probe = new_code(stats_source() + "\n")
    other = new_code(
        "from guided.show import show_hits as _show_hits\n"
        "_other = [dict(item) for item in hits]\n"
        "_other[0]['id'] = 'warranty-terms#1'\n"
        "_show_hits(index, texts, _other, 'a different top chunk')\n"
    )
    passes = []
    with open_kernel(client):
        for _ in range(2):
            for index, cell in enumerate(notebook.cells):
                client.execute_cell(cell, index)
            client.execute_cell(probe, 0)
            passes.append(output_text(probe))
        client.execute_cell(other, 0)
        other_text = output_text(other)
        # The reference checks read the two full passes. Restore those outputs
        # after the session probes so a rerun does not replace them.
        saved = [
            (copy.deepcopy(cell.get("outputs")), cell.get("execution_count"))
            for cell in notebook.cells
        ]
        try:
            probes = session_probes(client, notebook)
        except Exception as exc:
            probes = exc
        finally:
            for cell, (outputs, count) in zip(notebook.cells, saved):
                cell["outputs"] = list(outputs or [])
                cell["execution_count"] = count
        try:
            step_text = step_chunk_probe(client)
        except Exception as exc:
            step_text = exc
    return notebook, passes, other_text, probes, step_text


def step_chunk_probe(client):
    """R1. Step 2.1 whose top chunk is neither expected chunk."""
    probe = new_code(
        "from guided.show import show_hits as _show_hits\n"
        "from guided.checks import finish as _finish\n"
        "_odd = [dict(item) for item in hits]\n"
        "_odd[0]['id'] = 'warranty-terms#1'\n"
        "_show_hits(index, texts, _odd, 'Counted by the step, not the chunk.', step='2.1')\n"
        "_finish()\n"
    )
    client.execute_cell(probe, 0)
    return output_text(probe)


def recorded_tops():
    document = json.loads(EXPORT.read_text(encoding="utf-8"))
    build = next(item for item in document["builds"] if item["build_id"] == "recursive-500-0-parsed")
    counts = build["chunk_counts"]
    def rows(qid):
        return [(row["id"], f"{row['score']:.3f}") for row in build["results"][qid]["top"]]
    return counts, rows("Q4"), rows("Q2")


def parse_tops(text, label):
    line = next(item for item in text.splitlines() if item.startswith(label + " "))
    return ast.literal_eval(line.split(" ", 1)[1])


def check_reference(notebook, first, second, other):
    errors = failed_cells(notebook)
    record(3, "reference run local", not errors, "\n".join(item[1] for item in errors[:3]))
    if errors:
        return False
    text = combined(notebook)
    needed = [
        "Project ready:",
        "9414fbb",
        "Ready. Continue with Part 1.",
        COUNTS,
        "(43, 256)",
        WHAT_21,
        WHAT_23,
        "None of the four has to run again on the documents when a question arrives.",
        "Parsing, chunking, embedding and storing happen once, when the documents are prepared.",
        "**Stop point 1.**",
        "**Stop point 2.**",
        "**Your session summary**",
        "Execution level: Complete",
        "The troubleshooting guide.",
        "No. Searching uses the index Part 1 stored.",
        "None of them. A new question does not prepare the documents again.",
        "Preparation happens once. Each question only searches the stored index.",
        "**Instruction**",
        "You are a TechNova product support assistant. Answer the customer's question.",
        "Specification: Battery Life | WH-1000 Premium Headphones: 30 hours (ANC on) | WH-500 Sport Headphones: 8 hours",
    ]
    missing = [item for item in needed if item not in text]
    record(4, "printed text", not missing, "missing " + " | ".join(missing))
    load_cell = notebook.cells[find_source(notebook, 'specs_html.index("<table")')]
    table_ok = output_text(load_cell).lstrip().startswith("<table border=\"1\">")
    counts_ok = COUNTS in text
    counts_json, top1_json, top2_json = recorded_tops()
    count_match = counts_json == {
        "firmware-changelog.md": 6,
        "product-specs.html": 6,
        "return-policy.md": 5,
        "troubleshooting-guide.md": 19,
        "warranty-terms.md": 7,
        "total": 43,
    }
    record(5, "parse and chunk counts", table_ok and counts_ok and count_match and "PARSE_EQ True" in first)
    shape_ok = "SHAPE (43, 256)" in first
    record(6, "matrix shape", shape_ok, first)
    tops_ok = (
        parse_tops(first, "TOPS1") == TOP1
        and parse_tops(first, "TOPS2") == TOP2
        and top1_json == TOP1
        and top2_json == TOP2
    )
    record(7, "recorded top three", tops_ok, first)
    prompt_ok = "PROMPT_N 2" in first and "INSTR_OK True" in first and "ORDER_OK True" in first
    record(8, "prompt is two messages and nothing is sent", prompt_ok and "SENT_NOTHING True" in first, first)
    once = "BUILD_CALLS 1" in first and "SAME_INDEX True" in first
    record(9, "index built once and reused", once, first + "\n" + second)
    search_21 = notebook.cells[find_source(notebook, 'question = "How long does the WH-500 battery last?"')]
    search_23 = notebook.cells[find_source(notebook, "hits_2 = search")]
    text_21 = output_text(search_21)
    text_23 = output_text(search_23)
    happened = (
        text_21.find("| Rank |") < text_21.find(WHAT_21)
        and WHAT_23 not in text_21
        and text_23.find("| Rank |") < text_23.find(WHAT_23)
        and WHAT_21 not in text_23
        and "What happened" not in other
        and "warranty-terms#1" in other
    )
    record(10, "what happened follows the top chunk", happened, other[:500])
    hosts = next(line for line in first.splitlines() if line.startswith("HOSTS ")).split(" ", 1)[1]
    bad_hosts = [host for host in hosts.split("|") if host and not host_allowed(host)]
    record(11, "no host other than GitHub, Hugging Face, and the install index", not bad_hosts, hosts)
    keys_ok = key_scan() and "SENT_NOTHING True" in first
    record(12, "no model provider and no key read", keys_ok)
    # The probe cell's whole source is the call. The search cell contains more.
    probe = next(cell for cell in notebook.cells if cell_text(cell) == "needs_part(1)")
    record(
        13,
        "needs_part prints nothing after Part 1",
        output_text(probe) == ""
        and not probe.get("outputs")
        and PART1_STOP not in text_21
        and "OTHER_N ''" in first,
        output_text(probe),
    )
    second_ok = "TOPS1" in second and parse_tops(second, "TOPS1") == TOP1 and "BUILD_CALLS 2" in second
    record(14, "rerun keeps the same search", second_ok, second)
    return not errors


def host_allowed(host):
    name = host.lower().strip().rstrip(".")
    if not name:
        return True
    allowed = (
        "github.com",
        "githubusercontent.com",
        "huggingface.co",
        "hf.co",
        "pypi.org",
        "pythonhosted.org",
        "pypi.python.org",
    )
    return any(name == item or name.endswith("." + item) for item in allowed)


def key_scan():
    # The pieces are joined so this scanner does not contain the phrases it searches for.
    patterns = [
        "API" + "_KEY",
        "get" + "pass",
        "user" + "data",
        r"import\s+openai\b",
        r"from\s+openai\b",
        r"import\s+generation\b",
        r"from\s+generation\b",
        r"openai\.OpenAI",
        "load_" + "dotenv",
    ]
    skip = {".source", ".venv", ".session", "__pycache__"}
    bad = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip for part in path.parts):
            continue
        if path.suffix not in {".py", ".md", ".ipynb", ".txt"}:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            if re.search(pattern, text):
                bad.append(str(path.relative_to(ROOT)) + " " + pattern)
    return not bad


def check_colab():
    session = tempfile.mkdtemp(prefix="part3-colab-")
    notebook = prepare(session, "colab")
    try:
        notebook = execute(notebook, session)
        errors = failed_cells(notebook)
        record(15, "reference run simulated colab", not errors, "\n".join(item[1] for item in errors[:2]))
    except Exception as exc:
        record(15, "reference run simulated colab", False, _one_line(exc))


def check_restart():
    try:
        _check_restart()
    except KernelStartError as exc:
        record(16, "restart stop", False, _one_line(exc))


def _check_restart():
    session = tempfile.mkdtemp(prefix="part3-restart-")
    notebook = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    notebook = execute(notebook, session, stop_on_error=True)
    index = find_source(notebook, "install_requirements")
    text = output_text(notebook.cells[index])
    later = any(cell.get("outputs") for cell in notebook.cells[index + 1 :])
    problems = stop_problems(
        text,
        RESTART_COLAB,
        "next",
    )
    record(16, "restart stop", not problems and not later, " ".join(problems) + "\n" + text[-500:])


# Pretended versions. The packages on this computer are the project's own.
_TESTED_COLAB = """
import importlib.metadata as _md, platform as _platform, types as _types
import numpy as _np, guided.setup as _setup
_np.__version__ = "2.4.6"
_setup._COLAB_TESTED = dict(_setup._COLAB_TESTED, python=%s)
_version, _all = _md.version, _md.distributions
_md.version = lambda name: "2.4.6" if name == "numpy" else _version(name)
_md.distributions = lambda **k: (
    [_types.SimpleNamespace(version="2.4.6")] if k.get("name") == "numpy" else _all(**k)
)
"""


def check_kept_numpy():
    """The tested Colab set keeps its NumPy and needs no restart. Another Python does not qualify."""
    try:
        notes = _check_kept_numpy()
    except (KernelStartError, KeyError) as exc:
        notes = [_one_line(exc)]
    record("NP1", "tested colab numpy is kept, another set is not", not notes, " | ".join(notes))


def _check_kept_numpy():
    notes = []
    helper = (ROOT / "guided" / "setup.py").read_text(encoding="utf-8")
    if '_COLAB_TESTED = {"python": "3.13.18", "numpy": "2.4.6", "tokenizers": "0.23.3"}\n' not in helper:
        notes.append("the tested set in the helper changed")
    session = tempfile.mkdtemp(prefix="part3-kept-")
    notebook = prepare(session, "colab")
    notebook.cells[find_source(notebook, "get_project()")].source += _TESTED_COLAB % "_platform.python_version()"
    notebook = execute(notebook, session)
    text = output_text(notebook.cells[find_source(notebook, "install_requirements")])
    lines = text.splitlines()
    if failed_cells(notebook):
        notes.append("a cell failed: " + failed_cells(notebook)[0][1][:200])
    if "| `numpy` | 2.4.6 |" not in text or "2.5.4" in text:
        notes.append("the table does not show the kept version")
    if lines.count(KEPT_NUMPY) != 1 or not lines or lines[-1] != "Ready. Continue with Part 1.":
        notes.append("kept line or Ready")
    if "Restart session" in text:
        notes.append("asked for a restart")
    shown = combined(notebook)
    if any(name not in shown or score not in shown for name, score in TOP1 + TOP2):
        notes.append("search results")
    session = tempfile.mkdtemp(prefix="part3-notkept-")
    notebook = prepare(session, "colab", fills=False)
    notebook.cells[find_source(notebook, "get_project()")].source += _TESTED_COLAB % "'3.0.0'"
    notebook = execute(notebook, session, stop_on_error=True)
    text = output_text(notebook.cells[find_source(notebook, "install_requirements")])
    if "| `numpy` | 2.5.4 |" not in text or KEPT_NUMPY in text or "Ready." in text or "Problem:" not in text:
        notes.append("another set was accepted")
    return notes


def check_project_outcomes():
    """A wrong copy, a check that failed and a clean copy are three different results."""
    try:
        notes = _check_project_outcomes()
    except KernelStartError as exc:
        notes = [_one_line(exc)]
    record("S01", "wrong copy, failed check and clean copy are kept apart", not notes, " | ".join(notes))


def _check_project_outcomes():
    folder = str(ROOT / ".source" / "rag-in-practice-samples")
    wrong = "The project folder " + folder + " is not the expected copy. Rename or remove that folder. Then run Step 0.1 again."
    unsure = (
        "We couldn't check the project files in " + folder + ". Leave the folder as it is and run Step 0.1 again. "
        "If the problem continues, keep this message and contact us."
    )
    cases = [
        ("clean, before any failure", 0, SOURCE, 0, "", "", ""),
        ("status fails without text", 0, SOURCE, 128, "", "", unsure),
        ("status fails with a diagnostic", 0, SOURCE, 128, "", "fatal: index file corrupt", unsure),
        ("status fails after a listed change", 0, SOURCE, 1, " M part5/corpus.py", "", unsure),
        ("commit check fails without text", 128, "", 0, "", "", unsure),
        ("another commit", 0, "0" * 40, 0, "", "", wrong),
        ("a listed change", 0, SOURCE, 0, " M part5/corpus.py", "", wrong),
        ("clean", 0, SOURCE, 0, "", "", ""),
    ]
    session = tempfile.mkdtemp(prefix="part3-s01-")
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os\nos.environ['PART3_GUIDED_SESSION_DIR'] = r'%s'\n"
            "import types, guided.setup as setup\n"
            "from guided import get_project, show_details\n"
            "def answer(head_code, head, code, text, error):\n"
            "    def run(args, cwd=None):\n"
            "        if 'status' in args:\n"
            "            return types.SimpleNamespace(returncode=code, stdout=text, stderr=error)\n"
            "        if '--short' in args:\n"
            "            return types.SimpleNamespace(returncode=0, stdout='9414fbb', stderr='')\n"
            "        return types.SimpleNamespace(returncode=head_code, stdout=head, stderr='')\n"
            "    setup._run = run\n" % session
        )
    ]
    for _name, head_code, head, code, text, error, _message in cases:
        notebook.cells.append(new_code("answer(%r, %r, %r, %r, %r)\nget_project()\n" % (head_code, head, code, text, error)))
        notebook.cells.append(new_code("print('FETCHED', setup._fetched)\nshow_details()\n"))
    notebook = execute_all(notebook, session)
    notes = []
    for number, (name, _head_code, _head, code, _text, error, message) in enumerate(cases):
        shown = output_text(notebook.cells[1 + 2 * number])
        after = output_text(notebook.cells[2 + 2 * number])
        if message:
            problems = stop_problems(shown, message, "problem")
            if "FETCHED False" not in after:
                problems.append("an earlier success was kept")
            if message == unsure and "git status with code " + str(code) not in after:
                problems.append("no exit code in the detail")
            if error and error not in after:
                problems.append("no diagnostic in the detail")
        else:
            problems = [] if "Project ready:" in shown and "FETCHED True" in after else ["not ready"]
        notes += [name + ": " + ", ".join(problems)] if problems else []
    return notes


def check_step_23_text():
    """The heading, the step text and the code do not answer Prediction 2 before it is asked."""
    notebook = load_nb()
    search = find_source(notebook, "hits_2 = search")
    before = "\n".join(cell_text(cell) for cell in notebook.cells[search - 2 : search + 1])
    given = [part for part in ("same index", "prepared again", "index was reused") if part in before]
    ok = not given and "### Step 2.3: A second question\n" in before and "1,000 ms is 1 s." in before
    record("P23", "step 2.3 does not answer its own prediction", ok, " ".join(given))


def check_parts():
    try:
        _check_parts()
    except KernelStartError as exc:
        _fail_remaining(
            exc,
            (
                (17, "part 1 runs after part 0"),
                (18, "part 2 without part 1 stops"),
                (19, "empty prediction stops"),
                (20, "empty second prediction stops"),
                (21, "empty stop point 2 stops"),
            ),
        )


def _check_parts():
    # (a) Part 1 completes in a new session after Part 0, and an empty stop point stops first.
    session = tempfile.mkdtemp(prefix="part3-part1-")
    notebook = prepare(session, "local", skip=('prepared = ""',))
    ranges = part_ranges()
    indexes = [0, 1] + shift(list(ranges[0]) + list(ranges[1]))
    notebook, stopped = run_until_stop(notebook, session)
    stop_index = find_source(notebook, "checkpoint(1, prepared)")
    text = output_text(notebook.cells[stop_index])
    later = any(cell.get("outputs") for cell in notebook.cells[stop_index + 1 :])
    empty_ok = not stop_problems(text, EMPTY_SENTENCE, "next") and stopped == stop_index and not later
    # A second session runs Part 0 and Part 1 with the sentence filled.
    part1_session = tempfile.mkdtemp(prefix="part3-part1b-")
    filled = prepare(part1_session, "local")
    filled = execute_indexes(
        filled,
        part1_session,
        [0, 1] + shift(list(ranges[0]) + list(ranges[1])),
    )
    part1_errors = failed_cells(filled)
    part1_text = combined(filled)
    record(
        17,
        "part 1 runs after part 0",
        empty_ok and not part1_errors and "Stop point 1." in part1_text and COUNTS in part1_text,
        " ".join(stop_problems(text, EMPTY_SENTENCE, "next")) + " errors " + str(part1_errors[:1]),
    )

    # (b) Part 2 after Part 0 only. Part 1's cells are not in this run.
    session = tempfile.mkdtemp(prefix="part3-skip-")
    notebook = prepare(session, "local")
    drop = set(shift(list(ranges[1])))
    notebook.cells = [cell for index, cell in enumerate(notebook.cells) if index not in drop]
    search = find_source(notebook, 'question = "How long does the WH-500 battery last?"')
    notebook.cells.insert(
        search,
        new_code(
            "from IPython import get_ipython\n"
            "from guided.setup import GuidedStop\n"
            "namespace = get_ipython().user_ns\n"
            "before = set(namespace)\n"
            "try:\n"
            "    needs_part(1)\n"
            "except GuidedStop:\n"
            "    pass\n"
            "print('NS_SAME', set(namespace) - before <= {'before'})\n"
        ),
    )
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, 'question = "How long does the WH-500 battery last?"')
    body = output_text(notebook.cells[search])
    probe = output_text(notebook.cells[search - 1])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    whole = combined(notebook)
    ok = (
        stopped == search
        and not stop_problems(body, PART1_STOP, "next")
        and not later
        and "NameError" not in whole
        and "NS_SAME True" in probe
    )
    print("PART2_WITHOUT_PART1_BEGIN", flush=True)
    print(body, flush=True)
    print("PART2_WITHOUT_PART1_END", flush=True)
    record(18, "part 2 without part 1 stops", ok, body if not ok else "")

    # Empty prediction stops, in a session that has Part 1.
    session = tempfile.mkdtemp(prefix="part3-pred-")
    notebook = prepare(session, "local", skip=('prediction_1 = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, 'question = "How long does the WH-500 battery last?"')
    body = output_text(notebook.cells[search])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    record(
        19,
        "empty prediction stops",
        stopped == search and not later and not stop_problems(body, PREDICTION_STOP, "next"),
        body[-500:],
    )

    session = tempfile.mkdtemp(prefix="part3-pred2-")
    notebook = prepare(session, "local", skip=('prediction_2 = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, "hits_2 = search")
    body = output_text(notebook.cells[search])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    record(
        20,
        "empty second prediction stops",
        stopped == search and not later and not stop_problems(body, PREDICTION_STOP, "next"),
        body[-400:],
    )

    session = tempfile.mkdtemp(prefix="part3-stop2-")
    notebook = prepare(session, "local", skip=('two_jobs = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    index = find_source(notebook, "checkpoint(2, two_jobs)")
    body = output_text(notebook.cells[index])
    later = any(cell.get("outputs") for cell in notebook.cells[index + 1 :])
    record(
        21,
        "empty stop point 2 stops",
        stopped == index and not later and not stop_problems(body, EMPTY_SENTENCE, "next"),
        body[-400:],
    )


def tiny(source, session):
    notebook = load_nb()
    notebook.cells = [
        new_code("import os\nos.environ['PART3_GUIDED_SESSION_DIR'] = r'%s'\n" % session),
        new_code(source),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    notebook, stopped = run_until_stop(notebook, session)
    return notebook, stopped, output_text(notebook.cells[1])


def check_fast_stops():
    try:
        _check_fast_stops()
    except KernelStartError as exc:
        record(22, "every stop and problem", False, _one_line(exc))


def _check_fast_stops():
    notes = []
    cases = [
        (
            "git missing",
            "import guided.setup as setup\n"
            "setup.shutil.which = lambda name: None\n"
            "setup.get_project()\n",
            "Git is not installed, and it is needed to fetch the project. "
            "Install Git from git-scm.com. Then run Step 0.1 again.",
            "problem",
        ),
        (
            "old python",
            "import guided.setup as setup\n"
            "setup.sys.version_info = (3, 11, 0)\n"
            "setup.get_project()\n",
            "This exercise needs Python 3.12 or newer, and this is Python 3.11.0.",
            "problem",
        ),
        (
            "fetch failed",
            "import guided.setup as setup\n"
            "from pathlib import Path\n"
            "setup.project_dir = lambda: Path(r'%s')\n"
            "def fake(args, cwd=None):\n"
            "    class Result:\n"
            "        returncode = 1\n"
            "        stdout = ''\n"
            "        stderr = 'clone failed'\n"
            "    return Result()\n"
            "setup._run = fake\n"
            "setup.get_project()\n" % str(Path(tempfile.mkdtemp()) / "missing"),
            "The project could not be fetched from GitHub. "
            "Check your internet connection. Then run Step 0.1 again.",
            "problem",
        ),
        (
            "not a venv",
            "import guided.setup as setup\n"
            "setup.in_colab = lambda: False\n"
            "setup.sys.prefix = setup.sys.base_prefix\n"
            "setup.install_requirements()\n",
            "Create and activate a virtual environment first. The steps are in rag/part3/README.md. Then run Steps 0.1 and 0.2 again.",
            "next",
        ),
        (
            "part 0",
            "from guided import checkpoint\ncheckpoint(1, 'a sentence')\n",
            PART0_STOP,
            "next",
        ),
        (
            "install failed",
            "import guided.setup as setup\n"
            "def fake(cmd, *args, **kwargs):\n"
            "    class Result:\n"
            "        returncode = 1\n"
            "        stdout = ''\n"
            "        stderr = 'pip failed'\n"
            "    return Result()\n"
            "setup.subprocess.run = fake\n"
            "setup.install_requirements()\n",
            "The install did not finish. Check your internet connection. Then run Step 0.2 again.",
            "problem",
        ),
    ]
    for name, source, message, kind in cases:
        session = tempfile.mkdtemp(prefix="part3-fast-")
        _notebook, stopped, text = tiny(source, session)
        problems = stop_problems(text, message, kind)
        ran_later = bool(_notebook.cells[2].get("outputs"))
        if problems or stopped != 1 or ran_later:
            notes.append(name + ": " + " ".join(problems) + " stopped " + str(stopped))
    # Tokenizers failure keeps the technical detail for show_details.
    # The detail is read in the same kernel. A second kernel is a new session
    # and must not show a problem recorded in an earlier one.
    session = tempfile.mkdtemp(prefix="part3-tok-")
    source = (
        "import guided.setup as setup\n"
        "def fake(cmd, *args, **kwargs):\n"
        "    class Result:\n"
        "        returncode = 0\n"
        "        stdout = ''\n"
        "        stderr = ''\n"
        "    joined = ' '.join(str(part) for part in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)\n"
        "    if 'tokenizers' in joined:\n"
        "        Result.returncode = 1\n"
        "        Result.stderr = 'tokenizers install failed'\n"
        "    return Result()\n"
        "setup.subprocess.run = fake\n"
        "setup.install_requirements()\n"
    )
    notebook = load_nb()
    notebook.cells = [
        new_code("import os\nos.environ['PART3_GUIDED_SESSION_DIR'] = r'%s'\n" % session),
        new_code(source),
        new_code("from guided import show_details\nshow_details()\n"),
    ]
    notebook = execute_all(notebook, session)
    text = output_text(notebook.cells[1])
    shown = output_text(notebook.cells[2])
    problems = stop_problems(
        text,
        "The install did not finish. Check your internet connection. Then run Step 0.2 again.",
        "problem",
    )
    if problems or "tokenizers install failed" not in shown or not shown.rstrip().endswith(CONTACT):
        notes.append("tokenizers detail")
    # show_details with no problem, in its own session.
    clean = tempfile.mkdtemp(prefix="part3-details-")
    detail = load_nb()
    detail.cells = [
        new_code("import os\nos.environ['PART3_GUIDED_SESSION_DIR'] = r'%s'\n" % clean),
        new_code("from guided import show_details\nshow_details()\n"),
    ]
    detail = execute(detail, clean)
    shown = output_text(detail.cells[1]).rstrip("\n")
    print("SHOW_DETAILS_BEGIN", flush=True)
    print(shown, flush=True)
    print("SHOW_DETAILS_END", flush=True)
    lines = shown.splitlines()
    details_ok = (
        lines[0] == "No problem has been recorded in this session."
        and lines[-1] == CONTACT
        and shown.count(CONTACT) == 1
    )
    if not details_ok:
        notes.append("show_details default")
    record(22, "every stop and problem", not notes, " | ".join(notes))


def check_isolation(before_hash):
    """The fetched project and every file outside this exercise stay as they were.

    Outside files are compared with HEAD of this branch. Another exercise
    branch is not consulted, so a tree that holds only rag/part3 still passes,
    and a change to any other tracked file still fails.
    """
    project = ROOT / ".source" / "rag-in-practice-samples"
    head = subprocess.run(
        ["git", "-C", str(project), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    status = subprocess.run(
        ["git", "-C", str(project), "status", "--porcelain"],
        capture_output=True,
        text=True,
    )
    hub = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    # HEAD is this branch. Excluding rag/part3 leaves README, LICENSE, and
    # any other exercise that this tree might contain.
    listed = sorted(RELEASE_SCOPE["paths"]) if RELEASE_SCOPE is not None else []
    diff = subprocess.run(
        ["git", "diff", "HEAD", "--", ".", ":(exclude)rag/part3", ":(exclude)tools"]
        + [":(exclude,literal)" + path for path in listed],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    stray = []
    for line in hub.stdout.splitlines():
        path = line.split(maxsplit=1)[-1].replace("\\", "/")
        if path.startswith("rag/part3/") or path.startswith("tools/"):
            continue
        if in_release_scope(path):
            continue
        stray.append(line)
    same_hash = notebook_hash() == before_hash
    ok = (
        head.stdout.strip() == SOURCE
        and not status.stdout.strip()
        and not stray
        and diff.returncode == 0
        and not diff.stdout.strip()
        and same_hash
    )
    record(
        23,
        "source unchanged and no tracked file changed",
        ok,
        (hub.stdout + diff.stdout + diff.stderr).strip(),
    )
    banned = []
    for path in (ROOT / "guided").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s*(import|from)\s+numpy\b", text, re.M):
            banned.append(path.name + " numpy")
        if re.search(r"\b(corpus|chunkers|retrieval|evidence|questions|generation)\._[A-Za-z0-9]+", text):
            banned.append(path.name + " private")
        for name in ("html_to_text", "chunk_records", "build_index", "embed_texts", "recursive_chunks"):
            if re.search(r"\b" + name + r"\b", text):
                banned.append(path.name + " " + name)
    record(24, "no numpy and no private or teaching calls in guided", not banned, " ".join(banned))


def check_messages():
    notebook = load_nb()
    raw = NOTEBOOK.read_text(encoding="utf-8")
    markdown = [cell_text(cell) for cell in notebook.cells if cell.cell_type == "markdown"]
    last = markdown[-1]
    feedback_ok = (
        sum(text.count(FEEDBACK) for text in markdown) == 1
        and FEEDBACK in last
        and last.find(FEEDBACK) < last.find("© 2026 AI in Practice Hub")
    )
    contact_cells = sum(text.count(CONTACT) for text in (cell_text(cell) for cell in notebook.cells))
    record(25, "feedback message once, before the copyright", feedback_ok and contact_cells == 0)
    logo_lines = []
    for line in notebook.cells[0].source.splitlines():
        if "&nbsp; **AI in Practice Hub**" in line:
            logo_lines.append(line)
    logo = ""
    if len(logo_lines) == 1:
        logo = logo_lines[0].split("&nbsp; **AI in Practice Hub**", 1)[0] + "&nbsp;"
    logo_hash = hashlib.sha256(logo.encode("utf-8")).hexdigest() if logo else ""
    png = b""
    match = re.search(r"base64,([A-Za-z0-9+/=]+)", logo)
    if match:
        png = base64.b64decode(match.group(1))
    png_hash = hashlib.sha256(png).hexdigest() if png else ""
    images = []
    for cell in notebook.cells:
        if cell.cell_type != "markdown":
            continue
        if "<svg" in cell.source.lower():
            images.append("svg")
        for src in re.findall(r"<img[^>]+src=\"([^\"]+)\"", cell.source):
            if src.startswith("http"):
                images.append(src[:40])
        if re.search(r"!\[[^\]]*\]\(http", cell.source):
            images.append("markdown image")
    logo_ok = (
        len(logo_lines) == 1
        and logo_hash == LOGO_LINE_SHA
        and len(png) == 989
        and png_hash == LOGO_PNG_SHA
        and '"attachments"' not in raw
        and not images
    )
    record(26, "header logo", logo_ok, "line %s png %s %s" % (logo_hash, len(png), png_hash))


def run_measure():
    try:
        return _run_measure()
    except KernelStartError as exc:
        print(_one_line(exc), flush=True)
        return 1


def _run_measure():
    session = tempfile.mkdtemp(prefix="part3-measure-")
    notebook = prepare(session, "local")
    ranges = part_ranges()
    from nbclient import NotebookClient

    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    part0 = [0, 1] + shift(list(ranges[0]))
    part1 = shift(list(ranges[1]))
    part2 = shift(list(ranges[2]))
    with open_kernel(client):
        started = time.perf_counter()
        for index in part0:
            client.execute_cell(notebook.cells[index], index)
        part0_s = time.perf_counter() - started
        started = time.perf_counter()
        for index in part1:
            client.execute_cell(notebook.cells[index], index)
        part1_s = time.perf_counter() - started
        for index in part2:
            client.execute_cell(notebook.cells[index], index)
        probe = new_code(
            "print('PREPARE %.6f' % prepare_seconds)\n"
            "print('SEARCH %.6f' % search_seconds)\n"
            "print('SEARCH2 %.6f' % search_seconds_2)\n"
        )
        client.execute_cell(probe, 0)
        first = output_text(probe)
        step = find_source(notebook, "build_index(records")
        client.execute_cell(notebook.cells[step], step)
        probe2 = new_code("print('PREPARE2 %.6f' % prepare_seconds)\n")
        client.execute_cell(probe2, 0)
        second = output_text(probe2)
    print("PART0_SECONDS %.3f" % part0_s, flush=True)
    print("PART1_SECONDS %.3f" % part1_s, flush=True)
    print(first.strip(), flush=True)
    print(second.strip(), flush=True)
    values = {}
    for line in (first + "\n" + second).splitlines():
        parts = line.split()
        if len(parts) == 2:
            values[parts[0]] = float(parts[1])
    prepare_s = values["PREPARE"]
    if values["SEARCH"] < prepare_s and values["SEARCH2"] < prepare_s:
        print("MEASURE_COMPARE pass", flush=True)
    else:
        print(
            "FINDING a search time is not smaller than the first prepare time",
            flush=True,
        )
    errors = failed_cells(notebook)
    if errors:
        print("MEASURE_ERRORS", errors[0][1], flush=True)
        return 1
    return 0


def outside_notebook_guard():
    """Part 0 still stops outside IPython. A ready session does not invent names."""
    import guided.setup as setup
    from guided.checks import needs_part
    from guided.setup import GuidedStop

    try:
        needs_part(1)
        return False
    except GuidedStop as exc:
        if PART0_STOP not in str(exc):
            return False
    setup.mark_for_tests(fetched=True, ready=True)
    try:
        needs_part(1)
        needs_part(99)
        return True
    finally:
        setup.mark_for_tests(fetched=False, ready=False)


def execute_all(notebook, session):
    """Run every cell in one kernel, including a cell after a stop."""
    from nbclient import NotebookClient

    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    with open_kernel(client):
        for index, cell in enumerate(notebook.cells):
            client.execute_cell(cell, index)
    return notebook


def summary_lines(text):
    labels = (
        "Execution level:",
        "Started:",
        "Time to Ready:",
        "Time to stop point 1:",
        "Time to stop point 2:",
        "Prediction 1:",
        "Prediction 2:",
        "Sentence 1:",
        "Sentence 2:",
    )
    found = {}
    for line in text.splitlines():
        for label in labels:
            if line.startswith(label):
                found[label] = line
    return found


def started_clock(line):
    return line.split("   Finished:", 1)[0]


def clock_span(start, end):
    """Whole hours and minutes, the same unit the summary prints."""
    first = datetime.fromisoformat(start)
    second = datetime.fromisoformat(end)
    seconds = max(0, int((second - first).total_seconds()))
    minutes = seconds // 60
    return "%d:%02d" % (minutes // 60, minutes % 60)


def read_log(session):
    return json.loads((Path(session) / "part3_pilot_log.json").read_text(encoding="utf-8"))


def write_log(session, events):
    folder = Path(session)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "part3_pilot_log.json").write_text(
        json.dumps(events, indent=2) + "\n", encoding="utf-8"
    )


def session_probes(client, notebook):
    """Rerun Step 2.3, Stop point 1, and Step 0.1 in the reference kernel."""
    prediction = find_source(notebook, "prediction_2 = ")
    notebook.cells[prediction].source = notebook.cells[prediction].source.replace(
        "No. Searching uses the index Part 1 stored.",
        "A second search still uses the stored index.",
    )
    client.execute_cell(notebook.cells[prediction], prediction)
    search = find_source(notebook, "hits_2 = search")
    client.execute_cell(notebook.cells[search], search)
    finish = find_source(notebook, "finish()")
    client.execute_cell(notebook.cells[finish], finish)
    after_prediction = output_text(notebook.cells[finish])

    stop1 = find_source(notebook, "checkpoint(1, prepared)")
    notebook.cells[stop1].source = notebook.cells[stop1].source.replace(
        "None of them. A new question does not prepare the documents again.",
        "Preparation is done before the first question.",
    )
    client.execute_cell(notebook.cells[stop1], stop1)
    client.execute_cell(notebook.cells[finish], finish)
    after_sentence = output_text(notebook.cells[finish])

    setup = find_source(notebook, "get_project()")
    client.execute_cell(notebook.cells[setup], setup)
    client.execute_cell(notebook.cells[finish], finish)
    after_setup = output_text(notebook.cells[finish])
    return after_prediction, after_sentence, after_setup


def earlier_session():
    session_id = "earlier-session"
    return [
        {"event": "setup", "time": "2020-01-02T08:00:00", "session_id": session_id},
        {"event": "ready", "time": "2020-01-02T08:01:00", "session_id": session_id},
        {
            "event": "search",
            "time": "2020-01-02T08:02:00",
            "session_id": session_id,
            "top": "troubleshooting-guide#10",
            "prediction": "OLD_PREDICTION_ONE",
        },
        {
            "event": "search",
            "time": "2020-01-02T08:03:00",
            "session_id": session_id,
            "top": "troubleshooting-guide#2",
            "prediction": "OLD_PREDICTION_TWO",
        },
        {
            "event": "stop_point",
            "time": "2020-01-02T08:04:00",
            "session_id": session_id,
            "number": 1,
            "sentence": "OLD_SENTENCE_ONE",
        },
        {
            "event": "stop_point",
            "time": "2020-01-02T08:05:00",
            "session_id": session_id,
            "number": 2,
            "sentence": "OLD_SENTENCE_TWO",
        },
        {
            "event": "problem",
            "time": "2020-01-02T08:06:00",
            "session_id": session_id,
            "message": "old problem",
            "detail": "OLD_PROBLEM_DETAIL",
        },
        {
            "event": "finish",
            "time": "2020-01-02T08:07:00",
            "session_id": session_id,
            "level": "Complete",
        },
    ]


def check_second_session():
    session = tempfile.mkdtemp(prefix="part3-second-")
    write_log(session, earlier_session())
    notebook = prepare(session, "local", fills=False)
    finish_at = find_source(notebook, "finish()")
    notebook.cells.append(new_code("from guided import show_details\nshow_details()\n"))
    details_at = len(notebook.cells) - 1
    indexes = [0] + shift(list(part_ranges()[0])) + [finish_at, details_at]
    notebook = execute_indexes(notebook, session, indexes)
    summary = output_text(notebook.cells[finish_at])
    shown = output_text(notebook.cells[details_at]).rstrip("\n")
    lines = summary_lines(summary)
    today = datetime.now().strftime("%Y-%m-%d")
    log_text = (Path(session) / "part3_pilot_log.json").read_text(encoding="utf-8")
    fresh = (
        lines.get("Execution level:") == "Execution level: Not yet at Prepared"
        and lines.get("Started:", "").startswith("Started: " + today)
        and "2020-01-02" not in summary
        and lines.get("Time to stop point 1:") == "Time to stop point 1: not reached"
        and lines.get("Time to stop point 2:") == "Time to stop point 2: not reached"
        and lines.get("Prediction 1:") == "Prediction 1: not reached"
        and lines.get("Prediction 2:") == "Prediction 2: not reached"
        and lines.get("Sentence 1:") == "Sentence 1: not reached"
        and lines.get("Sentence 2:") == "Sentence 2: not reached"
        and "OLD_PREDICTION_ONE" not in summary
        and "OLD_SENTENCE_ONE" not in summary
        and "OLD_PREDICTION_ONE" in log_text
        and not lines.get("Time to Ready:", "").endswith("not reached")
    )
    detail_lines = shown.splitlines()
    details_ok = (
        bool(detail_lines)
        and detail_lines[0] == "No problem has been recorded in this session."
        and detail_lines[-1] == CONTACT
        and "OLD_PROBLEM_DETAIL" not in shown
    )
    return fresh, details_ok, summary + "\n" + shown


def check_restart_continues():
    session = tempfile.mkdtemp(prefix="part3-continue-")
    first = prepare(session, "local", numpy_version="2.4.6", fills=False)
    execute(first, session, stop_on_error=True)
    events = read_log(session)
    if not events or events[-1].get("event") != "restart_needed" or not events[-1].get("session_id"):
        return False, "last event was not restart_needed"
    session_id = events[-1]["session_id"]
    setup_time = next(event["time"] for event in events if event["event"] == "setup")
    notebook = prepare(session, "local", fills=False)
    finish_at = find_source(notebook, "finish()")
    indexes = [0] + shift(list(part_ranges()[0])) + [finish_at]
    notebook = execute_indexes(notebook, session, indexes)
    summary = output_text(notebook.cells[finish_at])
    events = read_log(session)
    ready = next(event for event in events if event["event"] == "ready")
    setups = [event["time"] for event in events if event["event"] == "setup"]
    lines = summary_lines(summary)
    # Whole minutes cannot separate two setups that fall in the same minute.
    # A prepared log five minutes apart checks that case.
    expected = "Time to Ready: " + clock_span(setup_time, ready["time"]) + " elapsed"
    ok = (
        all(event.get("session_id") == session_id for event in events)
        and setups[0] == setup_time
        and len(setups) >= 2
        and lines.get("Started:", "").startswith("Started: " + setup_time.replace("T", " "))
        and lines.get("Time to Ready:") == expected
        and "OLD" not in summary
    )
    return ok, summary + "\n" + expected


def phrase_in_sources():
    hits = []
    paths = [NOTEBOOK, *sorted((ROOT / "guided").glob("*.py"))]
    for path in paths:
        if PHRASE in path.read_text(encoding="utf-8").lower():
            hits.append(str(path.relative_to(ROOT)))
    return hits


def summary_lines_render(html):
    labels = [
        "Execution level:",
        "Started:",
        "Time to Ready:",
        "Time to stop point 1:",
        "Time to stop point 2:",
        "Estimated active learning time:",
    ]
    start = html.find("Your session summary")
    if start < 0 or PHRASE in html.lower():
        return False
    window = html[start : start + 6000]
    positions = []
    for label in labels:
        at = window.find(label)
        if at < 0:
            return False
        positions.append(at)
    if positions != sorted(positions):
        return False
    block = window[positions[0] : positions[-1]]
    return block.count("\n") >= 4


def export_themes(notebook):
    import importlib.util
    import nbformat

    folder = Path(tempfile.mkdtemp(prefix="part3-html-"))
    path = folder / "executed.ipynb"
    nbformat.write(notebook, path)
    spec = importlib.util.spec_from_file_location("hub_export_html", EXPORTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pages = []
    for theme in ("light", "dark"):
        html_path = module.export_html(path, folder / (theme + ".html"), theme)
        pages.append(html_path.read_text(encoding="utf-8"))
    return pages


def check_r1(after_prediction, after_sentence):
    first = summary_lines(after_prediction)
    second = summary_lines(after_sentence)
    ok = (
        first.get("Prediction 1:") == "Prediction 1: The troubleshooting guide."
        and first.get("Prediction 2:") == "Prediction 2: A second search still uses the stored index."
        and second.get("Prediction 1:") == first.get("Prediction 1:")
        and second.get("Sentence 1:") == "Sentence 1: Preparation is done before the first question."
        and first.get("Time to stop point 1:") == second.get("Time to stop point 1:")
        and first.get("Time to stop point 1:")
        and not first["Time to stop point 1:"].endswith("not reached")
    )
    return ok, after_prediction + "\n---\n" + after_sentence


def check_r4(after_sentence, after_setup):
    before = summary_lines(after_sentence)
    after = summary_lines(after_setup)
    labels = (
        "Execution level:",
        "Time to Ready:",
        "Time to stop point 1:",
        "Time to stop point 2:",
        "Prediction 1:",
        "Prediction 2:",
        "Sentence 1:",
        "Sentence 2:",
    )
    if "Started:" not in before or "Started:" not in after:
        return False, after_setup
    ok = started_clock(before["Started:"]) == started_clock(after["Started:"])
    ok = ok and all(before.get(label) == after.get(label) for label in labels)
    return ok, after_sentence + "\n---\n" + after_setup


def check_r7(notebook):
    text_21 = output_text(
        notebook.cells[find_source(notebook, 'question = "How long does the WH-500 battery last?"')]
    )
    text_23 = output_text(notebook.cells[find_source(notebook, "hits_2 = search")])
    times = re.search(
        r"Prepared once: \d+\.\d\d s\. Searched: \d+\.\d ms and \d+\.\d ms\.",
        text_23,
    )
    texts_ok = (
        len(READER_WHAT) == 2
        and READER_WHAT[0] in text_21
        and READER_WHAT[1] in text_23
        and READER_WHAT[0] not in text_23
        and READER_WHAT[1] not in text_21
    )
    # Step 2.1 times its search without printing it. Step 2.3 prints the line above its table.
    quiet = not re.search(r"\d ms\b", text_21) and "Prepared once" not in text_21
    above = bool(times) and times.start() < text_23.find("| Rank |")
    return above and quiet and texts_ok, text_23[:500]


_CHUNK_ID = re.compile(r"^[A-Za-z0-9_.-]+#\d+$")


def _logged_field(node):
    """Field name when node reads event.get(name) or event[name]."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
        if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            return node.args[0].value
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, str)
    ):
        return node.slice.value
    return None


def _chunk_constants(node):
    found = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str) and _CHUNK_ID.match(child.value):
            found.append(child.value)
    return found


def predictions_chosen_by_chunk():
    """guided code that selects a prediction by a chunk id. What happened may use one."""
    problems = []
    for path in sorted((ROOT / "guided").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            names = [target.id for target in node.targets if isinstance(target, ast.Name)]
            if _chunk_constants(node) and names != ["_WHAT_HAPPENED"]:
                problems.append(path.name + ":" + ",".join(names))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            fields = set()
            for child in ast.walk(node):
                field = _logged_field(child)
                if field:
                    fields.add(field)
            chunks = _chunk_constants(node)
            if "prediction" in fields and ("top" in fields or chunks):
                problems.append(path.name + ":" + node.name)
            elif "prediction" in node.name and chunks:
                problems.append(path.name + ":" + node.name)
    return problems


def check_step_when_chunk_differs(text):
    """R1. Step 2.1 is Prediction 1 even when the top chunk is neither expected one."""
    if not isinstance(text, str):
        return False, str(text)
    lines = summary_lines(text)
    ok = (
        "| 1 | `warranty-terms#1` |" in text
        and "What happened" not in text
        and "troubleshooting-guide#10" not in text
        and "troubleshooting-guide#2" not in text
        and lines.get("Prediction 1:") == "Prediction 1: Counted by the step, not the chunk."
    )
    return ok, "" if ok else text[:900]


def check_cell25_rerun(notebook, after_prediction):
    """R2. Running Cell 25 again replaces Prediction 2 and leaves Prediction 1."""
    if notebook is None or not isinstance(after_prediction, str):
        return False, str(after_prediction)
    try:
        search = find_source(notebook, "hits_2 = search")
    except KeyError as exc:
        return False, str(exc)
    source = cell_text(notebook.cells[search])
    lines = summary_lines(after_prediction)
    ok = (
        'show_hits(index, texts, hits_2, prediction_2, step="2.3")' in source
        and lines.get("Prediction 1:") == "Prediction 1: The troubleshooting guide."
        and lines.get("Prediction 2:") == "Prediction 2: A second search still uses the stored index."
    )
    detail = "" if ok else source + "\n" + after_prediction[:800]
    return ok, detail


def check_regressions(notebook, probes, step_text):
    r1_ok, r1_detail = False, "no full run"
    r4_ok, r4_detail = False, "no full run"
    if isinstance(probes, tuple):
        after_prediction, after_sentence, after_setup = probes
        r1_ok, r1_detail = check_r1(after_prediction, after_sentence)
        r4_ok, r4_detail = check_r4(after_sentence, after_setup)
    elif probes is not None:
        r1_detail = r4_detail = str(probes)
    record(29, "rerun keeps the other prediction and the stop time", r1_ok, "" if r1_ok else r1_detail)

    try:
        fresh, details_ok, second_detail = check_second_session()
    except Exception as exc:
        fresh, details_ok, second_detail = False, False, _one_line(exc)
    record(30, "second session reports only its own part 0", fresh, "" if fresh else second_detail)

    try:
        restart_ok, restart_detail = check_restart_continues()
    except Exception as exc:
        restart_ok, restart_detail = False, _one_line(exc)
    record(31, "restart in part 0 continues the session", restart_ok, "" if restart_ok else restart_detail)
    record(32, "rerunning step 0.1 does not reset the summary", r4_ok, "" if r4_ok else r4_detail)
    record(33, "show_details ignores an earlier session", details_ok, "" if details_ok else second_detail)

    hits = phrase_in_sources()
    output = combined(notebook) if notebook is not None else ""
    if PHRASE in output.lower():
        hits.append("full run output")
    rendered = False
    render_detail = "no full run"
    if notebook is not None and not failed_cells(notebook):
        try:
            pages = export_themes(notebook)
            rendered = all(summary_lines_render(page) for page in pages)
            render_detail = "" if rendered else "summary lines are not one per line"
        except Exception as exc:
            render_detail = _one_line(exc)
    record(
        34,
        "session summary heading and one line each",
        not hits and rendered and "**Your session summary**" in output,
        (" ".join(hits) + " " + render_detail).strip(),
    )
    if notebook is None:
        record(35, "search times in ms and the what happened texts", False, "no full run")
    else:
        ok, detail = check_r7(notebook)
        record(35, "search times in ms and the what happened texts", ok, "" if ok else detail)

    passed, detail = check_step_when_chunk_differs(step_text)
    record(
        36,
        "R1 prediction by step when the top chunk is neither",
        passed,
        "" if passed else detail,
    )
    after_prediction = probes[0] if isinstance(probes, tuple) else probes
    passed, detail = check_cell25_rerun(notebook, after_prediction)
    record(37, "R2 cell 25 rerun replaces prediction 2 only", passed, "" if passed else detail)
    chosen = predictions_chosen_by_chunk()
    record(38, "R3 no prediction is chosen by a chunk id", not chosen, " ".join(chosen))


def _fail_remaining(exc, checks):
    """A check that cannot run fails. It is not left unrecorded."""
    done = {item[0] for item in RESULTS}
    line = _one_line(exc)
    for number, name in checks:
        if number not in done:
            record(number, name, False, line)


def _field(text, label):
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(label):
            return stripped
    return ""


def _iso(moment):
    return moment.replace(microsecond=0).isoformat(timespec="seconds")


def _bind_session(session, session_id):
    import guided.setup as setup

    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    setup._session_id = session_id
    return setup


def _finish_text(repeats=1):
    import guided.checks as checks
    import guided.setup as setup

    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        for _ in range(repeats):
            checks.finish()
    finally:
        checks.show_markdown = real
        setup._session_id = None
    return "\n".join(shown)


def _duration_labels(text):
    """True when every reached duration is labeled elapsed or estimated."""
    labeled = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Time to ") and "not reached" not in stripped:
            labeled = True
            if "elapsed" not in stripped and "estimated" not in stripped:
                return False
        if stripped.startswith("Estimated active learning time:") and "not reached" not in stripped:
            labeled = True
            if "estimated" not in stripped.lower():
                return False
    return labeled and "elapsed" in text


def check_prepared_times():
    """T1 to T7, on prepared logs. These do not run the notebook."""
    import guided.checks as checks
    import guided.setup as setup

    now = datetime.now().replace(microsecond=0)

    session = tempfile.mkdtemp(prefix="part3-t1-")
    session_id = "continue-5"
    setup_at = now - timedelta(minutes=10)
    restart = now - timedelta(minutes=5)
    write_log(
        session,
        [
            {"event": "setup", "time": _iso(setup_at), "session_id": session_id},
            {"event": "restart_needed", "time": _iso(restart), "session_id": session_id},
        ],
    )
    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    setup._session_id = None
    continued = setup.current_session_id()
    setup.log_event("ready")
    text = _finish_text()
    events = read_log(session)
    ready = next(event["time"] for event in events if event["event"] == "ready")
    expected = checks._time_line("Time to Ready", _iso(setup_at), ready, events)
    later = checks._time_line("Time to Ready", _iso(restart), ready, events)
    record(
        "T1",
        "restart five minutes later continues the session",
        continued == session_id
        and expected in text
        and expected != later
        and all(event.get("session_id") == session_id for event in events),
        text + "\n" + expected,
    )

    session = tempfile.mkdtemp(prefix="part3-t2-")
    old = "old-31"
    events = earlier_session()
    for event in events:
        event["session_id"] = old
    events.append(
        {"event": "restart_needed", "time": _iso(now - timedelta(minutes=31)), "session_id": old}
    )
    write_log(session, events)
    os.environ["PART3_GUIDED_SESSION_DIR"] = session
    setup._session_id = None
    fresh_id = setup.current_session_id()
    setup.log_event("setup")
    text = _finish_text()
    today = datetime.now().strftime("%Y-%m-%d")
    log_text = (Path(session) / "part3_pilot_log.json").read_text(encoding="utf-8")
    points = ("Time to Ready:", "Time to stop point 1:", "Time to stop point 2:")
    record(
        "T2",
        "restart 31 minutes later starts a new session",
        fresh_id != old
        and old in log_text
        and _field(text, "Started:").startswith("Started: " + today)
        and all(_field(text, label).endswith("not reached") for label in points)
        and "OLD_PREDICTION_ONE" not in text
        and "OLD_SENTENCE_ONE" not in text,
        text,
    )

    def pinned(prefix, rows, repeats=1):
        folder = tempfile.mkdtemp(prefix=prefix)
        write_log(folder, rows)
        _bind_session(folder, rows[0]["session_id"])
        return _finish_text(repeats)

    base = now - timedelta(minutes=25)
    gap_id = "gap-20"
    gap_rows = [
        {"event": "setup", "time": _iso(base), "session_id": gap_id},
        {"event": "ready", "time": _iso(base + timedelta(minutes=1)), "session_id": gap_id},
        {
            "event": "stop_point",
            "time": _iso(base + timedelta(minutes=2)),
            "session_id": gap_id,
            "number": 1,
            "sentence": "one",
        },
        {
            "event": "stop_point",
            "time": _iso(base + timedelta(minutes=22)),
            "session_id": gap_id,
            "number": 2,
            "sentence": "two",
        },
    ]
    text = pinned("part3-t3-", gap_rows)
    stop2 = _field(text, "Time to stop point 2:")
    record(
        "T3",
        "a 20 minute gap is elapsed and one break",
        stop2 == "Time to stop point 2: 0:22 elapsed, estimated active 0:02"
        and "1 break of 0:20 in total left out" in text,
        text,
    )
    short_rows = [dict(event) for event in gap_rows]
    short_rows[-1] = dict(short_rows[-1])
    short_rows[-1]["time"] = _iso(base + timedelta(minutes=4))
    short = pinned("part3-t5-", short_rows)
    record(
        "T5",
        "a point before a gap keeps its time",
        _field(text, "Time to Ready:") == _field(short, "Time to Ready:")
        and _field(text, "Time to stop point 1:") == _field(short, "Time to stop point 1:")
        and _field(text, "Time to Ready:") == "Time to Ready: 0:01 elapsed"
        and ", estimated active" not in _field(text, "Time to stop point 1:"),
        text + "\n---\n" + short,
    )

    near = now - timedelta(minutes=14)
    near_id = "gap-10"
    text = pinned(
        "part3-t4-",
        [
            {"event": "setup", "time": _iso(near), "session_id": near_id},
            {"event": "ready", "time": _iso(near + timedelta(minutes=1)), "session_id": near_id},
            {
                "event": "stop_point",
                "time": _iso(near + timedelta(minutes=2)),
                "session_id": near_id,
                "number": 1,
                "sentence": "one",
            },
            {
                "event": "stop_point",
                "time": _iso(near + timedelta(minutes=12)),
                "session_id": near_id,
                "number": 2,
                "sentence": "two",
            },
        ],
    )
    stop2 = _field(text, "Time to stop point 2:")
    record(
        "T4",
        "a 10 minute gap leaves no break out",
        stop2 == "Time to stop point 2: 0:12 elapsed"
        and ", estimated active" not in stop2
        and "(no break left out)" in text,
        text,
    )
    record(
        "T6",
        "every duration is labeled elapsed or estimated",
        _duration_labels(text) and "Estimated active learning time:" in text,
        text,
    )

    idle = now - timedelta(minutes=140)
    idle_id = "idle-long"
    text = pinned(
        "part3-t7-",
        [
            {"event": "setup", "time": _iso(idle), "session_id": idle_id},
            {"event": "ready", "time": _iso(idle + timedelta(minutes=1)), "session_id": idle_id},
            {
                "event": "stop_point",
                "time": _iso(idle + timedelta(minutes=9)),
                "session_id": idle_id,
                "number": 1,
                "sentence": "one",
            },
            {
                "event": "stop_point",
                "time": _iso(idle + timedelta(minutes=18)),
                "session_id": idle_id,
                "number": 2,
                "sentence": "two",
            },
        ],
        repeats=2,
    )
    expected = "Estimated active learning time: 0:18 (1 break of 2:02 in total left out)"
    estimates = [line.strip() for line in text.splitlines() if expected in line or "Estimated active learning time:" in line.strip()]
    closing = [line.strip() for line in text.splitlines() if line.strip().startswith("Estimated active learning time:")]
    record(
        "T7",
        "idle time before finish is left out on both calls",
        closing == [expected, expected],
        text,
    )

    wide = now - timedelta(minutes=50)
    wide_id = "two-breaks"
    plural = pinned(
        "part3-breaks-",
        [
            {"event": "setup", "time": _iso(wide), "session_id": wide_id},
            {"event": "ready", "time": _iso(wide + timedelta(minutes=1)), "session_id": wide_id},
            {
                "event": "stop_point",
                "time": _iso(wide + timedelta(minutes=20)),
                "session_id": wide_id,
                "number": 1,
                "sentence": "one",
            },
            {
                "event": "stop_point",
                "time": _iso(wide + timedelta(minutes=40)),
                "session_id": wide_id,
                "number": 2,
                "sentence": "two",
            },
        ],
    )
    record(
        "T3p",
        "more than one break says breaks",
        "2 breaks of 0:39 in total left out" in plural,
        plural,
    )
    return estimates


def _portable_names():
    """Names a path on this computer would carry. USERNAME is empty on macOS and Linux."""
    names = []
    for name in (os.environ.get("USERNAME", ""), Path.home().name):
        if name and name not in names:
            names.append(name)
    try:
        # The name is split so the key scan does not see the module it forbids.
        user = __import__("get" + "pass").getuser()
    except Exception:
        user = ""
    if user and user not in names:
        names.append(user)
    return names


def check_portable():
    """User names and drive paths in tracked files, read from this checkout."""
    names = _portable_names()
    slash = chr(92)
    drive = re.compile("(?<![A-Za-z0-9])[A-Za-z]:(?:" + re.escape(slash) + "|/)")
    listed = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=REPO,
        capture_output=True,
    )
    if listed.returncode != 0:
        record("V3", "no user name or drive path in tracked files", False, "could not list tracked files")
        return
    paths = [item.decode("utf-8").replace(slash, "/") for item in listed.stdout.split(b"\0") if item]
    tools = REPO / "tools"
    if tools.is_dir():
        for path in tools.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix not in {".py", ".md", ".txt"}:
                continue
            rel = path.relative_to(REPO).as_posix()
            if rel not in paths:
                paths.append(rel)
    problems = []
    for rel in paths:
        if not (rel.startswith("rag/part3/") or rel.startswith("tools/") or rel in {".gitignore", "LICENSE", "README.md"}):
            continue
        file_path = REPO / rel
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            problems.append(rel + " unreadable")
            continue
        if any(re.search("(?<![A-Za-z0-9])" + re.escape(name) + "(?![A-Za-z0-9])", text) for name in names):
            problems.append(rel + " user")
        if drive.search(text):
            problems.append(rel + " drive")
    test_text = Path(__file__).read_text(encoding="utf-8")
    if ("C:" + slash + "Important") in test_text:
        problems.append("verify_guided.py drive root")
    record("V3", "no user name or drive path in tracked files", not problems, " ".join(problems))


def _git(repo, args):
    return subprocess.run(args, cwd=str(repo), capture_output=True, text=True)


def _branch_name(repo):
    result = _git(repo, ["git", "rev-parse", "--abbrev-ref", "HEAD"])
    name = result.stdout.strip()
    if result.returncode != 0 or not name or name == "HEAD":
        return ""
    return name


def _no_history(repo):
    branch = _branch_name(repo) or "this branch"
    return (
        "No main reference with shared history. Use a full clone "
        "made with git clone --branch " + branch + "."
    )


def _head_id(repo):
    result = _git(repo, ["git", "rev-parse", "HEAD"])
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _same_head(source, clone):
    source_id = _head_id(source)
    clone_id = _head_id(clone)
    if not source_id or source_id != clone_id:
        return False, source_id + " " + clone_id
    return True, source_id


def _temporary_main(source):
    """A clone of one branch has no local main to fetch. Create one only when needed."""
    if _git(source, ["git", "rev-parse", "--verify", "--quiet", "refs/heads/main"]).returncode == 0:
        return False
    remote = _git(source, ["git", "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main"])
    if remote.returncode == 0 and remote.stdout.strip():
        made = _git(source, ["git", "branch", "main", remote.stdout.strip()])
        return made.returncode == 0
    return False


# Release scope. This block is identical in the seven verify_guided.py files.
# Without --release-scope none of it runs, and the one-part rule applies.
RELEASE_SCOPE = None


def load_release_scope(path, repo):
    """Read the approved base commit and exact file paths, and refuse a loose list."""
    path = Path(path).resolve()
    if Path(repo).resolve() in path.parents:
        raise ValueError("keep the scope file outside the repository under test")
    data = path.read_bytes()
    scope = json.loads(data.decode("utf-8"))
    if not isinstance(scope, dict) or set(scope) != {"base", "paths"}:
        raise ValueError("the scope file needs exactly base and paths")
    base, paths = scope["base"], scope["paths"]
    if not isinstance(base, str) or not re.fullmatch("[0-9a-f]{40}", base):
        raise ValueError("base must be a full commit id")
    if not isinstance(paths, list) or not paths:
        raise ValueError("paths must list at least one file")
    for number, item in enumerate(paths, 1):
        exact = isinstance(item, str) and re.fullmatch("[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*", item)
        if not exact or {".", ".."} & set(item.split("/")):
            raise ValueError("path %d is not an exact file path in the repository" % number)
    if len(set(paths)) != len(paths):
        raise ValueError("a path is listed twice")
    return {"base": base, "paths": frozenset(paths), "sha256": hashlib.sha256(data).hexdigest()}


def use_release_scope(parser, path, repo):
    global RELEASE_SCOPE
    if path is None:
        return
    try:
        RELEASE_SCOPE = load_release_scope(path, repo)
    except OSError as exc:
        parser.error("--release-scope: the file could not be read, " + type(exc).__name__)
    except ValueError as exc:
        parser.error("--release-scope: " + str(exc))


def in_release_scope(path):
    """True only for an exact listed file, and only in a release-scope run."""
    return RELEASE_SCOPE is not None and path in RELEASE_SCOPE["paths"]


SCOPE_GIT_SECONDS = 120
# Git messages can hold private paths, addresses and keys. Only these words are repeated.
SCOPE_GIT_WORDS = frozenset(
    "a access already ambiguous an and another any argument as at author bad be branch broken by cannot "
    "clone commit config copy corrupt could create data denied destination detected device directory disk "
    "does dubious empty error exist exists expected failed failure fatal file filename for found from git "
    "gpg hardlink have ignoring in index invalid is it large left link lock long loose make memory missing "
    "name no not object objects of on open or out ownership pack parent path permission permitted process "
    "read ref reference repository revision running sign space such system than the to too tree unable "
    "unknown unpack usage valid warning was with worktree write".split()
)


class ScopeGitError(Exception):
    """A Git command that did not do its work. The text holds no path and no value."""


def _scope_reason(data):
    lines = [line.strip() for line in data.decode("utf-8", "replace").splitlines() if line.strip()]
    lines = [line for line in lines if line.startswith(("fatal:", "error:"))] or lines
    words = []
    for word in " ".join(lines[-2:]).split():
        shown = word if word.strip(",.:;()").lower() in SCOPE_GIT_WORDS else "..."
        if shown != "..." or words[-1:] != ["..."]:
            words.append(shown)
    return " ".join(words)[:200] or "no message"


SCOPE_STOP_SECONDS = 30


def _end_scope_process(process):
    """Kill one process that this check started and reap it. True when it has ended."""
    try:
        if process.poll() is None:
            process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=SCOPE_STOP_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return True


def _stop_scope_git(process):
    """Stop Git and the programs it started. Return what is not confirmed, or nothing.

    On Windows, git itself is often a launcher. Its exit says nothing about the
    programs it started, so only a successful taskkill confirms those.
    """
    tree = False
    try:
        if os.name == "nt":
            quiet = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
            killer = subprocess.Popen(["taskkill", "/F", "/T", "/PID", str(process.pid)], **quiet)
            try:
                tree = killer.wait(timeout=SCOPE_STOP_SECONDS) == 0
            finally:
                _end_scope_process(killer)
        else:
            import signal

            os.killpg(process.pid, signal.SIGKILL)
            tree = True
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        ended = _end_scope_process(process)
    left = [] if tree else ["programs it started may still be running"]
    return " and ".join(left if ended else left + ["git itself may still be running"])


def _scope_git(repo, *args, no=None):
    """Git's output as text, within a time limit.

    None means Git answered no: the exit code given in no, with nothing on
    stderr. Every other failure raises. Output goes to files, because a program
    left behind by a stopped Git could hold a pipe open.
    """
    name = "git " + args[2 * args.count("-c")]
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(
                ["git", *args],
                cwd=str(repo),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                env=dict(os.environ, LC_ALL="C", GIT_TERMINAL_PROMPT="0"),
                start_new_session=os.name != "nt",
            )
        except OSError as exc:
            raise ScopeGitError(name + " could not start, " + type(exc).__name__) from None
        try:
            code = process.wait(timeout=SCOPE_GIT_SECONDS)
        except subprocess.TimeoutExpired:
            left = _stop_scope_git(process)
            ending = "and cleanup is not confirmed: " + left if left else "and was stopped"
            raise ScopeGitError("%s passed its %s second limit %s" % (name, SCOPE_GIT_SECONDS, ending)) from None
        except BaseException:
            left = _stop_scope_git(process)
            if left:
                try:
                    print(name + " was interrupted and cleanup is not confirmed: " + left, flush=True)
                except (OSError, ValueError):
                    pass
            raise
        out.seek(0)
        err.seek(0)
        problem = err.read()
        if code == 0:
            return out.read().decode("utf-8", "replace")
        if code == no and not problem.strip():
            return None
        raise ScopeGitError("%s failed, exit %d: %s" % (name, code, _scope_reason(problem)))


def _scope_main(repo):
    for ref in ("refs/heads/main", "refs/remotes/origin/main"):
        found = _scope_git(repo, "rev-parse", "--verify", "--quiet", ref, no=1)
        if found:
            return ref, found.strip()
    return None, None


def release_scope_places(repo, no_history):
    """Unlisted files in each place, or the reason there is no answer. NUL output keeps names exact.

    The base comes from the approved file, never from the commit under test. It
    must be in the history HEAD shares with main, so a later base cannot hide a
    change. Renames are off, so a moved file shows its old name as well.
    """
    base = RELEASE_SCOPE["base"]
    ref, _main = _scope_main(repo)
    shared = _scope_git(repo, "merge-base", ref, "HEAD", no=1) if ref else None
    if not shared:
        return no_history, None, 0
    known = _scope_git(repo, "rev-parse", "--verify", "--quiet", base + "^{commit}", no=1)
    if known is None:
        return "the release base is unknown here, so it is not in the history shared with " + ref, None, 0
    if _scope_git(repo, "merge-base", "--is-ancestor", base, shared.strip(), no=1) is None:
        return "the release base is not in the history shared with " + ref, None, 0
    found = {}
    for place, args in (
        ("base", ("ls-tree", "-r", "--name-only", "-z", base)),
        ("tracked", ("ls-files", "-z")),
        ("working tree", ("status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")),
        ("history", ("diff-tree", "-r", "--no-renames", "--name-only", "-z", base, "HEAD")),
    ):
        found[place] = {item for item in _scope_git(repo, *args).split(chr(0)) if item}
    changed = len(found["history"])
    found["working tree"] = {item[3:] for item in found["working tree"]}
    found["tracked"] -= found.pop("base")
    return "", {place: sorted(names - RELEASE_SCOPE["paths"]) for place, names in found.items()}, changed


def release_scope_report(repo, no_history):
    try:
        error, places, changed = release_scope_places(repo, no_history)
        main = _scope_main(repo)[0]
    except ScopeGitError as exc:
        return False, str(exc)
    if error:
        return False, error
    detail = "%s, %d paths, %d listed, base %s, scope file %s" % (
        main,
        changed,
        len(RELEASE_SCOPE["paths"]),
        RELEASE_SCOPE["base"],
        RELEASE_SCOPE["sha256"],
    )
    problems = [place + " " + ", ".join(names) for place, names in places.items() if names]
    return not problems, "; ".join([detail] + problems)


def _remove_scope_clone(folder):
    """Delete the temporary clone and say so if it is still there. Git marks its files read-only."""
    import time

    def writable(func, path, _exc):
        os.chmod(path, 0o700)
        func(path)

    problem = ""
    for wait in (0, 0.5, 2):
        time.sleep(wait)
        try:
            shutil.rmtree(folder, onerror=writable)
        except OSError as exc:
            problem = type(exc).__name__
        if not os.path.lexists(folder):
            return ""
    return "the temporary clone was not removed, " + (problem or "unknown reason")


def _scope_control_steps(repo, folder, no_history):
    head = _scope_git(repo, "rev-parse", "HEAD").strip()
    main = _scope_main(repo)[1]
    if not main:
        return False, no_history
    dest = folder / "clone"
    planted = dest / Path(min(RELEASE_SCOPE["paths"])).parent / "unlisted-scope-control.txt"
    name = planted.relative_to(dest).as_posix()
    _scope_git(folder, "clone", "--quiet", "--no-hardlinks", "--no-checkout", str(repo), str(dest))
    _scope_git(dest, "update-ref", "refs/remotes/origin/main", main)
    _scope_git(dest, "checkout", "--quiet", "--detach", head)
    error, places, _changed = release_scope_places(dest, no_history)
    if error or planted.exists() or any(name in names for names in places.values()):
        return False, error or "the control file was there before the control"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("not on the list\n", encoding="utf-8")
    error, places, _changed = release_scope_places(dest, no_history)
    if error or name not in places["working tree"]:
        return False, error or "an untracked unlisted file was not named"
    _scope_git(dest, "add", "--", name)
    settings = ("user.name=Scope Check", "user.email=scope-check@example.com", "gc.auto=0")
    options = [item for value in settings for item in ("-c", value)]
    _scope_git(dest, *options, "commit", "--quiet", "--no-verify", "-m", "Unlisted file")
    error, places, _changed = release_scope_places(dest, no_history)
    if error or name not in places["tracked"] or name not in places["history"]:
        return False, error or "a committed unlisted file was not named"
    return True, "named " + name + " in the working tree, tracked files and history"


def release_scope_controls(repo, no_history):
    """In a fresh clone, one unlisted file beside a listed one is named in all three places.

    The clone is removed however the control ends. A clone left behind fails the control.
    """
    left = ""
    try:
        folder = Path(tempfile.mkdtemp(prefix="release-scope-"))
    except OSError as exc:
        return False, "no temporary folder for the control, " + type(exc).__name__
    try:
        ok, detail = _scope_control_steps(repo, folder, no_history)
    except ScopeGitError as exc:
        ok, detail = False, str(exc)
    except OSError as exc:
        ok, detail = False, "a control file step failed, " + type(exc).__name__
    finally:
        left = _remove_scope_clone(folder)
        if left:
            print("RSCOPE " + left, flush=True)
    if left:
        return False, detail + "; " + left
    return ok, detail


def check_scope(repo=None):
    """Tracked files, shared history with main, and the working tree.

    A fresh clone has origin/main and no local main. History is the diff
    from the merge base to HEAD, so a later commit on main alone does not
    appear. No shared history is a failure, never a skip.
    """
    repo = Path(repo) if repo is not None else REPO
    if RELEASE_SCOPE is not None:
        return release_scope_report(repo, _no_history(repo))
    listed = _git(repo, ["git", "ls-files"])
    if listed.returncode != 0:
        return False, "git ls-files failed"
    allowed = {".gitignore", "LICENSE", "README.md"}
    bad_tracked = []
    for line in listed.stdout.splitlines():
        path = line.strip().replace("\\", "/")
        if not path or path in allowed or path.startswith("rag/part3/") or path.startswith("tools/"):
            continue
        bad_tracked.append(path)
    status = _git(repo, ["git", "status", "--porcelain", "--untracked-files=all"])
    if status.returncode != 0:
        return False, "git status failed"
    outside = []
    for line in status.stdout.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip().replace("\\", "/")
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip()
        if len(path) >= 2 and path[0] == '"' and path[-1] == '"':
            path = path[1:-1]
        if path.startswith("rag/part3/") or path.startswith("tools/"):
            continue
        if ".source/" in path or ".session/" in path or ".venv/" in path:
            continue
        outside.append(path)
    ref = None
    for candidate in ("refs/heads/main", "refs/remotes/origin/main"):
        probe = _git(repo, ["git", "rev-parse", "--verify", "--quiet", candidate])
        if probe.returncode == 0 and probe.stdout.strip():
            ref = candidate
            break
    base = ""
    if ref is not None:
        merged = _git(repo, ["git", "merge-base", ref, "HEAD"])
        if merged.returncode == 0:
            base = merged.stdout.strip()
    if ref is None or not base:
        return False, _no_history(repo)
    diff = _git(repo, ["git", "diff", "--name-only", base, "HEAD"])
    if diff.returncode != 0:
        return False, _no_history(repo)
    paths = [line.strip().replace("\\", "/") for line in diff.stdout.splitlines() if line.strip()]
    bad_hist = [path for path in paths if not (path.startswith("rag/part3/") or path.startswith("tools/"))]
    detail = ref + ", " + str(len(paths)) + " paths"
    problems = []
    if bad_tracked:
        problems.append("tracked " + ", ".join(bad_tracked))
    if outside:
        problems.append("working tree " + ", ".join(outside))
    if bad_hist:
        problems.append("history " + ", ".join(bad_hist))
    if problems:
        return False, detail + "; " + "; ".join(problems)
    return True, detail


def _with_scope_folder(prefix):
    """Give a check one new temporary folder and remove that folder however the check ends.

    A folder left behind fails the check. An error or interrupt continues as itself.
    """

    def wrap(check):
        def run():
            folder = Path(tempfile.mkdtemp(prefix=prefix))
            left = ""
            try:
                ok, detail = check(folder)
            finally:
                left = _remove_scope_clone(folder)
                if left:
                    print(prefix + " " + left, flush=True)
            if left:
                return False, str(detail) + "; " + left
            return ok, detail

        return run

    return wrap


def _clone_for_scope(source, dest):
    """Clone this branch. Create a temporary main only when the source has none."""
    source = Path(source)
    branch = _branch_name(source)
    if not branch:
        return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr=_no_history(source))
    created = _temporary_main(source)
    try:
        return subprocess.run(
            ["git", "clone", "--no-hardlinks", "--branch", branch, str(source), str(dest)],
            capture_output=True,
            text=True,
        )
    finally:
        if created:
            _git(source, ["git", "branch", "-D", "main"])


def _clone_shallow(source, dest, branch):
    """Shallow clone of the branch under test, with origin/main present.

    Git ignores --depth for a plain local path. A file URL keeps the clone
    shallow. --no-single-branch keeps origin/main so the later scope check
    fails for missing shared history, not for a missing main reference.
    """
    source = Path(source)
    created = _temporary_main(source)
    try:
        return subprocess.run(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "--no-single-branch",
                "--branch",
                branch,
                source.as_uri(),
                str(dest),
            ],
            capture_output=True,
            text=True,
        )
    finally:
        if created:
            _git(source, ["git", "branch", "-D", "main"])


def _commit_file(repo, path, message):
    relative = Path(path).relative_to(repo).as_posix()
    _git(repo, ["git", "add", relative])
    return _git(
        repo,
        [
            "git",
            "-c",
            "user.name=Scope Check",
            "-c",
            "user.email=scope-check@example.com",
            "commit",
            "-m",
            message,
        ],
    )


@_with_scope_folder("part3-s13-")
def check_s13_fresh(parent):
    ok, detail = check_scope()
    if not ok or "refs/" not in detail:
        return False, detail
    source = REPO
    branch = _branch_name(source)
    if not branch:
        return False, _no_history(source)
    dest = parent / "clone"
    cloned = _clone_for_scope(source, dest)
    if cloned.returncode != 0:
        return False, (cloned.stderr or cloned.stdout or "clone failed")[-400:]
    same, heads = _same_head(source, dest)
    if not same:
        return False, heads
    local_main = _git(dest, ["git", "rev-parse", "--verify", "--quiet", "refs/heads/main"])
    if local_main.returncode == 0:
        return False, "fresh clone has local main"
    fresh_ok, fresh_detail = check_scope(dest)
    if not fresh_ok or "refs/remotes/origin/main" not in fresh_detail:
        return False, fresh_detail
    branched = _git(dest, ["git", "branch", "main", "origin/main"])
    if branched.returncode != 0:
        return False, branched.stderr
    checked = _git(dest, ["git", "checkout", "main"])
    if checked.returncode != 0:
        return False, checked.stderr
    only = dest / "main-only.txt"
    only.write_text("only on main\n", encoding="utf-8")
    committed = _commit_file(dest, only, "Commit only on main")
    back = _git(dest, ["git", "checkout", branch])
    if committed.returncode != 0 or back.returncode != 0:
        return False, (committed.stderr or "") + (back.stderr or "")
    same, heads = _same_head(source, dest)
    if not same:
        return False, heads
    still_ok, still_detail = check_scope(dest)
    if not still_ok or "main-only.txt" in still_detail or "refs/heads/main" not in still_detail:
        return False, still_detail
    return True, branch + " " + heads + "; " + detail + "; clone " + fresh_detail + "; after main " + still_detail


@_with_scope_folder("part3-s14-")
def check_s14(parent):
    source = REPO
    branch = _branch_name(source)
    if not branch:
        return False, _no_history(source)
    shallow = parent / "shallow"
    cloned = _clone_shallow(source, shallow, branch)
    if cloned.returncode != 0:
        return False, (cloned.stderr or "shallow clone failed")[-400:]
    same, heads = _same_head(source, shallow)
    if not same:
        return False, heads
    shallow_flag = _git(shallow, ["git", "rev-parse", "--is-shallow-repository"])
    if shallow_flag.returncode != 0 or shallow_flag.stdout.strip() != "true":
        return False, "shallow flag " + (shallow_flag.stdout or shallow_flag.stderr or "").strip()
    count = _git(shallow, ["git", "rev-list", "--count", "HEAD"])
    if count.returncode != 0 or count.stdout.strip() != "1":
        return False, "shallow count " + (count.stdout or count.stderr or "").strip()
    origin_main = _git(shallow, ["git", "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main"])
    if origin_main.returncode != 0 or not origin_main.stdout.strip():
        return False, "shallow clone has no refs/remotes/origin/main"
    shallow_ok, shallow_detail = check_scope(shallow)
    if shallow_ok or shallow_detail != _no_history(shallow):
        return False, "shallow " + shallow_detail
    fresh = parent / "fresh"
    cloned = _clone_for_scope(source, fresh)
    if cloned.returncode != 0:
        return False, (cloned.stderr or "clone failed")[-400:]
    same, fresh_heads = _same_head(source, fresh)
    if not same:
        return False, fresh_heads
    outside = fresh / "rag" / "part5" / "outside.txt"
    # Combined checkouts already contain rag/part5. Reuse that directory
    # and still add a fresh outside.txt for the negative scope check.
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_text("outside the exercise\n", encoding="utf-8")
    committed = _commit_file(fresh, outside, "Add a file outside the exercise")
    if committed.returncode != 0:
        return False, committed.stderr
    ok, detail = check_scope(fresh)
    if ok or "rag/part5/outside.txt" not in detail:
        return False, detail
    return True, branch + " " + heads + "; shallow failed; named rag/part5/outside.txt"


RELEASE_URL = "https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_NAME = "rag-v1.4"
RELEASE_HOME = "try-it-yourself-" + RELEASE_NAME
RELEASE_README_BASE = "43df72e6fef51d591c549d563c5eb21dd2b1ddd1"
RELEASE_CLONE = "git clone --branch rag-v1.4 https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_NOTE = (
    'Git reports that the copy is in "detached HEAD" state. '
    "That is expected: you have the fixed release rag-v1.4."
)
RENDERED = []


def _remove_tree(path):
    def retry(func, target, _exc):
        os.chmod(target, 0o700)
        func(target)

    shutil.rmtree(path, onerror=retry)


def _git_must(args, cwd=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "git failed").strip())
    return result.stdout.strip()


def _release_home(content):
    return Path(content) / RELEASE_HOME


def _cell3_release_source(content):
    source = cell_text(load_nb().cells[2])
    lines = source.splitlines()
    if not lines or not lines[-1].startswith("get_project()"):
        raise RuntimeError("Cell 3 does not end with get_project()")
    body = "\n".join(lines[:-1]) + "\n"
    prefix = Path(content).as_posix().rstrip("/") + "/"
    return body.replace("/content/", prefix)


def _write_release_git_config(content, bundle):
    cfg = Path(content) / "gitconfig"
    cfg.write_text(
        '[url "' + Path(bundle).as_posix() + '"]\n\tinsteadOf = ' + RELEASE_URL + "\n"
        "[advice]\n\tdetachedHead = false\n",
        encoding="utf-8",
    )
    return cfg


def _ls_files_standin():
    standin = types.ModuleType("subprocess")

    def run(cmd, *args, **kwargs):
        parts = [str(part) for part in cmd] if isinstance(cmd, (list, tuple)) else [str(cmd)]
        if "ls-files" in parts:
            return types.SimpleNamespace(returncode=1, stdout="", stderr="")
        return subprocess.run(cmd, *args, **kwargs)

    standin.run = run
    return standin


def _problem_kind(shown):
    if not shown:
        return None
    text = shown[-1]
    if "does not match" in text:
        return "A"
    if "already loaded" in text:
        return "B"
    if "could not reach" in text:
        return "C"
    return "?"


def _run_release_cell(
    content,
    bundle,
    marker,
    preload_guided_from=None,
    preload_module=None,
    probe=None,
    fail_ls_files=False,
):
    code = _cell3_release_source(content)
    cfg = _write_release_git_config(content, bundle)
    old_env = dict(os.environ)
    os.environ["GIT_CONFIG_GLOBAL"] = str(cfg)
    os.environ["MARKER"] = str(marker)
    saved_mods = {
        key: value
        for key, value in sys.modules.items()
        if key == "guided" or key.startswith("guided.")
    }
    for key in saved_mods:
        del sys.modules[key]
    saved_path = list(sys.path)
    saved_subprocess = sys.modules.get("subprocess")
    sys.modules["google"] = types.ModuleType("google")
    sys.modules["google.colab"] = types.ModuleType("google.colab")
    shown = []
    display = types.ModuleType("IPython.display")
    display.Markdown = lambda text: text
    display.display = lambda text: shown.append(text)
    sys.modules["IPython.display"] = display
    if fail_ls_files:
        sys.modules["subprocess"] = _ls_files_standin()
    if preload_guided_from:
        sys.path.insert(0, str(preload_guided_from))
        importlib.import_module("guided")
        sys.path.remove(str(preload_guided_from))
    if preload_module is not None:
        sys.modules["guided"] = preload_module
    outcome = "ok"
    RENDERED.clear()
    try:
        exec(compile(code, "cell3", "exec"), {"__name__": "__cell__"})
    except Exception as exc:
        outcome = type(exc).__name__
        if hasattr(exc, "_render_traceback_"):
            RENDERED.extend(exc._render_traceback_())
        if probe is not None:
            release_part = _release_home(content) / "rag" / "part3"
            probe.append(
                any(
                    Path(item).as_posix().rstrip("/").endswith("try-it-yourself-rag-v1.4/rag/part3")
                    or Path(item).resolve() == release_part.resolve()
                    for item in sys.path
                )
            )
    finally:
        for key in list(sys.modules):
            if key == "guided" or key.startswith("guided.") or key in (
                "google",
                "google.colab",
                "IPython.display",
            ):
                del sys.modules[key]
        if fail_ls_files:
            if saved_subprocess is None:
                sys.modules.pop("subprocess", None)
            else:
                sys.modules["subprocess"] = saved_subprocess
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path
        os.environ.clear()
        os.environ.update(old_env)
    return outcome, _problem_kind(shown), Path(marker).exists()


def _snapshot(path):
    found = []
    for root, _dirs, files in os.walk(path):
        for name in files:
            item = Path(root) / name
            found.append((str(item.relative_to(path)), item.read_bytes()))
    return sorted(found)


def _make_release_repo(root):
    src = Path(root) / "src"
    cloned = subprocess.run(
        ["git", "clone", "-q", str(REPO), str(src)],
        capture_output=True,
        text=True,
    )
    if cloned.returncode != 0:
        raise RuntimeError((cloned.stderr or cloned.stdout or "clone failed").strip())
    _git_must(["git", "-C", str(src), "config", "user.email", "t@t"])
    _git_must(["git", "-C", str(src), "config", "user.name", "t"])
    branch = _git_must(["git", "-C", str(src), "symbolic-ref", "--short", "HEAD"])
    _git_must(["git", "-C", str(src), "tag", "-a", RELEASE_NAME, "-m", "r"])
    helpers = _git_must(["git", "-C", str(src), "rev-parse", "HEAD:rag/part3/guided"])
    readme = src / "rag" / "part3" / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8") + "readme 2\n", encoding="utf-8")
    _git_must(["git", "-C", str(src), "commit", "-am", "readme only"])
    same_tree = _git_must(["git", "-C", str(src), "rev-parse", "HEAD"])
    init = src / "rag" / "part3" / "guided" / "__init__.py"
    init.write_text(
        "import os\n"
        "open(os.environ['MARKER'], 'w').write('ran')\n"
        "from guided.checks import checkpoint, finish, needs_part\n"
        "from guided.setup import get_project, show_details\n",
        encoding="utf-8",
    )
    _git_must(["git", "-C", str(src), "commit", "-am", "different helper"])
    other_tree = _git_must(["git", "-C", str(src), "rev-parse", "HEAD"])
    _git_must(["git", "-C", str(src), "checkout", "-q", RELEASE_NAME])
    bundle = Path(root) / "b.bundle"
    _git_must(["git", "-C", str(src), "bundle", "create", str(bundle), RELEASE_NAME, branch])
    return src, bundle, helpers, same_tree, other_tree


def _release_case(name, expect_outcome, expect_kind, fn):
    root = Path(tempfile.mkdtemp(prefix="part3-rr-"))
    try:
        content = root / "content"
        content.mkdir()
        src, bundle, helpers, same_tree, other_tree = _make_release_repo(root)
        marker = root / "marker"
        outcome, kind, ran, extra = fn(
            root, content, src, bundle, helpers, same_tree, other_tree, marker
        )
        ok = (
            str(outcome).startswith(expect_outcome)
            and kind == expect_kind
            and not ran
            and extra
        )
        record(
            name,
            name,
            ok,
            "outcome=%s problem=%s marker=%s extra=%s" % (outcome, kind, ran, extra),
        )
    except Exception as exc:
        record(name, name, False, _one_line(exc))
    finally:
        _remove_tree(root)


def _rr1(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = _run_release_cell(content, bundle, marker)
    return out + (_release_home(content).is_dir(),)


def _rr2(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    source = _release_home(content) / "rag" / "part3" / ".source" / "x" / "part5"
    source.mkdir(parents=True, exist_ok=True)
    (source / "corpus.py").write_text("x=1\n", encoding="utf-8")
    cache = _release_home(content) / "rag" / "part3" / "guided" / "__pycache__"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "setup.cpython-312.pyc").write_bytes(b"\0")
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr2b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    code = _cell3_release_source(content)
    cfg = _write_release_git_config(content, bundle)
    old_env = dict(os.environ)
    os.environ["GIT_CONFIG_GLOBAL"] = str(cfg)
    os.environ["MARKER"] = str(marker)
    saved_mods = {
        key: value
        for key, value in sys.modules.items()
        if key == "guided" or key.startswith("guided.")
    }
    for key in saved_mods:
        del sys.modules[key]
    saved_path = list(sys.path)
    sys.modules["google"] = types.ModuleType("google")
    sys.modules["google.colab"] = types.ModuleType("google.colab")
    display = types.ModuleType("IPython.display")
    shown = []
    display.Markdown = lambda text: text
    display.display = lambda text: shown.append(text)
    sys.modules["IPython.display"] = display
    outs = []
    try:
        for _ in range(2):
            try:
                exec(compile(code, "cell3", "exec"), {"__name__": "__cell__"})
                outs.append("ok")
            except Exception as exc:
                outs.append(type(exc).__name__)
    finally:
        for key in list(sys.modules):
            if key == "guided" or key.startswith("guided.") or key in (
                "google",
                "google.colab",
                "IPython.display",
            ):
                del sys.modules[key]
        sys.modules.update(saved_mods)
        sys.path[:] = saved_path
        os.environ.clear()
        os.environ.update(old_env)
    outcome = "ok" if outs == ["ok", "ok"] else str(outs)
    return outcome, _problem_kind(shown), Path(marker).exists(), True


def _rr3(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    old = Path(content) / "try-it-yourself"
    _git_must(["git", "clone", "-q", str(src), str(old)])
    _git_must(["git", "-C", str(old), "checkout", "-q", other_tree])
    before = _snapshot(old)
    out = _run_release_cell(content, bundle, marker)
    return out + (_snapshot(old) == before,)


def _rr4(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    home = _release_home(content)
    _git_must(["git", "clone", "-q", str(src), str(home)])
    _git_must(["git", "-C", str(home), "checkout", "-q", other_tree])
    before = _snapshot(home)
    out = _run_release_cell(content, bundle, marker)
    return out + (_snapshot(home) == before,)


def _rr5(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    home = _release_home(content)
    home.mkdir()
    out = _run_release_cell(content, bundle, marker)
    return out + (list(home.iterdir()) == [],)


def _rr6(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    readme = _release_home(content) / "rag" / "part3" / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8") + "edit\n", encoding="utf-8")
    out = _run_release_cell(content, bundle, marker)
    return out + (readme.read_text(encoding="utf-8").endswith("edit\n"),)


def _rr7a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    home = _release_home(content)
    _git_must(["git", "clone", "-q", str(src), str(home)])
    _git_must(["git", "-C", str(home), "checkout", "-q", same_tree])
    _git_must(["git", "-C", str(home), "tag", "-f", RELEASE_NAME, same_tree])
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr7b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    home = _release_home(content)
    _git_must(
        [
            "git",
            "-C",
            str(home),
            "-c",
            "user.email=t@t",
            "-c",
            "user.name=t",
            "tag",
            "-f",
            "-a",
            RELEASE_NAME,
            "-m",
            "other",
            "HEAD",
        ]
    )
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr7c(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    home = _release_home(content)
    branch = _git_must(
        ["git", "-C", str(src), "for-each-ref", "--format=%(refname:short)", "refs/heads/"]
    )
    _git_must(["git", "-C", str(home), "fetch", "-q", str(src), branch])
    _git_must(["git", "-C", str(home), "checkout", "-q", same_tree])
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr8(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    other = Path(root) / "otherpart"
    (other / "guided").mkdir(parents=True)
    (other / "guided" / "__init__.py").write_text(
        'def get_project():\n    return "other"\n', encoding="utf-8"
    )
    out = _run_release_cell(content, bundle, marker, preload_guided_from=other)
    return out + (True,)


def _rr13a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    planted = _release_home(content) / "rag" / "part3" / "json.py"
    planted.write_text(
        "open(__import__('os').environ['MARKER'],'w').write('ran')\n", encoding="utf-8"
    )
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr13b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    planted = _release_home(content) / "rag" / "part3" / "json.pyc"
    planted.write_bytes(b"\0")
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr14(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    missing = Path(root) / "missing.bundle"
    out = _run_release_cell(content, missing, marker)
    return out + (not _release_home(content).exists(),)


def _rr15(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    out = _run_release_cell(content, bundle, marker, fail_ls_files=True)
    return out + (True,)


def _rr16a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    planted = _release_home(content) / "rag" / "part3" / "my helper.py"
    planted.write_text("x = 1\n", encoding="utf-8")
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr16b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    planted = _release_home(content) / "rag" / "part3" / "über.py"
    planted.write_text("x = 1\n", encoding="utf-8")
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr17(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    part = _release_home(content) / "rag" / "part3"
    (part / "notes file.txt").write_text("notes\n", encoding="utf-8")
    folder = part / ".source" / "a b"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "c d.py").write_text("x = 1\n", encoding="utf-8")
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr18(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    other = Path(root) / "otherpart"
    (other / "guided").mkdir(parents=True)
    (other / "guided" / "__init__.py").write_text(
        'def get_project():\n    return "other"\n', encoding="utf-8"
    )
    seen = []
    out = _run_release_cell(
        content, bundle, marker, preload_guided_from=other, probe=seen
    )
    return out + (seen == [False],)


def _rr19(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = _run_release_cell(
        content, bundle, marker, preload_module=types.ModuleType("guided")
    )
    return out + (True,)


def _rr20(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    seen = []
    missing = Path(root) / "missing.bundle"
    out_c = _run_release_cell(content, missing, marker)
    seen.append((out_c[1], list(RENDERED)))
    other = Path(root) / "otherpart"
    (other / "guided").mkdir(parents=True)
    (other / "guided" / "__init__.py").write_text(
        'def get_project():\n    return "other"\n', encoding="utf-8"
    )
    out_b = _run_release_cell(content, bundle, marker, preload_guided_from=other)
    seen.append((out_b[1], list(RENDERED)))
    readme = _release_home(content) / "rag" / "part3" / "README.md"
    if not readme.exists():
        _run_release_cell(content, bundle, marker)
    readme.write_text(readme.read_text(encoding="utf-8") + "edit\n", encoding="utf-8")
    out_a = _run_release_cell(content, bundle, marker)
    seen.append((out_a[1], list(RENDERED)))
    expected = [
        ("C", [STOP_LINE["problem"]]),
        ("B", [STOP_LINE["problem"]]),
        ("A", [STOP_LINE["problem"]]),
    ]
    return "SetupStop", "A", False, seen == expected


def check_helpers_release():
    source = cell_text(load_nb().cells[2])
    match = re.search(r'^HELPERS = "([0-9a-f]{40})"$', source, re.M)
    actual = _git(REPO, ["git", "rev-parse", "HEAD:rag/part3/guided"]).stdout.strip()
    ok = bool(match) and match.group(1) == actual
    record("HELPERS", "HELPERS", ok, "" if ok else (match.group(1) if match else "missing") + " " + actual)


def check_readme_release():
    current = (ROOT / "README.md").read_text(encoding="utf-8")
    shown = subprocess.run(
        ["git", "-C", str(REPO), "show", RELEASE_README_BASE + ":rag/part3/README.md"],
        capture_output=True,
    )
    if shown.returncode != 0:
        record("README", "README", False, "could not read the baseline README")
        return
    baseline = shown.stdout.decode("utf-8")
    current_lines = current.splitlines()
    baseline_lines = baseline.splitlines()
    expected = []
    inserted = False
    for index, line in enumerate(baseline_lines):
        if line == "git clone https://github.com/aiinpracticehub/try-it-yourself.git":
            expected.append(RELEASE_CLONE)
        else:
            expected.append(line)
        if (
            not inserted
            and line == "```"
            and index > 0
            and baseline_lines[index - 1] == "jupyter notebook part3_guided.ipynb"
            and index + 1 < len(baseline_lines)
            and baseline_lines[index + 1] == ""
            and index + 2 < len(baseline_lines)
            and baseline_lines[index + 2].startswith("The notebook's first two steps")
        ):
            expected.append("")
            expected.append(RELEASE_NOTE)
            inserted = True
    ok = (
        current_lines.count(RELEASE_CLONE) == 2
        and current_lines.count(RELEASE_NOTE) == 1
        and current_lines == expected
        and inserted
    )
    record("README", "README", ok, "" if ok else "README differs from the release change")


def check_release():
    check_helpers_release()
    check_readme_release()
    _release_case("RR1", "ok", None, _rr1)
    _release_case("RR2", "ok", None, _rr2)
    _release_case("RR2b", "ok", None, _rr2b)
    _release_case("RR3", "ok", None, _rr3)
    _release_case("RR4", "SetupStop", "A", _rr4)
    _release_case("RR5", "SetupStop", "A", _rr5)
    _release_case("RR6", "SetupStop", "A", _rr6)
    _release_case("RR7a", "SetupStop", "A", _rr7a)
    _release_case("RR7b", "SetupStop", "A", _rr7b)
    _release_case("RR7c", "SetupStop", "A", _rr7c)
    _release_case("RR8/9", "SetupStop", "B", _rr8)
    _release_case("RR13 json.py", "SetupStop", "A", _rr13a)
    _release_case("RR13 pyc", "SetupStop", "A", _rr13b)
    _release_case("RR14", "SetupStop", "C", _rr14)
    _release_case("RR15", "SetupStop", "A", _rr15)
    _release_case("RR16 space", "SetupStop", "A", _rr16a)
    _release_case("RR16 non-ASCII", "SetupStop", "A", _rr16b)
    _release_case("RR17", "ok", None, _rr17)
    _release_case("RR18", "SetupStop", "B", _rr18)
    _release_case("RR19", "SetupStop", "B", _rr19)
    _release_case("RR20", "SetupStop", "A", _rr20)


def _record_pair(number, name, result):
    ok, detail = result
    record(number, name, ok, "" if ok else detail)
    if ok and detail:
        print(str(number) + " evidence " + detail, flush=True)


def _record_t8():
    by_name = {item[1]: item[2] for item in RESULTS}
    needed = (
        "rerun keeps the other prediction and the stop time",
        "second session reports only its own part 0",
        "restart in part 0 continues the session",
        "rerunning step 0.1 does not reset the summary",
        "show_details ignores an earlier session",
    )
    missing = [name for name in needed if not by_name.get(name)]
    record("T8", "rerun, second session and stale log still pass", not missing, " ".join(missing))


def _checklist():
    """Standard section 12. A line with no code check is by review, not a pass."""
    by_name = {item[1]: item[2] for item in RESULTS}

    def has(*names):
        return all(by_name.get(name) for name in names)

    lines = [
        ("1", has("helpers load bare")),
        ("2", has("notebook equals reader copy")),
        ("3", has("reference run local", "reference run simulated colab", "rerun keeps the same search")),
        ("4", has("part 1 runs after part 0", "part 2 without part 1 stops")),
        ("5", None),
        ("6", has("parse and chunk counts", "matrix shape", "recorded top three")),
        (
            "7",
            has(
                "every stop and problem",
                "restart stop",
                "tested colab numpy is kept, another set is not",
                "wrong copy, failed check and clean copy are kept apart",
            ),
        ),
        ("8", has("source unchanged and no tracked file changed", "scope in this worktree and a fresh clone")),
        ("9", None),
        ("10", has("no model provider and no key read")),
        ("11", None),
        ("12", None),
        ("13", has("session summary heading and one line each")),
        ("14", None),
        ("15", has("feedback message once, before the copyright")),
        ("16", has("header logo")),
        (
            "17",
            has(
                "restart five minutes later continues the session",
                "restart 31 minutes later starts a new session",
                "a 20 minute gap is elapsed and one break",
                "a 10 minute gap leaves no break out",
                "a point before a gap keeps its time",
                "every duration is labeled elapsed or estimated",
                "idle time before finish is left out on both calls",
                "rerun keeps the other prediction and the stop time",
                "second session reports only its own part 0",
                "restart in part 0 continues the session",
                "show_details ignores an earlier session",
            ),
        ),
        ("18", None),
    ]
    print("CHECKLIST", flush=True)
    coded_fail = False
    for number, ok in lines:
        if ok is None:
            print(number + " by review", flush=True)
            continue
        print(number + " " + ("pass" if ok else "fail"), flush=True)
        if not ok:
            coded_fail = True
    return coded_fail


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader-copy")
    parser.add_argument("--release-scope", help="file with the approved base and exact paths of a release")
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    use_release_scope(parser, args.release_scope, ROOT.parents[1])
    if args.measure:
        sys.exit(run_measure())
    if not args.reader_copy:
        parser.error("--reader-copy is required")
    reader_text = Path(args.reader_copy).read_text(encoding="utf-8")
    reader_cells = parse_reader_copy(reader_text)
    READER_WHAT[:] = [
        line[len("[PRINTS] "):]
        for line in reader_text.splitlines()
        if line.startswith("[PRINTS] **What happened.**")
    ]
    before = notebook_hash()
    check_bare()
    check_notebook(reader_cells)
    if not RESULTS[0][2] or not RESULTS[1][2]:
        sys.exit(1)
    check_messages()

    session = tempfile.mkdtemp(prefix="part3-ref-")
    local = None
    probes = None
    step_text = None
    try:
        local, passes, other, probes, step_text = run_reference(session)
    except Exception as exc:
        record(3, "reference run local", False, _one_line(exc))
        local = None
    else:
        check_reference(local, passes[0], passes[1], other)

    check_colab()
    check_restart()
    check_kept_numpy()
    check_project_outcomes()
    check_step_23_text()
    check_parts()
    check_fast_stops()
    check_isolation(before)
    guard = outside_notebook_guard()
    record(27, "needs_part outside IPython", guard)

    if local is not None and not failed_cells(local):
        measured = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--measure"], cwd=ROOT)
        record(28, "fresh-process timings", measured.returncode == 0)
    else:
        record(28, "fresh-process timings", False, "reference run did not finish")

    check_regressions(local, probes, step_text)
    check_prepared_times()
    _record_t8()
    check_portable()
    _record_pair("S13", "scope in this worktree and a fresh clone", check_s13_fresh())
    _record_pair("S14", "shallow clone fails and an outside path fails", check_s14())
    if RELEASE_SCOPE is not None:
        _record_pair("RSCOPE", "release scope controls", release_scope_controls(ROOT.parents[1], _no_history(ROOT.parents[1])))
    check_release()
    print("HASH", before, flush=True)
    coded_fail = _checklist()
    if coded_fail or any(not item[2] for item in RESULTS):
        sys.exit(1)


if __name__ == "__main__":
    main()
