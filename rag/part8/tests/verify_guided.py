# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 8 guided notebook.

From rag/part8, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to reader copy v5>"
"""

import argparse
import base64
import getpass
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
NOTEBOOK = ROOT / "part8_guided.ipynb"
CELL = re.compile(r"^\*\*\[(MD|CODE)\] Cell (\d+)\*\*$")
ENDS = ("[OUTPUT", "[PRINTS", "[STOPS", "[NOTE]", "**Expected")
SOURCE = "9414fbb73268202b47728687d9c79fa15093ed79"
# Found from this file, so a clone does not depend on a path outside the repository.
EXPORTER = ROOT.parents[1] / "tools" / "export_html.py"
LOGO_LINE_SHA = "a3e496ebaa93b083a095f2217892d5e8789f7ed3ef6726a229ee2422b32eb63f"
PNG_SHA = "de8916f5ca133d774394e1f2d9a98cbfd19232f7159ea4ceb7a9d914a62973c5"
FEEDBACK = (
    "**Questions or feedback?** If something did not work, or you see a way to "
    "improve this exercise, write to [hello@aiinpracticehub.com]"
    "(mailto:hello@aiinpracticehub.com). We would love to hear from you. "
    "Please leave out API keys, passwords and other private details."
)
CONTACT = (
    "Still stuck? Write to hello@aiinpracticehub.com. "
    "Please leave out API keys, passwords and other private details."
)
WHAT_23 = "its text was never embedded, so no search of this index can return it"
WHAT_24 = "The new index has one more chunk, the holiday rule, and the search can now return it"
HOLIDAY_TEXT = (
    "## Holiday Returns\n\n"
    "Products bought between November 15 and December 24 can be returned until January 31."
)
HOLIDAY_RULE = (
    "\n## Holiday Returns\n\n"
    "Products bought between November 15 and December 24 can be returned until January 31.\n"
)
HOLIDAY_QUESTION = "Can I return a holiday gift in January?"
PART0_MESSAGE = (
    "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, "
    "then run this cell again."
)
PART2_MESSAGE = (
    "Part 2 continues from Part 1, and Part 1 has not run in this session. "
    "Run Steps 1.1 and 1.2, then run this cell again."
)
EMPTY_PREDICTION = (
    "Find **Predict** in the text of this step. Write your prediction in the code cell below that text and run it. "
    "Then run this cell again."
)
EMPTY_SENTENCE = "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it."
YOUR_TURN_STOP = "Stopped for your turn. The message above says what to do and what to run next."
PROBLEM_STOP = "Stopped by a problem. The message above says how to fix it and what to run again."
RESTART_STOP = (
    "**Nothing went wrong.** Colab already loaded a different version of NumPy, the library "
    "this exercise uses for calculations. A restart lets Colab use the version the exercise "
    "needs.\n"
    "\n"
    "1. Save any work you want to keep.\n"
    "2. Choose **Runtime → Restart session**.\n"
    "3. When Colab reconnects, run **Step 0.1: Get the project** again.\n"
    "4. Run **Step 0.2: Install the four packages** again.\n"
    "5. Look for **Ready**.\n"
    "\n"
    "If Colab asks you to restart again, stop and keep the message."
)
RESTART_LOCAL = (
    "**Nothing went wrong.** This kernel loaded a different version of NumPy than this exercise needs. "
    "Restart the kernel, then run Steps 0.1 and 0.2 again."
)
FILLS = {
    'snapshot = ""': 'snapshot = "It holds one embedding per chunk, made when I ran Step 1.1."',
    'prediction_1 = ""': 'prediction_1 = "The search will not find the new rule."',
    'prediction_2 = ""': 'prediction_2 = "The rebuilt index can return the new rule."',
    'stale = ""': 'stale = "The first search used the old snapshot, and rebuilding fixed it."',
}
RESULTS = []
PART_TIMES = {}


def parse_reader_copy(text):
    """Return [(kind, source)] for every cell, in order. Same rules as Part 5."""
    cells, kind, body = [], None, []

    def close():
        nonlocal kind, body
        if kind == "CODE":
            start = body.index("```python") + 1
            body = body[start:body.index("```", start)]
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


def combined(notebook):
    return "\n".join(output_text(cell) for cell in notebook.cells)


def printed(notebook, line):
    """True if a cell printed the line, also when Jupyter stored it as several adjacent outputs of one stream."""
    for cell in notebook.cells:
        text, before = "", None
        for item in cell.get("outputs", []):
            stream = item.get("name") if item.get("output_type") == "stream" else None
            text += "" if stream and stream == before else "\n"
            text += "".join(item.get("text", "")) if stream else ""
            before = stream
        if line in text:
            return True
    return False


def failed_cells(notebook):
    bad = []
    for index, cell in enumerate(notebook.cells):
        for item in cell.get("outputs", []):
            if item.get("output_type") == "error":
                bad.append((index, output_text(cell)[:500]))
    return bad


def fill_source(source, skip=()):
    updated = source
    for old, new in FILLS.items():
        if old in skip:
            continue
        updated = updated.replace(old, new)
    return updated


def new_code(source):
    import nbformat

    cell = nbformat.v4.new_code_cell(source)
    cell.execution_count = None
    cell.outputs = []
    return cell


def ensure_kernel():
    """Point the python3 kernel at this virtual environment for the test run."""
    data = ROOT / ".session" / "jupyterdata"
    spec_dir = data / "kernels" / "python3"
    spec_dir.mkdir(parents=True, exist_ok=True)
    spec = {
        "argv": [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"],
        "display_name": "Python 3",
        "language": "python",
    }
    (spec_dir / "kernel.json").write_text(json.dumps(spec), encoding="utf-8")
    os.environ["JUPYTER_PATH"] = str(data)


def _host_guard(path):
    """Record every host this kernel looks up or connects to.

    The guard first makes one control connection to itself. A record without it proves nothing.
    """
    return textwrap.dedent(
        """
        import socket
        def _start_host_record(path):
            real_lookup, real_create = socket.getaddrinfo, socket.create_connection
            def note(host):
                name = host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)
                with open(path, "a", encoding="utf-8") as handle:
                    handle.write(name + "\\n")
            def lookup(host, *args, **kwargs):
                if host is not None:
                    note(host)
                return real_lookup(host, *args, **kwargs)
            def create(address, *args, **kwargs):
                note(address[0])
                return real_create(address, *args, **kwargs)
            socket.getaddrinfo, socket.create_connection = lookup, create
            with socket.create_server(("127.0.0.1", 0)) as server:
                socket.create_connection(server.getsockname(), timeout=30).close()
        _start_host_record(r"%s")
        """
        % path
    ).strip()


def prepare(session, mode, numpy_version=None, fills=True, skip_fills=(), probe=False, model=False):
    notebook = load_nb()
    if fills:
        for cell in notebook.cells:
            if cell.cell_type == "code":
                cell.source = fill_source(cell.source, skip_fills)
    host_file = str(Path(session) / "hosts.txt")
    lines = [
        "import os, sys",
        "os.environ['PART8_GUIDED_SESSION_DIR'] = r'%s'" % session,
        "os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'",
        "os.environ['HF_HUB_VERBOSITY'] = 'error'",
        _host_guard(host_file),
    ]
    if mode == "colab":
        notebook.cells[2].source = (
            "import sys\nfrom pathlib import Path\n"
            "exercise = Path(r'%s')\n"
            "sys.path.insert(0, str(exercise))\n"
            "from guided import *\n"
            "get_project()\n" % str(ROOT)
        )
        lines.append(textwrap.dedent(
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
        ).strip())
    if mode == "colab" and not numpy_version:
        lines.append("import numpy")
    if numpy_version:
        # A real numpy with only its version changed. An empty stand-in module
        # makes IPython's display formatter raise while drawing the stop block.
        lines.append("import numpy\nnumpy.__version__ = '%s'\n" % numpy_version)
    model_file = str(Path(session) / "model.txt")
    if model:
        lines.append(_model_guard(model_file))
    notebook.cells.insert(0, new_code("\n".join(lines) + "\n"))
    last = ""
    if probe:
        last += (
            "from corpus import load_source_texts\n"
            "print('TEXTS_MATCH' if texts == load_source_texts() else 'TEXTS_DIFFER')\n"
        )
    if model:
        last += _model_probe(model_file) + "\n"
    if last:
        notebook.cells.append(new_code(last))
    return notebook


def execute(notebook, session, repeats=1, stop_on_error=False, indexes=None, between=None):
    from nbclient import NotebookClient

    env = {
        "PART8_GUIDED_SESSION_DIR": session,
        "PYTHONUTF8": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HUB_VERBOSITY": "error",
        "PYTHONWARNINGS": "ignore:unauthenticated requests to the HF Hub",
    }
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
        with client.setup_kernel():
            def run_indexes(chosen):
                for index in chosen:
                    client.execute_cell(notebook.cells[index], index)
                    if stop_on_error and any(
                        item.get("output_type") == "error" for item in notebook.cells[index].get("outputs", [])
                    ):
                        return False
                return True

            for _ in range(repeats):
                chosen = range(len(notebook.cells)) if indexes is None else indexes
                if not run_indexes(chosen):
                    return notebook
            # Same kernel, so a later pass can rerun cells without starting a session.
            if between is not None:
                between(notebook, run_indexes)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return notebook


def execute_timed(notebook, session):
    """Run the local notebook and time Part 0, Part 1 and Part 2."""
    from nbclient import NotebookClient

    env = {
        "PART8_GUIDED_SESSION_DIR": session,
        "PYTHONUTF8": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HUB_VERBOSITY": "error",
        "PYTHONWARNINGS": "ignore:unauthenticated requests to the HF Hub",
    }
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    # Preamble is cell 0. The 27 reader cells follow. A probe may be last.
    groups = {
        "part0": range(1, 7),
        "part1": range(7, 13),
        "part2": range(13, 28),
    }
    saved = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    times = {}
    try:
        with client.setup_kernel():
            client.execute_cell(notebook.cells[0], 0)
            for name, indexes in groups.items():
                started = time.perf_counter()
                for index in indexes:
                    client.execute_cell(notebook.cells[index], index)
                times[name] = round(time.perf_counter() - started, 1)
            if len(notebook.cells) > 28:
                client.execute_cell(notebook.cells[28], 28)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return notebook, times


def find_cell(notebook, snippet):
    for index, cell in enumerate(notebook.cells):
        if snippet in cell_text(cell):
            return index
    raise AssertionError(snippet)


def stdout_runs(cell):
    """The printed text of a cell. Adjacent stdout pieces are one text, and any other output ends it."""
    runs, stdout_open = [], False
    for item in cell.get("outputs", []):
        stdout = item.get("output_type") == "stream" and item.get("name") == "stdout"
        if stdout:
            text = item.get("text", "")
            text = "".join(text) if isinstance(text, list) else text
            if stdout_open:
                runs[-1] += text
            else:
                runs.append(text)
        stdout_open = stdout
    return runs


# Each index has its own cell and its own count.
COUNTS = {
    "first index": ('print(len(records), "chunks indexed")', "45 chunks indexed\n"),
    "rebuilt index": ('print(len(records_new), "chunks indexed")', "46 chunks indexed\n"),
}


def count_lines(notebook):
    """Every printed line about a chunk count, with the cell that printed it."""
    return [
        (index, line)
        for index, cell in enumerate(notebook.cells)
        for text in stdout_runs(cell)
        for line in text.splitlines(True)
        if "chunks indexed" in line
    ]


def count_problem(notebook, name):
    """Why the count of one index is not proven, or nothing.

    Its own cell must print the whole line once. 145 chunks indexed is another count.
    The reasons are fixed texts, so none of them repeats what the notebook showed.
    """
    cells = {}
    for key, (source, _) in COUNTS.items():
        places = [index for index, cell in enumerate(notebook.cells) if cell.cell_type == "code" and source in cell_text(cell)]
        if len(places) != 1:
            return "count, " + name + ": the cells that print the counts are not as expected"
        cells[key] = places[0]
    found = count_lines(notebook)
    lines = [line for index, line in found if index == cells[name]]
    if any(index not in cells.values() for index, _ in found):
        return "count, " + name + ": another cell printed a count"
    if any(item.get("output_type") == "error" for item in notebook.cells[cells[name]].get("outputs", [])):
        return "count, " + name + ": its cell stopped with an error"
    if not lines:
        return "count, " + name + ": no whole line was printed"
    if len(lines) > 1:
        return "count, " + name + ": more than one line was printed"
    return "" if lines[0] == COUNTS[name][1] else "count, " + name + ": the line is not the expected one"


def level_problem(notebook, level):
    """Why the execution level is not proven, or nothing. It is the first line of the one session summary."""
    title = "**Your session summary**"
    places = [index for index, cell in enumerate(notebook.cells) if cell.cell_type == "code" and "finish()" in cell_text(cell)]
    if len(places) != 1:
        return "status: the summary cell is not as expected"
    if any(item.get("output_type") == "error" for item in notebook.cells[places[0]].get("outputs", [])):
        return "status: the summary cell stopped with an error"
    found = []
    for index, cell in enumerate(notebook.cells):
        for item in cell.get("outputs", []):
            if item.get("output_type") == "display_data":
                text = item.get("data", {}).get("text/markdown", "")
                text = "".join(text) if isinstance(text, list) else text
                if text.startswith(title):
                    found.append((index, text))
    if not found:
        return "status: no session summary was shown"
    if len(found) > 1:
        return "status: more than one session summary was shown"
    if found[0][0] != places[0]:
        return "status: another cell showed the summary"
    whole = re.fullmatch(re.escape(title) + r"\n\n```\n(.*)\n```", found[0][1], re.DOTALL)
    if not whole:
        return "status: the summary is not whole"
    lines = whole.group(1).split("\n")
    levels = [line for line in lines if line.strip().startswith("Execution level")]
    if not levels:
        return "status: the summary has no execution level"
    if len(levels) > 1:
        return "status: the summary has more than one execution level"
    if lines[0] != "Execution level: " + level:
        return "status: the execution level is not the expected one"
    return ""


def part_indexes(part):
    """Reader-cell indexes shifted by the preamble at position 0."""
    ranges = {
        0: range(0, 6),
        1: range(6, 12),
        2: range(12, 27),
    }
    return [0] + [index + 1 for index in ranges[part]]


def project_on_path():
    folder = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    if folder not in sys.path:
        sys.path.insert(0, folder)


def shifted(original):
    return original + 1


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
            if name in before or name == "__main__":
                continue
            path = (getattr(mod, "__file__", "") or "").replace("\\\\", "/")
            if "site-packages" in path or "/.source/" in path:
                bad.append(name)
        print("BAD " + str(len(bad)))
        if bad:
            print("\\n".join(bad))
        print("ALL " + ",".join(guided.__all__))
        """
    )
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True)
    expected = "get_project,checkpoint,finish,show_details,needs_part"
    ok = result.returncode == 0 and "BAD 0" in result.stdout and expected in result.stdout
    record(1, "helpers load bare", ok, result.stdout + result.stderr)


def check_notebook(reader_cells):
    notebook = load_nb()
    same = len(notebook.cells) == len(reader_cells) == 27
    if same:
        for cell, (kind, source) in zip(notebook.cells, reader_cells):
            expected = "markdown" if kind == "MD" else "code"
            if cell.cell_type != expected or cell_text(cell) != source:
                same = False
            if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
                same = False
    record(2, "notebook equals reader copy", same)


