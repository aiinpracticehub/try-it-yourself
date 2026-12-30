# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 7 guided notebook.

From rag/part7, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to the reader copy>"
"""

import argparse
import ast
import base64
import copy
from contextlib import contextmanager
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
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NOTEBOOK = ROOT / "part7_guided.ipynb"
KERNEL = "python3"


class KernelStartError(Exception):
    """The notebook kernel did not start. The message is one line."""
CELL = re.compile(r"^\*\*\[(MD|CODE)\] Cell (\d+)\*\*$")
ENDS = ("[OUTPUT", "[PRINTS", "[STOPS", "[NOTE]", "**Expected")
SOURCE = "9414fbb73268202b47728687d9c79fa15093ed79"
EXPORT = ROOT / ".source" / "rag-in-practice-samples" / "part5" / "experiment" / "part5_chunking.json"
RULES = ROOT / ".source" / "rag-in-practice-samples" / "part5" / "evidence_rules.json"
LOGO_LINE_SHA = "a3e496ebaa93b083a095f2217892d5e8789f7ed3ef6726a229ee2422b32eb63f"
LOGO_PNG_SHA = "de8916f5ca133d774394e1f2d9a98cbfd19232f7159ea4ceb7a9d914a62973c5"
EXPORTER = REPO / "tools" / "export_html.py"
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
    "Find **Predict** in the text of this step. Write your prediction in the code cell below that text and run it. Then run this cell again."
)
EMPTY_SENTENCE = "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it."
PART0_STOP = (
    "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, then run this cell again."
)
STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}
WHAT_13 = "The chunk with the full answer exists, so nothing is missing"
WHAT_21 = "The chunk for Q1 rose from 25th to 15th"
WHAT_22 = "Every question has a complete chunk again"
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
FILLS = (
    ('prediction_1 = ""', 'prediction_1 = "Lower than the top 10."'),
    (
        'prediction_2 = ""',
        'prediction_2 = "No. A different cut can drop facts out of every chunk."',
    ),
    ('hidden = ""', 'hidden = "It hides Q1. The chunk is ranked outside the top 10."'),
    (
        'per_question = ""',
        'per_question = "The average hides which question missed and why."',
    ),
)
EXPECTED_RANKS = "25,1,3,1 15,none,none,1 1,1,3,1"
EXPECTED_NUMS = "0.75 0.75 0.59 0.25 0.25 0.27 1.00 1.00 0.83"
BUILDS = (
    ("recursive-500-0-raw", 45, (25, 1, 3, 1)),
    ("fixed-500-100-raw", 41, (15, None, None, 1)),
    ("fixed-1000-100-raw", 20, (1, 1, 3, 1)),
)
PRINTS = []
RESULTS = []


def parse_reader_copy(text):
    """Return [(kind, source)] for every cell, in order."""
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


def record(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name, flush=True)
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


# E1: the cell that prints each count (by a piece of its source) and the line it must show.
E1_CELLS = (
    ("records = chunk_records(texts", "45 chunks indexed"),
    ("records_b = chunk_records(texts", "41 chunks indexed"),
    ("records_c = chunk_records(texts", "20 chunks indexed"),
)


def e1_clean(text, limit=200):
    """Short, one-line, without local folders, for a diagnostic."""
    text = str(text)
    for folder, mark in ((str(ROOT), "<part>"), (tempfile.gettempdir(), "<tmp>"), (str(Path.home()), "<home>")):
        text = text.replace(folder, mark).replace(folder.replace("\\", "/"), mark)
    return json.dumps(text[:limit]) + ("..." if len(text) > limit else "")


def e1_cells(notebook):
    """(position, copy) of each code cell that prints a count. Call before a later pass overwrites the outputs."""
    return [
        (index, copy.deepcopy(cell))
        for index, cell in enumerate(notebook.cells)
        if cell.get("cell_type") == "code" and any(marker in cell_text(cell) for marker, _ in E1_CELLS)
    ]


def stdout_runs(cell):
    """The cell's stdout as [text, number of outputs]. Only adjacent stdout outputs are joined."""
    runs, joined = [], False
    for item in cell.get("outputs", []):
        stdout = item.get("output_type") == "stream" and item.get("name") == "stdout"
        if stdout:
            if not joined:
                runs.append(["", 0])
            runs[-1][0] += "".join(item.get("text", ""))
            runs[-1][1] += 1
        joined = stdout
    return runs


def stdout_lines(cell):
    return [line for text, _ in stdout_runs(cell) for line in text.split("\n")]


def e1_problems(passes, probe_lines):
    """Every reason E1 fails. Reads the full outputs, never the shortened diagnostics."""
    problems = []
    if [line for line in probe_lines if "COUNTS" in line] != ["COUNTS 45 41 20"]:
        problems.append("kernel: no single complete line COUNTS 45 41 20")
    for name, cells in passes.items():
        for marker, expected in E1_CELLS:
            found = [cell for _, cell in cells if marker in cell_text(cell)]
            if len(found) != 1:
                problems.append("%s %s: %d source cells" % (name, expected, len(found)))
                continue
            shown = [line for line in stdout_lines(found[0]) if "chunks indexed" in line]
            if shown != [expected]:
                problems.append("%s %s: not the one count line in its cell's stdout, count lines: %d" % (
                    name, expected, len(shown)))
    return problems


def e1_fragments(passes):
    """One line for each count and pass, printed on every run: how many stdout outputs each stretch came in."""
    lines = []
    for name, cells in passes.items():
        for marker, expected in E1_CELLS:
            for index, cell in cells:
                if marker in cell_text(cell):
                    lines.append("E1_DIAG %s cell=%d expected=%r stdout outputs per stretch=%s" % (
                        name, index, expected, [count for _, count in stdout_runs(cell)][:8]))
    return "\n".join(lines)


def e1_report(passes, problems, first, second):
    """Diagnostic lines for a failed E1. None of them starts like a result line."""
    lines = ["E1_DIAG kernel %s | %s" % (e1_clean(line_value(first, "COUNTS")), e1_clean(line_value(second, "COUNTS")))]
    lines += ["E1_DIAG problem " + problem for problem in problems]
    for name, cells in passes.items():
        for index, cell in cells:
            outputs = cell.get("outputs", [])
            lines.append("E1_DIAG %s cell=%d source=%s execution=%s outputs=%d" % (
                name, index, hashlib.sha256(cell_text(cell).encode("utf-8")).hexdigest()[:12],
                cell.get("execution_count"), len(outputs)))
            for position, item in enumerate(outputs[:8]):
                text = "".join(item.get("text", "")) or "".join(item.get("data", {}).get("text/plain", ""))
                lines.append("E1_DIAG %s   output %d %s %s %s" % (
                    name, position, item.get("output_type"), item.get("name", ""), e1_clean(text)))
    return "\n".join(lines[:80])


def new_code(source):
    import nbformat

    cell = nbformat.v4.new_code_cell(source)
    cell.execution_count = None
    cell.outputs = []
    return cell


def part_ranges():
    """Original notebook indexes, before the test preamble."""
    return {0: range(1, 6), 1: range(6, 20), 2: range(20, 31)}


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
        "os.environ['PART7_GUIDED_SESSION_DIR'] = r'%s'" % session,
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
        preamble.append("import numpy\nnumpy.__version__ = '%s'\n" % numpy_version)
    elif mode == "colab":
        preamble.append("import numpy")
    notebook.cells.insert(0, new_code("\n".join(preamble) + "\n"))
    return notebook


def shift(indexes):
    return [index + 1 for index in indexes]


def kernel_client(notebook, allow_errors=True):
    from nbclient import NotebookClient

    os.environ["PYTHONUTF8"] = "1"
    return NotebookClient(
        notebook,
        timeout=1200,
        kernel_name=KERNEL,
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=allow_errors,
    )


@contextmanager
def open_kernel(client):
    """Start the kernel. A failure becomes one line and does not leak a traceback."""
    manager = client.setup_kernel()
    try:
        started = manager.__enter__()
    except Exception as exc:
        message = " ".join(str(exc).split()) or "the notebook kernel did not start"
        raise KernelStartError(message) from None
    try:
        yield started
    finally:
        manager.__exit__(*sys.exc_info())


def guard_kernel(fn):
    """Record one line when the kernel cannot start, then let the suite continue."""

    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except KernelStartError as exc:
            record(fn.__name__, False, str(exc))
            return None

    wrapped.__name__ = fn.__name__
    return wrapped


def execute(notebook, session, repeats=1, stop_on_error=False):
    env_key = "PART7_GUIDED_SESSION_DIR"
    os.environ[env_key] = session
    os.environ["PYTHONUTF8"] = "1"
    client = kernel_client(notebook)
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
        os.environ.pop(env_key, None)
    return notebook