def check_logo_source():
    notebook = load_nb()
    source = cell_text(notebook.cells[0])
    img_lines = [line for line in source.splitlines() if "<img " in line]
    if len(img_lines) != 1:
        return record(21, "header logo", False, "img lines " + str(len(img_lines)))
    line = img_lines[0]
    marker = "&nbsp;"
    if marker not in line:
        return record(21, "header logo", False, "missing nbsp")
    logo = line[: line.index(marker) + len(marker)]
    digest = hashlib.sha256(logo.encode("utf-8")).hexdigest()
    rest = line[len(logo):]
    match = re.search(r"base64,([A-Za-z0-9+/=]+)", logo)
    raw = base64.b64decode(match.group(1)) if match else b""
    file_text = NOTEBOOK.read_text(encoding="utf-8")
    markdown = "\n".join(
        cell_text(cell) for cell in notebook.cells if cell.cell_type == "markdown"
    )
    ok = (
        digest == LOGO_LINE_SHA
        and len(raw) == 989
        and hashlib.sha256(raw).hexdigest() == PNG_SHA
        and rest.startswith(" **AI in Practice Hub**")
        and source.count(logo) == 1
        and '"attachments"' not in file_text
        and "<svg" not in markdown
        and 'src="http' not in file_text
        and "src='http" not in file_text
    )
    detail = ""
    if not ok:
        detail = "sha " + digest + " bytes " + str(len(raw)) + " rest " + rest[:40]
    return record(21, "header logo", ok, detail)


def check_static_boundaries():
    helper_notes = []
    key_notes = []
    key_pattern = re.compile(
        r"(?m)^\s*(?:import|from)\s+.*\b(?:generation|openai|dotenv)\b"
        r"|load_dotenv\s*\(|getpass\.|userdata\.get|\bAPI_KEY\b|\bapi_key\b"
        r"|environ(?:\.get)?\(\s*['\"][^'\"]*KEY"
    )
    private_pattern = re.compile(
        r"\b(?:corpus|chunkers|retrieval|evidence|questions|generation)\._[A-Za-z0-9]+"
    )
    numpy_pattern = re.compile(r"(?m)^\s*(?:import|from)\s+numpy\b")
    taught = re.compile(r"\b(?:build_index|embed_texts|load_source_texts|chunk_records|sha256_text)\s*\(")
    search_call = re.compile(r"\bsearch\s*\(")
    for path in (ROOT / "guided").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if numpy_pattern.search(text):
            helper_notes.append(path.name + " numpy")
        if private_pattern.search(text):
            helper_notes.append(path.name + " private")
        if taught.search(text):
            helper_notes.append(path.name + " taught call")
        if search_call.search(text):
            helper_notes.append(path.name + " search call")
        if key_pattern.search(text):
            key_notes.append(path.name)
    exercise_files = list((ROOT / "guided").glob("*.py"))
    exercise_files.extend([NOTEBOOK, ROOT / "README.md", ROOT / ".gitignore"])
    for path in exercise_files:
        text = path.read_text(encoding="utf-8")
        if key_pattern.search(text):
            key_notes.append(str(path.relative_to(ROOT)))
    record(11, "no numpy, private names, or taught calls in guided", not helper_notes, ", ".join(helper_notes))
    record(14, "no key read and no generation, openai, or dotenv import", not key_notes, ", ".join(key_notes))


def _score(hit):
    import corpus

    return f"{corpus.round_score(hit['score']):.3f}"


def _hits(index, question, top_k):
    import retrieval

    return retrieval.search(index, question, top_k=top_k)


def _build(texts):
    import corpus
    import retrieval

    records = corpus.chunk_records(texts, "raw", "recursive", 500, 0)
    index = retrieval.build_index(records, texts, corpus.chunk_text)
    return records, index


def _chunk_map(records, texts):
    import corpus

    return {record["id"]: corpus.chunk_text(texts, record) for record in records}


def check_objectives(notebook):
    if notebook is None:
        record(15, "A recorded search", False, "no local run")
        record(16, "B texts and changed file", False, "no local run")
        record(17, "C old index misses the rule", False, "no local run")
        record(18, "D rebuilt index returns the rule", False, "no local run")
        return
    project_on_path()
    import corpus

    text = combined(notebook)
    experiment = json.loads(
        (ROOT / ".source" / "rag-in-practice-samples" / "part5" / "experiment" / "part5_chunking.json").read_text(
            encoding="utf-8"
        )
    )
    build = next(item for item in experiment["builds"] if item["build_id"] == "recursive-500-0-raw")
    recorded = build["results"]["Q2"]["top"]
    recorded_rows = [(item["id"], f"{item['score']:.3f}") for item in recorded]
    texts = corpus.load_source_texts()
    records, index = _build(texts)
    bluetooth = _hits(index, "My WH-1000 doesn't show up in Bluetooth. What do I do?", 3)
    fresh_rows = [(hit["id"], _score(hit)) for hit in bluetooth]
    step_12 = output_text(notebook.cells[find_cell(notebook, "show_hits(index, texts, search(index, question))")])
    first_count = count_problem(notebook, "first index")
    a_ok = (
        fresh_rows == recorded_rows
        == [
            ("troubleshooting-guide#2", "0.620"),
            ("troubleshooting-guide#4", "0.521"),
            ("troubleshooting-guide#10", "0.455"),
        ]
        and not first_count
        and all(chunk_id in step_12 and score in step_12 for chunk_id, score in fresh_rows)
        and "What happened" not in step_12
    )
    record(15, "A step 1.1 count and step 1.2 recorded results", a_ok, "; ".join(filter(None, [first_count, str(fresh_rows)])))

    current = dict(texts)
    current["return-policy.md"] = texts["return-policy.md"] + HOLIDAY_RULE
    changed = [name for name in texts if corpus.sha256_text(texts[name]) != corpus.sha256_text(current[name])]
    probe = output_text(notebook.cells[-1])
    project = ROOT / ".source" / "rag-in-practice-samples"
    status = subprocess.run(
        ["git", "-C", str(project), "status", "--porcelain"],
        capture_output=True,
        text=True,
    )
    b_ok = (
        texts == corpus.load_source_texts()
        and "TEXTS_MATCH" in probe
        and changed == ["return-policy.md"]
        and "['return-policy.md']" in text
        and not status.stdout.strip()
    )
    record(16, "B texts unchanged and step 2.2", b_ok, "changed " + str(changed) + " status " + status.stdout)

    old_map = _chunk_map(records, texts)
    holiday_old = _hits(index, HOLIDAY_QUESTION, 3)
    old_has_rule = any("Holiday Returns" in value for value in old_map.values())
    top_has_rule = any("Holiday Returns" in old_map[hit["id"]] for hit in holiday_old)
    step_23 = output_text(notebook.cells[find_cell(notebook, "show_hits(index, texts, search(index, holiday_question)")])
    old_rows = [(hit["rank"], hit["id"], _score(hit)) for hit in holiday_old]
    print("STEP_2_3 " + " | ".join(str(item[0]) + " " + item[1] + " " + item[2] for item in old_rows), flush=True)
    c_ok = (
        not old_has_rule
        and not top_has_rule
        and WHAT_23 in step_23
        and all(item[1] in step_23 and item[2] in step_23 for item in old_rows)
    )
    record(17, "C old index misses the rule", c_ok, str(old_rows))

    records_new, index_new = _build(current)
    new_map = _chunk_map(records_new, current)
    holiday_new = _hits(index_new, HOLIDAY_QUESTION, len(records_new))
    rule = next((hit for hit in holiday_new if hit["id"] == "return-policy#6"), None)
    same_old = all(new_map.get(chunk_id) == value for chunk_id, value in old_map.items())
    step_24 = output_text(
        notebook.cells[find_cell(notebook, "show_hits(index_new, current, search(index_new, holiday_question)")]
    )
    top3 = holiday_new[:3]
    top_rows = [(hit["rank"], hit["id"], _score(hit)) for hit in top3]
    print("STEP_2_4 " + " | ".join(str(item[0]) + " " + item[1] + " " + item[2] for item in top_rows), flush=True)
    if rule is None or rule["rank"] > 3:
        print("STOP AND REPORT", flush=True)
        print("NEW_INDEX_FULL", flush=True)
        for hit in holiday_new:
            print(str(hit["rank"]) + " " + hit["id"] + " " + _score(hit), flush=True)
        print("OLD_INDEX_TOP3", flush=True)
        for hit in holiday_old:
            print(str(hit["rank"]) + " " + hit["id"] + " " + _score(hit), flush=True)
        record(18, "D rebuilt index returns the rule", False, "return-policy#6 is not in the top three")
        return
    print(
        "RETURN_POLICY_6 rank " + str(rule["rank"]) + " score " + _score(rule),
        flush=True,
    )
    new_count = count_problem(notebook, "rebuilt index")
    d_ok = (
        len(records_new) == 46
        and not new_count
        and new_map.get("return-policy#6") == HOLIDAY_TEXT
        and same_old
        and len(new_map) == len(old_map) + 1
        and rule["rank"] <= 3
        and WHAT_24 in step_24
        and "return-policy#6" in step_24
        and _score(rule) in step_24
    )
    record(18, "D rebuilt index returns the rule", d_ok, "; ".join(filter(None, [new_count, "text " + repr(new_map.get("return-policy#6"))])))


def _your_turn(text, message):
    return (
        text.count(message) == 1
        and text.count(YOUR_TURN_STOP) == 1
        and "#7F77DD" in text
        and "Your turn:" in text
        and "Traceback" not in text
        and "NameError" not in text
    )


def check_empty_predictions():
    first_session = tempfile.mkdtemp(prefix="part8-empty1-")
    first = prepare(first_session, "local", skip_fills=('prediction_1 = ""',))
    first = execute(first, first_session, stop_on_error=True)
    cell = find_cell(first, "show_hits(index, texts, search(index, holiday_question)")
    first_text = output_text(first.cells[cell])
    later = any(item.get("outputs") for item in first.cells[cell + 1:])
    bare = find_cell(first, "show_hits(index, texts, search(index, question))")
    bare_text = output_text(first.cells[bare])
    first_ok = _your_turn(first_text, EMPTY_PREDICTION) and not later and "| Rank |" not in first_text
    bare_ok = "What happened" not in bare_text and "| Rank |" in bare_text

    second_session = tempfile.mkdtemp(prefix="part8-empty2-")
    second = prepare(second_session, "local", skip_fills=('prediction_2 = ""',))
    second = execute(second, second_session, stop_on_error=True)
    cell2 = find_cell(second, "show_hits(index_new, current, search(index_new, holiday_question)")
    second_text = output_text(second.cells[cell2])
    later2 = any(item.get("outputs") for item in second.cells[cell2 + 1:])
    second_ok = _your_turn(second_text, EMPTY_PREDICTION) and not later2 and "| Rank |" not in second_text
    record(19, "E empty prediction shows no table", first_ok and bare_ok and second_ok, first_text[-300:] + "\n" + second_text[-300:])


def check_parts():
    notes = []
    session_a = tempfile.mkdtemp(prefix="part8-a-")
    part_a = prepare(session_a, "local")
    part_a = execute(part_a, session_a, indexes=part_indexes(0) + part_indexes(1)[1:])
    text_a = combined(part_a)
    problem_a = count_problem(part_a, "first index")
    if failed_cells(part_a) or problem_a or len(count_lines(part_a)) != 1 or "46 chunks indexed" in text_a or printed(part_a, "46 chunks indexed"):
        notes.append("part 1 alone " + problem_a)
    session_b = tempfile.mkdtemp(prefix="part8-b-")
    part_b = prepare(session_b, "local", fills=False)
    part_b = execute(
        part_b,
        session_b,
        indexes=part_indexes(0) + part_indexes(2)[1:],
        stop_on_error=True,
    )
    need = find_cell(part_b, "needs_part(1)")
    text_b = output_text(part_b.cells[need])
    later_b = any(cell.get("outputs") for cell in part_b.cells[need + 1:])
    whole_b = combined(part_b)
    if not (
        _your_turn(text_b, PART2_MESSAGE)
        and not later_b
        and "NameError" not in whole_b
        and "chunks indexed" not in whole_b
        and not printed(part_b, "chunks indexed")
    ):
        notes.append("part 2 alone: " + text_b[:400])
    session_c = tempfile.mkdtemp(prefix="part8-c-")
    part_c = prepare(session_c, "local")
    indexes = part_indexes(0) + part_indexes(1)[1:] + part_indexes(2)[1:]
    part_c = execute(part_c, session_c, indexes=indexes)
    text_c = combined(part_c)
    problems_c = [found for found in (count_problem(part_c, name) for name in COUNTS) if found]
    if failed_cells(part_c) or problems_c or "**Stop point 2.**" not in text_c:
        notes.append("parts 0, 1 and 2 " + "; ".join(problems_c))
    record(8, "parts alone", not notes, "\n".join(notes))


def check_rerun():
    session = tempfile.mkdtemp(prefix="part8-rerun-")
    notebook = prepare(session, "local")
    notebook = execute(notebook, session, repeats=2)
    log_path = Path(session) / "part8_pilot_log.json"
    events = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else []
    sentences = [
        event.get("sentence")
        for event in events
        if event.get("event") == "stop_point" and event.get("number") == 1
    ]
    project = ROOT / ".source" / "rag-in-practice-samples"
    status = subprocess.run(
        ["git", "-C", str(project), "status", "--porcelain"],
        capture_output=True,
        text=True,
    )
    ok = (
        not failed_cells(notebook)
        and sentences
        and sentences[0] == "It holds one embedding per chunk, made when I ran Step 1.1."
        and not status.stdout.strip()
        and not (Path(session) / "part8_pilot_requests.json").exists()
    )
    record(9, "rerun", ok, "sentences " + str(len(sentences)))


def check_isolation():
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
        cwd=ROOT.parents[1],
        capture_output=True,
        text=True,
    )
    tracked_dirty = []
    for line in hub.stdout.splitlines():
        path = line.split(maxsplit=1)[-1].replace("\\", "/")
        if any(part in path for part in (".source/", ".session/", ".venv/", "__pycache__/")):
            continue
        if path.startswith("rag/part8/") and (line.startswith("??") or line.startswith("A ")):
            continue
        if in_release_scope(path) and not path.startswith("rag/part8/"):
            continue
        tracked_dirty.append(line)
    ok = head.stdout.strip() == SOURCE and not status.stdout.strip() and not tracked_dirty
    record(10, "isolation", ok, "\n".join(tracked_dirty))


def _capture_stop(call):
    from guided.setup import GuidedStop

    try:
        call()
    except GuidedStop as exc:
        return str(exc)
    return ""


def check_stop_messages():
    import guided.setup as setup

    notes = []
    real_version = setup.sys.version_info
    real_which = setup.shutil.which
    real_dir = setup.project_dir
    real_run = setup._run
    real_subprocess = setup.subprocess.run
    real_prefix = setup.sys.prefix
    real_colab = setup.in_colab
    real_plain = setup.show_plain
    saved_numpy = sys.modules.get("numpy")
    try:
        setup.sys.version_info = (3, 11, 9)
        seen = _capture_stop(setup.get_project)
        if "This exercise needs Python 3.12" not in seen or "Step 0.1" not in seen:
            notes.append("python: " + seen)
        setup.sys.version_info = real_version

        setup.shutil.which = lambda name: None
        seen = _capture_stop(setup.get_project)
        if "Git is not installed" not in seen or "Step 0.1" not in seen:
            notes.append("git: " + seen)
        setup.shutil.which = real_which

        missing = Path(tempfile.mkdtemp(prefix="part8-fetch-")) / "rag-in-practice-samples"

        def missing_dir():
            return missing

        def failed_run(args, cwd=None):
            class Result:
                returncode = 1
                stdout = ""
                stderr = "clone failed"

            return Result()

        setup.project_dir = missing_dir
        setup._run = failed_run
        seen = _capture_stop(setup.get_project)
        if "could not be fetched" not in seen or "Step 0.1" not in seen:
            notes.append("fetch: " + seen)

        bad = Path(tempfile.mkdtemp(prefix="part8-bad-")) / "rag-in-practice-samples"
        bad.mkdir()

        def bad_dir():
            return bad

        def bad_run(args, cwd=None):
            class Result:
                returncode = 0
                stdout = "deadbeef\n"
                stderr = ""

            return Result()

        setup.project_dir = bad_dir
        setup._run = bad_run
        seen = _capture_stop(setup.get_project)
        if "is not the expected copy" not in seen or "Step 0.1" not in seen:
            notes.append("folder: " + seen)
        setup.project_dir = real_dir
        setup._run = real_run

        setup.sys.prefix = setup.sys.base_prefix
        setup.in_colab = lambda: False
        seen = _capture_stop(setup.install_requirements)
        if (
            "Create and activate a virtual environment first. The steps are in rag/part8/README.md. Then run Steps 0.1 and 0.2 again."
            not in seen
        ):
            notes.append("venv: " + seen)
        setup.sys.prefix = real_prefix
        setup.in_colab = real_colab

        def pip_fail(cmd, *args, **kwargs):
            class Result:
                returncode = 1
                stdout = ""
                stderr = "pip failed"

            return Result()

        setup.subprocess.run = pip_fail
        setup.mark_for_tests(fetched=True, ready=False)
        seen = _capture_stop(setup.install_requirements)
        if "The install did not finish" not in seen or "Step 0.2" not in seen:
            notes.append("pip: " + seen)

        def tokenizers_fail(cmd, *args, **kwargs):
            joined = " ".join(str(part) for part in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)

            class Result:
                returncode = 0
                stdout = ""
                stderr = ""

            if "tokenizers" in joined:
                Result.returncode = 1
                Result.stderr = "tokenizers install failed"
            return Result()

        setup.subprocess.run = tokenizers_fail
        seen = _capture_stop(setup.install_requirements)
        shown = []
        setup.show_plain = lambda line: shown.append(str(line))
        setup.show_details()
        detail = "\n".join(shown)
        if (
            "The install did not finish" not in seen
            or "Step 0.2" not in seen
            or "tokenizers install failed" not in detail
            or detail.strip().splitlines()[-1] != CONTACT
        ):
            notes.append("tokenizers: " + seen + " / " + detail)
        setup.show_plain = real_plain
        setup.subprocess.run = real_subprocess

        import types

        fake = types.ModuleType("numpy")
        fake.__version__ = "2.4.6"
        sys.modules["numpy"] = fake
        setup.mark_for_tests(fetched=True, ready=False)
        seen = _capture_stop(setup.install_requirements)
        if RESTART_LOCAL not in seen:
            notes.append("restart-local: " + seen)
    finally:
        setup.sys.version_info = real_version
        setup.shutil.which = real_which
        setup.project_dir = real_dir
        setup._run = real_run
        setup.subprocess.run = real_subprocess
        setup.sys.prefix = real_prefix
        setup.in_colab = real_colab
        setup.show_plain = real_plain
        if saved_numpy is None:
            sys.modules.pop("numpy", None)
        else:
            sys.modules["numpy"] = saved_numpy
        setup.mark_for_tests(fetched=True, ready=True)

    from guided.setup import stop

    session = tempfile.mkdtemp(prefix="part8-once-")
    os.environ["PART8_GUIDED_SESSION_DIR"] = session
    notebook = load_nb()
    notebook.cells = [
        new_code('from guided.setup import stop\nstop("next", "%s")\n' % EMPTY_PREDICTION),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    notebook = execute(notebook, session, stop_on_error=True)
    first = output_text(notebook.cells[0])
    if not _your_turn(first, EMPTY_PREDICTION) or notebook.cells[1].get("outputs"):
        notes.append("your turn render")
    problem = (
        "Git is not installed, and it is needed to fetch the project. "
        "Install Git from git-scm.com. Then run Step 0.1 again."
    )
    session2 = tempfile.mkdtemp(prefix="part8-problem-")
    os.environ["PART8_GUIDED_SESSION_DIR"] = session2
    notebook = load_nb()
    notebook.cells = [
        new_code('from guided.setup import stop\nstop("problem", "%s")\n' % problem),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    notebook = execute(notebook, session2, stop_on_error=True)
    second = output_text(notebook.cells[0])
    if not (
        second.count("Git is not installed, and it is needed") == 1
        and second.count(PROBLEM_STOP) == 1
        and "#E8593C" in second
        and "Problem:" in second
        and "show_details()" in second
        and "Traceback" not in second
        and not notebook.cells[1].get("outputs")
    ):
        notes.append("problem render: " + second[:400])

    outside = tempfile.mkdtemp(prefix="part8-plain-")
    os.environ["PART8_GUIDED_SESSION_DIR"] = outside
    setup.mark_for_tests(fetched=False, ready=False)
    seen = _capture_stop(lambda: __import__("guided").checkpoint(1, "a sentence"))
    if PART0_MESSAGE not in seen:
        notes.append("part0: " + seen)
    setup.mark_for_tests(fetched=True, ready=True)
    seen = _capture_stop(lambda: __import__("guided").checkpoint(1, "   "))
    if EMPTY_SENTENCE not in seen:
        notes.append("sentence: " + seen)
    import guided

    guided.needs_part(1)
    record(7, "stops and problems", not notes, "\n".join(notes))


def check_restart():
    session = tempfile.mkdtemp(prefix="part8-restart-")
    notebook = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    notebook = execute(notebook, session, stop_on_error=True)
    install = find_cell(notebook, "install_requirements")
    text = combined(notebook)
    later = any(cell.get("outputs") for cell in notebook.cells[install + 1:])
    record(
        5,
        "restart",
        text.count(RESTART_STOP) == 1 and not later and "Traceback" not in text,
        text[-400:],
    )


def check_feedback_and_details(notebook):
    source_notebook = load_nb()
    markdown_cells = [cell for cell in source_notebook.cells if cell.cell_type == "markdown"]
    last = cell_text(markdown_cells[-1])
    whole = "\n".join(cell_text(cell) for cell in source_notebook.cells)
    feedback_ok = (
        whole.count(FEEDBACK) == 1
        and FEEDBACK in last
        and last.index(FEEDBACK) < last.index("© 2026 AI in Practice Hub")
        and CONTACT not in whole
    )
    helper_text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "guided").glob("*.py"))
    show_and_checks = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "guided").glob("*.py")
        if path.name != "setup.py"
    )
    source_ok = (
        FEEDBACK not in helper_text
        and CONTACT not in show_and_checks
        and helper_text.count(CONTACT) == 1
    )
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part8-details-")
    os.environ["PART8_GUIDED_SESSION_DIR"] = session
    shown = []
    real_plain = setup.show_plain
    setup.show_plain = lambda line: shown.append(str(line))
    try:
        setup.show_details()
        quiet = list(shown)
        shown.clear()
        setup.log_event("problem", message="example", detail="install detail")
        setup.show_details()
        noisy = list(shown)
    finally:
        setup.show_plain = real_plain
    details_ok = (
        quiet
        and quiet[-1] == CONTACT
        and quiet.count(CONTACT) == 1
        and noisy
        and noisy[-1] == CONTACT
        and noisy.count(CONTACT) == 1
        and "install detail" in noisy
    )
    output_ok = True
    if notebook is not None:
        output_ok = CONTACT not in combined(notebook) and FEEDBACK not in combined(notebook)
    record(20, "F feedback message and contact reminder", feedback_ok and source_ok and details_ok and output_ok)


MODEL_HOST = "huggingface.co"
ALLOWED_HOSTS = ("github.com", MODEL_HOST, "hf.co")
CONTROL_HOST = "127.0.0.1"
MODEL_CACHE = "models--minishlab--potion-base-8M"
# The model this release was checked with: its revision, and the three files the exercise loads.
# Another model needs a review first. Do not replace these values only to make the check pass.
MODEL_REVISION = "bf8b056651a2c21b8d2565580b8569da283cab23"
MODEL_FILES = {
    "config.json": "2a6ac0e9aaa356a68a5688070db78fc3a464fefe85d2f06a1905ce3718687553",
    "model.safetensors": "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2",
    "tokenizer.json": "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50",
}
# Other models that a review confirmed at Hugging Face itself: revision, then the SHA-256 of each file.
# An entry only gives the result "changed", which still fails. A lookup or a new folder is not a review.
REVIEWED_MODELS = {}


def _real(path):
    return os.path.normcase(os.path.realpath(path))


def _fits_name(name, body):
    """Hugging Face names a saved file by its content: SHA-256, or Git's SHA-1 for a small file."""
    return name in (hashlib.sha256(body).hexdigest(), hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest())


def read_model(folder, wanted=None, reviewed=None):
    """The model files in one snapshot folder, and what kind of copy they are.

    expected    the files this release was checked with
    changed     another model that a review confirmed at its source and listed in REVIEWED_MODELS
    damaged     a file does not fit its saved name, or does not fit the expected revision
    incomplete  a file is missing
    unreadable  a file cannot be read
    unverified  other files. Nothing here can show where they come from
    """
    wanted = wanted or MODEL_FILES
    reviewed = REVIEWED_MODELS if reviewed is None else reviewed
    copy = {"folder": Path(folder).name, "files": {}, "kind": "unreadable"}
    fits = []
    try:
        for name in wanted:
            path = Path(folder) / name
            if not path.is_file():
                copy["kind"] = "incomplete"
                return copy
            body = path.read_bytes()
            fits.append(_fits_name(Path(os.readlink(path)).name, body) if path.is_symlink() else None)
            saved = {None: "no-saved-name", True: "saved-name-fits", False: "saved-name-differs"}[fits[-1]]
            copy["files"][name] = [len(body), hashlib.sha256(body).hexdigest(), saved]
    except Exception:
        return copy
    digests = {name: copy["files"][name][1] for name in wanted}
    if digests == wanted:
        copy["kind"] = "expected"
    elif False in fits or copy["folder"] == MODEL_REVISION:
        copy["kind"] = "damaged"
    else:
        copy["kind"] = "changed" if reviewed.get(copy["folder"]) == digests else "unverified"
    return copy


def model_before(cache=None, wanted=None):
    """The model cache just before a run, and the copy in it that model2vec 0.10.0 would take: the newest."""
    state = {"kind": "unreadable", "cache": "", "folders": [], "folder": "", "files": {}}
    try:
        if cache is None:
            from huggingface_hub.constants import HF_HUB_CACHE as cache
        state["cache"] = _real(cache)
        snapshots = Path(cache) / MODEL_CACHE / "snapshots"
        folders = [path for path in snapshots.iterdir() if path.is_dir()] if snapshots.exists() else []
        state["folders"] = sorted(path.name for path in folders)
        if not folders:
            state["kind"] = "empty"
            return state
        times = [path.stat().st_mtime for path in folders]
        if times.count(max(times)) > 1:
            state["kind"] = "ambiguous"
        else:
            state.update(read_model(folders[times.index(max(times))], wanted))
    except Exception:
        state["kind"] = "unreadable"
    return state


def _model_guard(path):
    """Record, inside the kernel, the model folder that the loader itself opens.

    Python reports every file it opens. The guard first opens one control file. A record without it proves nothing.
    """
    return textwrap.dedent(
        """
        def _start_model_record(path):
            import os, sys, threading
            busy = set()
            def seen(event, args):
                if event != "open" or threading.get_ident() in busy:
                    return
                name = str(args[0])
                folder, file = os.path.split(name)
                if file != "config.json" and name != path + ".control":
                    return
                busy.add(threading.get_ident())
                try:
                    saved = os.path.dirname(folder)
                    line = ""
                    if name == path + ".control":
                        line = "control"
                    elif "w" not in str(args[1]) and os.path.basename(saved) == "snapshots" and (
                        os.path.basename(os.path.dirname(saved)) == "%s"
                    ):
                        line = "read " + folder
                    if line:
                        with open(path, "a", encoding="utf-8") as handle:
                            handle.write(line + "\\n")
                finally:
                    busy.discard(threading.get_ident())
            sys.addaudithook(seen)
            open(path + ".control", "w").close()
        _start_model_record(r"%s")
        """
        % (MODEL_CACHE, path)
    ).strip()


def _model_probe(path):
    """After the last cell: the cache the loader used, and whether the exercise holds a loaded model."""
    return textwrap.dedent(
        """
        def _end_model_record(path):
            import sys
            import retrieval
            lines = []
            loader = sys.modules.get("model2vec.persistence.hf")
            if loader is not None:
                lines.append("cache " + str(loader.HF_HUB_CACHE))
            model = retrieval._model
            if type(model).__name__ == "StaticModel" and len(model.embedding):
                lines.append("loaded")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("".join(line + "\\n" for line in lines))
        try:
            _end_model_record(r"%s")
        except Exception:
            pass
        """
        % path
    ).strip()


def host_evidence(session):
    """The hosts one real run used, and the first problem with that record. An unexpected host always comes first."""
    path = Path(session) / "hosts.txt"
    if not path.is_file():
        return [], "no host record"
    lines = path.read_text(encoding="utf-8").splitlines()
    hosts = sorted({line.strip().lower().rstrip(".") for line in lines} - {""})
    outside = [host for host in hosts if host not in (CONTROL_HOST, "localhost", "::1")]
    for host in outside:
        if not any(host == item or host.endswith("." + item) for item in ALLOWED_HOSTS):
            return outside, "unexpected host " + host
    if CONTROL_HOST not in hosts:
        return outside, "the record misses its own control connection"
    return outside, ""


def host_words(hosts):
    """Fixed words for the hosts, so that a printed line never repeats a host name."""
    words = set()
    for host in hosts:
        if host == MODEL_HOST:
            words.add("model")
        elif host.endswith((".hf.co", "." + MODEL_HOST)) or host == "hf.co":
            words.add("storage")
        elif host == "github.com" or host.endswith(".github.com"):
            words.add("project")
        else:
            words.add("unexpected")
    return sorted(words)


MODEL_PROBLEMS = {
    "changed": "MODEL CHANGED, a reviewed model that is not the expected one. It needs a decision",
    "damaged": "a model file is damaged",
    "incomplete": "a model file is missing",
    "unreadable": "a model file cannot be read",
    "unverified": "the model files are not the expected ones, and their source is not verified",
}


def model_evidence(session, before, hosts, wanted=None, reviewed=None):
    """The model copy one real run loaded, and the first problem with that evidence.

    before is model_before() from just before the run. The model host may be missing from the
    record only when the run read the very copy that was already there and was the expected one.
    The model host in the record shows that the run looked for it, not that a download succeeded.
    """
    copy = {"kind": "not-proven", "folder": "", "files": {}}
    path = Path(session) / "model.txt"
    if not path.is_file():
        return copy, "no model record"
    lines = path.read_text(encoding="utf-8").splitlines()
    if "control" not in lines:
        return copy, "the model record misses its own control"
    if before["kind"] in ("unreadable", "ambiguous", "unknown"):
        return copy, "the model cache before the run is not known (" + before["kind"] + ")"
    if {_real(line[6:]) for line in lines if line.startswith("cache ")} != {before["cache"]}:
        return copy, "the loader did not confirm the model cache that was checked"
    read = {_real(line[5:]) for line in lines if line.startswith("read ")}
    if len(read) != 1:
        return copy, "the run read more than one model folder" if read else "the run read no model folder"
    folder = read.pop()
    if os.path.dirname(folder) != os.path.join(before["cache"], os.path.normcase(MODEL_CACHE), "snapshots"):
        return copy, "the run read a model outside the cache that was checked"
    if "loaded" not in lines:
        return copy, "the run did not show a loaded model"
    copy = read_model(folder, wanted, reviewed)
    fetched = MODEL_HOST in hosts
    if copy["kind"] != "expected":
        return copy, MODEL_PROBLEMS[copy["kind"]]
    same = all(before[key] == copy[key] for key in ("kind", "folder", "files"))
    if not fetched and not same:
        return copy, "the run loaded the model but its host is not in the record (before the run: " + before["kind"] + ")"
    return copy, ""