def execute_indexes(notebook, session, indexes):
    os.environ["PART7_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = kernel_client(notebook)
    with open_kernel(client):
        for index in indexes:
            client.execute_cell(notebook.cells[index], index)
    return notebook


def run_until_stop(notebook, session):
    from nbclient.exceptions import CellExecutionError

    os.environ["PART7_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = kernel_client(notebook, allow_errors=False)
    stopped = None
    with open_kernel(client):
        for index, cell in enumerate(notebook.cells):
            try:
                client.execute_cell(cell, index)
            except CellExecutionError:
                stopped = index
                break
    return notebook, stopped


def run_source(session, source):
    """Run one code string in a fresh kernel against a prepared log."""
    os.environ["PART7_GUIDED_SESSION_DIR"] = session
    notebook = load_nb()
    notebook.cells = [new_code(source)]
    notebook = execute(notebook, session)
    return output_text(notebook.cells[0])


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
    if text.count(STOP_LINE[kind]) != 1:
        problems.append("stop line count " + str(text.count(STOP_LINE[kind])))
    if "Traceback" in text or "NameError" in text:
        problems.append("traceback or NameError")
    if color not in text or label not in text:
        problems.append("missing block")
    if kind == "problem" and text.count("show_details()") != 1:
        problems.append("details hint")
    return problems


def line_value(text, label):
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(label):
            return stripped
    return ""


def durations_labeled(summary):
    problems = []
    for line in summary.splitlines():
        stripped = line.strip()
        watched = stripped.startswith("Time to ") or stripped.startswith(
            "Estimated active learning time:"
        )
        if not watched:
            continue
        if stripped.endswith("not reached"):
            continue
        if "elapsed" not in stripped and "estimated" not in stripped.lower():
            problems.append(stripped)
    return problems


def hmm(start, end):
    seconds = int((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
    minutes = max(0, seconds) // 60
    hours, mins = divmod(minutes, 60)
    return "%d:%02d" % (hours, mins)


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
    ok = result.returncode == 0 and "BAD 0" in result.stdout and "ALL " + expected in result.stdout
    record("1 helpers load with nothing but Python", ok, result.stdout + result.stderr)


def check_notebook(reader_cells):
    notebook = load_nb()
    markdown = sum(1 for cell in notebook.cells if cell.cell_type == "markdown")
    code = sum(1 for cell in notebook.cells if cell.cell_type == "code")
    same = len(notebook.cells) == len(reader_cells) == 31 and markdown == 14 and code == 17
    detail = []
    if not same:
        detail.append(
            "counts nb %s reader %s md %s code %s" % (len(notebook.cells), len(reader_cells), markdown, code)
        )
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
    needs = cell_text(notebook.cells[22]).startswith("needs_part(1)")
    record("2 notebook equals reader copy, 31 cells, no outputs", same and needs, " ".join(detail))


def probe_source():
    return textwrap.dedent(
        """
        try:
            from retrieval import search
            from evidence import label_text
            from guided.show import hit_texts, show_question

            def fmt(ranks):
                return ",".join("none" if rank is None else str(rank) for rank in ranks)

            def nums(result):
                return "%s %s %.2f %.2f %.2f" % (fmt(result[0]), "", result[1], result[2], result[3])

            print("COUNTS", len(records), len(records_b), len(records_c))
            print("RANKS", fmt(result_start[0]), fmt(result_b[0]), fmt(result_c[0]))
            print(
                "NUMS",
                "%.2f" % result_start[1],
                "%.2f" % result_start[2],
                "%.2f" % result_start[3],
                "%.2f" % result_b[1],
                "%.2f" % result_b[2],
                "%.2f" % result_b[3],
                "%.2f" % result_c[1],
                "%.2f" % result_c[2],
                "%.2f" % result_c[3],
            )
            print(
                "SAME",
                evaluate(index, texts) == result_start,
                evaluate(index_b, texts) == result_b,
                evaluate(index_c, texts) == result_c,
            )
            _chunk = hit_texts(index, texts, search(index, questions[0]["text"], top_k=25))[-1]
            print("CHUNK", "15-day return window" in _chunk, "date of delivery" in _chunk)
            show_question(questions[3])
            for _name, _index in (("recursive", index), ("fixed500", index_b), ("fixed1000", index_c)):
                for _question in questions:
                    _hits = search(_index, _question["text"], top_k=len(_index["records"]))
                    _found = hit_texts(_index, texts, _hits)
                    for _hit, _text in zip(_hits, _found):
                        print(
                            "RANKING",
                            _name,
                            _question["id"],
                            _hit["rank"],
                            "%.3f" % _hit["score"],
                            label_text(_text, _question["accepted_sets"]),
                            _hit["id"],
                        )
            _q2 = next(item for item in questions if item["id"] == "Q2")
            _q3 = next(item for item in questions if item["id"] == "Q3")
            _top = search(index_b, _q2["text"], top_k=3)
            _top_text = hit_texts(index_b, texts, _top)
            print("E10_TOP", " ".join("%s:%s" % (hit["id"], hit["rank"]) for hit in _top))
            _holders = []
            for _fact in _q2["accepted_sets"][0]:
                _where = [hit["id"] for hit, chunk in zip(_top, _top_text) if _fact in chunk]
                _holders.append("|".join(_where) if _where else "MISSING")
            print("E10_Q2", len(_q2["accepted_sets"][0]), " ".join(_holders))
            print("E10_Q2_LABEL", label_text("\\n".join(_top_text), _q2["accepted_sets"]))
            _all = search(index_b, _q3["text"], top_k=len(index_b["records"]))
            _all_text = hit_texts(index_b, texts, _all)
            _missing = [
                fact
                for fact in _q3["accepted_sets"][0]
                if not any(fact in chunk for chunk in _all_text)
            ]
            print("E10_Q3_MISSING", len(_missing))
            for _fact in _missing:
                print("E10_Q3_FACT", _fact)
            print("HOSTS", "|".join(sorted(_hosts)))
            import sys as _sys
            print(
                "SENT_NOTHING",
                "generation" not in _sys.modules
                and "openai" not in _sys.modules
                and "dotenv" not in _sys.modules,
            )
            print("PROBE_OK")
        except Exception as exc:
            print("PROBE_FAIL", type(exc).__name__, exc)
        """
    ).strip()


def run_reference(session):
    """One kernel, two full passes, then the rerun and quiet-rank probes."""
    notebook = prepare(session, "local")
    os.environ["PART7_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = kernel_client(notebook)
    ranges = part_ranges()
    groups = [shift(list(ranges[0])), shift(list(ranges[1])), shift(list(ranges[2]))]
    probe = new_code(probe_source() + "\n")
    times = []
    with open_kernel(client):
        client.execute_cell(notebook.cells[0], 0)
        for indexes in groups:
            started = time.perf_counter()
            for index in indexes:
                client.execute_cell(notebook.cells[index], index)
            times.append(time.perf_counter() - started)
        client.execute_cell(probe, 0)
        first = output_text(probe)
        e1_probe, e1_pass1 = stdout_lines(probe), e1_cells(notebook)
        for index, cell in enumerate(notebook.cells):
            client.execute_cell(cell, index)
        client.execute_cell(probe, 0)
        second = output_text(probe)
        finish_at = find_source(notebook, "finish()")
        baseline = output_text(notebook.cells[finish_at])
        saved = [
            (cell.source, copy.deepcopy(cell.get("outputs")), cell.get("execution_count"))
            for cell in notebook.cells
        ]
        try:
            probes = session_probes(client, notebook)
        except Exception as exc:
            probes = exc
        finally:
            for cell, (source, outputs, count) in zip(notebook.cells, saved):
                cell.source = source
                cell["outputs"] = list(outputs or [])
                cell["execution_count"] = count
    probes = probes if isinstance(probes, dict) else {"error": probes}
    probes["baseline"] = baseline
    probes["e1_probe"], probes["e1_pass1"] = e1_probe, e1_pass1
    return notebook, first, second, probes, times


def session_probes(client, notebook):
    prediction = find_source(notebook, "prediction_1 = ")
    notebook.cells[prediction].source = notebook.cells[prediction].source.replace(
        "Lower than the top 10.",
        "Counted again under Step 1.3.",
    )
    client.execute_cell(notebook.cells[prediction], prediction)
    rank_cell = find_source(notebook, 'step="1.3"')
    client.execute_cell(notebook.cells[rank_cell], rank_cell)
    finish_at = find_source(notebook, "finish()")
    client.execute_cell(notebook.cells[finish_at], finish_at)
    after = output_text(notebook.cells[finish_at])
    other = new_code(
        "from guided.show import show_rank, show_evaluation\n"
        'show_rank(questions[0], 99, "A different rank.", step="1.3")\n'
        "show_evaluation('other', ([4, 1, 1, 1], 0.75, 0.75, 0.50), result_start, 'other ranks', step='2.1')\n"
        "show_evaluation('no step', ([1, 1, 3, 1], 1.0, 1.0, 0.83), result_start)\n"
    )
    client.execute_cell(other, 0)
    empty_rank = new_code(
        "from guided.show import show_rank\n"
        'show_rank(questions[0], 25, "   ", step="1.3")\n'
    )
    client.execute_cell(empty_rank, 0)
    empty_eval = new_code(
        "from guided.show import show_evaluation\n"
        "show_evaluation('fixed 500, overlap 100', result_b, result_start, '  ', step='2.1')\n"
    )
    client.execute_cell(empty_eval, 0)
    step = new_code(
        "from guided.show import show_rank\n"
        "from guided.checks import finish\n"
        'show_rank(questions[0], 4, "Found by the step name.", step="1.3")\n'
        "finish()\n"
    )
    client.execute_cell(step, 0)
    return {
        "after": after,
        "other": output_text(other),
        "empty_rank": output_text(empty_rank),
        "empty_eval": output_text(empty_eval),
        "step": output_text(step),
    }


def hosts_in_probe(text):
    """Hosts after the HOSTS label. An empty list is a real empty list, not the word HOSTS."""
    line = line_value(text, "HOSTS")
    if not line.startswith("HOSTS"):
        return []
    rest = line[len("HOSTS") :].strip()
    if not rest:
        return []
    return [host for host in rest.split("|") if host]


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
    patterns = [
        "API" + "_KEY",
        "OPENAI" + "_API" + "_KEY",
        "get" + "pass",
        "load_" + "dotenv",
        r"import\s+openai\b",
        r"from\s+openai\b",
        r"import\s+generation\b",
        r"from\s+generation\b",
        r"import\s+dotenv\b",
        r"from\s+dotenv\b",
        r"openai\.OpenAI",
    ]
    skip = {".source", ".venv", ".session", "__pycache__"}
    bad = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in skip for part in path.parts):
            continue
        if path.suffix not in {".py", ".md", ".ipynb", ".txt"}:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            if re.search(pattern, text):
                bad.append(str(path.relative_to(ROOT)) + " " + pattern)
    return bad


def ranking_text(probe):
    return "\n".join(line for line in probe.splitlines() if line.startswith("RANKING"))


def check_reference(notebook, first, second, probes):
    errors = failed_cells(notebook)
    record("3 local run, twice in one kernel", not errors and "PROBE_OK" in first and "PROBE_OK" in second, "\n".join(item[1] for item in errors[:3]))
    if errors or "PROBE_OK" not in first:
        return False
    text = combined(notebook)
    ranks = line_value(first, "RANKS")
    nums = line_value(first, "NUMS")
    ranks_ok = ranks == "RANKS " + EXPECTED_RANKS
    if not ranks_ok:
        print("STOP AND REPORT: a measured rank differs. Full ranking follows.", flush=True)
        print(ranking_text(first), flush=True)
    record("E2 ranks", ranks_ok, "" if ranks_ok else ranks + "\n" + ranking_text(first))
    record("E3 recall and MRR", nums == "NUMS " + EXPECTED_NUMS, nums)
    # The notebook holds the second pass's outputs again. The first pass's were copied before that pass ran.
    passes = {"pass1": probes.get("e1_pass1", []), "pass2": e1_cells(notebook)}
    missing = e1_problems(passes, probes.get("e1_probe", []))
    print(e1_fragments(passes), flush=True)
    record("E1 chunk counts", not missing, "" if not missing else line_value(first, "COUNTS") + "\n" + e1_report(passes, missing, first, second))
    record("E4 evaluate is stable", "SAME True True True" in first and "SAME True True True" in second, line_value(first, "SAME"))
    record("E9 rank-25 chunk holds both facts", "CHUNK True True" in first, line_value(first, "CHUNK"))
    cell_13 = output_text(notebook.cells[find_source(notebook, 'step="1.3"')])
    cell_14 = output_text(notebook.cells[find_source(notebook, 'show_evaluation("recursive 500"')])
    cell_21 = output_text(notebook.cells[find_source(notebook, 'step="2.1"')])
    cell_22 = output_text(notebook.cells[find_source(notebook, 'step="2.2"')])
    happened = (
        WHAT_13 in cell_13
        and WHAT_13 not in cell_14
        and "What happened" not in cell_14
        and WHAT_21 in cell_21
        and WHAT_21 not in cell_22
        and WHAT_22 in cell_22
        and WHAT_22 not in cell_21
    )
    record("E7 what happened only for its recorded ranks", happened)
    lines_ok = (
        "Full answer in one chunk: 4 of 4 questions" in cell_14
        and ", was" not in cell_14
        and "Full answer in one chunk: 2 of 4 questions, was 4 of 4" in cell_21
        and "Full answer in one chunk: 4 of 4 questions, was 4 of 4" in cell_22
        and "| no single chunk |" in cell_21
        and "None" not in cell_21
        and "was 25, now 15" in cell_21
        and "was 1, now no single chunk" in cell_21
        and "Recall at 3: 75%" in cell_14
        and "Recall at 10: 75%" in cell_14
        and "MRR: 0.59" in cell_14
        and "Recall at 3: 25%, was 75%, change -50 percentage points." in cell_21
        and "MRR: 0.27, was 0.59, change -0.32." in cell_21
        and "Recall at 3: 100%, was 75%, change +25 percentage points." in cell_22
        and "MRR: 0.83, was 0.59, change +0.24." in cell_22
        and "Rank: 25" in cell_13
        and "In the top 3: no" in cell_13
        and "In the top 10: no" in cell_13
    )
    record("E9 coverage line and table", lines_ok)
    question = output_text(notebook.cells[find_source(notebook, "show_question(questions[0])")])
    record(
        "question one shows its fields and facts",
        "Q1" in question
        and "How long do I have to return my WH-1000?" in question
        and "15-day return window" in question
        and "date of delivery" in question,
    )
    record(
        "question four keeps two accepted sets apart",
        "\nor\n" in first and "The WH-500 has a rated battery life of approximately 8 hours." in first,
    )
    missing = [item for item in PRINTS if item not in text]
    record("printed text equals the reader copy", not missing, " | ".join(missing[:4]))
    needed = [
        "Project ready:",
        "9414fbb",
        "Ready. Continue with Part 1.",
        "**Stop point 1.**",
        "**Stop point 2.**",
        "**Your session summary**",
        "Execution level: Complete",
        "Lower than the top 10.",
        "No. A different cut can drop facts out of every chunk.",
        "It hides Q1. The chunk is ranked outside the top 10.",
        "The average hides which question missed and why.",
        "4 questions",
    ]
    absent = [item for item in needed if item not in text]
    record("reference run shows the session and the stop points", not absent, " | ".join(absent))
    bad_hosts = [host for host in hosts_in_probe(first) if not host_allowed(host)]
    empty_ok = hosts_in_probe("HOSTS") == [] and hosts_in_probe("HOSTS ") == []
    blocked = hosts_in_probe("HOSTS evil.example")
    record(
        "no host other than GitHub, Hugging Face, and the package index",
        not bad_hosts and empty_ok and blocked == ["evil.example"],
        " ".join(bad_hosts),
    )
    keys = key_scan()
    record(
        "E6 no key read and no model import",
        not keys and "SENT_NOTHING True" in first,
        " ".join(keys),
    )
    second_ok = line_value(second, "RANKS") == ranks and "PROBE_OK" in second
    record("rerun keeps the same measurement", second_ok, line_value(second, "RANKS"))
    return not errors and ranks_ok


def recorded_agreement():
    if not EXPORT.exists():
        return ["export missing"]
    document = json.loads(EXPORT.read_text(encoding="utf-8"))
    by_id = {item["build_id"]: item for item in document["builds"]}
    problems = []
    for build_id, total, ranks in BUILDS:
        build = by_id.get(build_id)
        if build is None:
            problems.append("missing " + build_id)
            continue
        if build["chunk_counts"]["total"] != total:
            problems.append(build_id + " total " + str(build["chunk_counts"]["total"]))
        for question_id, rank in zip(("Q1", "Q2", "Q3", "Q4"), ranks):
            top = build["results"][question_id]["top"]
            recorded = next((row["rank"] for row in top if row.get("label") == "all"), None)
            if recorded is not None:
                if rank != recorded:
                    problems.append(build_id + " " + question_id + " recorded " + str(recorded))
            elif not (rank is None or rank > 3):
                problems.append(build_id + " " + question_id + " notebook " + str(rank))
    return problems


def check_e10(probe):
    """The fixed 500 setting splits Q2 across two top chunks and cuts one Q3 fact."""
    top = line_value(probe, "E10_TOP")
    counted = line_value(probe, "E10_Q2")
    label = line_value(probe, "E10_Q2_LABEL")
    missing = line_value(probe, "E10_Q3_MISSING")
    facts = [line for line in probe.splitlines() if line.startswith("E10_Q3_FACT ")]
    tokens = counted[len("E10_Q2") :].split()
    holders = tokens[1:]
    used = set()
    for token in holders:
        used.update(part for part in token.split("|") if part)
    ok = (
        "troubleshooting-guide#2:1" in top
        and "troubleshooting-guide#1:3" in top
        and tokens[:1] == ["5"]
        and len(holders) == 5
        and "MISSING" not in holders
        and used == {"troubleshooting-guide#2", "troubleshooting-guide#1"}
        and label == "E10_Q2_LABEL all"
        and missing == "E10_Q3_MISSING 1"
    )
    detail = "\n".join([top, counted, label, missing, *facts])
    if not ok:
        print(
            "STOP AND REPORT: the fixed 500 setting does not match the strict measure.",
            flush=True,
        )
        print(detail, flush=True)
    record(
        "E10 fixed 500 splits Q2 across two top chunks and cuts one Q3 fact",
        ok,
        "" if ok else detail,
    )


def check_e11():
    """Reader copy equality for the notebook is check 2. These two texts must match it too."""
    whats = [item for item in PRINTS if item.startswith("**What happened.**")]
    compares = [item for item in PRINTS if item.startswith("The number hides") or item.startswith("An average says")]
    from guided.checks import _COMPARE_2
    from guided.show import WHAT_21

    notebook_ok = any(name.startswith("2 ") and passed for name, passed, _detail in RESULTS)
    texts_ok = (
        len(whats) == 3
        and len(compares) == 2
        and WHAT_21 == whats[1]
        and _COMPARE_2 == compares[1]
    )
    record(
        "E11 notebook matches reader copy v4 and the two printed texts match it",
        notebook_ok and texts_ok,
        "" if texts_ok else "printed text differs from the reader copy",
    )


def check_k1():
    text = Path(__file__).read_text(encoding="utf-8")
    named = set(re.findall(r'kernel_name\s*=\s*["\']([^"\']+)["\']', text))
    named.update(re.findall(r'KERNEL\s*=\s*["\']([^"\']+)["\']', text))
    extra = sorted(name for name in named if name != "python3")
    record("K1 the only kernel name is python3", named == {"python3"} and not extra, " ".join(extra))


@guard_kernel
def check_colab():
    session = tempfile.mkdtemp(prefix="part7-colab-")
    notebook = prepare(session, "colab")
    try:
        notebook = execute(notebook, session)
        errors = failed_cells(notebook)
        text = combined(notebook)
        ok = not errors and "Ready. Continue with Part 1." in text and "Execution level: Complete" in text
        record("15 simulated Colab run", ok, "\n".join(item[1] for item in errors[:2]))
    except Exception as exc:
        record("15 simulated Colab run", False, str(exc))


@guard_kernel
def check_restart():
    session = tempfile.mkdtemp(prefix="part7-restart-")
    notebook = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    notebook = execute(notebook, session, stop_on_error=True)
    index = find_source(notebook, "install_requirements")
    text = output_text(notebook.cells[index])
    later = any(cell.get("outputs") for cell in notebook.cells[index + 1 :])
    problems = stop_problems(
        text,
        RESTART_STOP,
        "next",
    )
    record("16 restart stop", not problems and not later, " ".join(problems))


@guard_kernel
def check_parts():
    session = tempfile.mkdtemp(prefix="part7-stop1-")
    notebook = prepare(session, "local", skip=('hidden = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    stop_index = find_source(notebook, "checkpoint(1, hidden)")
    text = output_text(notebook.cells[stop_index])
    later = any(cell.get("outputs") for cell in notebook.cells[stop_index + 1 :])
    record(
        "17 empty stop point 1 stops",
        stopped == stop_index and not later and not stop_problems(text, EMPTY_SENTENCE, "next"),
        " ".join(stop_problems(text, EMPTY_SENTENCE, "next")),
    )

    session = tempfile.mkdtemp(prefix="part7-skip-")
    notebook = prepare(session, "local")
    drop = set(shift(list(part_ranges()[1])))
    notebook.cells = [cell for index, cell in enumerate(notebook.cells) if index not in drop]
    marker = 'records_b = chunk_records(texts, "raw", "fixed", 500, 100)'
    search = find_source(notebook, marker)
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
    search = find_source(notebook, marker)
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
    record("S9 part 2 after part 0 alone stops at cell 23", ok, body[-500:] if not ok else "")

    session = tempfile.mkdtemp(prefix="part7-pred1-")
    notebook = prepare(session, "local", skip=('prediction_1 = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, 'step="1.3"')
    body = output_text(notebook.cells[search])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    record(
        "E7 empty prediction stops at step 1.3",
        stopped == search
        and not later
        and not stop_problems(body, PREDICTION_STOP, "next")
        and "Rank:" not in body
        and WHAT_13 not in body,
        body[-400:],
    )

    session = tempfile.mkdtemp(prefix="part7-pred2-")
    notebook = prepare(session, "local", skip=('prediction_2 = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, 'step="2.1"')
    body = output_text(notebook.cells[search])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    record(
        "E7 empty prediction stops at step 2.1",
        stopped == search
        and not later
        and not stop_problems(body, PREDICTION_STOP, "next")
        and "Full answer in one chunk" not in body
        and WHAT_21 not in body,
        body[-400:],
    )

    session = tempfile.mkdtemp(prefix="part7-stop2-")
    notebook = prepare(session, "local", skip=('per_question = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    index = find_source(notebook, "checkpoint(2, per_question)")
    body = output_text(notebook.cells[index])
    later = any(cell.get("outputs") for cell in notebook.cells[index + 1 :])
    record(
        "21 empty stop point 2 stops",
        stopped == index and not later and not stop_problems(body, EMPTY_SENTENCE, "next"),
        body[-400:],
    )


def tiny(source, session):
    notebook = load_nb()
    notebook.cells = [
        new_code("import os\nos.environ['PART7_GUIDED_SESSION_DIR'] = r'%s'\n" % session),
        new_code(source),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    notebook, stopped = run_until_stop(notebook, session)
    return notebook, stopped, output_text(notebook.cells[1])


@guard_kernel
def check_fast_stops():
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
            "Create and activate a virtual environment first. The steps are in rag/part7/README.md. Then run Steps 0.1 and 0.2 again.",
            "next",
        ),
        (
            "part 0",
            "from guided.show import show_question, show_rank, show_evaluation\n"
            "show_question({'id': 'Q1', 'text': 'x', 'accepted_sets': [['a']]})\n",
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
        session = tempfile.mkdtemp(prefix="part7-fast-")
        _notebook, stopped, text = tiny(source, session)
        problems = stop_problems(text, message, kind)
        ran_later = bool(_notebook.cells[2].get("outputs"))
        if problems or stopped != 1 or ran_later:
            notes.append(name + ": " + " ".join(problems) + " stopped " + str(stopped))
    session = tempfile.mkdtemp(prefix="part7-tok-")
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
        new_code("import os\nos.environ['PART7_GUIDED_SESSION_DIR'] = r'%s'\n" % session),
        new_code(source),
        new_code("from guided import show_details\nshow_details()\n"),
    ]
    notebook = execute(notebook, session)
    text = output_text(notebook.cells[1])
    shown = output_text(notebook.cells[2])
    problems = stop_problems(
        text,
        "The install did not finish. Check your internet connection. Then run Step 0.2 again.",
        "problem",
    )
    if problems or "tokenizers install failed" not in shown or not shown.rstrip().endswith(CONTACT):
        notes.append("tokenizers detail")
    clean = tempfile.mkdtemp(prefix="part7-details-")
    detail = load_nb()
    detail.cells = [
        new_code("import os\nos.environ['PART7_GUIDED_SESSION_DIR'] = r'%s'\n" % clean),
        new_code("from guided import show_details\nshow_details()\n"),
    ]
    detail = execute(detail, clean)
    shown = output_text(detail.cells[0] if False else detail.cells[1]).rstrip("\n")
    lines = shown.splitlines()
    if not lines or lines[0] != "No problem has been recorded in this session." or lines[-1] != CONTACT:
        notes.append("show_details default")
    record("22 every stop and problem", not notes, " | ".join(notes))


def project_status():
    project = ROOT / ".source" / "rag-in-practice-samples"
    head = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(
        ["git", "-C", str(project), "status", "--porcelain"],
        capture_output=True,
        text=True,
    )
    return head.stdout.strip(), status.stdout.strip()


def check_isolation(before_hash, rules_hash):
    head, status = project_status()
    rules_now = hashlib.sha256(RULES.read_bytes()).hexdigest() if RULES.exists() else ""
    hub = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    stray = []
    for line in hub.stdout.splitlines():
        path = line[3:].strip().replace("\\", "/")
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path.startswith("rag/part7/") or path.startswith("tools/"):
            continue
        if in_release_scope(path):
            continue
        stray.append(path)
    same_hash = notebook_hash() == before_hash
    ok = head == SOURCE and not status and rules_now == rules_hash and not stray and same_hash
    record(
        "E5 fetched project unchanged at the pinned commit",
        ok,
        "head %s status %s rules %s stray %s" % (head, status, rules_now == rules_hash, stray),
    )
    banned = []
    for path in (ROOT / "guided").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s*(import|from)\s+numpy\b", text, re.M):
            banned.append(path.name + " numpy")
        if re.search(r"\b(corpus|chunkers|retrieval|evidence|questions|generation)\._[A-Za-z0-9_]+", text):
            banned.append(path.name + " private")
        if "label_text" in text or re.search(r"\bsearch\s*\(", text):
            banned.append(path.name + " search or label")
        for name in ("html_to_text", "chunk_records", "build_index", "embed_texts", "recursive_chunks"):
            called = re.search(r"\b" + name + r"\s*\(", text)
            imported = re.search(r"\b(import|from)\s+" + name + r"\b", text)
            if called or imported:
                banned.append(path.name + " " + name)
    record("24 no numpy and no teaching calls in guided", not banned, " ".join(banned))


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
    contact_cells = sum(CONTACT in cell_text(cell) for cell in notebook.cells)
    record("S12 feedback message once, before the copyright", feedback_ok and contact_cells == 0)
    logo_lines = [line for line in notebook.cells[0].source.splitlines() if "&nbsp; **AI in Practice Hub**" in line]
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
        for src in re.findall(r'<img[^>]+src="([^"]+)"', cell.source):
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
        and "hub-reading-width" not in raw
    )
    record("S11 header logo", logo_ok, "line %s png %s %s" % (logo_hash, len(png), png_hash))
    phrase_hits = []
    for path in [NOTEBOOK, *sorted((ROOT / "guided").glob("*.py")), ROOT / "README.md"]:
        if PHRASE in path.read_text(encoding="utf-8").lower():
            phrase_hits.append(path.name)
    record("feedback form appears nowhere", not phrase_hits, " ".join(phrase_hits))


def write_log(session, events):
    folder = Path(session)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "part7_pilot_log.json").write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")


def read_log(session):
    return json.loads((Path(session) / "part7_pilot_log.json").read_text(encoding="utf-8"))


def event(kind, when, session_id, **fields):
    item = {"event": kind, "time": when.isoformat(timespec="seconds"), "session_id": session_id}
    item.update(fields)
    return item


def summary_fields(text):
    labels = (
        "Execution level:",
        "Started:",
        "Time to Ready:",
        "Time to stop point 1:",
        "Time to stop point 2:",
        "Estimated active learning time:",
        "Step 1.3 prediction:",
        "Step 2.1 prediction:",
        "Stop point 1:",
        "Stop point 2:",
    )
    found = {}
    for line in text.splitlines():
        stripped = line.strip()
        for label in labels:
            if stripped.startswith(label):
                found[label] = stripped
    return found


def check_s1(probes):
    if not isinstance(probes, dict) or "after" not in probes:
        return record("S1 rerun replaces one prediction and keeps the times", False, str(probes))
    before = summary_fields(probes["baseline"])
    after = summary_fields(probes["after"])
    labels = ("Time to Ready:", "Time to stop point 1:", "Time to stop point 2:")
    ok = (
        after.get("Step 1.3 prediction:") == "Step 1.3 prediction: Counted again under Step 1.3."
        and probes["after"].count("Counted again under Step 1.3.") == 1
        and "Lower than the top 10." not in probes["after"]
        and after.get("Step 2.1 prediction:") == before.get("Step 2.1 prediction:")
        and all(before.get(label) == after.get(label) and before.get(label) for label in labels)
        and before.get("Started:", "").split("   Finished:")[0] == after.get("Started:", "").split("   Finished:")[0]
    )
    record("S1 rerun replaces one prediction and keeps the times", ok, probes["after"][:800] if not ok else "")


def check_quiet(probes):
    if not isinstance(probes, dict):
        record("E7 other ranks stay quiet", False, str(probes))
        record("S8 prediction follows the step name", False, str(probes))
        return
    other = probes.get("other", "")
    empty_rank = probes.get("empty_rank", "")
    empty_eval = probes.get("empty_eval", "")
    step = probes.get("step", "")
    quiet = (
        "Rank: 99" in other
        and WHAT_13 not in other
        and WHAT_21 not in other
        and WHAT_22 not in other
        and "What happened" not in other
        and "Full answer in one chunk" in other
        and not stop_problems(empty_rank, PREDICTION_STOP, "next")
        and "Rank:" not in empty_rank
        and WHAT_13 not in empty_rank
        and not stop_problems(empty_eval, PREDICTION_STOP, "next")
        and "Full answer in one chunk" not in empty_eval
    )
    record("E7 other ranks and a blank prediction", quiet, other[:400] if not quiet else "")
    found = summary_fields(step)
    step_ok = (
        "Rank: 4" in step
        and WHAT_13 not in step
        and found.get("Step 1.3 prediction:") == "Step 1.3 prediction: Found by the step name."
        and "What happened" not in step
    )
    record("S8 prediction is found by its step name", step_ok, step[:600] if not step_ok else "")


def finish_source():
    return (
        "import os\n"
        "os.environ['PART7_GUIDED_SESSION_DIR'] = r'%s'\n"
        "from guided.checks import finish\n"
        "finish()\n"
    )


def part0_source():
    return (
        "import os\n"
        "os.environ['PART7_GUIDED_SESSION_DIR'] = r'%s'\n"
        "from guided.setup import get_project, install_requirements\n"
        "from guided.checks import finish\n"
        "get_project()\n"
        "install_requirements()\n"
        "finish()\n"
    )


@guard_kernel
def check_prepared():
    # S5. A 20-minute gap before stop point 2, adopted by a fresh kernel.
    base = datetime.now().replace(microsecond=0)
    session_id = "prepared-gap"
    session = tempfile.mkdtemp(prefix="part7-s5-")
    write_log(
        session,
        [
            event("setup", base - timedelta(minutes=22), session_id),
            event("ready", base - timedelta(minutes=21), session_id),
            event("stop_point", base - timedelta(minutes=21), session_id, number=1, sentence="one"),
            event("stop_point", base - timedelta(minutes=1), session_id, number=2, sentence="two"),
            event("restart_needed", base - timedelta(seconds=20), session_id),
        ],
    )
    summary = run_source(session, finish_source() % session)
    fields = summary_fields(summary)
    s5 = (
        fields.get("Time to stop point 2:") == "Time to stop point 2: 0:21 elapsed, estimated active 0:01"
        and "1 break of 0:20" in summary
        and "in total left out" in summary
    )
    record("S5 a 20-minute gap is elapsed time and one break", s5, summary if not s5 else "")

    session = tempfile.mkdtemp(prefix="part7-s6-")
    write_log(
        session,
        [
            event("setup", base - timedelta(minutes=12), session_id),
            event("ready", base - timedelta(minutes=11), session_id),
            event("stop_point", base - timedelta(minutes=11), session_id, number=1, sentence="one"),
            event("stop_point", base - timedelta(minutes=1), session_id, number=2, sentence="two"),
            event("restart_needed", base - timedelta(seconds=20), session_id),
        ],
    )
    summary = run_source(session, finish_source() % session)
    fields = summary_fields(summary)
    s6 = (
        fields.get("Time to stop point 2:") == "Time to stop point 2: 0:11 elapsed"
        and "estimated active" not in fields.get("Time to stop point 2:", "")
        and "(no break left out)" in summary
    )
    record("S6 a 10-minute gap is not a break", s6, summary if not s6 else "")
    record("S7 times are labeled elapsed or estimated", not durations_labeled(summary), " ".join(durations_labeled(summary)))

    # Boundary: under 30 minutes continues, 30 minutes starts a new session.
    def adopted(age_seconds):
        folder = tempfile.mkdtemp(prefix="part7-age-")
        when = datetime.now() - timedelta(seconds=age_seconds)
        write_log(folder, [event("restart_needed", when, "keep-me")])
        text = run_source(
            folder,
            "import os\n"
            "os.environ['PART7_GUIDED_SESSION_DIR'] = r'%s'\n"
            "import guided.setup as setup\n"
            "print('SESSION ' + setup.current_session_id())\n" % folder,
        )
        line = line_value(text, "SESSION")
        return line == "SESSION keep-me", line

    under, under_line = adopted(29 * 60)
    over, over_line = adopted(30 * 60)
    record("restart under 30 minutes keeps the session", under, under_line)
    record("restart at 30 minutes starts a session", not over, over_line)

    # S3. Five minutes before the restart, then a new kernel reaches Ready.
    session = tempfile.mkdtemp(prefix="part7-s3-")
    write_log(
        session,
        [
            event("setup", base - timedelta(minutes=5), "same-session"),
            event("restart_needed", base - timedelta(minutes=4), "same-session"),
        ],
    )
    summary = run_source(session, part0_source() % session)
    events = read_log(session)
    setups = [item for item in events if item["event"] == "setup"]
    ready = next(item for item in events if item["event"] == "ready")
    fields = summary_fields(summary)
    one_session = len({item["session_id"] for item in events}) == 1
    shown = fields.get("Time to Ready:", "")
    expected = "Time to Ready: " + hmm(setups[0]["time"], ready["time"]) + " elapsed"
    later = "Time to Ready: " + hmm(setups[-1]["time"], ready["time"]) + " elapsed"
    s3 = (
        one_session
        and len(setups) >= 2
        and shown == expected
        and expected != later
        and fields.get("Started:", "").startswith("Started: " + setups[0]["time"].replace("T", " "))
        and not durations_labeled(summary)
    )
    record("S3 restart five minutes later keeps the setup", s3, summary if not s3 else "")

    # S4. A restart 31 minutes ago is a new session.
    session = tempfile.mkdtemp(prefix="part7-s4-")
    write_log(
        session,
        [
            event("setup", base - timedelta(minutes=40), "old-session"),
            event("stop_point", base - timedelta(minutes=39), "old-session", number=2, sentence="OLD_SENTENCE"),
            event("restart_needed", base - timedelta(minutes=31), "old-session"),
        ],
    )
    summary = run_source(session, part0_source() % session)
    events = read_log(session)
    setups = [item for item in events if item["event"] == "setup"]
    fields = summary_fields(summary)
    s4 = (
        setups[-1]["session_id"] != "old-session"
        and "OLD_SENTENCE" not in summary
        and fields.get("Execution level:") == "Execution level: Not yet at Measured"
        and fields.get("Started:", "").startswith("Started: " + setups[-1]["time"].replace("T", " "))
        and fields.get("Time to stop point 2:") == "Time to stop point 2: not reached"
    )
    record("S4 restart 31 minutes later is a new session", s4, summary if not s4 else "")

    # S2. A second session over a finished log.
    session = tempfile.mkdtemp(prefix="part7-s2-")
    old = "earlier-session"
    morning = datetime(2020, 1, 2, 8, 0, 0)
    write_log(
        session,
        [
            event("setup", morning, old),
            event("ready", morning + timedelta(minutes=1), old),
            event("rank", morning + timedelta(minutes=2), old, step="1.3", prediction="OLD_PREDICTION_ONE"),
            event("evaluation", morning + timedelta(minutes=3), old, step="2.1", prediction="OLD_PREDICTION_TWO"),
            event("stop_point", morning + timedelta(minutes=4), old, number=1, sentence="OLD_SENTENCE_ONE"),
            event("stop_point", morning + timedelta(minutes=5), old, number=2, sentence="OLD_SENTENCE_TWO"),
            event("problem", morning + timedelta(minutes=6), old, message="old", detail="OLD_PROBLEM_DETAIL"),
            event("finish", morning + timedelta(minutes=7), old, level="Complete"),
        ],
    )
    notebook = prepare(session, "local", fills=False)
    finish_at = find_source(notebook, "finish()")
    notebook.cells.append(new_code("from guided import show_details\nshow_details()\n"))
    details_at = len(notebook.cells) - 1
    indexes = [0] + shift(list(part_ranges()[0])) + [finish_at, details_at]
    notebook = execute_indexes(notebook, session, indexes)
    summary = output_text(notebook.cells[finish_at])
    shown = output_text(notebook.cells[details_at]).rstrip("\n")
    fields = summary_fields(summary)
    today = datetime.now().strftime("%Y-%m-%d")
    log_text = (Path(session) / "part7_pilot_log.json").read_text(encoding="utf-8")
    fresh = (
        fields.get("Execution level:") == "Execution level: Not yet at Measured"
        and fields.get("Started:", "").startswith("Started: " + today)
        and "2020-01-02" not in summary
        and fields.get("Time to stop point 1:") == "Time to stop point 1: not reached"
        and fields.get("Time to stop point 2:") == "Time to stop point 2: not reached"
        and fields.get("Step 1.3 prediction:") == "Step 1.3 prediction: not reached"
        and fields.get("Step 2.1 prediction:") == "Step 2.1 prediction: not reached"
        and fields.get("Stop point 1:") == "Stop point 1: not reached"
        and fields.get("Stop point 2:") == "Stop point 2: not reached"
        and "OLD_PREDICTION_ONE" not in summary
        and "OLD_PREDICTION_ONE" in log_text
        and not fields.get("Time to Ready:", "").endswith("not reached")
        and not durations_labeled(summary)
    )
    detail_lines = shown.splitlines()
    details_ok = (
        bool(detail_lines)
        and detail_lines[0] == "No problem has been recorded in this session."
        and detail_lines[-1] == CONTACT
        and "OLD_PROBLEM_DETAIL" not in shown
    )
    record("S2 second session reports only its own part 0", fresh, "" if fresh else summary)
    record("S10 show_details ignores an earlier session", details_ok, shown)


@guard_kernel
def check_live_restart():
    """The notebook's own restart_needed event continues the session."""
    session = tempfile.mkdtemp(prefix="part7-live-restart-")
    first = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    execute(first, session, stop_on_error=True)
    events = read_log(session)
    if not events or events[-1].get("event") != "restart_needed":
        record("restart request continues the same session", False, "last event was not restart_needed")
        return
    session_id = events[-1]["session_id"]
    setup_time = next(item["time"] for item in events if item["event"] == "setup")
    summary = run_source(session, part0_source() % session)
    events = read_log(session)
    fields = summary_fields(summary)
    ok = (
        all(item.get("session_id") == session_id for item in events)
        and fields.get("Started:", "").startswith("Started: " + setup_time.replace("T", " "))
        and not fields.get("Time to Ready:", "").endswith("not reached")
    )
    record("restart request continues the same session", ok, summary if not ok else "")


def stored_bytes(rel):
    committed = subprocess.run(["git", "cat-file", "-e", "HEAD:" + rel], cwd=REPO, capture_output=True)
    if committed.returncode == 0:
        return subprocess.check_output(["git", "cat-file", "blob", "HEAD:" + rel], cwd=REPO)
    return (REPO / rel).read_bytes()


def check_portability():
    problems = []
    user = Path.home().name
    paths = []
    for path in (ROOT).rglob("*"):
        if not path.is_file():
            continue
        if any(part in {".source", ".venv", ".session", "__pycache__"} for part in path.parts):
            continue
        if path.suffix not in {".py", ".md", ".ipynb", ".txt", ".gitignore"} and path.name != ".gitignore":
            continue
        rel = path.relative_to(REPO).as_posix()
        paths.append(rel)
    for rel in paths:
        data = stored_bytes(rel)
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            problems.append(rel + " is not utf-8")
            continue
        if b"\r" in data:
            problems.append(rel + " is not LF in git")
        # A URL is not a drive letter, and the pinned project account is not a local path.
        if re.search(r"(^|[\\/])" + re.escape(user) + r"([\\/]|$)", text, re.I):
            problems.append(rel + " names the user")
        if re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]", text):
            problems.append(rel + " has a drive letter")
        # String and regex escapes are not paths. A path keeps a backslash between names.
        cleaned = re.sub(r"\\u[0-9a-fA-F]{4}", "", text)
        cleaned = re.sub(r"\\[^A-Za-z0-9]", "", cleaned)
        cleaned = re.sub(r"\\[nrtbfv]", "", cleaned)
        if rel != "rag/part7/README.md" and re.search(
            r"[A-Za-z0-9_.-]{2,}\\[A-Za-z0-9_.-]{2,}", cleaned
        ):
            problems.append(rel + " has a backslash path")
    record("S13 portable files, UTF-8, LF in git", not problems, " | ".join(problems))


def _git(args, text=True):
    return subprocess.run(args, cwd=REPO, capture_output=True, text=text)


def list_tracked_outside(part):
    """Tracked paths need no history. Root license files are part of every exercise."""
    listed = _git(["git", "ls-files", "-z"], text=False)
    if listed.returncode != 0:
        return None
    prefix = "rag/part%d/" % part
    allowed = {".gitignore", "LICENSE", "README.md"}
    bad = []
    for item in listed.stdout.split(b"\0"):
        if not item:
            continue
        name = item.decode("utf-8").replace(chr(92), "/")
        if name.startswith(prefix) or name.startswith("tools/") or name in allowed:
            continue
        bad.append(name)
    return bad


def list_history(part):
    """Use local main when this checkout has it, otherwise origin/main.

    A fresh clone of the pilot branch has no local main. No shared history
    is a failed check, not a skip: a depth-1 clone would otherwise pass.
    """
    ref = None
    for candidate in ("refs/heads/main", "refs/remotes/origin/main"):
        found = _git(["git", "show-ref", "--verify", "--quiet", candidate])
        if found.returncode == 0:
            ref = candidate
            break
    if ref is None:
        return None, None, None
    base = _git(["git", "merge-base", ref, "HEAD"])
    if base.returncode != 0 or not base.stdout.strip():
        return None, None, None
    diff = _git(["git", "diff", "--name-only", base.stdout.strip(), "HEAD"])
    if diff.returncode != 0:
        return ref, None, None
    prefix = "rag/part%d/" % part
    changed = []
    bad = []
    for line in diff.stdout.splitlines():
        name = line.strip().replace(chr(92), "/")
        if not name:
            continue
        changed.append(name)
        if name.startswith(prefix) or name.startswith("tools/"):
            continue
        bad.append(name)
    return ref, changed, bad


def list_worktree_outside(part):
    """Uncommitted and untracked paths. Ignored folders stay out of this list."""
    state = _git(["git", "status", "--porcelain", "--untracked-files=all"])
    if state.returncode != 0:
        return None
    prefix = "rag/part%d/" % part
    bad = []
    for line in state.stdout.splitlines():
        if not line.strip():
            continue
        path = line.split(maxsplit=1)[-1].replace(chr(92), "/")
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip()
        if path.startswith(prefix) or path.startswith("tools/"):
            continue
        bad.append(path)
    return bad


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
        env["PART7_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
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
        env["PART7_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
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
        env["PART7_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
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


def scope_report(part):
    missing = (
        "No main reference with shared history. Use a full clone "
        "made with git clone --branch part%d-guided-pilot." % part
    )
    if RELEASE_SCOPE is not None:
        return release_scope_report(REPO, missing)
    tracked = list_tracked_outside(part)
    if tracked is None:
        return False, "could not list tracked files"
    ref, changed, history_bad = list_history(part)
    if ref is None:
        return False, missing
    if changed is None:
        return False, "could not list changes from the merge base"
    work = list_worktree_outside(part)
    if work is None:
        return False, "could not read the working tree"
    bad = []
    for name in tracked + history_bad + work:
        if name not in bad:
            bad.append(name)
    detail = "%s %d paths" % (ref, len(changed))
    if bad:
        detail = detail + "\n" + "\n".join(bad)
    return not bad, detail


def check_scope():
    scope_ok, detail = scope_report(7)
    status_ok, status_detail = check_project_status()
    record("STAT1 a project check that cannot finish is not Ready", status_ok, status_detail)
    status_ok, status_detail = check_numpy_routes()
    record("KEEP1 the tested Colab NumPy stays and every other state uses the pin", status_ok, status_detail)
    status_ok, status_detail = check_install_stops()
    record("INST1 a wrong installed version gets its own message", status_ok, status_detail)
    if RELEASE_SCOPE is not None:
        controls_ok, controls = release_scope_controls(REPO, "No main reference with shared history.")
        record("RSCOPE release scope controls", controls_ok, controls)
    passed = record("scope is rag/part7 and tools", scope_ok, "" if scope_ok else detail)
    if passed:
        print(detail, flush=True)


def export_themes(notebook):
    import importlib.util
    import nbformat

    folder = Path(tempfile.mkdtemp(prefix="part7-html-"))
    path = folder / "executed.ipynb"
    nbformat.write(notebook, str(path))
    spec = importlib.util.spec_from_file_location("hub_export_html", EXPORTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pages = {}
    for theme in ("light", "dark"):
        html_path = module.export_html(path, folder / (theme + ".html"), theme)
        pages[theme] = html_path.read_text(encoding="utf-8")
    print("HTML_DIR", folder, flush=True)
    return pages


def check_export(notebook):
    if notebook is None or failed_cells(notebook):
        record("13 light and dark HTML previews", False, "no clean executed notebook")
        return
    try:
        pages = export_themes(notebook)
    except Exception as exc:
        record("13 light and dark HTML previews", False, str(exc))
        return
    problems = []
    for theme, html in pages.items():
        if html.count('id="hub-reading-width"') != 1:
            problems.append(theme + " style")
        if 'alt="Logo"' not in html or html.count('alt="Logo"') != 1:
            problems.append(theme + " logo " + str(html.count('alt="Logo"')))
        if "Your session summary" not in html:
            problems.append(theme + " summary")
        if PHRASE in html.lower():
            problems.append(theme + " phrase")
    record("13 light and dark HTML previews", not problems, " ".join(problems))


def outside_notebook_guard():
    import guided.setup as setup
    from guided.checks import needs_part
    from guided.setup import GuidedStop

    session = tempfile.mkdtemp(prefix="part7-guard-")
    os.environ["PART7_GUIDED_SESSION_DIR"] = session
    setup._session_id = None
    setup.mark_for_tests(fetched=False, ready=False)
    try:
        try:
            needs_part(1)
            return False
        except GuidedStop as exc:
            if PART0_STOP not in str(exc):
                return False
        setup._session_id = None
        setup.mark_for_tests(fetched=True, ready=True)
        try:
            needs_part(1)
            needs_part(99)
            return True
        finally:
            setup.mark_for_tests(fetched=False, ready=False)
    finally:
        setup._session_id = None
        os.environ.pop("PART7_GUIDED_SESSION_DIR", None)


def dash_scan():
    bad = []
    for path in [ROOT / "README.md", *sorted((ROOT / "guided").glob("*.py"))]:
        text = path.read_text(encoding="utf-8")
        if "\u2014" in text or "\u2013" in text:
            bad.append(path.name)
    return bad


RELEASE_URL = "https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_TAG = "rag-v1.4"
RELEASE_PART = "rag/part7"
RELEASE_PROBLEM_LINE = (
    "Stopped by a problem. The message above says how to fix it and what to run again."
)
RELEASE_RENDERED = []
BASE_README_COMMIT = "4d23ab9f683cdbadb3a02025a4f5271fcc72d850"
RELEASE_CLONE = "git clone --branch rag-v1.4 https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_DETACHED = (
    'Git reports that the copy is in "detached HEAD" state. '
    "That is expected: you have the fixed release rag-v1.4."
)


def release_git(*args, cwd=None):
    return subprocess.run(
        list(args), cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


def release_cell3_source():
    """The notebook Cell 3, without the final get_project() line."""
    source = cell_text(load_nb().cells[2])
    lines = [line for line in source.splitlines() if not line.startswith("get_project()")]
    return "\n".join(lines) + "\n"


def make_release_repo(root):
    """A temporary repository of HEAD, tagged rag-v1.4, plus two later commits."""
    src = os.path.join(root, "src")
    head = release_git("git", "-C", str(REPO), "rev-parse", "HEAD")
    os.makedirs(src)
    release_git("git", "init", "-q", src)
    release_git("git", "-C", src, "fetch", "-q", str(REPO), head)
    release_git("git", "-C", src, "checkout", "-q", "FETCH_HEAD")
    for key, value in (("user.email", "t@t"), ("user.name", "t")):
        release_git("git", "-C", src, "config", key, value)
    release_git("git", "-C", src, "checkout", "-q", "-b", "release-src")
    release_git("git", "-C", src, "tag", "-a", RELEASE_TAG, "-m", "r")
    helpers = release_git("git", "-C", src, "rev-parse", "HEAD:" + RELEASE_PART + "/guided")
    readme = os.path.join(src, "rag", "part7", "README.md")
    with open(readme, "a", encoding="utf-8") as handle:
        handle.write("readme 2\n")
    release_git("git", "-C", src, "commit", "-qam", "readme only")
    other_same_tree = release_git("git", "-C", src, "rev-parse", "HEAD")
    init = os.path.join(src, "rag", "part7", "guided", "__init__.py")
    planted = (
        "import os\n"
        "open(os.environ['MARKER'], 'w').write('ran')\n"
        "from guided.checks import checkpoint, finish, needs_part\n"
        "from guided.setup import get_project, show_details\n"
        "__all__ = ['get_project', 'checkpoint', 'finish', 'show_details', 'needs_part']\n"
    )
    with open(init, "w", encoding="utf-8") as handle:
        handle.write(planted)
    release_git("git", "-C", src, "commit", "-qam", "different helper")
    other_tree = release_git("git", "-C", src, "rev-parse", "HEAD")
    release_git("git", "-C", src, "checkout", "-q", RELEASE_TAG)
    bundle = os.path.join(root, "b.bundle")
    release_git("git", "-C", src, "bundle", "create", bundle, RELEASE_TAG, "release-src")
    return src, bundle, helpers, other_same_tree, other_tree


def install_release_standins(shown):
    sys.modules["google"] = types.ModuleType("google")
    sys.modules["google.colab"] = types.ModuleType("google.colab")
    display_mod = types.ModuleType("IPython.display")
    display_mod.Markdown = lambda text: text
    display_mod.display = lambda text: shown.append(text)
    sys.modules["IPython.display"] = display_mod


class FailingLsFiles:
    """Stand-in subprocess that fails only when git ls-files is asked."""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def run(self, cmd, *args, **kwargs):
        parts = cmd if isinstance(cmd, (list, tuple)) else str(cmd).split()
        if "ls-files" in parts:
            class Result:
                returncode = 1
                stdout = ""
                stderr = "ls-files failed"

            return Result()
        return self._real.run(cmd, *args, **kwargs)


def run_release_cell(
    content,
    bundle_or_missing,
    marker,
    preload_guided_from=None,
    preload_module=None,
    probe=None,
    fail_ls_files=False,
):
    content_fwd = content.replace("\\", "/")
    code = release_cell3_source().replace("/content/", content_fwd + "/")
    cfg = os.path.join(content, "gitconfig")
    bundle_fwd = bundle_or_missing.replace("\\", "/")
    with open(cfg, "w", encoding="utf-8") as handle:
        handle.write(
            '[url "%s"]\n\tinsteadOf = %s\n[advice]\n\tdetachedHead = false\n'
            % (bundle_fwd, RELEASE_URL)
        )
    env = dict(os.environ, GIT_CONFIG_GLOBAL=cfg, MARKER=marker)
    old_env = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    saved_guided = {
        key: value
        for key, value in sys.modules.items()
        if key == "guided" or key.startswith("guided.")
    }
    for key in saved_guided:
        del sys.modules[key]
    saved_path = list(sys.path)
    saved_subprocess = sys.modules.get("subprocess")
    shown = []
    install_release_standins(shown)
    if fail_ls_files:
        sys.modules["subprocess"] = FailingLsFiles(saved_subprocess or subprocess)
    if preload_guided_from:
        sys.path.insert(0, preload_guided_from)
        importlib.import_module("guided")
        sys.path.remove(preload_guided_from)
    if preload_module is not None:
        sys.modules["guided"] = preload_module
    namespace = {"__name__": "__cell__"}
    outcome = "ok"
    RELEASE_RENDERED.clear()
    try:
        exec(compile(code, "cell3", "exec"), namespace)
        outcome = "ok"
    except Exception as exc:
        outcome = type(exc).__name__
        if hasattr(exc, "_render_traceback_"):
            RELEASE_RENDERED.extend(exc._render_traceback_())
        if probe is not None:
            probe.append(
                any(
                    path.replace("\\", "/").endswith("try-it-yourself-rag-v1.4/rag/part7")
                    for path in sys.path
                )
            )
    finally:
        for key in list(sys.modules):
            if key == "guided" or key.startswith("guided.") or key in ("google", "google.colab"):
                del sys.modules[key]
        sys.modules.pop("IPython.display", None)
        if saved_subprocess is not None:
            sys.modules["subprocess"] = saved_subprocess
        sys.modules.update(saved_guided)
        sys.path[:] = saved_path
        os.environ.clear()
        os.environ.update(old_env)
    kind = None
    if shown:
        text = shown[-1]
        kind = (
            "A"
            if "does not match" in text
            else "B"
            if "already loaded" in text
            else "C"
            if "could not reach" in text
            else "?"
        )
    return outcome, kind, os.path.exists(marker)


def release_snapshot(path):
    found = []
    for folder, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(folder, name)
            found.append((os.path.relpath(full, path), open(full, "rb").read()))
    return sorted(found)


def release_home(content):
    return os.path.join(content, "try-it-yourself-rag-v1.4")


def run_release_case(name, expect_outcome, expect_kind, fn):
    root = tempfile.mkdtemp(prefix="part7-release-")
    content = os.path.join(root, "content")
    os.makedirs(content)
    try:
        src, bundle, helpers, same_tree, other_tree = make_release_repo(root)
        marker = os.path.join(root, "marker")
        outcome, kind, ran, extra = fn(
            root, content, src, bundle, helpers, same_tree, other_tree, marker
        )
        ok = (
            outcome.startswith(expect_outcome)
            and kind == expect_kind
            and not ran
            and extra
        )
        detail = "outcome=%s problem=%s marker=%s extra=%s" % (outcome, kind, ran, extra)
        record(name, ok, "" if ok else detail)
    except Exception as exc:
        record(name, False, " ".join(str(exc).split()) or type(exc).__name__)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def rr1(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = run_release_cell(content, bundle, marker)
    return out + (os.path.isdir(release_home(content)),)


def rr2(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    os.makedirs(os.path.join(home, "rag", "part7", ".source", "x", "part5"), exist_ok=True)
    with open(os.path.join(home, "rag", "part7", ".source", "x", "part5", "corpus.py"), "w") as handle:
        handle.write("x=1\n")
    os.makedirs(os.path.join(home, "rag", "part7", "guided", "__pycache__"), exist_ok=True)
    with open(
        os.path.join(home, "rag", "part7", "guided", "__pycache__", "setup.cpython-312.pyc"),
        "wb",
    ) as handle:
        handle.write(b"\0")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr3(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    old = os.path.join(content, "try-it-yourself")
    release_git("git", "clone", "-q", src, old)
    release_git("git", "-C", old, "checkout", "-q", other_tree)
    before = release_snapshot(old)
    out = run_release_cell(content, bundle, marker)
    return out + (release_snapshot(old) == before,)


def rr4(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    home = release_home(content)
    release_git("git", "clone", "-q", src, home)
    release_git("git", "-C", home, "checkout", "-q", other_tree)
    before = release_snapshot(home)
    out = run_release_cell(content, bundle, marker)
    return out + (release_snapshot(home) == before,)


def rr5(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    home = release_home(content)
    os.makedirs(home)
    out = run_release_cell(content, bundle, marker)
    return out + (os.listdir(home) == [],)


def rr6(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part7", "README.md")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("edit\n")
    out = run_release_cell(content, bundle, marker)
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return out + (text.endswith("edit\n"),)


def rr7a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    home = release_home(content)
    release_git("git", "clone", "-q", src, home)
    release_git("git", "-C", home, "checkout", "-q", same_tree)
    release_git("git", "-C", home, "tag", "-f", RELEASE_TAG, same_tree)
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr7b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    release_git(
        "git",
        "-C",
        home,
        "-c",
        "user.email=t@t",
        "-c",
        "user.name=t",
        "tag",
        "-f",
        "-a",
        RELEASE_TAG,
        "-m",
        "other",
        "HEAD",
    )
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr8(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    other = os.path.join(root, "otherpart")
    os.makedirs(os.path.join(other, "guided"))
    with open(os.path.join(other, "guided", "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write('def get_project():\n    return "other"\n')
    out = run_release_cell(content, bundle, marker, preload_guided_from=other)
    return out + (True,)


def rr13a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part7", "json.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("open(__import__('os').environ['MARKER'],'w').write('ran')\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr13b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part7", "json.pyc")
    with open(path, "wb") as handle:
        handle.write(b"\0")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr14(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = run_release_cell(content, os.path.join(root, "missing.bundle"), marker)
    return out + (not os.path.exists(release_home(content)),)


def rr2b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    content_fwd = content.replace("\\", "/")
    code = release_cell3_source().replace("/content/", content_fwd + "/")
    cfg = os.path.join(content, "gitconfig")
    with open(cfg, "w", encoding="utf-8") as handle:
        handle.write(
            '[url "%s"]\n\tinsteadOf = %s\n' % (bundle.replace("\\", "/"), RELEASE_URL)
        )
    old_env = dict(os.environ)
    os.environ["GIT_CONFIG_GLOBAL"] = cfg
    os.environ["MARKER"] = marker
    shown = []
    install_release_standins(shown)
    saved_path = list(sys.path)
    saved_guided = {
        key: value
        for key, value in sys.modules.items()
        if key == "guided" or key.startswith("guided.")
    }
    for key in saved_guided:
        del sys.modules[key]
    outcomes = []
    try:
        for _ in range(2):
            namespace = {}
            try:
                exec(compile(code, "cell3", "exec"), namespace)
                outcomes.append("ok")
            except Exception as exc:
                outcomes.append(type(exc).__name__)
    finally:
        for key in list(sys.modules):
            if key == "guided" or key.startswith("guided.") or key in (
                "google",
                "google.colab",
                "IPython.display",
            ):
                del sys.modules[key]
        sys.modules.update(saved_guided)
        sys.path[:] = saved_path
        os.environ.clear()
        os.environ.update(old_env)
    outcome = "ok" if outcomes == ["ok", "ok"] else str(outcomes)
    kind = None if not shown else "?"
    return outcome, kind, os.path.exists(marker), True


def rr7c(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    release_git("git", "-C", home, "fetch", "-q", src, same_tree)
    release_git("git", "-C", home, "checkout", "-q", same_tree)
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr15(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    out = run_release_cell(content, bundle, marker, fail_ls_files=True)
    return out + (True,)


def rr16a(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part7", "my helper.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr16b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part7", "\u00fcber.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr17(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    with open(os.path.join(home, "rag", "part7", "notes file.txt"), "w", encoding="utf-8") as handle:
        handle.write("notes\n")
    os.makedirs(os.path.join(home, "rag", "part7", ".source", "a b"), exist_ok=True)
    with open(
        os.path.join(home, "rag", "part7", ".source", "a b", "c d.py"), "w", encoding="utf-8"
    ) as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr18(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    other = os.path.join(root, "otherpart")
    os.makedirs(os.path.join(other, "guided"))
    with open(os.path.join(other, "guided", "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write('def get_project():\n    return "other"\n')
    seen = []
    out = run_release_cell(
        content, bundle, marker, preload_guided_from=other, probe=seen
    )
    return out + (seen == [False],)


def rr19(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = run_release_cell(
        content, bundle, marker, preload_module=types.ModuleType("guided")
    )
    return out + (True,)


def rr20(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    seen = []
    out_c = run_release_cell(content, os.path.join(root, "missing.bundle"), marker)
    seen.append((out_c[1], list(RELEASE_RENDERED)))
    other = os.path.join(root, "otherpart")
    os.makedirs(os.path.join(other, "guided"))
    with open(os.path.join(other, "guided", "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write('def get_project():\n    return "other"\n')
    out_b = run_release_cell(content, bundle, marker, preload_guided_from=other)
    seen.append((out_b[1], list(RELEASE_RENDERED)))
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part7", "README.md")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("edit\n")
    out_a = run_release_cell(content, bundle, marker)
    seen.append((out_a[1], list(RELEASE_RENDERED)))
    ok = seen == [
        ("C", [RELEASE_PROBLEM_LINE]),
        ("B", [RELEASE_PROBLEM_LINE]),
        ("A", [RELEASE_PROBLEM_LINE]),
    ]
    return "SetupStop", "A", False, ok


def check_helpers_value():
    source = cell_text(load_nb().cells[2])
    match = re.search(r'^HELPERS = "([0-9a-f]{40})"$', source, re.M)
    found = match.group(1) if match else ""
    expected = subprocess.run(
        ["git", "rev-parse", "HEAD:rag/part7/guided"],
        cwd=REPO,
        capture_output=True,
        text=True,
    ).stdout.strip()
    record("HELPERS", found == expected and bool(found), found + " " + expected)


def check_readme_release():
    current = (ROOT / "README.md").read_text(encoding="utf-8")
    previous = subprocess.run(
        ["git", "show", BASE_README_COMMIT + ":rag/part7/README.md"],
        cwd=REPO,
        capture_output=True,
        text=True,
    ).stdout
    old_clone = "git clone --branch part7-guided-pilot https://github.com/aiinpracticehub/try-it-yourself.git"
    expected = previous.replace(old_clone, RELEASE_CLONE)
    marker = (
        "jupyter notebook part7_guided.ipynb\n```\n\n"
        "The notebook's first two steps"
    )
    expected = expected.replace(
        marker,
        "jupyter notebook part7_guided.ipynb\n```\n\n"
        + RELEASE_DETACHED
        + "\n\nThe notebook's first two steps",
        1,
    )
    clone_ok = current.count(RELEASE_CLONE) == 2
    paragraph_ok = RELEASE_DETACHED in current
    same_rest = current.replace("\r\n", "\n") == expected.replace("\r\n", "\n")
    record(
        "README",
        clone_ok and paragraph_ok and same_rest,
        "" if clone_ok and paragraph_ok and same_rest else "README differs from the release lines",
    )


def check_release():
    cases = (
        ("RR1 fresh runtime", "ok", None, rr1),
        ("RR2 rerun, with .source and __pycache__ present", "ok", None, rr2),
        ("RR3 old /content/try-it-yourself untouched", "ok", None, rr3),
        ("RR4 folder at a commit with another helper tree", "SetupStop", "A", rr4),
        ("RR5 partial clone, no valid HEAD", "SetupStop", "A", rr5),
        ("RR6 a tracked file modified", "SetupStop", "A", rr6),
        ("RR7a same helper tree, other commit, local tag moved", "SetupStop", "A", rr7a),
        ("RR7b local tag id differs from the published one", "SetupStop", "A", rr7b),
        ("RR8/9 guided already loaded from elsewhere", "SetupStop", "B", rr8),
        ("RR13 untracked json.py", "SetupStop", "A", rr13a),
        ("RR13 untracked .pyc", "SetupStop", "A", rr13b),
        ("RR14 GitHub unreachable", "SetupStop", "C", rr14),
        ("RR2b second run in the same kernel, guided cached from the release", "ok", None, rr2b),
        ("RR7c published tag intact, HEAD moved to a same-tree commit", "SetupStop", "A", rr7c),
        ("RR15 listing of untracked files fails: fail closed", "SetupStop", "A", rr15),
        ("RR16 untracked .py with a space in its name", "SetupStop", "A", rr16a),
        ("RR16 untracked .py with a non-ASCII name", "SetupStop", "A", rr16b),
        ("RR17 no false positive: a .txt with a space, and .source with spaces", "ok", None, rr17),
        (
            "RR18 guided already loaded elsewhere: stopped before the release folder is put on the path",
            "SetupStop",
            "B",
            rr18,
        ),
        ("RR19 guided already loaded with no file", "SetupStop", "B", rr19),
        ("RR20 Problems A, B and C each end with the Problem stop line", "SetupStop", "A", rr20),
    )
    for name, outcome, kind, fn in cases:
        run_release_case(name, outcome, kind, fn)
    check_helpers_value()
    check_readme_release()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader-copy", required=True)
    parser.add_argument("--release-scope", help="file with the approved base and exact paths of a release")
    args = parser.parse_args()
    use_release_scope(parser, args.release_scope, ROOT.parents[1])
    reader_text = Path(args.reader_copy).read_text(encoding="utf-8")
    reader_cells = parse_reader_copy(reader_text)
    PRINTS[:] = []
    for line in reader_text.splitlines():
        if not line.startswith("[PRINTS] "):
            continue
        text = line[len("[PRINTS] ") :]
        if len(text) >= 2 and text.startswith("`") and text.endswith("`") and text.count("`") == 2:
            text = text[1:-1]
        PRINTS.append(text)
    before = notebook_hash()
    rules_before = hashlib.sha256(RULES.read_bytes()).hexdigest() if RULES.exists() else ""
    jupyter_data = tempfile.mkdtemp(prefix="part7-jupyter-data-")
    jupyter_path = tempfile.mkdtemp(prefix="part7-jupyter-path-")
    os.environ["JUPYTER_DATA_DIR"] = jupyter_data
    os.environ["JUPYTER_PATH"] = jupyter_path
    check_bare()
    check_notebook(reader_cells)
    check_e11()
    check_k1()
    record(
        "K2 only the environment kernel is visible",
        os.environ.get("JUPYTER_DATA_DIR") == jupyter_data
        and os.environ.get("JUPYTER_PATH") == jupyter_path
        and os.listdir(jupyter_data) == []
        and os.listdir(jupyter_path) == [],
    )
    check_messages()
    if not RESULTS[0][1] or not RESULTS[1][1]:
        sys.exit(1)

    session = tempfile.mkdtemp(prefix="part7-ref-")
    local = None
    probes = None
    try:
        local, first, second, probes, times = run_reference(session)
    except KernelStartError as exc:
        record("3 local run, twice in one kernel", False, str(exc))
        first = second = ""
        times = []
    except Exception as exc:
        record("3 local run, twice in one kernel", False, " ".join(str(exc).split()) or "the notebook run failed")
        first = second = ""
        times = []
    else:
        print(
            "PART_SECONDS %.3f %.3f %.3f" % (times[0], times[1], times[2]),
            flush=True,
        )
        check_reference(local, first, second, probes)
        check_e10(first)
        problems = recorded_agreement()
        record("E8 agrees with the recorded top three", not problems, " ".join(problems))
        check_s1(probes)
        check_quiet(probes)
        if PHRASE in combined(local).lower():
            record("feedback form stays out of the run", False)
        else:
            record("feedback form stays out of the run", True)
        record(
            "S9 after parts 0 and 1 the notebook finishes",
            not failed_cells(local) and "Execution level: Complete" in combined(local),
        )

    rules_hash = hashlib.sha256(RULES.read_bytes()).hexdigest() if RULES.exists() else rules_before
    check_colab()
    check_restart()
    check_live_restart()
    check_parts()
    check_fast_stops()
    check_prepared()
    check_isolation(before, rules_hash)
    check_portability()
    check_scope()
    record("27 needs_part outside IPython does nothing once ready", outside_notebook_guard())
    dashes = dash_scan()
    record("helpers and readme have no em or en dashes", not dashes, " ".join(dashes))
    check_export(local)
    check_release()

    import nbformat

    if local is not None and not failed_cells(local):
        path = Path(tempfile.gettempdir()) / "part7-executed.ipynb"
        nbformat.write(local, str(path))
        print("EXECUTED", path, flush=True)
    failed = [item for item in RESULTS if not item[1]]
    print("RESULT %s passed, %s failed" % (len(RESULTS) - len(failed), len(failed)), flush=True)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