def capture_run(name, session, before, wanted=None, reviewed=None):
    """Everything one reference run proved about its hosts and its model, read as soon as that run ends.

    The result is fixed text. A later run can change the files on disk, but not this text.
    """
    saved = {"run": name, "before": before, "hosts": [], "host_problem": "the evidence could not be read",
             "copy": {"kind": "not-proven", "folder": "", "files": {}}, "model_problem": "the evidence could not be read"}
    try:
        saved["hosts"], saved["host_problem"] = host_evidence(session)
        saved["copy"], saved["model_problem"] = model_evidence(session, before, saved["hosts"], wanted, reviewed)
    except Exception:
        pass
    return json.dumps(saved, sort_keys=True)


def captured_run(name, text):
    """The evidence of one run, from the text that capture_run() made. Anything else proves nothing."""
    try:
        saved = json.loads(text)
        whole = (
            saved["run"] == name
            and all(isinstance(saved[key], str) for key in ("host_problem", "model_problem"))
            and isinstance(saved["hosts"], list)
            and all(isinstance(saved[key][item], str) for key in ("before", "copy") for item in ("kind", "folder"))
            and (saved["model_problem"] or saved["copy"]["kind"] == "expected" and set(saved["copy"]["files"]) == set(MODEL_FILES))
        )
    except Exception:
        whole = False
    if whole:
        return saved
    missing = "no complete evidence was captured when the run ended"
    empty = {"kind": "not-proven", "folder": "", "files": {}}
    return {"run": name, "before": empty, "hosts": [], "host_problem": missing, "copy": empty, "model_problem": missing}


def model_controls():
    """Made-up caches and records. Each problem must be seen, and only a proven model may pass."""
    text = {name: "made up " + name for name in MODEL_FILES}
    wanted = {name: hashlib.sha256(body.encode()).hexdigest() for name, body in text.items()}
    other = {**text, "tokenizer.json": "made up tokenizer.jsoN"}
    reviewed = {"c": {**wanted, "tokenizer.json": hashlib.sha256(other["tokenizer.json"].encode()).hexdigest()}}
    part = {name: body for name, body in text.items() if name != "tokenizer.json"}
    here = [MODEL_HOST]
    host = "the run loaded the model but its host is not in the record (before the run: %s)"
    unknown = MODEL_PROBLEMS["unverified"]
    full = ("control", "read", "cache", "loaded")
    # saved before the run, saved after it, hosts, lines in the record, expected problem
    cases = (
        ({}, {"a": text}, here, full, ""),
        ({"a": text}, {"a": text}, [], full, ""),
        ({"a": text}, {"a": text}, here, full, ""),
        ({"a": part}, {"a": text}, here, full, ""),
        ({}, {"a": text}, [], full, host % "empty"),
        ({"a": part}, {"a": text}, [], full, host % "incomplete"),
        ({"b": text}, {"a": text}, [], full, host % "expected"),
        ({"a": text}, {"a": part}, [], full, MODEL_PROBLEMS["incomplete"]),
        ({"a": other}, {"a": other}, [], full, unknown),
        ({"a": other}, {"a": other}, here, full, unknown),
        ({}, {"a": other}, here, full, unknown),
        ({}, {"c": other}, here, full, MODEL_PROBLEMS["changed"]),
        ({}, {"c": part}, here, full, MODEL_PROBLEMS["incomplete"]),
        ({}, {MODEL_REVISION: other}, here, full, MODEL_PROBLEMS["damaged"]),
        ({"a": text}, {"a": text}, [], (), "no model record"),
        ({"a": text}, {"a": text}, [], full[1:], "the model record misses its own control"),
        ({"a": text}, {"a": text}, [], ("control", "cache", "loaded"), "the run read no model folder"),
        ({"a": text}, {"a": text}, [], full[:2] + full[3:], "the loader did not confirm the model cache that was checked"),
        ({"a": text}, {"a": text}, here, full[:3], "the run did not show a loaded model"),
    )
    notes, good = [], ""
    for number, (saved, later, hosts, lines, expected) in enumerate(cases, 1):
        cache = Path(tempfile.mkdtemp(prefix="part8-model-case-"))
        snapshots = cache / MODEL_CACHE / "snapshots"

        def save(copies):
            if snapshots.exists():
                shutil.rmtree(snapshots)
            for revision, bodies in copies.items():
                (snapshots / revision).mkdir(parents=True)
                for name, body in bodies.items():
                    (snapshots / revision / name).write_text(body, encoding="utf-8")

        save(saved)
        before = model_before(cache, wanted)
        save(later)
        values = {"read": "read " + str(snapshots / list(later)[0]), "cache": "cache " + str(cache)}
        if lines:
            text_lines = "".join(values.get(line, line) + "\n" for line in lines)
            (cache / "model.txt").write_text(text_lines, encoding="utf-8")
        if hosts:
            (cache / "hosts.txt").write_text("\n".join([CONTROL_HOST] + hosts), encoding="utf-8")
        else:
            (cache / "hosts.txt").write_text(CONTROL_HOST, encoding="utf-8")
        kept = capture_run("local", cache, before, wanted, reviewed)
        # What happens to the files after the run must not change what the run proved.
        save({list(later)[0]: other if later[list(later)[0]] == text else text})
        found = captured_run("local", kept)["model_problem"]
        good = kept if number == 1 else good
        if found != expected:
            notes.append("model case " + str(number) + ": " + (found or "accepted"))
    if not captured_run("local", None)["model_problem"] or not captured_run("colab", good)["model_problem"]:
        notes.append("missing evidence was accepted")
    return notes


def host_controls():
    """The check must see a request to another host, and must refuse a record that proves nothing."""
    session = tempfile.mkdtemp(prefix="part8-host-control-")
    other = "model-provider.invalid"
    notebook = load_nb()
    notebook.cells = [
        # The made-up host leads to a stand-in on this computer. Nothing leaves it.
        new_code(
            "import socket\n"
            "_real = socket.getaddrinfo\n"
            "socket.getaddrinfo = lambda host, *args, **kwargs: _real(\n"
            "    '127.0.0.1' if host == '%s' else host, *args, **kwargs)\n" % other
            + _host_guard(str(Path(session) / "hosts.txt"))
            + "\n"
        ),
        new_code(
            "import http.client, http.server, threading\n"
            "class StandIn(http.server.BaseHTTPRequestHandler):\n"
            "    def do_POST(self):\n"
            "        body = ('STAND-IN SAW ' + self.headers['Host'].split(':')[0]).encode()\n"
            "        self.send_response(200)\n"
            "        self.send_header('Content-Length', str(len(body)))\n"
            "        self.end_headers()\n"
            "        self.wfile.write(body)\n"
            "    def log_message(self, *args):\n"
            "        pass\n"
            "server = http.server.HTTPServer(('127.0.0.1', 0), StandIn)\n"
            "threading.Thread(target=server.serve_forever, daemon=True).start()\n"
            "link = http.client.HTTPConnection('%s', server.server_port, timeout=30)\n"
            "link.request('POST', '/v1/chat/completions')\n"
            "print(link.getresponse().read().decode())\n"
            "server.shutdown()\n" % other
        ),
    ]
    notebook = execute(notebook, session)
    notes = []
    if "STAND-IN SAW " + other not in output_text(notebook.cells[1]):
        notes.append("stand-in: " + output_text(notebook.cells[1])[-200:])
    if host_evidence(session) != ([other], "unexpected host " + other):
        notes.append("a request to another host: " + str(host_evidence(session)))
    no_record = "no host record"
    no_control = "the record misses its own control connection"
    cases = (
        (None, no_record),
        ("", no_control),
        ("huggingface.co\n", no_control),
        ("127.0.0.1\n", ""),
        ("127.0.0.1\ngithub.com\n", ""),
        ("127.0.0.1\nHuggingFace.co.\ncdn.hf.co\n", ""),
        ("127.0.0.1\nhuggingface.co.example.invalid\n", "unexpected host huggingface.co.example.invalid"),
        ("127.0.0.1\nhuggingface.co\nmodel-provider.invalid\n", "unexpected host model-provider.invalid"),
        ("127.0.0.1\nnothf.co\n", "unexpected host nothf.co"),
        ("huggingface.co\nmodel-provider.invalid\n", "unexpected host model-provider.invalid"),
    )
    for text, expected in cases:
        folder = Path(tempfile.mkdtemp(prefix="part8-host-case-"))
        if text is not None:
            (folder / "hosts.txt").write_text(text, encoding="utf-8")
        found = host_evidence(folder)[1]
        if found != expected:
            notes.append(repr(text) + ": " + (found or "accepted"))
    return notes


MODEL_OUTCOMES = ("not-proven", "unreadable", "incomplete", "damaged", "unverified", "changed", "expected")


def check_hosts(evidence):
    """The hosts and the model copy the reference runs really used, from the evidence captured when each run ended."""
    bad, model_bad, host_results, model_results = [], [], [], []

    def revision(copy):
        return copy["folder"] if re.fullmatch(r"[0-9a-f]{40}", copy["folder"]) else "no-revision"

    for name in ("local", "colab"):
        run = captured_run(name, evidence.get(name))
        copy, before = run["copy"], run["before"]
        host = "ok" if not run["host_problem"] else "evidence-missing"
        if run["host_problem"].startswith("unexpected host"):
            host = "unexpected-host"
        model = copy["kind"]
        if run["model_problem"] and model == "expected":
            model = "not-proven"
        print("HOSTS " + name + " " + (" ".join(host_words(run["hosts"])) or "none"), flush=True)
        print("HOST RESULT " + name + " " + host, flush=True)
        print("MODEL BEFORE " + name + " " + before["kind"] + " " + revision(before), flush=True)
        print("MODEL LOADED " + name + " " + copy["kind"] + " " + revision(copy), flush=True)
        for file, (size, digest, saved) in sorted(copy["files"].items()):
            print("MODEL FILE " + name + " " + file + " " + str(size) + " " + digest + " " + saved, flush=True)
        print("MODEL RESULT " + name + " " + model, flush=True)
        host_results.append(host)
        model_results.append(model)
        if run["host_problem"]:
            bad.append(name + ": " + run["host_problem"])
        if run["model_problem"]:
            model_bad.append(name + ": " + run["model_problem"])
    notes = ["control: " + note for note in host_controls()]
    model_notes = ["control: " + note for note in model_controls()]
    urls = []
    for path in list((ROOT / "guided").glob("*.py")) + [NOTEBOOK]:
        text = path.read_text(encoding="utf-8")
        for url in re.findall(r"https://[^'\"\s)>]+", text):
            if "github.com" in url or "aiinpracticehub.com" in url:
                continue
            urls.append(url)
    # Two separate results for a reviewer, in fixed words. Only "ok" with "expected" can pass.
    outcome = "ok"
    for word, seen in (
        ("evidence-missing", "evidence-missing" in host_results),
        ("control-failed", notes),
        ("unexpected-address", urls),
        ("unexpected-host", "unexpected-host" in host_results),
    ):
        outcome = word if seen else outcome
    print("HOST OUTCOME " + outcome, flush=True)
    model_results += ["not-proven"] if model_notes else []
    print("MODEL OUTCOME " + min(model_results, key=MODEL_OUTCOMES.index), flush=True)
    bad += model_bad + notes + model_notes
    record(13, "hosts and zero model requests", not bad and not urls, ", ".join(bad + urls))


def check_printed(notebook):
    if notebook is None:
        record(6, "printed text", False, "no local run")
        return
    text = combined(notebook)
    needed = [
        "Project ready:",
        "9414fbb",
        "Ready. Continue with Part 1.",
        "['return-policy.md']",
        WHAT_23,
        WHAT_24,
        "The index holds one embedding",
        "The first search used an index",
        "**Stop point 1.**",
        "Part 2 needs no API key.",
        "**Stop point 2.**",
        "**Your session summary**",
        "elapsed",
        "Estimated active learning time:",
        "return-policy#6",
        "0.620",
        "0.521",
        "0.455",
    ]
    missing = [item for item in needed if item not in text]
    problems = [found for found in (count_problem(notebook, name) for name in COUNTS) if found]
    problems += [found for found in (level_problem(notebook, "Complete"),) if found]
    record(6, "printed text", not missing and not problems, "; ".join(problems + ["missing " + " | ".join(missing)]))


def check_html(executed_path):
    if not EXPORTER.exists():
        record(22, "html export", False, "exporter missing")
        return
    spec = importlib.util.spec_from_file_location("hub_export_html", EXPORTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    folder = Path(tempfile.mkdtemp(prefix="part8-html-"))
    counts = []
    for theme in ("light", "dark"):
        target = folder / ("part8-" + theme + ".html")
        module.export_html(executed_path, target, theme)
        html = target.read_text(encoding="utf-8")
        counts.append((html.count('id="hub-reading-width"'), html.count('alt="Logo"')))
    ok = counts == [(1, 1), (1, 1)]
    record(22, "html reading width and one logo", ok, str(counts))


def _summary_line(text, label):
    for line in text.splitlines():
        if line.startswith(label):
            return line
    return ""


def _started_clock(text):
    line = _summary_line(text, "Started:")
    if "Finished:" not in line:
        return ""
    return line.split("Finished:")[0].strip()


def _span_seconds(line):
    """Seconds in a Time-to line. The summary now shows whole hours and minutes."""
    value = line.split(":", 1)[-1].strip()
    value = value.split(",", 1)[0].replace("elapsed", "").strip()
    if not value or value == "not reached" or ":" not in value:
        return None
    hours, minutes = value.split(":", 1)
    return int(hours) * 3600 + int(minutes) * 60


def _write_log(session, events):
    path = Path(session) / "part8_pilot_log.json"
    path.write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")


def _read_log(session):
    path = Path(session) / "part8_pilot_log.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def check_session_reruns():
    """R1 and R4 share one kernel: a full run, then the two reruns."""
    new_sentence = "A later sentence about the snapshot."
    new_prediction = "A later prediction about the old index."
    kept_prediction = "The rebuilt index can return the new rule."
    first_sentence = "It holds one embedding per chunk, made when I ran Step 1.1."
    try:
        session = tempfile.mkdtemp(prefix="part8-r1-")
        notebook = prepare(session, "local")
        captured = {}

        def between(nb, run):
            finish_index = find_cell(nb, "finish()")
            captured["before"] = output_text(nb.cells[finish_index])
            cell12 = find_cell(nb, "checkpoint(1, snapshot)")
            cell19 = find_cell(nb, "show_hits(index, texts, search(index, holiday_question), prediction_1)")
            nb.cells[cell12].source = (
                'snapshot = "' + new_sentence + '"\ncheckpoint(1, snapshot)\n'
            )
            nb.cells[cell19].source = (
                'holiday_question = "Can I return a holiday gift in January?"\n'
                "show_hits(index, texts, search(index, holiday_question), "
                '"' + new_prediction + '")\n'
            )
            run([cell12, cell19, finish_index])
            captured["after_r1"] = output_text(nb.cells[finish_index])
            run([find_cell(nb, "get_project()"), finish_index])
            captured["after_r4"] = output_text(nb.cells[finish_index])
            captured["level_r4"] = level_problem(nb, "Complete")

        execute(notebook, session, between=between)
        before = captured.get("before", "")
        after = captured.get("after_r1", "")
        time_before = _summary_line(before, "Time to stop point 1:")
        time_after = _summary_line(after, "Time to stop point 1:")
        r1_ok = (
            "Step 2.3: " + new_prediction in after
            and "Step 2.4: " + kept_prediction in after
            and "Stop point 1: " + new_sentence in after
            and time_before
            and time_before == time_after
            and "not reached" not in time_before
        )
        record(
            "R1",
            "rerun keeps the new sentence and prediction",
            r1_ok,
            "before " + time_before + "\nafter " + time_after + "\n" + after[-500:],
        )
        later = captured.get("after_r4", "")
        events = _read_log(session)
        sessions = {event.get("session") for event in events}
        sentences = [
            event.get("sentence")
            for event in events
            if event.get("event") == "stop_point" and event.get("number") == 1
        ]
        started_before = _started_clock(before)
        r4_ok = (
            started_before
            and started_before == _started_clock(later)
            and captured.get("level_r4") == ""
            and time_before == _summary_line(later, "Time to stop point 1:")
            and "Step 2.3: " + new_prediction in later
            and "Step 2.4: " + kept_prediction in later
            and "Stop point 1: " + new_sentence in later
            and sessions
            and None not in sessions
            and len(sessions) == 1
            and all(event.get("session") for event in events)
            and sum(1 for event in events if event.get("event") == "setup") >= 2
            and sentences
            and sentences[0] == first_sentence
            and sentences[-1] == new_sentence
        )
        record(
            "R4",
            "rerunning Step 0.1 does not reset the summary",
            r4_ok,
            captured.get("level_r4", "status: no summary was captured") + " started " + started_before + " -> " + _started_clock(later) + " sessions " + str(sessions),
        )
    except Exception as exc:
        record("R1", "rerun keeps the new sentence and prediction", False, str(exc))
        record("R4", "rerunning Step 0.1 does not reset the summary", False, str(exc))


def check_second_session():
    """R2. A prior complete session must not leak into a new Part 0 run."""
    try:
        session = tempfile.mkdtemp(prefix="part8-r2-")
        prior = [
            {
                "event": "setup",
                "time": "2020-01-01T09:00:00",
                "session": "earlier-session",
                "project_commit": SOURCE,
                "exercise_commit": "earlier",
            },
            {"event": "ready", "time": "2020-01-01T09:01:00", "session": "earlier-session"},
            {
                "event": "stop_point",
                "time": "2020-01-01T09:03:00",
                "session": "earlier-session",
                "number": 1,
                "sentence": "Old stop sentence one.",
            },
            {
                "event": "prediction",
                "time": "2020-01-01T09:04:00",
                "session": "earlier-session",
                "step": "2.3",
                "text": "Old prediction one.",
            },
            {
                "event": "prediction",
                "time": "2020-01-01T09:05:00",
                "session": "earlier-session",
                "step": "2.4",
                "text": "Old prediction two.",
            },
            {
                "event": "stop_point",
                "time": "2020-01-01T09:06:00",
                "session": "earlier-session",
                "number": 2,
                "sentence": "Old stop sentence two.",
            },
            {
                "event": "finish",
                "time": "2020-01-01T09:07:00",
                "session": "earlier-session",
                "level": "Complete",
            },
        ]
        _write_log(session, prior)
        notebook = prepare(session, "local", fills=False)
        finish_index = find_cell(notebook, "finish()")
        notebook = execute(notebook, session, indexes=part_indexes(0) + [finish_index])
        text = output_text(notebook.cells[finish_index])
        ready = _summary_line(text, "Time to Ready:")
        events = _read_log(session)
        kept = [event for event in events if event.get("session") == "earlier-session"]
        ok = (
            "Execution level: Not yet at Index built" in text.splitlines()
            and date.today().isoformat() in _started_clock(text)
            and "2020-01-01" not in text
            and "Old stop sentence" not in text
            and "Old prediction" not in text
            and "Execution level: Complete" not in text
            and "Time to stop point 1: not reached" in text.splitlines()
            and "Time to stop point 2: not reached" in text.splitlines()
            and "- Step 2.3: not reached" in text.splitlines()
            and "- Step 2.4: not reached" in text.splitlines()
            and "- Stop point 1: not reached" in text.splitlines()
            and "- Stop point 2: not reached" in text.splitlines()
            and ready
            and not ready.endswith("not reached")
            and len(kept) == len(prior)
        )
        record("R2", "second session starts clean", ok, text[-700:])
    except Exception as exc:
        record("R2", "second session starts clean", False, str(exc))


def check_restart_continues_session():
    """R3. restart_needed keeps the session, and Ready counts from the first setup."""
    try:
        session = tempfile.mkdtemp(prefix="part8-r3-")
        start = (datetime.now() - timedelta(minutes=10)).replace(microsecond=0)
        session_id = "restart-session"
        _write_log(
            session,
            [
                {
                    "event": "setup",
                    "time": start.isoformat(timespec="seconds"),
                    "session": session_id,
                    "project_commit": SOURCE,
                    "exercise_commit": "before-restart",
                },
                {
                    "event": "restart_needed",
                    "time": (start + timedelta(seconds=30)).isoformat(timespec="seconds"),
                    "session": session_id,
                    "numpy": "2.4.6",
                },
            ],
        )
        notebook = prepare(session, "local", fills=False)
        finish_index = find_cell(notebook, "finish()")
        notebook = execute(notebook, session, indexes=part_indexes(0) + [finish_index])
        text = output_text(notebook.cells[finish_index])
        elapsed = _span_seconds(_summary_line(text, "Time to Ready:"))
        events = _read_log(session)
        setups = [event for event in events if event.get("event") == "setup"]
        ok = (
            elapsed is not None
            and elapsed >= 9 * 60
            and len(setups) >= 2
            and all(event.get("session") == session_id for event in events)
            and "Execution level: Not yet at Index built" in text.splitlines()
        )
        record(
            "R3",
            "Part 0 restart continues the session",
            ok,
            _summary_line(text, "Time to Ready:") + " setups " + str(len(setups)),
        )
    except Exception as exc:
        record("R3", "Part 0 restart continues the session", False, str(exc))


def check_details_new_session():
    """R5. A problem from an earlier session stays out of show_details()."""
    try:
        session = tempfile.mkdtemp(prefix="part8-r5-")
        _write_log(
            session,
            [
                {
                    "event": "problem",
                    "time": "2020-01-01T09:00:00",
                    "session": "earlier-session",
                    "message": "Old problem.",
                    "detail": "Old problem detail that must stay hidden.",
                }
            ],
        )
        notebook = load_nb()
        notebook.cells = [
            new_code(
                "from guided.setup import show_details\nshow_details()\n"
            )
        ]
        notebook = execute(notebook, session)
        text = output_text(notebook.cells[0])
        lines = [line for line in text.splitlines() if line.strip()]
        ok = (
            lines
            and "No problem has been recorded in this session." in lines
            and lines[-1] == CONTACT
            and lines.count(CONTACT) == 1
            and "Old problem" not in text
        )
        record("R5", "show_details ignores an earlier session", ok, text)
    except Exception as exc:
        record("R5", "show_details ignores an earlier session", False, str(exc))


def check_summary_wording(notebook, executed_path):
    """R6. Heading, no feedback-form phrase, and one summary line per row in HTML."""
    try:
        files = list((ROOT / "guided").glob("*.py")) + [NOTEBOOK]
        blob = "\n".join(path.read_text(encoding="utf-8") for path in files)
        output = combined(notebook) if notebook is not None else ""
        fenced = re.search(
            r"\*\*Your session summary\*\*\n\n```\n"
            r"Execution level: .+\n"
            r"Started: .+\n"
            r"Time to Ready: .+ elapsed.*\n"
            r"Time to stop point 1: .+ elapsed.*\n"
            r"Time to stop point 2: .+ elapsed.*\n"
            r"Estimated active learning time: .+\n"
            r"```",
            output,
        )
        absent = "feedback form" not in blob.lower() and "feedback form" not in output.lower()
        html_ok = False
        if executed_path is None:
            html_detail = "no executed notebook"
        elif not EXPORTER.exists():
            html_detail = "needs tools/export_html.py"
        else:
            html_detail = ""
        if executed_path is not None and EXPORTER.exists():
            spec = importlib.util.spec_from_file_location("hub_export_html_r6", EXPORTER)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            folder = Path(tempfile.mkdtemp(prefix="part8-r6-"))
            html_pattern = re.compile(
                r"<pre><code>Execution level: .+\n"
                r"Started: .+\n"
                r"Time to Ready: .+ elapsed.*\n"
                r"Time to stop point 1: .+ elapsed.*\n"
                r"Time to stop point 2: .+ elapsed.*\n"
                r"Estimated active learning time: .+\n"
                r"</code></pre>"
            )
            misses = []
            for theme in ("light", "dark"):
                target = folder / ("part8-" + theme + ".html")
                module.export_html(executed_path, target, theme)
                html = target.read_text(encoding="utf-8").replace("\r\n", "\n")
                if (
                    "<strong>Your session summary</strong>" not in html
                    or "feedback form" in html.lower()
                    or not html_pattern.search(html)
                ):
                    misses.append(theme)
            html_ok = not misses
            html_detail = "misses " + ", ".join(misses)
        ok = bool(fenced) and absent and html_ok and "Your session summary" in blob
        record(
            "R6",
            "session summary heading and one line each",
            ok,
            html_detail if not ok else "",
        )
    except Exception as exc:
        record("R6", "session summary heading and one line each", False, str(exc))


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


def _summary_field(text, label):
    return _summary_line(text, label)


def _minutes_of(line):
    seconds = _span_seconds(line)
    if seconds is None:
        return None
    return seconds // 60


def _stamp(moment):
    return moment.replace(microsecond=0).isoformat(timespec="seconds")


def _fresh_summary(session, code):
    """Run one new interpreter. A new kernel is a new process."""
    script = textwrap.dedent(code)
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PART8_GUIDED_SESSION_DIR": str(session), "PYTHONUTF8": "1"},
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "kernel failed").strip().splitlines()
        return "", detail[-1] if detail else "kernel failed"
    return result.stdout, ""


def check_restart_window():
    """T1 and T2. The restart continues the session only under 30 minutes."""
    try:
        recent = tempfile.mkdtemp(prefix="part8-t1-")
        start = (datetime.now() - timedelta(minutes=6)).replace(microsecond=0)
        kept = "kept-session"
        _write_log(
            recent,
            [
                {
                    "event": "setup",
                    "time": _stamp(start),
                    "session": kept,
                    "project_commit": SOURCE,
                    "exercise_commit": "before",
                },
                {
                    "event": "restart_needed",
                    "time": _stamp(start + timedelta(minutes=1)),
                    "session": kept,
                    "numpy": "2.4.6",
                },
            ],
        )
        text, error = _fresh_summary(
            recent,
            """
            import os
            import guided.setup as setup
            import guided.checks as checks
            shown = []
            checks.show_markdown = lambda text: shown.append(text)
            session = setup.current_session()
            setup.log_event("ready")
            checks.finish()
            print("SESSION " + session)
            print("SUMMARY")
            print("\\n".join(shown))
            """,
        )
        ready = _summary_field(text, "Time to Ready:")
        events = _read_log(recent)
        t1 = (
            not error
            and "SESSION " + kept in text
            and events
            and all(event.get("session") == kept for event in events)
            and _minutes_of(ready) is not None
            and _minutes_of(ready) >= 5
            and "elapsed" in ready
        )
        record(
            "T1",
            "restart within 30 minutes continues the session",
            t1,
            error or ready,
        )
    except Exception as exc:
        record("T1", "restart within 30 minutes continues the session", False, str(exc).splitlines()[0])

    try:
        closed = tempfile.mkdtemp(prefix="part8-t2-")
        old = "old-session"
        _write_log(
            closed,
            [
                {
                    "event": "setup",
                    "time": _stamp(datetime.now() - timedelta(hours=10)),
                    "session": old,
                    "project_commit": SOURCE,
                    "exercise_commit": "old",
                },
                {
                    "event": "restart_needed",
                    "time": _stamp(datetime.now() - timedelta(minutes=31)),
                    "session": old,
                    "numpy": "2.4.6",
                },
            ],
        )
        text, error = _fresh_summary(
            closed,
            """
            import guided.setup as setup
            import guided.checks as checks
            shown = []
            checks.show_markdown = lambda text: shown.append(text)
            session = setup.current_session()
            setup.log_event("setup", project_commit="new", exercise_commit="new")
            checks.finish()
            print("SESSION " + session)
            print("SUMMARY")
            print("\\n".join(shown))
            """,
        )
        today = date.today().isoformat()
        lines = text.splitlines()
        t2 = (
            not error
            and "SESSION " + old not in text
            and "SESSION " in text
            and today in _started_clock(text)
            and "Time to Ready: not reached" in lines
            and "Time to stop point 1: not reached" in lines
            and "Time to stop point 2: not reached" in lines
            and any(event.get("session") == old for event in _read_log(closed))
        )
        record("T2", "restart after 30 minutes is a new session", t2, error or text[-500:])
    except Exception as exc:
        record("T2", "restart after 30 minutes is a new session", False, str(exc).splitlines()[0])


def _prepared_summary(events):
    """finish() for one prepared log. The session id is this process's new session."""
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part8-prepared-")
    previous = os.environ.get("PART8_GUIDED_SESSION_DIR")
    os.environ["PART8_GUIDED_SESSION_DIR"] = session
    # A different folder does not reuse an id cached for another folder.
    sid = setup.current_session()
    prepared = []
    for event in events:
        item = dict(event)
        item["session"] = sid
        prepared.append(item)
    _write_log(session, prepared)
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish()
        first = "\n".join(shown)
        shown.clear()
        checks.finish()
        second = "\n".join(shown)
    finally:
        checks.show_markdown = real
        if previous is None:
            os.environ.pop("PART8_GUIDED_SESSION_DIR", None)
        else:
            os.environ["PART8_GUIDED_SESSION_DIR"] = previous
    return first, second


def _time_lines(text):
    labels = (
        "Time to Ready:",
        "Time to stop point 1:",
        "Time to stop point 2:",
        "Estimated active learning time:",
    )
    return [_summary_field(text, label) for label in labels]


def check_break_rules():
    """T3 to T7. Elapsed time keeps a gap. The estimate leaves a long gap out."""
    try:
        base = datetime.now().replace(microsecond=0)
        gap = [
            {"event": "setup", "time": _stamp(base - timedelta(minutes=25))},
            {"event": "ready", "time": _stamp(base - timedelta(minutes=24))},
            {"event": "stop_point", "number": 1, "sentence": "snapshot", "time": _stamp(base - timedelta(minutes=20))},
            {"event": "stop_point", "number": 2, "sentence": "rebuilt", "time": _stamp(base)},
        ]
        first, _second = _prepared_summary(gap)
        stop1 = _summary_field(first, "Time to stop point 1:")
        stop2 = _summary_field(first, "Time to stop point 2:")
        closing = _summary_field(first, "Estimated active learning time:")
        t3 = (
            stop2.endswith("0:25 elapsed, estimated active 0:05")
            and "estimated active" not in stop1
            and closing.endswith("0:05 (1 break of 0:20 in total left out)")
        )
        record("T3", "a 20 minute gap is elapsed and not active time", t3, stop2 + " | " + closing)

        short, _again = _prepared_summary(
            [
                {"event": "setup", "time": _stamp(base - timedelta(minutes=10))},
                {"event": "stop_point", "number": 1, "sentence": "short", "time": _stamp(base)},
            ]
        )
        short_line = _summary_field(short, "Time to stop point 1:")
        short_close = _summary_field(short, "Estimated active learning time:")
        t4 = short_line.endswith("0:10 elapsed") and "estimated active" not in short_line and short_close.endswith("(no break left out)")
        record("T4", "a 10 minute gap leaves nothing out", t4, short_line + " | " + short_close)

        before, _unused = _prepared_summary(
            [
                {"event": "setup", "time": _stamp(base - timedelta(minutes=10))},
                {"event": "stop_point", "number": 1, "sentence": "before", "time": _stamp(base)},
            ]
        )
        after, _unused = _prepared_summary(
            [
                {"event": "setup", "time": _stamp(base - timedelta(minutes=30))},
                {"event": "stop_point", "number": 1, "sentence": "before", "time": _stamp(base - timedelta(minutes=20))},
                {"event": "stop_point", "number": 2, "sentence": "after the gap", "time": _stamp(base)},
            ]
        )
        same = _summary_field(before, "Time to stop point 1:")
        later = _summary_field(after, "Time to stop point 1:")
        record(
            "T5",
            "a point before a gap keeps its time",
            same == later and same.endswith("0:10 elapsed"),
            same + " | " + later,
        )

        labeled = _time_lines(first)
        t6 = all(line and ("elapsed" in line or "estimated" in line.lower()) for line in labeled)
        record("T6", "summary times are labeled elapsed or estimated", t6, " | ".join(labeled))

        moment = datetime.now().replace(microsecond=0)
        long_first, long_second = _prepared_summary(
            [
                {"event": "setup", "time": _stamp(moment - timedelta(hours=2, minutes=20))},
                {"event": "ready", "time": _stamp(moment - timedelta(hours=2, minutes=10))},
                {
                    "event": "stop_point",
                    "number": 2,
                    "sentence": "done",
                    "time": _stamp(moment - timedelta(hours=2, minutes=2)),
                },
            ]
        )
        expected = "Estimated active learning time: 0:18 (1 break of 2:02 in total left out)"
        t7 = (
            _summary_field(long_first, "Estimated active learning time:") == expected
            and _summary_field(long_second, "Estimated active learning time:") == expected
            and _time_lines(long_first) == _time_lines(long_second)
        )
        record(
            "T7",
            "finish twice leaves out the trailing break",
            t7,
            _summary_field(long_first, "Estimated active learning time:")
            + " / "
            + _summary_field(long_second, "Estimated active learning time:"),
        )

        plural, _rest = _prepared_summary(
            [
                {"event": "setup", "time": _stamp(base - timedelta(minutes=40))},
                {"event": "ready", "time": _stamp(base - timedelta(minutes=20))},
                {"event": "stop_point", "number": 1, "sentence": "two", "time": _stamp(base)},
            ]
        )
        plural_line = _summary_field(plural, "Estimated active learning time:")
        record(
            "T3b",
            "more than one break says breaks",
            "2 breaks of 0:40" in plural_line,
            plural_line,
        )
    except Exception as exc:
        line = str(exc).splitlines()[0]
        for number, name in (
            ("T3", "a 20 minute gap is elapsed and not active time"),
            ("T4", "a 10 minute gap leaves nothing out"),
            ("T5", "a point before a gap keeps its time"),
            ("T6", "summary times are labeled elapsed or estimated"),
            ("T7", "finish twice leaves out the trailing break"),
            ("T3b", "more than one break says breaks"),
        ):
            if not any(item[0] == number for item in RESULTS):
                record(number, name, False, line)


def _portable_names():
    """Names a path on this computer would carry. USERNAME is empty on macOS and Linux."""
    names = []
    for name in (os.environ.get("USERNAME", ""), os.environ.get("USER", ""), Path.home().name):
        if name and name not in names:
            names.append(name)
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    if user and user not in names:
        names.append(user)
    return [name for name in names if len(name) > 3]


def check_portable():
    """Tracked files must not carry this computer's user name or a drive path."""
    names = _portable_names()
    listed = _git(ROOT.parents[1], ["git", "ls-files"])
    if listed.returncode != 0:
        record("V3", "portable files", False, "git ls-files failed")
        return
    bad = []
    slash = chr(92)
    drive = re.compile("(?<![A-Za-z])[A-Za-z]:(?:" + re.escape(slash) + "|/)")
    for line in listed.stdout.splitlines():
        rel = line.strip().replace("\\", "/")
        if not rel.startswith("rag/part8/") and not rel.startswith("tools/"):
            continue
        path = ROOT.parents[1] / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if rel == "rag/part8/tests/verify_guided.py":
            # The verifier's own regular expressions use backslash escapes. They are not paths.
            visible = text
        else:
            visible = text
        # Built in pieces so this file does not contain the path it rejects.
        absolute = "C:" + slash + "Important"
        forwarded = "C:" + "/" + "Important"
        if absolute in text or forwarded in text:
            bad.append(rel + " absolute")
        if drive.search(text):
            bad.append(rel + " drive")
        for name in names:
            if re.search("(?<![A-Za-z0-9])" + re.escape(name) + "(?![A-Za-z0-9])", visible):
                bad.append(rel + " user")
                break
    record("V3", "portable files", not bad, " ".join(bad))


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


STATUS_PROBLEM = (
    "We couldn't check the project files in %s. Leave the folder as it is and run Step 0.1 again. "
    "If the problem continues, keep this message and contact us."
)
WRONG_COPY = "The project folder %s is not the expected copy. Rename or remove that folder. Then run Step 0.1 again."
PROJECT_STATUS_SCRIPT = r'''
import contextlib, hashlib, io, json, os, subprocess, sys
from pathlib import Path
import guided.setup as setup

folder = Path(sys.argv[1])
real_run = subprocess.run


def git(*args):
    return real_run(["git", "-C", str(folder), "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                     "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
                    capture_output=True, text=True, check=True).stdout.strip()


folder.mkdir(parents=True)
git("init", "-q")
(folder / "part5").mkdir()
(folder / "part5" / "a.txt").write_text("one\n", encoding="utf-8")
git("add", "."); git("commit", "-q", "-m", "one")
wanted = git("rev-parse", "HEAD")
git("commit", "-q", "--allow-empty", "-m", "two")
other = git("rev-parse", "HEAD")
git("checkout", "-q", "--detach", wanted)
setup.SOURCE_COMMIT = wanted
setup.project_dir = lambda: folder
fault = {}


def faulty(args, *rest, **named):
    words = [str(word) for word in args] if isinstance(args, (list, tuple)) else []
    for name, (code, out, err) in fault.items():
        if name in words and str(folder) in words:
            return subprocess.CompletedProcess(args, code, out, err)
    return real_run(args, *rest, **named)


subprocess.run = faulty


def files():
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def step(name):
    before, out = files(), io.StringIO()
    stopped = ""
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            setup.get_project()
        except BaseException as problem:
            stopped = type(problem).__name__ + " " + str(problem)
    print("CASE " + json.dumps({"name": name, "text": out.getvalue() + "\n" + stopped, "stopped": bool(stopped),
                                "fetched": bool(setup._fetched), "same": files() == before}))


step("clean")
for name, faults in (
    ("status fails, no text", {"status": (128, "", "")}),
    ("status fails, message", {"status": (128, "", "fatal: fixture message")}),
    ("status fails, partial list", {"status": (1, " M part5/a.txt\n", "")}),
    ("commit check fails, no text", {"rev-parse": (128, "", "")}),
    ("commit check fails, right commit", {"rev-parse": (1, wanted + "\n", "fatal: fixture message")}),
):
    fault.update(faults); step(name); fault.clear(); step("again after " + name)
index = folder / ".git" / "index"
kept = index.read_bytes()
index.write_bytes(b"broken"); step("broken index"); index.write_bytes(kept); step("again after broken index")
text = folder / "part5" / "a.txt"
# Another length. After a same-second change of equal length, git status may rewrite its own index.
text.write_text("changed\n", encoding="utf-8"); step("changed file")
text.write_text("one\n", encoding="utf-8"); git("status", "--porcelain"); step("again after changed file")
# The same length, with a file time that Git has not recorded.
earlier = text.stat().st_mtime - 10
text.write_text("two\n", encoding="utf-8"); os.utime(text, (earlier, earlier)); step("changed file, same length")
text.write_text("one\n", encoding="utf-8"); git("status", "--porcelain"); step("again after changed file, same length")
(folder / "part5" / "b.txt").write_text("new\n", encoding="utf-8"); step("extra file"); (folder / "part5" / "b.txt").unlink()
git("checkout", "-q", "--detach", other); step("other commit")
'''


def check_project_status():
    """Step 0.1 keeps three results apart: ready, wrong copy, and a check that could not finish."""
    with tempfile.TemporaryDirectory(prefix="project status ", ignore_cleanup_errors=True) as home:
        folder = Path(home) / "fixture"
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        env["PART8_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
        done = subprocess.run([sys.executable, "-c", PROJECT_STATUS_SCRIPT, str(folder)], cwd=home, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        rows = [json.loads(line[5:]) for line in done.stdout.splitlines() if line.startswith("CASE ")]
        shown = str(folder)
    if done.returncode != 0 or len(rows) != 19:
        return False, "%d of 19 cases, exit %d: %s" % (len(rows), done.returncode, "; ".join(done.stderr.strip().splitlines()[-1:]))
    wrong = {"changed file", "changed file, same length", "extra file", "other commit"}
    problems = []
    for row in rows:
        name, text = row["name"], " ".join(row["text"].split())
        ready = name == "clean" or name.startswith("again after ")
        counts = (text.count("Project ready:"), text.count(WRONG_COPY % shown), text.count(STATUS_PROBLEM % shown))
        expected = (1, 0, 0) if ready else (0, 1, 0) if name in wrong else (0, 0, 1)
        found = tuple(min(1, count) for count in counts)
        if found != expected or row["stopped"] == ready or row["fetched"] != ready or not row["same"]:
            problems.append(name)
    return not problems, "wrong result: " + "; ".join(problems) if problems else "19 cases"


KEPT_NUMPY = (
    "**NumPy 2.4.6 is already available in Colab. We tested this version with the exercise. "
    "You can continue without restarting.**"
)
NUMPY_ROUTES_SCRIPT = r'''
import importlib, importlib.metadata as metadata, json, subprocess, sys, types
from pathlib import Path

home = Path(sys.argv[1])
(home / "part5").mkdir(parents=True)
pins = {"model2vec": "0.10.0", "numpy": "2.5.4", "openai": "3.29.0", "python-dotenv": "1.2.4"}
source = "".join(name + "==" + version + "\n" for name, version in pins.items())
(home / "part5" / "requirements.txt").write_text(source, encoding="utf-8")
metadata.distributions = lambda **named: [types.SimpleNamespace(version=item) for item in versions.get(named["name"], [])]
metadata.version = lambda name: versions[name][0]


def pip(args, *rest, **named):
    words = [str(word) for word in args]
    assert words[1:4] == ["-m", "pip", "install"], words
    calls.append(" -c " in " ".join(words))
    if "-r" in words:
        for line in Path(words[words.index("-r") + 1]).read_text(encoding="utf-8").splitlines():
            name, version = line.split("==")
            versions[name] = [version]
    return subprocess.CompletedProcess(args, 0, "", "")


subprocess.run = pip
for case, colab, python, installed, loaded, tokenizers in (
    ("kept, loaded", True, (3, 13, 18), "2.4.6", "2.4.6", "0.23.3"),
    ("kept, not loaded", True, (3, 13, 18), "2.4.6", None, "0.23.3"),
    ("another NumPy", True, (3, 13, 18), "2.4.7", "2.4.7", "0.23.3"),
    ("another tokenizers", True, (3, 13, 18), "2.4.6", "2.4.6", "0.24.0"),
    ("another Python", True, (3, 12, 13), "2.4.6", "2.4.6", "0.23.3"),
    ("own computer", False, (3, 13, 18), "2.4.6", None, "0.23.3"),
):
    versions = {"numpy": [installed], "tokenizers": [tokenizers]}
    calls, shown = [], []
    for name in [name for name in sys.modules if name.split(".")[0] in ("guided", "numpy")]:
        del sys.modules[name]
    if loaded:
        sys.modules["numpy"] = types.ModuleType("numpy")
        sys.modules["numpy"].__version__ = loaded
    setup = importlib.import_module("guided.setup")
    setup.sys = types.SimpleNamespace(modules=sys.modules, executable=sys.executable, path=sys.path, prefix="venv",
                                      base_prefix="base", version_info=(*python, "final", 0))
    setup.project_dir = lambda: home
    setup.in_colab = lambda colab=colab: colab
    setup.show_plain = setup.show_markdown = lambda text: shown.append(str(text))
    setup.mark_for_tests(fetched=True)

    def stopped(call):
        try:
            call()
        except setup.GuidedStop as problem:
            return str(problem)
        return ""

    setup.show_requirements()
    message = stopped(setup.install_requirements)
    later = stopped(setup.require_ready)
    end = versions["numpy"][0]
    versions["numpy"] = ["2.0.0"]
    print("CASE " + json.dumps({"name": case, "shown": shown, "message": message, "later": later, "numpy": end,
                                "held": calls, "changed": stopped(setup.require_ready),
                                "source": (home / "part5" / "requirements.txt").read_text(encoding="utf-8") == source}))
'''


def check_numpy_routes():
    """The tested Colab versions stay without a restart. Every other state uses the project's pin. Versions and pip are simulated."""
    with tempfile.TemporaryDirectory(prefix="numpy routes ", ignore_cleanup_errors=True) as home:
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        env["PART8_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
        done = subprocess.run([sys.executable, "-c", NUMPY_ROUTES_SCRIPT, str(Path(home) / "project")], cwd=home, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        rows = [json.loads(line[5:]) for line in done.stdout.splitlines() if line.startswith("CASE ")]
    if done.returncode != 0 or len(rows) != 6:
        return False, "%d of 6 cases, exit %d: %s" % (len(rows), done.returncode, "; ".join(done.stderr.strip().splitlines()[-1:]))
    problems = []
    for row in rows:
        kept, restart = row["name"].startswith("kept"), row["name"].startswith("another")
        wanted = "2.4.6" if kept else "2.5.4"
        ready = [place for place, text in enumerate(row["shown"]) if text.startswith("Ready.")]
        lines = [place for place, text in enumerate(row["shown"]) if text == KEPT_NUMPY]
        good = (
            row["numpy"] == wanted
            and "| `numpy` | %s |" % wanted in row["shown"][0]
            and row["held"] == [kept, kept]
            and row["source"]
            and row["changed"]
            and ((RESTART_STOP in row["message"] and row["later"] and not ready) if restart
                 else (not row["message"] and not row["later"] and len(ready) == 1))
            and (len(lines) == 1 and lines[0] == ready[0] - 1 if kept else not lines)
        )
        if not good:
            problems.append(row["name"])
    return not problems, "wrong result: " + "; ".join(problems) if problems else "6 states, versions and pip simulated"


INSTALL_FAILED = "The install did not finish. Check your internet connection. Then run Step 0.2 again."
VERSION_WRONG = (
    "The install finished, but a package version is not the one this exercise needs. Run Step 0.2 again. "
    "If the problem continues, keep this message and contact us."
)
INSTALL_STOPS_SCRIPT = r'''
import importlib, importlib.metadata as metadata, json, subprocess, sys, types
from pathlib import Path

home = Path(sys.argv[1])
(home / "part5").mkdir(parents=True)
pins = {"model2vec": "0.10.0", "numpy": "2.5.4", "openai": "3.29.0", "python-dotenv": "1.2.4"}
source = "".join(name + "==" + version + "\n" for name, version in pins.items())
(home / "part5" / "requirements.txt").write_text(source, encoding="utf-8")
metadata.distributions = lambda **named: [types.SimpleNamespace(version=item) for item in versions.get(named["name"], [])]
metadata.version = lambda name: versions[name][0]


def pip(args, *rest, **named):
    words = [str(word) for word in args]
    assert words[1:4] == ["-m", "pip", "install"], words
    calls.append(" -c " in " ".join(words))
    if "-r" in words:
        for line in Path(words[words.index("-r") + 1]).read_text(encoding="utf-8").splitlines():
            name, version = line.split("==")
            versions[name] = [version]
    versions.update(wrong)
    failed = fails == len(calls)
    return subprocess.CompletedProcess(args, int(failed), "", "pip output" if failed else "")


subprocess.run = pip
for case, colab, fails, wrong in (
    ("Colab, tokenizers wrong", True, 0, {"tokenizers": ["0.24.0"]}),
    ("Colab, NumPy wrong", True, 0, {"numpy": ["2.4.9"]}),
    ("project pin, NumPy wrong", False, 0, {"numpy": ["2.4.9"]}),
    ("first install fails", True, 1, {}),
    ("second install fails", True, 2, {}),
):
    loaded, python = None, (3, 13, 18)
    versions = {"numpy": ["2.4.6"], "tokenizers": ["0.23.3"]}
    calls, shown = [], []
    for name in [name for name in sys.modules if name.split(".")[0] in ("guided", "numpy")]:
        del sys.modules[name]
    if loaded:
        sys.modules["numpy"] = types.ModuleType("numpy")
        sys.modules["numpy"].__version__ = loaded
    setup = importlib.import_module("guided.setup")
    setup.sys = types.SimpleNamespace(modules=sys.modules, executable=sys.executable, path=sys.path, prefix="venv",
                                      base_prefix="base", version_info=(*python, "final", 0))
    setup.project_dir = lambda: home
    setup.in_colab = lambda colab=colab: colab
    setup.show_plain = setup.show_markdown = lambda text: shown.append(str(text))
    setup.mark_for_tests(fetched=True)
    details = []
    keep = setup.stop

    def noted(kind, text, detail=None):
        details.append([kind, text, detail])
        keep(kind, text, detail=detail)

    setup.stop = noted

    def stopped(call):
        try:
            call()
        except setup.GuidedStop as problem:
            return str(problem)
        return ""

    message = stopped(setup.install_requirements)
    print("CASE " + json.dumps({"name": case, "shown": shown, "message": message, "stops": details[:1],
                                "later": stopped(setup.require_ready), "calls": len(calls)}))
'''


def check_install_stops():
    """A failed install and a wrong installed version get different messages. Versions and pip are simulated."""
    with tempfile.TemporaryDirectory(prefix="install stops ", ignore_cleanup_errors=True) as home:
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        env["PART8_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
        done = subprocess.run([sys.executable, "-c", INSTALL_STOPS_SCRIPT, str(Path(home) / "project")], cwd=home, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        rows = [json.loads(line[5:]) for line in done.stdout.splitlines() if line.startswith("CASE ")]
    if done.returncode != 0 or len(rows) != 5:
        return False, "%d of 5 cases, exit %d: %s" % (len(rows), done.returncode, "; ".join(done.stderr.strip().splitlines()[-1:]))
    kept = "Expected NumPy 2.4.6 and tokenizers 0.23.3. Installed now: {'numpy': '%s', 'tokenizers': '%s'}."
    wanted = {
        "Colab, tokenizers wrong": (VERSION_WRONG, kept % ("2.4.6", "0.24.0"), 2),
        "Colab, NumPy wrong": (VERSION_WRONG, kept % ("2.4.9", "0.23.3"), 2),
        "project pin, NumPy wrong": (
            VERSION_WRONG, "Expected NumPy 2.5.4. Installed now: {'numpy': '2.4.9', 'tokenizers': '0.23.3'}.", 2),
        "first install fails": (INSTALL_FAILED, None, 1),
        "second install fails": (INSTALL_FAILED, None, 2),
    }
    problems = []
    for row in rows:
        text, detail, calls = wanted[row["name"]]
        kind, said, noted = row["stops"][0] if row["stops"] else ("", "", "")
        good = (
            kind == "problem"
            and said == text
            and text in row["message"]
            and (noted == detail if detail else "pip output" in str(noted))
            and row["calls"] == calls
            and row["later"]
            and not any(line.startswith("Ready.") for line in row["shown"])
        )
        if not good:
            problems.append(row["name"])
    return not problems, "wrong result: " + "; ".join(problems) if problems else "5 states, versions and pip simulated"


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
    repo = Path(repo) if repo is not None else ROOT.parents[1]
    if RELEASE_SCOPE is not None:
        return release_scope_report(repo, _no_history(repo))
    listed = _git(repo, ["git", "ls-files"])
    if listed.returncode != 0:
        return False, "git ls-files failed"
    allowed = {".gitignore", "LICENSE", "README.md"}
    bad_tracked = []
    for line in listed.stdout.splitlines():
        path = line.strip().replace("\\", "/")
        if not path or path in allowed or path.startswith("rag/part8/") or path.startswith("tools/"):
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
        if path.startswith("rag/part8/") or path.startswith("tools/"):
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
    bad_hist = [path for path in paths if not (path.startswith("rag/part8/") or path.startswith("tools/"))]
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


def _record_pair(number, name, result):
    ok, detail = result
    record(number, name, ok, "" if ok else detail)
    if ok and detail:
        print(str(number) + " evidence " + detail, flush=True)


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
    _git(repo, ["git", "add", "--", relative])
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


@_with_scope_folder("part8-s13-")
def check_s13_fresh(parent):
    ok, detail = check_scope()
    if not ok or "refs/" not in detail:
        return False, detail
    source = ROOT.parents[1]
    branch = _branch_name(source)
    if not branch:
        return False, _no_history(source)
    dest = parent / "clone"
    cloned = _clone_for_scope(source, dest)
    if cloned.returncode != 0:
        return False, (cloned.stderr or "clone failed")[-400:]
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


@_with_scope_folder("part8-s14-")
def check_s14(parent):
    source = ROOT.parents[1]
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
    # Combined checkouts already contain rag/part5; the fixture only needs a new file.
    outside.parent.mkdir(parents=True, exist_ok=True)
    if outside.exists():
        return False, "outside.txt already exists"
    outside.write_text("outside the exercise\n", encoding="utf-8")
    committed = _commit_file(fresh, outside, "Add a file outside the exercise")
    if committed.returncode != 0:
        return False, committed.stderr
    ok, detail = check_scope(fresh)
    if ok or "rag/part5/outside.txt" not in detail:
        return False, detail
    return True, branch + " " + heads + "; shallow failed; named rag/part5/outside.txt"


def _guard(fn):
    """A notebook that cannot start fails the check with one line and no traceback."""
    try:
        fn()
    except Exception as exc:
        line = str(exc).splitlines()[0] if str(exc) else "could not run"
        record(fn.__name__, "could not run", False, line)


def _checklist():
    by_name = {item[1]: item[2] for item in RESULTS}

    def has(*names):
        return all(by_name.get(name) for name in names)

    lines = [
        ("1", has("helpers load bare")),
        ("2", has("notebook equals reader copy")),
        ("3", has("reference run local", "reference run simulated colab", "rerun")),
        ("4", has("parts alone")),
        ("5", None),
        ("6", has("printed text", "A step 1.1 count and step 1.2 recorded results")),
        ("7", has("stops and problems", "restart")),
        ("8", has("isolation")),
        ("9", None),
        ("10", has("hosts and zero model requests")),
        ("11", None),
        ("12", has("no solution material")),
        ("13", has("html reading width and one logo")),
        ("14", None),
        ("15", has("F feedback message and contact reminder")),
        ("16", has("header logo")),
        (
            "17",
            has(
                "rerun keeps the new sentence and prediction",
                "second session starts clean",
                "rerunning Step 0.1 does not reset the summary",
                "Part 0 restart continues the session",
                "show_details ignores an earlier session",
                "session summary heading and one line each",
                "restart within 30 minutes continues the session",
                "restart after 30 minutes is a new session",
                "a 20 minute gap is elapsed and not active time",
                "a 10 minute gap leaves nothing out",
                "a point before a gap keeps its time",
                "summary times are labeled elapsed or estimated",
                "finish twice leaves out the trailing break",
                "more than one break says breaks",
            ),
        ),
        ("18", None),
    ]
    print("CHECKLIST", flush=True)
    failed = False
    for number, ok in lines:
        # Lines with no code check are read by a person. They are not a code pass.
        if ok is None:
            print(number + " by review", flush=True)
            continue
        print(number + " " + ("pass" if ok else "fail"), flush=True)
        if not ok:
            failed = True
    return failed


def save_executed(notebook):
    import nbformat

    clone = nbformat.reads(nbformat.writes(notebook), as_version=4)
    kept = []
    for cell in clone.cells:
        source = cell_text(cell)
        if "PART8_GUIDED_SESSION_DIR" in source and "create_connection" in source:
            continue
        if "TEXTS_MATCH" in source:
            continue
        kept.append(cell)
    clone.cells = kept
    path = ROOT / ".session" / "part8_executed.ipynb"
    path.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(clone, path)
    return path


RELEASE_URL = "https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_PART = "rag/part8"
RELEASE_TAG = "rag-v1.4"
RELEASE_CLONE = "git clone --branch rag-v1.4 https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_NOTE = (
    'Git reports that the copy is in "detached HEAD" state. '
    "That is expected: you have the fixed release rag-v1.4."
)
RELEASE_BASE = "f27973a0dc1ccc9b43f5a81e9677beb1a4bcf964"
PROBLEM_LINE = "Stopped by a problem. The message above says how to fix it and what to run again."


def _release_sh(*args, cwd=None):
    done = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "command failed")[-400:])
    return done.stdout.strip()


def _cell3_without_fetch():
    """The notebook's real Cell 3, with the final get_project() line left out."""
    source = cell_text(load_nb().cells[2])
    lines = source.splitlines()
    if lines and lines[-1].startswith("get_project()"):
        lines = lines[:-1]
    return "\n".join(lines) + "\n"


def _make_release_repo(root):
    """A temporary repository from HEAD, tagged rag-v1.4 and served as a bundle."""
    src = os.path.join(root, "src")
    _release_sh("git", "clone", "-q", str(ROOT.parents[1]), src)
    for key, value in (("user.email", "release-check@example.com"), ("user.name", "Release Check")):
        _release_sh("git", "-C", src, "config", key, value)
    _release_sh("git", "-C", src, "tag", "-a", RELEASE_TAG, "-m", "release")
    helpers = _release_sh("git", "-C", src, "rev-parse", "HEAD:" + RELEASE_PART + "/guided")
    readme = os.path.join(src, "rag/part8/README.md")
    with open(readme, "a", encoding="utf-8") as handle:
        handle.write("readme only\n")
    _release_sh("git", "-C", src, "commit", "-qam", "readme only")
    same_tree = _release_sh("git", "-C", src, "rev-parse", "HEAD")
    init = os.path.join(src, "rag/part8/guided/__init__.py")
    original = Path(init).read_text(encoding="utf-8")
    Path(init).write_text(
        "import os\n"
        "open(os.environ['MARKER'], 'w').write('ran')\n"
        + original,
        encoding="utf-8",
    )
    _release_sh("git", "-C", src, "commit", "-qam", "different helper")
    other_tree = _release_sh("git", "-C", src, "rev-parse", "HEAD")
    _release_sh("git", "-C", src, "checkout", "-q", RELEASE_TAG)
    branch = _release_sh("git", "-C", src, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
    branch = branch.splitlines()[0]
    bundle = os.path.join(root, "release.bundle")
    _release_sh("git", "-C", src, "bundle", "create", bundle, RELEASE_TAG, branch)
    return src, bundle, helpers, same_tree, other_tree


def _module_origin(module):
    found = getattr(module, "__file__", None)
    return os.path.dirname(os.path.realpath(found)) if found else None


class _FailLsFiles:
    """Stand-in subprocess that fails only for git ls-files."""

    def __init__(self, real):
        self._real = real

    def run(self, cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and any(part == "ls-files" for part in cmd):
            class Result:
                returncode = 1
                stdout = ""
                stderr = "ls-files failed"

            return Result()
        return self._real.run(cmd, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _run_release_cell(content, bundle, marker, preload_guided_from=None, fail_ls_files=False,
                      preload_module=None, probe=None, rendered=None):
    import types

    content_fwd = str(content).replace("\\", "/")
    code = _cell3_without_fetch().replace("/content/", content_fwd.rstrip("/") + "/")
    cfg = os.path.join(content, "gitconfig")
    bundle_fwd = str(bundle).replace("\\", "/")
    Path(cfg).write_text(
        '[url "' + bundle_fwd + '"]\n\tinsteadOf = ' + RELEASE_URL + "\n",
        encoding="utf-8",
    )
    saved_env = {key: os.environ.get(key) for key in ("GIT_CONFIG_GLOBAL", "MARKER")}
    os.environ["GIT_CONFIG_GLOBAL"] = cfg
    os.environ["MARKER"] = marker
    for name in [key for key in sys.modules if key == "guided" or key.startswith("guided.")]:
        del sys.modules[name]
    saved_path = list(sys.path)
    saved_subprocess = sys.modules.get("subprocess")
    sys.modules["google"] = types.ModuleType("google")
    sys.modules["google.colab"] = types.ModuleType("google.colab")
    shown = []
    display_mod = types.ModuleType("IPython.display")
    display_mod.Markdown = lambda text: text
    display_mod.display = lambda text: shown.append(text)
    sys.modules["IPython.display"] = display_mod
    if fail_ls_files:
        sys.modules["subprocess"] = _FailLsFiles(saved_subprocess)
    if preload_guided_from:
        sys.path.insert(0, preload_guided_from)
        __import__("guided")
        sys.path.remove(preload_guided_from)
    if preload_module is not None:
        sys.modules["guided"] = preload_module
    outcome = "ok"
    lines = []
    try:
        exec(compile(code, "cell3", "exec"), {"__name__": "__cell__"})
        loaded = sys.modules.get("guided")
        home = os.path.join(content, "try-it-yourself-" + RELEASE_TAG)
        expected = os.path.realpath(os.path.join(home, RELEASE_PART, "guided"))
        if loaded is None or _module_origin(loaded) != expected:
            outcome = "guided-mismatch"
    except Exception as exc:
        outcome = type(exc).__name__
        if hasattr(exc, "_render_traceback_"):
            lines.extend(exc._render_traceback_())
        if probe is not None:
            probe.append(any(
                item.replace("\\", "/").endswith("try-it-yourself-rag-v1.4/rag/part8")
                for item in sys.path
            ))
    finally:
        for name in list(sys.modules):
            if name == "guided" or name.startswith("guided.") or name in ("google", "google.colab"):
                del sys.modules[name]
        sys.modules.pop("IPython.display", None)
        if fail_ls_files:
            if saved_subprocess is None:
                sys.modules.pop("subprocess", None)
            else:
                sys.modules["subprocess"] = saved_subprocess
        sys.path[:] = saved_path
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    if rendered is not None:
        rendered[:] = lines
    kind = None
    if shown:
        text = shown[-1]
        kind = (
            "A" if "does not match" in text
            else "B" if "already loaded" in text
            else "C" if "could not reach" in text
            else "?"
        )
    return outcome, kind, os.path.exists(marker)


def _release_snapshot(path):
    found = []
    for folder, dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(folder, name)
            found.append((os.path.relpath(full, path), Path(full).read_bytes()))
    return sorted(found)


def _release_home(content):
    return os.path.join(content, "try-it-yourself-" + RELEASE_TAG)


def check_release_helpers():
    source = cell_text(load_nb().cells[2])
    match = re.search(r'^HELPERS = "([0-9a-f]{40})"$', source, re.M)
    expected = _git(ROOT.parents[1], ["git", "rev-parse", "HEAD:rag/part8/guided"]).stdout.strip()
    ok = bool(match) and match.group(1) == expected and bool(expected)
    record("HELPERS", "HELPERS", ok, "" if ok else "cell " + (match.group(1) if match else "missing") + " git " + expected)


def check_release_readme():
    current = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    shown = _git(ROOT.parents[1], ["git", "show", RELEASE_BASE + ":rag/part8/README.md"])
    if shown.returncode != 0:
        record("README", "README", False, "could not read the README at f27973a")
        return
    old = shown.stdout.splitlines()
    expected = []
    inserted = False
    for index, line in enumerate(old):
        if line == "git clone https://github.com/aiinpracticehub/try-it-yourself.git":
            expected.append(RELEASE_CLONE)
        else:
            expected.append(line)
        if (
            not inserted
            and line == "```"
            and index > 0
            and old[index - 1] == "jupyter notebook part8_guided.ipynb"
            and index + 2 < len(old)
            and old[index + 1] == ""
            and old[index + 2].startswith("The notebook's first two steps")
        ):
            expected.append("")
            expected.append(RELEASE_NOTE)
            inserted = True
    ok = (
        current == expected
        and current.count(RELEASE_CLONE) == 2
        and RELEASE_NOTE in current
        and inserted
    )
    record("README", "README", ok, "" if ok else "readme differs from the release change")


def check_release_tests():
    """RR cases of harness v3, run against the notebook's real Cell 3."""
    import types

    def run_case(name, expect_outcome, expect_kind, fn):
        root = tempfile.mkdtemp(prefix="part8-rr-")
        try:
            content = os.path.join(root, "content")
            os.makedirs(content)
            src, bundle, helpers, same_tree, other_tree = _make_release_repo(root)
            marker = os.path.join(root, "marker")
            outcome, kind, ran, extra = fn(root, content, src, bundle, helpers, same_tree, other_tree, marker)
            ok = outcome == expect_outcome and kind == expect_kind and not ran and extra
            record(name, name, ok, "outcome " + str(outcome) + " problem " + str(kind) + " marker " + str(ran))
        except Exception as exc:
            record(name, name, False, str(exc).splitlines()[0] if str(exc) else "could not run")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def rr1(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        out = _run_release_cell(content, bundle, marker)
        return out + (os.path.isdir(_release_home(content)),)

    def rr2(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        home = _release_home(content)
        os.makedirs(os.path.join(home, "rag/part8/.source/x/part5"), exist_ok=True)
        Path(os.path.join(home, "rag/part8/.source/x/part5/corpus.py")).write_text("x=1\n", encoding="utf-8")
        os.makedirs(os.path.join(home, "rag/part8/guided/__pycache__"), exist_ok=True)
        Path(os.path.join(home, "rag/part8/guided/__pycache__/setup.cpython-312.pyc")).write_bytes(b"\0")
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr3(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        old = os.path.join(content, "try-it-yourself")
        _release_sh("git", "clone", "-q", src, old)
        _release_sh("git", "-C", old, "checkout", "-q", other_tree)
        before = _release_snapshot(old)
        out = _run_release_cell(content, bundle, marker)
        return out + (_release_snapshot(old) == before,)

    def rr4(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        home = _release_home(content)
        _release_sh("git", "clone", "-q", src, home)
        _release_sh("git", "-C", home, "checkout", "-q", other_tree)
        before = _release_snapshot(home)
        out = _run_release_cell(content, bundle, marker)
        return out + (_release_snapshot(home) == before,)

    def rr5(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        os.makedirs(_release_home(content))
        out = _run_release_cell(content, bundle, marker)
        return out + (os.listdir(_release_home(content)) == [],)

    def rr6(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        path = os.path.join(_release_home(content), "rag/part8/README.md")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("edit\n")
        out = _run_release_cell(content, bundle, marker)
        return out + (Path(path).read_text(encoding="utf-8").endswith("edit\n"),)

    def rr7a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        home = _release_home(content)
        _release_sh("git", "clone", "-q", src, home)
        _release_sh("git", "-C", home, "checkout", "-q", same_tree)
        _release_sh("git", "-C", home, "tag", "-f", RELEASE_TAG, same_tree)
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr7b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        home = _release_home(content)
        _release_sh(
            "git", "-C", home, "-c", "user.email=release-check@example.com",
            "-c", "user.name=Release Check", "tag", "-f", "-a", RELEASE_TAG, "-m", "other", "HEAD",
        )
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr8(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        other = os.path.join(root, "otherpart")
        os.makedirs(os.path.join(other, "guided"))
        Path(os.path.join(other, "guided/__init__.py")).write_text(
            'def get_project():\n    return "other"\n', encoding="utf-8"
        )
        out = _run_release_cell(content, bundle, marker, preload_guided_from=other)
        return out + (True,)

    def rr13a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        Path(os.path.join(_release_home(content), "rag/part8/json.py")).write_text(
            "open(__import__('os').environ['MARKER'],'w').write('ran')\n", encoding="utf-8"
        )
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr13b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        Path(os.path.join(_release_home(content), "rag/part8/json.pyc")).write_bytes(b"\0")
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr14(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        out = _run_release_cell(content, os.path.join(root, "missing.bundle"), marker)
        return out + (not os.path.exists(_release_home(content)),)

    def rr2b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        content_fwd = str(content).replace("\\", "/")
        code = _cell3_without_fetch().replace("/content/", content_fwd.rstrip("/") + "/")
        cfg = os.path.join(content, "gitconfig")
        Path(cfg).write_text(
            '[url "' + str(bundle).replace("\\", "/") + '"]\n\tinsteadOf = ' + RELEASE_URL + "\n",
            encoding="utf-8",
        )
        saved_env = {key: os.environ.get(key) for key in ("GIT_CONFIG_GLOBAL", "MARKER")}
        os.environ["GIT_CONFIG_GLOBAL"] = cfg
        os.environ["MARKER"] = marker
        sys.modules["google"] = types.ModuleType("google")
        sys.modules["google.colab"] = types.ModuleType("google.colab")
        display_mod = types.ModuleType("IPython.display")
        shown = []
        display_mod.Markdown = lambda text: text
        display_mod.display = lambda text: shown.append(text)
        sys.modules["IPython.display"] = display_mod
        saved_path = list(sys.path)
        outs = []
        try:
            for _ in range(2):
                try:
                    exec(compile(code, "cell3", "exec"), {"__name__": "__cell__"})
                    outs.append("ok")
                except Exception as exc:
                    outs.append(type(exc).__name__)
        finally:
            for name in list(sys.modules):
                if name == "guided" or name.startswith("guided.") or name in (
                    "google", "google.colab", "IPython.display"
                ):
                    del sys.modules[name]
            sys.path[:] = saved_path
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        outcome = "ok" if outs == ["ok", "ok"] else str(outs)
        kind = None if not shown else "?"
        return outcome, kind, os.path.exists(marker), True

    def rr7c(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        home = _release_home(content)
        branch = _release_sh("git", "-C", src, "for-each-ref", "--format=%(refname:short)", "refs/heads/")
        _release_sh("git", "-C", home, "fetch", "-q", src, branch.splitlines()[0])
        _release_sh("git", "-C", home, "checkout", "-q", same_tree)
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr15(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        out = _run_release_cell(content, bundle, marker, fail_ls_files=True)
        return out + (True,)

    def rr16a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        Path(os.path.join(_release_home(content), "rag/part8/my helper.py")).write_text("x = 1\n", encoding="utf-8")
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr16b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        Path(os.path.join(_release_home(content), "rag/part8/\u00fcber.py")).write_text("x = 1\n", encoding="utf-8")
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr17(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        _run_release_cell(content, bundle, marker)
        home = _release_home(content)
        Path(os.path.join(home, "rag/part8/notes file.txt")).write_text("notes\n", encoding="utf-8")
        os.makedirs(os.path.join(home, "rag/part8/.source/a b"), exist_ok=True)
        Path(os.path.join(home, "rag/part8/.source/a b/c d.py")).write_text("x = 1\n", encoding="utf-8")
        out = _run_release_cell(content, bundle, marker)
        return out + (True,)

    def rr18(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        other = os.path.join(root, "otherpart")
        os.makedirs(os.path.join(other, "guided"))
        Path(os.path.join(other, "guided/__init__.py")).write_text(
            'def get_project():\n    return "other"\n', encoding="utf-8"
        )
        seen = []
        out = _run_release_cell(content, bundle, marker, preload_guided_from=other, probe=seen)
        return out + (seen == [False],)

    def rr19(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        out = _run_release_cell(content, bundle, marker, preload_module=types.ModuleType("guided"))
        return out + (True,)

    def rr20(root, content, src, bundle, helpers, same_tree, other_tree, marker):
        seen = []
        rendered = []
        out_c = _run_release_cell(content, os.path.join(root, "missing.bundle"), marker, rendered=rendered)
        seen.append((out_c[1], list(rendered)))
        other = os.path.join(root, "otherpart")
        os.makedirs(os.path.join(other, "guided"))
        Path(os.path.join(other, "guided/__init__.py")).write_text(
            'def get_project():\n    return "other"\n', encoding="utf-8"
        )
        out_b = _run_release_cell(content, bundle, marker, preload_guided_from=other, rendered=rendered)
        seen.append((out_b[1], list(rendered)))
        _run_release_cell(content, bundle, marker)
        path = os.path.join(_release_home(content), "rag/part8/README.md")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("edit\n")
        out_a = _run_release_cell(content, bundle, marker, rendered=rendered)
        seen.append((out_a[1], list(rendered)))
        ok = seen == [("C", [PROBLEM_LINE]), ("B", [PROBLEM_LINE]), ("A", [PROBLEM_LINE])]
        return "SetupStop", "A", False, ok

    run_case("RR1", "ok", None, rr1)
    run_case("RR2", "ok", None, rr2)
    run_case("RR3", "ok", None, rr3)
    run_case("RR4", "SetupStop", "A", rr4)
    run_case("RR5", "SetupStop", "A", rr5)
    run_case("RR6", "SetupStop", "A", rr6)
    run_case("RR7a", "SetupStop", "A", rr7a)
    run_case("RR7b", "SetupStop", "A", rr7b)
    run_case("RR8/9", "SetupStop", "B", rr8)
    run_case("RR13 json.py", "SetupStop", "A", rr13a)
    run_case("RR13 .pyc", "SetupStop", "A", rr13b)
    run_case("RR14", "SetupStop", "C", rr14)
    run_case("RR2b", "ok", None, rr2b)
    run_case("RR7c", "SetupStop", "A", rr7c)
    run_case("RR15", "SetupStop", "A", rr15)
    run_case("RR16 space", "SetupStop", "A", rr16a)
    run_case("RR16 non-ASCII", "SetupStop", "A", rr16b)
    run_case("RR17", "ok", None, rr17)
    run_case("RR18", "SetupStop", "B", rr18)
    run_case("RR19", "SetupStop", "B", rr19)
    run_case("RR20", "SetupStop", "A", rr20)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader-copy", required=True)
    parser.add_argument("--release-scope", help="file with the approved base and exact paths of a release")
    args = parser.parse_args()
    use_release_scope(parser, args.release_scope, ROOT.parents[1])
    ensure_kernel()
    import nbformat

    smoke = nbformat.v4.new_notebook()
    smoke.cells = [new_code("import sys\nprint(sys.prefix)\n")]
    smoke_session = tempfile.mkdtemp(prefix="part8-kernel-")
    try:
        smoke = execute(smoke, smoke_session)
    except Exception as exc:
        line = str(exc).splitlines()[0] if str(exc) else "notebook run could not start"
        record(0, "kernel is the virtual environment", False, line)
        sys.exit(1)
    smoke_text = output_text(smoke.cells[0]).strip()
    if not record(0, "kernel is the virtual environment", smoke_text == sys.prefix, smoke_text):
        sys.exit(1)
    reader_cells = parse_reader_copy(Path(args.reader_copy).read_text(encoding="utf-8"))
    before = notebook_hash()
    check_bare()
    check_notebook(reader_cells)
    check_release_helpers()
    check_release_readme()
    check_release_tests()
    check_logo_source()
    check_static_boundaries()

    session = tempfile.mkdtemp(prefix="part8-ref-")
    local = prepare(session, "local", probe=True, model=True)
    evidence, before_run = {}, model_before()
    try:
        try:
            local, times = execute_timed(local, session)
        finally:
            # Now, before anything else can use or change the model cache.
            evidence["local"] = capture_run("local", session, before_run)
    except Exception as exc:
        record(3, "reference run local", False, str(exc))
        local = None
        times = {}
    else:
        errors = failed_cells(local)
        record(3, "reference run local", not errors, "\n".join(item[1] for item in errors[:3]))
    PART_TIMES.update(times)
    for name, seconds in times.items():
        print(name.upper() + "_SECONDS " + str(seconds), flush=True)

    check_printed(local)
    check_objectives(local)

    colab_session = tempfile.mkdtemp(prefix="part8-colab-")
    colab = prepare(colab_session, "colab", model=True)
    before_run = model_before()
    try:
        try:
            colab = execute(colab, colab_session)
        finally:
            evidence["colab"] = capture_run("colab", colab_session, before_run)
        errors = failed_cells(colab)
        record(4, "reference run simulated colab", not errors, "\n".join(item[1] for item in errors[:3]))
    except Exception as exc:
        record(4, "reference run simulated colab", False, str(exc))

    _guard(check_restart)
    _guard(check_stop_messages)
    _guard(check_parts)
    _guard(check_empty_predictions)
    _guard(check_rerun)
    _guard(check_isolation)
    check_feedback_and_details(local)
    check_hosts(evidence)
    check_session_reruns()
    check_second_session()
    check_restart_continues_session()
    check_details_new_session()
    check_restart_window()
    check_break_rules()
    check_portable()
    _record_pair("S13", "scope in this worktree and a fresh clone", check_s13_fresh())
    _record_pair("S14", "shallow clone fails and an outside path is named", check_s14())
    _record_pair("STAT1", "a project check that cannot finish is not Ready", check_project_status())
    _record_pair("KEEP1", "the tested Colab NumPy stays and every other state uses the pin", check_numpy_routes())
    _record_pair("INST1", "a wrong installed version gets its own message", check_install_stops())
    if RELEASE_SCOPE is not None:
        _record_pair("RSCOPE", "release scope controls", release_scope_controls(ROOT.parents[1], _no_history(ROOT.parents[1])))
    executed = None
    if local is not None:
        executed = save_executed(local)
        check_html(executed)
    else:
        record(22, "html reading width and one logo", False, "no local run")
    check_summary_wording(local, executed)
    record(12, "canonical notebook unchanged", notebook_hash() == before)
    skipped = {".source", ".session", ".venv", "__pycache__"}
    solution_files = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in skipped for part in path.parts):
            continue
        name = path.name.lower()
        if "solution" in name or "answer-key" in name or "study-guide" in name:
            solution_files.append(str(path.relative_to(ROOT)))
    record(23, "no solution material", not solution_files, ", ".join(solution_files))
    print("PART_SECONDS", PART_TIMES, flush=True)
    print("HASH", before, flush=True)
    if executed is not None:
        print("EXECUTED", executed, flush=True)
    checklist_failed = _checklist()
    if any(not item[2] for item in RESULTS) or checklist_failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
