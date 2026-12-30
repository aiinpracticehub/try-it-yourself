# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 4 guided notebook.

From rag/part4, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to the reader copy>"
"""

import argparse
import ast
import base64
import copy
import hashlib
import importlib
import io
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
NOTEBOOK = ROOT / "part4_guided.ipynb"
CELL = re.compile(r"^\*\*\[(MD|CODE)\] Cell (\d+)\*\*$")
ENDS = ("[OUTPUT", "[PRINTS", "[STOPS", "[NOTE]", "**Expected")
SOURCE = "9414fbb73268202b47728687d9c79fa15093ed79"
LOG_NAME = "part4_pilot_log.json"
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
    "Run Steps 1.1 to 1.5, then run this cell again."
)
PREDICTION_STOP = (
    "Write your prediction in the cell above and run that cell. Then run this cell again."
)
EMPTY_SENTENCE = "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it."
PART0_STOP = (
    "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, then run this cell again."
)
STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}
VENV_STOP = (
    "Create and activate a virtual environment first. The steps are in rag/part4/README.md. Then run Steps 0.1 and 0.2 again."
)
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
    ('prediction_a = ""', 'prediction_a = "The semantic search."'),
    ('prediction_b = ""', 'prediction_b = "The keyword search."'),
    ('prediction_combined = ""', 'prediction_combined = "Only one of the two, until it is measured."'),
    (
        'two_searches = ""',
        'two_searches = "Keyword needs shared words, and semantic treats warranty chunks as alike."',
    ),
    (
        'when_it_helps = ""',
        'when_it_helps = "It helps when both lists contain the chunk, so I would measure it first."',
    ),
)
TOPS = {
    "SEM_A": ([("return-policy#3", "0.428"), ("return-policy#4", "0.403"), ("return-policy#5", "0.354")], 3),
    "KW_A": (
        [("firmware-changelog#5", "4.723"), ("troubleshooting-guide#12", "4.723"), ("return-policy#5", "3.807")],
        3,
    ),
    "SEM_B": ([("warranty-terms#7", "0.420"), ("warranty-terms#5", "0.419"), ("warranty-terms#3", "0.392")], 3),
    "KW_B": (
        [("warranty-terms#2", "5.875"), ("warranty-terms#3", "5.469"), ("warranty-terms#4", "5.469")],
        3,
    ),
    "COMB_B": (
        [("warranty-terms#2", "0.0320"), ("warranty-terms#3", "0.0320"), ("warranty-terms#7", "0.0309")],
        4,
    ),
    "COMB_A": (
        [("return-policy#5", "0.0317"), ("return-policy#2", "0.0308"), ("return-policy#3", "0.0164")],
        4,
    ),
}
FACT_A = "return-policy#4"
FACT_B = "warranty-terms#2"
RESULTS = []
SCORE_NOTES = []


def parse_reader_copy(text):
    """Return [(kind, source)] for every cell, in order. Same rules as the source exercise."""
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


def session_literal(session):
    return Path(session).as_posix()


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
        "os.environ['PART4_GUIDED_SESSION_DIR'] = %r" % session_literal(session),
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
            "exercise = Path(%r)\n"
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


def execute(notebook, session, repeats=1, stop_on_error=False):
    from nbclient import NotebookClient

    env = {"PART4_GUIDED_SESSION_DIR": session, "PYTHONUTF8": "1"}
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

    os.environ["PART4_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    with client.setup_kernel():
        for index in indexes:
            client.execute_cell(notebook.cells[index], index)
    return notebook


def run_until_stop(notebook, session):
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    os.environ["PART4_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    stopped = None
    with client.setup_kernel():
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


COUNT_CELL = 'print(len(chunk_ids), "chunks indexed")'


def count_problem(notebook):
    """Why the chunk count is not proven, or nothing.

    The whole line must be printed once, by the cell that counts. 145 chunks indexed is another count.
    The reasons are fixed texts, so none of them repeats what the notebook showed.
    """
    try:
        at = find_source(notebook, COUNT_CELL)
    except KeyError:
        return "count: the cell that prints it is missing"
    found = [
        (index, line)
        for index, cell in enumerate(notebook.cells)
        for text in stdout_runs(cell)
        for line in text.splitlines(True)
        if "chunks indexed" in line
    ]
    if not found:
        return "count: no whole line was printed"
    if len(found) > 1:
        return "count: more than one line was printed"
    if found[0][0] != at:
        return "count: another cell printed it"
    return "" if found[0][1] == "45 chunks indexed\n" else "count: the line is not the expected one"


def level_problem(notebook, level):
    """Why the execution level is not proven, or nothing. It is one line of the one session summary."""
    try:
        at, = [i for i, cell in enumerate(notebook.cells) if cell.get("cell_type") == "code" and cell_text(cell).strip() == "finish()"]
    except ValueError:
        return "status: the summary cell is missing"
    title = "**Your session summary**"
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
    if found[0][0] != at:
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
    if lines[:2] != ["This session", "  Execution level: " + level]:
        return "status: the execution level is not the expected one"
    return ""


def cell_problem(notebook):
    """The first cell that stopped with an error, by number only."""
    bad = failed_cells(notebook)
    return "cell: an error in cell " + str(bad[0][0]) + " of the test copy" if bad else ""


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


def prints_of(reader_text):
    return [line[len("[PRINTS] ") :] for line in reader_text.splitlines() if line.startswith("[PRINTS] ")]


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
            path = (getattr(mod, "__file__", "") or "").replace(chr(92), "/")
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
    same = len(notebook.cells) == len(reader_cells) == 31
    detail = []
    if len(notebook.cells) != 31 or len(reader_cells) != 31:
        detail.append("counts %s %s" % (len(notebook.cells), len(reader_cells)))
    kinds = {"MD": 0, "CODE": 0}
    for kind, _source in reader_cells:
        kinds[kind] += 1
    if kinds != {"MD": 15, "CODE": 16}:
        same = False
        detail.append("kinds " + str(kinds))
    if len(notebook.cells) == len(reader_cells):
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


def check_helper_texts(reader_text):
    import guided.checks as checks
    import guided.show as show
    from guided.setup import mark_for_tests

    captured = []
    checks.show_markdown = captured.append
    show.show_markdown = captured.append
    # This check only compares sentences. The project is not fetched yet.
    checks.require_ready = lambda: None
    session = tempfile.mkdtemp(prefix="part4-texts-")
    os.environ["PART4_GUIDED_SESSION_DIR"] = session
    mark_for_tests(True, True)
    try:
        checks.checkpoint(1, "words and meaning")
        checks.checkpoint(2, "measure before adopting")
    finally:
        mark_for_tests(False, False)
    blob = "\n".join(captured) + "\n" + "\n".join(show._WHAT_HAPPENED.values())
    missing = [item for item in prints_of(reader_text) if item not in blob]
    record("P", "printed sentences match the reader copy", not missing, " | ".join(missing))


def stats_source():
    return textwrap.dedent(
        """
        import math
        print("CHUNKS", len(chunk_ids))
        print("LIST_SEM_A", repr(results_a["Semantic"]))
        print("LIST_KW_A", repr(results_a["Keyword"]))
        print("LIST_SEM_B", repr(results_b["Semantic"]))
        print("LIST_KW_B", repr(results_b["Keyword"]))
        print("LIST_COMB_A", repr(results_a["Combined"]))
        print("LIST_COMB_B", repr(results_b["Combined"]))
        print("HOLD_A", [cid for cid, text in chunk_by_id.items() if fact_a in text])
        print("HOLD_B", [cid for cid, text in chunk_by_id.items() if fact_b in text])
        print("KW_A_LEN", len(results_a["Keyword"]))
        print("KW_A_POS", all(score > 0 for _cid, score in results_a["Keyword"]))
        print("KW_A_FACT", any(cid == "return-policy#4" for cid, _score in results_a["Keyword"]))
        def reference_bm25(question):
            docs = [words(text) for text in chunk_texts]
            count = len(docs)
            average = sum(len(doc) for doc in docs) / count
            seen = {}
            for doc in docs:
                for term in set(doc):
                    seen[term] = seen.get(term, 0) + 1
            scores = []
            query = set(words(question))
            for doc in docs:
                frequency = {}
                for term in doc:
                    frequency[term] = frequency.get(term, 0) + 1
                score = 0.0
                length = len(doc) or 1
                for term in query:
                    freq = frequency.get(term, 0)
                    if freq == 0:
                        continue
                    weight = math.log((count - seen[term] + 0.5) / (seen[term] + 0.5) + 1)
                    denom = freq + 1.5 * (1 - 0.75 + 0.75 * length / average)
                    score += weight * (freq * (1.5 + 1)) / denom
                scores.append(score)
            return scores
        _scores_a = reference_bm25(question_a)
        print("BM25_A_FACT", _scores_a[chunk_ids.index("return-policy#4")])
        _scores_b = reference_bm25(question_b)
        _order = sorted(range(len(_scores_b)), key=lambda i: (-_scores_b[i], chunk_ids[i]))
        print("BM25_B_TOP", chunk_ids[_order[0]])
        print("BM25_B_FIVE", [(chunk_ids[i], round(_scores_b[i], 4)) for i in _order[:5]])
        _ids = []
        for _ranked in (results_a["Semantic"], results_a["Keyword"], results_b["Semantic"], results_b["Keyword"], results_a["Combined"], results_b["Combined"]):
            _ids.extend(cid for cid, _score in list(_ranked)[:3])
        _previews = {}
        for _cid in _ids:
            _raw = chunk_by_id[_cid][:70].replace(chr(13) + chr(10), " ").replace(chr(10), " ").replace(chr(13), " ")
            _previews[_cid] = _raw
        print("PREVIEWS", repr(_previews))
        _question_words = set(words(question_a))
        def _shared(chunk_id):
            return sorted(_question_words & set(words(chunk_by_id[chunk_id])))
        print("SHARE_5", _shared("return-policy#5"))
        print("SHARE_2", _shared("return-policy#2"))
        print("KW_SHARES", {cid: _shared(cid) for cid, _score in results_a["Keyword"]})
        def keyword_without_can(question, top_k=10):
            # Copy of the notebook's keyword_search. "can" is left out of the question.
            chunk_words = [set(words(text)) for text in chunk_texts]
            scores = []
            question_words = set(words(question)) - {"can"}
            for chunk in chunk_words:
                score = 0.0
                for word in question_words:
                    if word in chunk:
                        chunks_with_word = sum(word in other for other in chunk_words)
                        score += math.log(len(chunk_words) / chunks_with_word)
                scores.append(score)
            order = sorted(range(len(scores)), key=lambda i: -scores[i])
            return [(chunk_ids[i], scores[i]) for i in order if scores[i] > 0][:top_k]
        _without_can = combine(results_a["Semantic"], keyword_without_can(question_a))
        print("E9_IDS", [cid for cid, _score in _without_can])
        print("SENT_NOTHING", "generation" not in sys.modules and "openai" not in sys.modules and "dotenv" not in sys.modules)
        print("HOSTS", "|".join(sorted(_hosts)))
        """
    ).strip()


def parse_line(text, label):
    prefix = label + " "
    for line in text.splitlines():
        if line.startswith(prefix):
            return ast.literal_eval(line[len(prefix) :])
    raise KeyError(label)


def shown_score(score, places):
    return format(score, "." + str(places) + "f")


def score_status(actual, expected, places):
    if actual == expected:
        return "same"
    unit = 10 ** (-places)
    if abs(float(actual) - float(expected)) <= unit + 1e-9:
        return "last"
    return "stop"


def place_of(ranked, chunk_id):
    ids = [item[0] for item in ranked]
    if chunk_id not in ids:
        return None
    return ids.index(chunk_id) + 1


def sections(text):
    parts = re.split(
        r"\*\*(Semantic|Keyword|Combined|Where is the chunk with the fact\?)\*\*",
        text,
    )
    found = {}
    for index in range(1, len(parts), 2):
        found[parts[index]] = parts[index + 1]
    return found


def rank_rows(section):
    rows = []
    for line in section.splitlines():
        match = re.match(r"^\| (\d+) \| `([^`]+)` \| ([0-9]+\.[0-9]+) \| (.*) \|$", line)
        if match:
            rows.append((int(match.group(1)), match.group(2), match.group(3), match.group(4)))
    return rows


def fact_rows(section):
    rows = []
    for line in section.splitlines():
        if not line.startswith("| ") or "---" in line or "Search" in line:
            continue
        cells = [item.strip() for item in line.strip("|").split("|")]
        if len(cells) == 3:
            rows.append(tuple(cells))
    return rows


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
    return bad


def bm25_scope():
    notebook = load_nb()
    bad = []
    for index, cell in enumerate(notebook.cells, 1):
        if cell.cell_type == "code" and "bm25" in cell.source.lower():
            bad.append("cell " + str(index))
    for path in (ROOT / "guided").glob("*.py"):
        if "bm25" in path.read_text(encoding="utf-8").lower():
            bad.append(path.name)
    return bad


def run_reference(session):
    from nbclient import NotebookClient

    notebook = prepare(session, "local")
    os.environ["PART4_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    passes = []
    probes = {}
    with client.setup_kernel():
        for _ in range(2):
            for index, cell in enumerate(notebook.cells):
                client.execute_cell(cell, index)
            probe = new_code(stats_source() + "\n")
            client.execute_cell(probe, 0)
            passes.append(output_text(probe))
        probes["before"] = output_text(notebook.cells[find_source(notebook, "finish()")])
        saved = [
            (copy.deepcopy(cell.get("outputs")), cell.get("execution_count"))
            for cell in notebook.cells
        ]
        try:
            probes.update(session_probes(client, notebook))
        except Exception as exc:
            probes["error"] = exc
        finally:
            for cell, (outputs, count) in zip(notebook.cells, saved):
                cell["outputs"] = list(outputs or [])
                cell["execution_count"] = count
    return notebook, passes, probes


def session_probes(client, notebook):
    """S1, the different-question copy, and S8, in the reference kernel."""
    prediction = find_source(notebook, "prediction_a = ")
    notebook.cells[prediction].source = notebook.cells[prediction].source.replace(
        "The semantic search.",
        "A second look at the refund question.",
    )
    client.execute_cell(notebook.cells[prediction], prediction)
    search = find_source(notebook, 'question_a = "Can I get my money back?"')
    client.execute_cell(notebook.cells[search], search)
    finish = find_source(notebook, "finish()")
    client.execute_cell(notebook.cells[finish], finish)
    after_s1 = output_text(notebook.cells[finish])

    odd = new_code(
        textwrap.dedent(
            """
            question_odd = "Where is the power button?"
            results_odd = {
                "Semantic": semantic_search(question_odd),
                "Keyword": keyword_search(question_odd),
            }
            show_results(results_odd, chunk_by_id, fact_a, "A different question.", step="1.4")
            """
        ).strip()
        + "\n"
    )
    client.execute_cell(odd, 0)
    e7 = output_text(odd)

    unexpected = new_code(
        textwrap.dedent(
            """
            show_results(
                {"Semantic": [("warranty-terms#1", 0.1)], "Keyword": [("warranty-terms#1", 1.0)]},
                chunk_by_id,
                fact_a,
                "Counted by the step, not the first chunk.",
                step="1.4",
            )
            finish()
            """
        ).strip()
        + "\n"
    )
    client.execute_cell(unexpected, 0)
    return {"s1": after_s1, "e7": e7, "s8": output_text(unexpected)}


def check_reference(notebook, first, second, reader_text):
    errors = failed_cells(notebook)
    record(3, "reference run local", not errors, "\n".join(item[1] for item in errors[:3]))
    if errors:
        return False
    text = combined(notebook)
    missing = [reason for reason in (count_problem(notebook), level_problem(notebook, "Complete")) if reason]
    missing += [item for item in prints_of(reader_text) if item not in text]
    for needle in (
        "Project ready:",
        "9414fbb",
        "Ready. Continue with Part 1.",
        "The semantic search.",
        "The keyword search.",
        "Only one of the two, until it is measured.",
        "Keyword needs shared words, and semantic treats warranty chunks as alike.",
        "It helps when both lists contain the chunk, so I would measure it first.",
        "#1D9E75",
    ):
        if needle not in text:
            missing.append(needle)
    record(4, "printed text", not missing, "missing " + " | ".join(missing[:8]))
    try:
        sem_a = parse_line(first, "LIST_SEM_A")
        kw_a = parse_line(first, "LIST_KW_A")
        sem_b = parse_line(first, "LIST_SEM_B")
        kw_b = parse_line(first, "LIST_KW_B")
        comb_a = parse_line(first, "LIST_COMB_A")
        comb_b = parse_line(first, "LIST_COMB_B")
    except Exception as exc:
        record("E1", "45 chunks indexed", False, str(exc))
        return False
    print("FULL_LISTS_BEGIN", flush=True)
    for label, ranked in (
        ("Semantic A", sem_a),
        ("Keyword A", kw_a),
        ("Combined A", comb_a),
        ("Semantic B", sem_b),
        ("Keyword B", kw_b),
        ("Combined B", comb_b),
    ):
        print(label, flush=True)
        for chunk_id, score in ranked:
            print("  %s %.6f" % (chunk_id, score), flush=True)
    print("FULL_LISTS_END", flush=True)
    counts = [line for line in first.splitlines() if line.startswith("CHUNKS")]
    record("E1", "45 chunks indexed", counts == ["CHUNKS 45"], first)
    lists = {
        "SEM_A": sem_a,
        "KW_A": kw_a,
        "SEM_B": sem_b,
        "KW_B": kw_b,
        "COMB_A": comb_a,
        "COMB_B": comb_b,
    }
    id_stops = []
    for name, (expected, places) in TOPS.items():
        actual = [(item[0], shown_score(item[1], places)) for item in lists[name][:3]]
        if len(lists[name]) < 3:
            id_stops.append(name + " shorter than 3")
        for (got_id, got_score), (want_id, want_score) in zip(actual, expected):
            if got_id != want_id:
                id_stops.append(name + " id " + got_id + " wanted " + want_id)
            else:
                status = score_status(got_score, want_score, places)
                if status == "last":
                    SCORE_NOTES.append(name + " " + got_id + " " + got_score + " wanted " + want_score)
                elif status == "stop":
                    id_stops.append(name + " score " + got_id + " " + got_score + " wanted " + want_score)
    cell_a = output_text(notebook.cells[find_source(notebook, 'question_a = "Can I get my money back?"')])
    cell_b = output_text(notebook.cells[find_source(notebook, 'question_b = "What is the SB-300 warranty?"')])
    cell_b2 = output_text(notebook.cells[find_source(notebook, 'results_b["Combined"]')])
    cell_a2 = output_text(
        notebook.cells[find_source(notebook, 'show_results(results_a, chunk_by_id, fact_a, step="2.3")')]
    )
    shown = {
        "SEM_A": rank_rows(sections(cell_a).get("Semantic", "")),
        "KW_A": rank_rows(sections(cell_a).get("Keyword", "")),
        "SEM_B": rank_rows(sections(cell_b2).get("Semantic", "")),
        "KW_B": rank_rows(sections(cell_b2).get("Keyword", "")),
        "COMB_B": rank_rows(sections(cell_b2).get("Combined", "")),
        "COMB_A": rank_rows(sections(cell_a2).get("Combined", "")),
    }
    for name, rows in shown.items():
        places = TOPS[name][1]
        if [row[1] for row in rows] != [item[0] for item in TOPS[name][0]]:
            id_stops.append("display " + name + " " + str([row[1] for row in rows]))
        for _rank, chunk_id, score, _preview in rows:
            if len(score.split(".")[1]) != places:
                id_stops.append("decimals " + name + " " + score)
    record("E2", "three best of each search", not id_stops, "\n".join(id_stops))
    if SCORE_NOTES:
        print("SCORE_LAST_DIGIT " + " | ".join(SCORE_NOTES), flush=True)
    positions = {
        "A semantic": place_of(sem_a, FACT_A),
        "A keyword": place_of(kw_a, FACT_A),
        "A combined": place_of(comb_a, FACT_A),
        "B semantic": place_of(sem_b, FACT_B),
        "B keyword": place_of(kw_b, FACT_B),
        "B combined": place_of(comb_b, FACT_B),
    }
    expected_positions = {
        "A semantic": 2,
        "A keyword": None,
        "A combined": 5,
        "B semantic": 4,
        "B keyword": 1,
        "B combined": 1,
    }
    position_stops = [
        key + "=" + str(positions[key]) for key, want in expected_positions.items() if positions[key] != want
    ]
    if len(comb_a) != 16:
        position_stops.append("combined A length " + str(len(comb_a)))
    if len(comb_b) != 14:
        position_stops.append("combined B length " + str(len(comb_b)))
    holds = parse_line(first, "HOLD_A"), parse_line(first, "HOLD_B")
    if holds != ([FACT_A], [FACT_B]):
        position_stops.append("holders " + str(holds))
    fact_a_rows = fact_rows(sections(cell_a).get("Where is the chunk with the fact?", ""))
    fact_b_rows = fact_rows(sections(cell_b2).get("Where is the chunk with the fact?", ""))
    if ("Semantic", "2", "yes") not in fact_a_rows or ("Keyword", "not returned", "no") not in fact_a_rows:
        position_stops.append("fact table A " + str(fact_a_rows))
    if ("Semantic", "4", "no") not in fact_b_rows or ("Keyword", "1", "yes") not in fact_b_rows:
        position_stops.append("fact table B " + str(fact_b_rows))
    if ("Combined", "1", "yes") not in fact_b_rows or ("Combined", "5", "no") not in fact_rows(
        sections(cell_a2).get("Where is the chunk with the fact?", "")
    ):
        position_stops.append("fact table combined")
    record("E3", "positions of the chunk with the fact", not position_stops, "\n".join(position_stops))
    bm25_ok = first_bm25_zero(first)
    bm25_top = ""
    for line in first.splitlines():
        if line.startswith("BM25_B_TOP "):
            bm25_top = line.split(" ", 1)[1].strip()
    record(
        "E4",
        "reference BM25 membership",
        bm25_ok and bm25_top == FACT_B and not bm25_scope(),
        first,
    )
    record(
        "E5",
        "keyword search keeps only scores above zero",
        {"KW_A_LEN 8", "KW_A_POS True", "KW_A_FACT False"} <= set(first.splitlines()),
        first,
    )
    hosts = ""
    for line in first.splitlines():
        if line.startswith("HOSTS "):
            hosts = line.split(" ", 1)[1]
    bad_hosts = [host for host in hosts.split("|") if host and not host_allowed(host)]
    keys = key_scan()
    record("E6", "no key and no model request", not keys and "SENT_NOTHING True" in first and not bad_hosts, hosts + " " + " ".join(keys))
    record(11, "no host other than GitHub, Hugging Face, and the install index", not bad_hosts, hosts)
    second_same = all(
        parse_line(first, label) == parse_line(second, label)
        for label in ("LIST_SEM_A", "LIST_KW_A", "LIST_SEM_B", "LIST_KW_B", "LIST_COMB_A", "LIST_COMB_B")
    )
    record(14, "rerun keeps the same lists", second_same, second[:500])
    return not errors and not id_stops and not position_stops


def first_bm25_zero(text):
    for line in text.splitlines():
        if line.startswith("BM25_A_FACT "):
            try:
                return float(line.split(" ", 1)[1]) == 0.0
            except ValueError:
                return False
    return False


def check_what(notebook, probes, reader_text):
    happened = [item for item in prints_of(reader_text) if item.startswith("**What happened.**")]
    cell_14 = output_text(notebook.cells[find_source(notebook, 'question_a = "Can I get my money back?"')])
    cell_15 = output_text(notebook.cells[find_source(notebook, 'question_b = "What is the SB-300 warranty?"')])
    cell_22 = output_text(notebook.cells[find_source(notebook, 'results_b["Combined"]')])
    cell_23 = output_text(
        notebook.cells[find_source(notebook, 'show_results(results_a, chunk_by_id, fact_a, step="2.3")')]
    )
    placed = (
        happened[0] in cell_14
        and happened[0] not in cell_15
        and happened[1] in cell_15
        and happened[1] not in cell_14
        and happened[2] in cell_22
        and happened[2] not in cell_15
        and happened[3] in cell_23
        and happened[3] not in cell_22
    )
    step23 = cell_text(
        notebook.cells[find_source(notebook, 'show_results(results_a, chunk_by_id, fact_a, step="2.3")')]
    )
    no_prediction = 'show_results(results_a, chunk_by_id, fact_a, step="2.3")' in step23
    e7 = probes.get("e7", "")
    quiet = isinstance(e7, str) and "What happened" not in e7 and "| Rank |" in e7
    record(
        "E7",
        "what happened only for the recorded positions",
        placed and no_prediction and quiet,
        "" if placed and quiet else str(e7)[:800],
    )


def check_s1_s8(probes):
    before = probes.get("before", "")
    after = probes.get("s1", "")
    later = probes.get("s8", "")

    def field(text, label):
        for line in text.splitlines():
            if label in line:
                return line.strip()
        return ""

    labels = ("Time to Ready:", "Time to stop point 1:", "Time to stop point 2:")
    same_times = all(field(before, label) == field(after, label) and field(before, label) for label in labels)
    new_line = field(after, "Step 1.4:")
    once = after.count("A second look at the refund question.") == 1
    kept = field(before, "Step 1.5:") == field(after, "Step 1.5:") and "The keyword search." in field(after, "Step 1.5:")
    record("S1", "rerun replaces one prediction and keeps the elapsed times", same_times and once and kept, after)
    s8_ok = (
        isinstance(later, str)
        and "What happened" not in later
        and field(later, "Step 1.4:") == "Step 1.4: Counted by the step, not the first chunk."
        and "| 1 | `warranty-terms#1` |" in later
    )
    record("S8", "prediction is found by its step name", s8_ok, "" if s8_ok else str(later)[:800])


def check_colab():
    session = tempfile.mkdtemp(prefix="part4-colab-")
    notebook = prepare(session, "colab")
    try:
        notebook = execute(notebook, session)
        reasons = (cell_problem(notebook), count_problem(notebook), level_problem(notebook, "Complete"))
        reasons = [reason for reason in reasons if reason]
        record(15, "reference run simulated colab", not reasons, "\n".join(reasons))
    except Exception as exc:
        record(15, "reference run simulated colab", False, "output: the run did not finish, " + type(exc).__name__)


def check_restart():
    session = tempfile.mkdtemp(prefix="part4-restart-")
    notebook = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    notebook = execute(notebook, session, stop_on_error=True)
    index = find_source(notebook, "install_requirements")
    text = output_text(notebook.cells[index])
    later = any(cell.get("outputs") for cell in notebook.cells[index + 1 :])
    problems = stop_problems(text, RESTART_STOP, "next")
    record(16, "restart stop", not problems and not later, " ".join(problems) + "\n" + text[-500:])


def check_parts():
    session = tempfile.mkdtemp(prefix="part4-part1-")
    notebook = prepare(session, "local", skip=('two_searches = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    stop_index = find_source(notebook, "checkpoint(1, two_searches)")
    text = output_text(notebook.cells[stop_index])
    later = any(cell.get("outputs") for cell in notebook.cells[stop_index + 1 :])
    empty_ok = not stop_problems(text, EMPTY_SENTENCE, "next") and stopped == stop_index and not later
    filled_session = tempfile.mkdtemp(prefix="part4-part1b-")
    filled = prepare(filled_session, "local")
    end = find_source(filled, "checkpoint(1, two_searches)")
    filled = execute_indexes(filled, filled_session, list(range(0, end + 1)))
    part1_text = combined(filled)
    count = count_problem(filled)
    record(
        17,
        "part 1 runs after part 0",
        empty_ok and not failed_cells(filled) and "Stop point 1." in part1_text and not count,
        " ".join(stop_problems(text, EMPTY_SENTENCE, "next") + [count]),
    )

    session = tempfile.mkdtemp(prefix="part4-skip-")
    notebook = prepare(session, "local")
    start = find_source(notebook, "## **Part 1:")
    end = find_source(notebook, "checkpoint(1, two_searches)")
    notebook.cells = [cell for index, cell in enumerate(notebook.cells) if not start <= index <= end]
    search = find_source(notebook, "def combine")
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
    search = find_source(notebook, "def combine")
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
    record("S9", "part 2 without part 1 stops at its message", ok, body if not ok else "")

    session = tempfile.mkdtemp(prefix="part4-pred-")
    notebook = prepare(session, "local", skip=('prediction_a = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, 'question_a = "Can I get my money back?"')
    body = output_text(notebook.cells[search])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    record(
        19,
        "empty prediction stops step 1.4 before a table",
        stopped == search and not later and not stop_problems(body, PREDICTION_STOP, "next") and "| Rank |" not in body,
        body[-400:],
    )
    session = tempfile.mkdtemp(prefix="part4-pred2-")
    notebook = prepare(session, "local", skip=('prediction_b = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, 'question_b = "What is the SB-300 warranty?"')
    body = output_text(notebook.cells[search])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    record(
        20,
        "empty prediction stops step 1.5 before a table",
        stopped == search and not later and not stop_problems(body, PREDICTION_STOP, "next") and "| Rank |" not in body,
        body[-400:],
    )
    session = tempfile.mkdtemp(prefix="part4-pred3-")
    notebook = prepare(session, "local", skip=('prediction_combined = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    search = find_source(notebook, 'results_b["Combined"]')
    body = output_text(notebook.cells[search])
    later = any(cell.get("outputs") for cell in notebook.cells[search + 1 :])
    record(
        21,
        "empty prediction stops step 2.2 before a table",
        stopped == search and not later and not stop_problems(body, PREDICTION_STOP, "next") and "| Rank |" not in body,
        body[-400:],
    )
    session = tempfile.mkdtemp(prefix="part4-stop2-")
    notebook = prepare(session, "local", skip=('when_it_helps = ""',))
    notebook, stopped = run_until_stop(notebook, session)
    index = find_source(notebook, "checkpoint(2, when_it_helps)")
    body = output_text(notebook.cells[index])
    later = any(cell.get("outputs") for cell in notebook.cells[index + 1 :])
    record(
        22,
        "empty stop point 2 stops",
        stopped == index and not later and not stop_problems(body, EMPTY_SENTENCE, "next"),
        body[-400:],
    )


def run_code(session, source):
    notebook = load_nb()
    notebook.cells = [
        new_code("import os\nos.environ['PART4_GUIDED_SESSION_DIR'] = %r\n" % session_literal(session)),
        new_code(source),
    ]
    notebook = execute(notebook, session)
    return output_text(notebook.cells[1]), failed_cells(notebook)


def tiny(source, session):
    notebook = load_nb()
    notebook.cells = [
        new_code("import os\nos.environ['PART4_GUIDED_SESSION_DIR'] = %r\n" % session_literal(session)),
        new_code(source),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    notebook, stopped = run_until_stop(notebook, session)
    return notebook, stopped, output_text(notebook.cells[1])


def check_fast_stops():
    notes = []
    missing = Path(tempfile.mkdtemp()) / "missing"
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
            "setup.project_dir = lambda: Path(%r)\n"
            "def fake(args, cwd=None):\n"
            "    class Result:\n"
            "        returncode = 1\n"
            "        stdout = ''\n"
            "        stderr = 'clone failed'\n"
            "    return Result()\n"
            "setup._run = fake\n"
            "setup.get_project()\n" % missing.as_posix(),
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
            VENV_STOP,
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
        session = tempfile.mkdtemp(prefix="part4-fast-")
        _notebook, stopped, text = tiny(source, session)
        problems = stop_problems(text, message, kind)
        ran_later = bool(_notebook.cells[2].get("outputs"))
        if problems or stopped != 1 or ran_later:
            notes.append(name + ": " + " ".join(problems) + " stopped " + str(stopped))
    session = tempfile.mkdtemp(prefix="part4-tok-")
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
        new_code("import os\nos.environ['PART4_GUIDED_SESSION_DIR'] = %r\n" % session_literal(session)),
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
    record(23, "every stop and problem", not notes, " | ".join(notes))
    return shown


def write_log(session, events):
    folder = Path(session)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / LOG_NAME).write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")


def read_log(session):
    return json.loads((Path(session) / LOG_NAME).read_text(encoding="utf-8"))


def iso(moment):
    return moment.replace(microsecond=0).isoformat(timespec="seconds")


def earlier_session():
    session_id = "earlier-session"
    return [
        {"event": "setup", "time": "2020-01-02T08:00:00", "session_id": session_id},
        {"event": "ready", "time": "2020-01-02T08:01:00", "session_id": session_id},
        {"event": "search", "time": "2020-01-02T08:02:00", "session_id": session_id, "step": "1.4", "prediction": "OLD_PREDICTION"},
        {"event": "stop_point", "time": "2020-01-02T08:04:00", "session_id": session_id, "number": 1, "sentence": "OLD_SENTENCE"},
        {"event": "stop_point", "time": "2020-01-02T08:05:00", "session_id": session_id, "number": 2, "sentence": "OLD_SENTENCE_TWO"},
        {"event": "problem", "time": "2020-01-02T08:06:00", "session_id": session_id, "message": "old problem", "detail": "OLD_PROBLEM_DETAIL"},
        {"event": "finish", "time": "2020-01-02T08:07:00", "session_id": session_id, "level": "Complete"},
    ]


def summary_field(text, label):
    for line in text.splitlines():
        if label in line:
            return line.strip()
    return ""


def check_second_session():
    session = tempfile.mkdtemp(prefix="part4-second-")
    write_log(session, earlier_session())
    notebook = prepare(session, "local", fills=False)
    setup = find_source(notebook, "get_project()")
    finish = find_source(notebook, "finish()")
    notebook = execute_indexes(notebook, session, [0, setup, finish])
    summary = output_text(notebook.cells[finish])
    today = datetime.now().strftime("%Y-%m-%d")
    log_text = (Path(session) / LOG_NAME).read_text(encoding="utf-8")
    points = (
        "Time to Ready:",
        "Time to stop point 1:",
        "Time to stop point 2:",
        "Step 1.4:",
        "Step 1.5:",
        "Step 2.2:",
        "Stop point 1:",
        "Stop point 2:",
    )
    fresh = (
        summary_field(summary, "Execution level:") == "Execution level: Not yet at Compared"
        and summary_field(summary, "Started:").startswith("Started: " + today)
        and "2020-01-02" not in summary
        and all(summary_field(summary, label).endswith("not reached") for label in points)
        and "OLD_PREDICTION" not in summary
        and "OLD_SENTENCE" not in summary
        and "OLD_PREDICTION" in log_text
    )
    record("S2", "second session reports only today and not reached", fresh, summary)


def check_restart_window():
    from guided.checks import _time_line

    now = datetime.now().replace(microsecond=0)
    session = tempfile.mkdtemp(prefix="part4-s3-")
    session_id = "continue-5"
    setup = now - timedelta(minutes=10)
    restart = now - timedelta(minutes=5)
    write_log(
        session,
        [
            {"event": "setup", "time": iso(setup), "session_id": session_id},
            {"event": "restart_needed", "time": iso(restart), "session_id": session_id},
        ],
    )
    text, errors = run_code(
        session,
        "from guided.setup import current_session_id, log_event\n"
        "from guided.checks import finish\n"
        "print('SESSION ' + current_session_id())\n"
        "log_event('ready')\n"
        "finish()\n",
    )
    events = read_log(session)
    ready = next(event["time"] for event in events if event["event"] == "ready")
    expected = _time_line("Time to Ready", iso(setup), ready, events)
    later = _time_line("Time to Ready", iso(restart), ready, events)
    ok = (
        not errors
        and "SESSION " + session_id in text
        and expected in text
        and expected != later
        and all(event.get("session_id") == session_id for event in events)
    )
    record("S3", "restart five minutes later continues the session", ok, text + "\n" + expected)

    session = tempfile.mkdtemp(prefix="part4-s4-")
    old = "old-31"
    events = earlier_session()
    for event in events:
        event["session_id"] = old
    events.append(
        {
            "event": "restart_needed",
            "time": iso(now - timedelta(minutes=31)),
            "session_id": old,
        }
    )
    write_log(session, events)
    text, errors = run_code(
        session,
        "from guided.setup import current_session_id\n"
        "from guided.checks import finish\n"
        "print('SESSION ' + current_session_id())\n"
        "finish()\n",
    )
    ok = (
        not errors
        and "SESSION " + old not in text
        and summary_field(text, "Execution level:") == "Execution level: Not yet at Compared"
        and "OLD_PREDICTION" not in text
        and "OLD_SENTENCE" not in text
    )
    record("S4", "restart 31 minutes later starts a new session", ok, text)


def check_word_evidence(first):
    """E8 and E9 use the notebook's words, searches, and combine."""
    if not isinstance(first, str):
        record("E8", "keyword matches are common words", False, "no run")
        record("E9", "leaving out can keeps the refund rule third", False, "no run")
        return
    try:
        share5 = parse_line(first, "SHARE_5")
        share2 = parse_line(first, "SHARE_2")
        shares = parse_line(first, "KW_SHARES")
        ids = parse_line(first, "E9_IDS")
    except Exception as exc:
        record("E8", "keyword matches are common words", False, str(exc))
        record("E9", "leaving out can keeps the refund rule third", False, str(exc))
        return
    allowed = {"can", "get", "back"}
    only_common = (
        share5 == ["get"]
        and share2 == ["can"]
        and len(shares) == 8
        and all(set(found) <= allowed and found for found in shares.values())
    )
    record("E8", "keyword matches are common words", only_common, str(shares))
    top = ids[:3]
    fact_at = ids.index(FACT_A) + 1 if FACT_A in ids else None
    kept = top == ["return-policy#5", "return-policy#3", "return-policy#4"] and fact_at == 3
    detail = ""
    if not kept:
        detail = "combined without can:\n" + "\n".join(ids)
        print("E9_STOP", detail, flush=True)
    record("E9", "leaving out can keeps the refund rule third", kept, detail)


def check_e10(reader_text, reader_cells):
    notebook = load_nb()
    same = len(notebook.cells) == len(reader_cells)
    detail = []
    if same:
        for index, (cell, (kind, source)) in enumerate(zip(notebook.cells, reader_cells), 1):
            expected = "markdown" if kind == "MD" else "code"
            if cell.cell_type != expected or cell_text(cell) != source:
                same = False
                detail.append("cell " + str(index))
                break
            if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
                same = False
                detail.append("outputs in cell " + str(index))
                break
    else:
        detail.append("count")
    import guided.checks as checks
    import guided.show as show_module
    from guided.setup import mark_for_tests

    captured = []
    previous = checks.show_markdown
    checks.show_markdown = captured.append
    session = tempfile.mkdtemp(prefix="part4-e10-")
    os.environ["PART4_GUIDED_SESSION_DIR"] = session
    checks.require_ready = lambda: None
    mark_for_tests(True, True)
    try:
        checks.checkpoint(2, "measure it first")
    finally:
        checks.show_markdown = previous
        mark_for_tests(False, False)
    blob = "\n".join(captured) + "\n" + show_module._WHAT_HAPPENED["2.2"] + "\n" + show_module._WHAT_HAPPENED["2.3"]
    wanted = [
        line[len("[PRINTS] ") :]
        for line in reader_text.splitlines()
        if line.startswith("[PRINTS] **What happened.** The chunk is first")
        or line.startswith("[PRINTS] **What happened.** The refund rule fell")
        or line.startswith("[PRINTS] Combining can help")
    ]
    missing = [item for item in wanted if item not in blob]
    record(
        "E10",
        "notebook and the three printed texts match reader copy v3",
        same and len(wanted) == 3 and not missing,
        " ".join(detail + missing),
    )


def pinned_finish(session, session_id, repeats=1):
    calls = "finish()\n" * repeats
    return run_code(
        session,
        "import guided.setup as setup\n"
        "from guided.checks import finish\n"
        "setup._session_id = %r\n" % session_id
        + calls,
    )


def active_lines(text):
    return [line.strip() for line in text.splitlines() if "Estimated active learning time:" in line]


def check_finish_idle():
    """T1 and T2: idle time before finish() is a gap. T3: an earlier long gap still is."""
    now = datetime.now().replace(microsecond=0)
    session = tempfile.mkdtemp(prefix="part4-t1-")
    session_id = "idle-long"
    setup = now - timedelta(minutes=140)
    write_log(
        session,
        [
            {"event": "setup", "time": iso(setup), "session_id": session_id},
            {"event": "ready", "time": iso(setup + timedelta(minutes=1)), "session_id": session_id},
            {"event": "stop_point", "time": iso(setup + timedelta(minutes=9)), "session_id": session_id, "number": 1, "sentence": "one"},
            {"event": "stop_point", "time": iso(setup + timedelta(minutes=18)), "session_id": session_id, "number": 2, "sentence": "two"},
        ],
    )
    text, errors = pinned_finish(session, session_id, repeats=2)
    estimates = active_lines(text)
    expected = "Estimated active learning time: 0:18 (1 break of 2:02 in total left out)"
    stop_lines = [line.strip() for line in text.splitlines() if "Time to stop point 2:" in line]
    record(
        "T1",
        "idle time before finish is left out on both calls",
        not errors and estimates == [expected, expected] and len(set(stop_lines)) == 1,
        text,
    )

    session = tempfile.mkdtemp(prefix="part4-t2-")
    session_id = "idle-short"
    setup = now - timedelta(minutes=28)
    write_log(
        session,
        [
            {"event": "setup", "time": iso(setup), "session_id": session_id},
            {"event": "ready", "time": iso(setup + timedelta(minutes=1)), "session_id": session_id},
            {"event": "stop_point", "time": iso(setup + timedelta(minutes=9)), "session_id": session_id, "number": 1, "sentence": "one"},
            {"event": "stop_point", "time": iso(setup + timedelta(minutes=18)), "session_id": session_id, "number": 2, "sentence": "two"},
        ],
    )
    text, errors = pinned_finish(session, session_id, repeats=1)
    record(
        "T2",
        "ten minutes after stop point 2 leaves no break out",
        not errors and active_lines(text) == ["Estimated active learning time: 0:28 (no break left out)"],
        text,
    )

    session = tempfile.mkdtemp(prefix="part4-t3-")
    session_id = "gap-still"
    base = now - timedelta(minutes=25)
    write_log(
        session,
        [
            {"event": "setup", "time": iso(base), "session_id": session_id},
            {"event": "ready", "time": iso(base + timedelta(minutes=1)), "session_id": session_id},
            {"event": "stop_point", "time": iso(base + timedelta(minutes=2)), "session_id": session_id, "number": 1, "sentence": "one"},
            {"event": "stop_point", "time": iso(base + timedelta(minutes=22)), "session_id": session_id, "number": 2, "sentence": "two"},
        ],
    )
    text, errors = pinned_finish(session, session_id, repeats=1)
    record(
        "T3",
        "a long gap between logged events is still left out",
        not errors
        and summary_field(text, "Time to stop point 2:") == "Time to stop point 2: 0:22 elapsed, estimated active 0:02"
        and "1 break of 0:20 in total left out" in text,
        text,
    )


def check_breaks():
    now = datetime.now().replace(microsecond=0)
    session = tempfile.mkdtemp(prefix="part4-s5-")
    session_id = "gap-20"
    base = now - timedelta(minutes=25)
    write_log(
        session,
        [
            {"event": "setup", "time": iso(base), "session_id": session_id},
            {"event": "ready", "time": iso(base + timedelta(minutes=1)), "session_id": session_id},
            {"event": "stop_point", "time": iso(base + timedelta(minutes=2)), "session_id": session_id, "number": 1, "sentence": "one"},
            {"event": "stop_point", "time": iso(base + timedelta(minutes=22)), "session_id": session_id, "number": 2, "sentence": "two"},
            {"event": "restart_needed", "time": iso(base + timedelta(minutes=24)), "session_id": session_id},
        ],
    )
    text, errors = run_code(session, "from guided.checks import finish\nfinish()\n")
    stop2 = summary_field(text, "Time to stop point 2:")
    ok = (
        not errors
        and stop2 == "Time to stop point 2: 0:22 elapsed, estimated active 0:02"
        and summary_field(text, "Time to Ready:") == "Time to Ready: 0:01 elapsed"
        and ", estimated active" not in summary_field(text, "Time to Ready:")
        and "1 break of 0:20 in total left out" in text
    )
    record("S5", "a 20 minute gap is elapsed and not estimated", ok, text)

    session = tempfile.mkdtemp(prefix="part4-s6-")
    session_id = "gap-10"
    base = now - timedelta(minutes=14)
    write_log(
        session,
        [
            {"event": "setup", "time": iso(base), "session_id": session_id},
            {"event": "ready", "time": iso(base + timedelta(minutes=1)), "session_id": session_id},
            {"event": "stop_point", "time": iso(base + timedelta(minutes=2)), "session_id": session_id, "number": 1, "sentence": "one"},
            {"event": "stop_point", "time": iso(base + timedelta(minutes=12)), "session_id": session_id, "number": 2, "sentence": "two"},
            {"event": "restart_needed", "time": iso(base + timedelta(minutes=13)), "session_id": session_id},
        ],
    )
    text, errors = run_code(session, "from guided.checks import finish\nfinish()\n")
    stop2 = summary_field(text, "Time to stop point 2:")
    ok = (
        not errors
        and stop2 == "Time to stop point 2: 0:12 elapsed"
        and ", estimated active" not in stop2
        and "(no break left out)" in text
    )
    record("S6", "a 10 minute gap leaves no break out", ok, text)
    labeled = True
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Time to ") and "not reached" not in stripped:
            if "elapsed" not in stripped and "estimated" not in stripped:
                labeled = False
        if stripped.startswith("Estimated active learning time:") and "not reached" not in stripped:
            if "Estimated" not in stripped:
                labeled = False
    record("S7", "every duration is labeled elapsed or estimated", labeled and "elapsed" in text and "Estimated active learning time:" in text, text)


def check_details_sessions():
    session = tempfile.mkdtemp(prefix="part4-details-")
    write_log(session, earlier_session())
    text, errors = run_code(session, "from guided import show_details\nshow_details()\n")
    lines = text.rstrip("\n").splitlines()
    ok = (
        not errors
        and lines
        and lines[0] == "No problem has been recorded in this session."
        and lines[-1] == CONTACT
        and text.count(CONTACT) == 1
        and "OLD_PROBLEM_DETAIL" not in text
    )
    record("S10", "show_details ends with the contact line and ignores an earlier session", ok, text)


def committed_paths():
    """Paths stored in HEAD. A checkout's line endings are not consulted."""
    result = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "-z", "HEAD"],
        cwd=REPO,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    return [item.decode("utf-8") for item in result.stdout.split(b"\0") if item]


def committed_blob(rel):
    """Raw committed bytes. cat-file does not apply checkout conversion."""
    result = subprocess.run(
        ["git", "cat-file", "blob", "HEAD:" + rel],
        cwd=REPO,
        capture_output=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout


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
        env["PART4_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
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
        env["PART4_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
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
        env["PART4_GUIDED_SESSION_DIR"] = str(Path(home) / "session")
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


def check_scope(before_hash):
    project = ROOT / ".source" / "rag-in-practice-samples"
    head = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"], capture_output=True, text=True)
    record(
        24,
        "fetched project unchanged",
        head.stdout.strip() == SOURCE and not status.stdout.strip(),
        (head.stdout + status.stdout + head.stderr).strip(),
    )
    scope_ok, detail = scope_report(4)
    status_ok, status_detail = check_project_status()
    record("STAT1", "a project check that cannot finish is not Ready", status_ok, status_detail)
    status_ok, status_detail = check_numpy_routes()
    record("KEEP1", "the tested Colab NumPy stays and every other state uses the pin", status_ok, status_detail)
    status_ok, status_detail = check_install_stops()
    record("INST1", "a wrong installed version gets its own message", status_ok, status_detail)
    if RELEASE_SCOPE is not None:
        controls_ok, controls = release_scope_controls(REPO, "No main reference with shared history.")
        record("RSCOPE", "release scope controls", controls_ok, controls)
    hash_ok = notebook_hash() == before_hash
    if scope_ok and not hash_ok:
        detail = detail + "\nnotebook hash changed"
    passed = record(
        25,
        "scope is rag/part4 and tools",
        scope_ok and hash_ok,
        "" if scope_ok and hash_ok else detail,
    )
    if passed:
        print(detail, flush=True)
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
    record(26, "no numpy and no private or teaching calls in guided", not banned, " ".join(banned))
    record(27, "BM25 stays out of guided and the notebook code", not bm25_scope(), " ".join(bm25_scope()))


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
    phrase_hits = []
    for path in [NOTEBOOK, *sorted((ROOT / "guided").glob("*.py")), ROOT / "README.md"]:
        if PHRASE in path.read_text(encoding="utf-8").lower():
            phrase_hits.append(path.name)
    record(
        "S12",
        "feedback message once, before the copyright",
        feedback_ok and contact_cells == 0 and not phrase_hits,
        " ".join(phrase_hits),
    )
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
    )
    record("S11", "header logo", logo_ok, "line %s png %s %s" % (logo_hash, len(png), png_hash))


def outside_notebook_guard():
    from guided.checks import needs_part
    from guided.setup import mark_for_tests

    needs_part(1)
    needs_part(99)
    mark_for_tests(fetched=True, ready=True)
    try:
        needs_part(1)
        needs_part(99)
        return True
    finally:
        mark_for_tests(fetched=False, ready=False)


def check_portable():
    """UTF-8 and LF are required of the committed blobs, not the checkout."""
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    slash = chr(92)
    problems = []
    paths = committed_paths()
    if paths is None:
        record("S13", "portable files under the exercise", False, "could not list HEAD")
        return
    for rel in paths:
        data = committed_blob(rel)
        if data is None:
            problems.append(rel + " missing blob")
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            problems.append(rel + " encoding")
            continue
        if b"\r" in data:
            problems.append(rel + " cr")
        if not rel.startswith("rag/part4/"):
            continue
        if user and re.search("(?<![A-Za-z0-9])" + re.escape(user) + "(?![A-Za-z0-9])", text):
            problems.append(rel + " user")
        if re.search("(?<![A-Za-z])[A-Za-z]:(?:" + slash + "|/)", text):
            problems.append(rel + " drive")
        if not rel.endswith("/README.md"):
            for folder in ("rag", "part", "Users", "content", "Scripts", ".venv"):
                if folder + slash in text or slash + folder in text:
                    problems.append(rel + " path")
        if "\u2014" in text or "\u2013" in text:
            problems.append(rel + " dash")
    record("S13", "portable files under the exercise", not problems, " ".join(problems))


def summary_lines_render(html):
    labels = [
        "Execution level:",
        "Started:",
        "Time to Ready:",
        "Time to stop point 1:",
        "Time to stop point 2:",
        "Step 1.4:",
        "Stop point 1:",
        "Stop point 2:",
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
    if window[positions[0] : positions[-1]].count("\n") < 4:
        return False
    logos = len(re.findall(r'alt="Logo"', html))
    return logos == 1 and 'id="hub-reading-width"' in html and "<svg" not in html.lower()


def export_themes(notebook):
    import importlib.util

    import nbformat

    folder = Path(tempfile.mkdtemp(prefix="part4-html-"))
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


def check_render(notebook):
    if notebook is None or failed_cells(notebook):
        record(34, "session summary renders one line each", False, "no clean run")
        return
    try:
        pages = export_themes(notebook)
        rendered = all(summary_lines_render(page) for page in pages)
        record(34, "session summary renders one line each", rendered, "" if rendered else "export check failed")
    except Exception as exc:
        record(34, "session summary renders one line each", False, str(exc))


def run_measure():
    session = tempfile.mkdtemp(prefix="part4-measure-")
    notebook = prepare(session, "local")
    from nbclient import NotebookClient

    os.environ["PART4_GUIDED_SESSION_DIR"] = session
    os.environ["PYTHONUTF8"] = "1"
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    part0_end = find_source(notebook, "Step 0.3")
    part1_end = find_source(notebook, "checkpoint(1, two_searches)")
    part2_end = find_source(notebook, "finish()")
    with client.setup_kernel():
        started = time.perf_counter()
        for index in range(0, part0_end + 1):
            client.execute_cell(notebook.cells[index], index)
        part0_s = time.perf_counter() - started
        started = time.perf_counter()
        for index in range(part0_end + 1, part1_end + 1):
            client.execute_cell(notebook.cells[index], index)
        part1_s = time.perf_counter() - started
        started = time.perf_counter()
        for index in range(part1_end + 1, part2_end + 1):
            client.execute_cell(notebook.cells[index], index)
        part2_s = time.perf_counter() - started
    print("PART0_SECONDS %.3f" % part0_s, flush=True)
    print("PART1_SECONDS %.3f" % part1_s, flush=True)
    print("PART2_SECONDS %.3f" % part2_s, flush=True)
    print("TO_STOP1_SECONDS %.3f" % (part0_s + part1_s), flush=True)
    print("TO_END_SECONDS %.3f" % (part0_s + part1_s + part2_s), flush=True)
    errors = failed_cells(notebook)
    if errors:
        print("MEASURE_ERRORS", errors[0][1], flush=True)
        return 1
    return 0


def ambiguity_lines():
    session = tempfile.mkdtemp(prefix="part4-fact-")
    source = textwrap.dedent(
        """
        import guided.setup as setup
        from guided.show import show_results
        setup.mark_for_tests(True, True)
        show_results(
            {"Semantic": [("a#1", 0.2)], "Keyword": [("a#2", 1.0)]},
            {"a#1": "alpha", "a#2": "beta"},
            "missing fact",
            "a guess",
            step="1.4",
        )
        print("NONE_DONE")
        show_results(
            {"Semantic": [("a#1", 0.2)], "Keyword": [("a#2", 1.0)]},
            {"a#1": "the fact is here", "a#2": "the fact is here too"},
            "the fact",
            "a guess",
            step="1.5",
        )
        print("MANY_DONE")
        """
    )
    text, errors = run_code(session, source)
    ok = (
        not errors
        and "No chunk contains the fact." in text
        and "More than one chunk contains the fact." in text
        and "Where is the chunk with the fact?" not in text
        and "What happened" not in text
        and text.count("| Rank |") == 4
    )
    record(18, "ambiguous fact prints one line and no position table", ok, text[-500:])


RELEASE_URL = "https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_NAME = "rag-v1.4"
RELEASE_HOME = "try-it-yourself-" + RELEASE_NAME
RELEASE_README_BASE = "4753e861a838dd2ae56daf9c3898a778bd693a20"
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
            release_part = _release_home(content) / "rag" / "part4"
            probe.append(
                any(
                    Path(item).as_posix().rstrip("/").endswith("try-it-yourself-rag-v1.4/rag/part4")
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
    helpers = _git_must(["git", "-C", str(src), "rev-parse", "HEAD:rag/part4/guided"])
    readme = src / "rag" / "part4" / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8") + "readme 2\n", encoding="utf-8")
    _git_must(["git", "-C", str(src), "commit", "-am", "readme only"])
    same_tree = _git_must(["git", "-C", str(src), "rev-parse", "HEAD"])
    init = src / "rag" / "part4" / "guided" / "__init__.py"
    init.write_text(
        "import os\n"
        "open(os.environ['MARKER'], 'w').write('ran')\n"
        + init.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _git_must(["git", "-C", str(src), "commit", "-am", "different helper"])
    other_tree = _git_must(["git", "-C", str(src), "rev-parse", "HEAD"])
    _git_must(["git", "-C", str(src), "checkout", "-q", RELEASE_NAME])
    bundle = Path(root) / "b.bundle"
    _git_must(["git", "-C", str(src), "bundle", "create", str(bundle), RELEASE_NAME, branch])
    return src, bundle, helpers, same_tree, other_tree


def _release_case(name, expect_outcome, expect_kind, fn):
    root = Path(tempfile.mkdtemp(prefix="part4-rr-"))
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
        record(name, name, False, " ".join(str(exc).split()) or type(exc).__name__)
    finally:
        _remove_tree(root)


def _rr1(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = _run_release_cell(content, bundle, marker)
    return out + (_release_home(content).is_dir(),)


def _rr2(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    source = _release_home(content) / "rag" / "part4" / ".source" / "x" / "part5"
    source.mkdir(parents=True, exist_ok=True)
    (source / "corpus.py").write_text("x=1\n", encoding="utf-8")
    cache = _release_home(content) / "rag" / "part4" / "guided" / "__pycache__"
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
    readme = _release_home(content) / "rag" / "part4" / "README.md"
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
    planted = _release_home(content) / "rag" / "part4" / "json.py"
    planted.write_text(
        "open(__import__('os').environ['MARKER'],'w').write('ran')\n", encoding="utf-8"
    )
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr13b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    planted = _release_home(content) / "rag" / "part4" / "json.pyc"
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
    planted = _release_home(content) / "rag" / "part4" / "my helper.py"
    planted.write_text("x = 1\n", encoding="utf-8")
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr16b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    planted = _release_home(content) / "rag" / "part4" / "über.py"
    planted.write_text("x = 1\n", encoding="utf-8")
    out = _run_release_cell(content, bundle, marker)
    return out + (True,)


def _rr17(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    _run_release_cell(content, bundle, marker)
    part = _release_home(content) / "rag" / "part4"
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
    readme = _release_home(content) / "rag" / "part4" / "README.md"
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
    actual = _git(["git", "rev-parse", "HEAD:rag/part4/guided"]).stdout.strip()
    ok = bool(match) and match.group(1) == actual
    record("HELPERS", "HELPERS", ok, "" if ok else (match.group(1) if match else "missing") + " " + actual)


def check_readme_release():
    current = (ROOT / "README.md").read_text(encoding="utf-8")
    shown = subprocess.run(
        ["git", "-C", str(REPO), "show", RELEASE_README_BASE + ":rag/part4/README.md"],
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
    old_clone = "git clone --branch part4-guided-pilot https://github.com/aiinpracticehub/try-it-yourself.git"
    for index, line in enumerate(baseline_lines):
        if line == old_clone:
            expected.append(RELEASE_CLONE)
        else:
            expected.append(line)
        if (
            not inserted
            and line == "```"
            and index > 0
            and baseline_lines[index - 1] == "jupyter notebook part4_guided.ipynb"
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
    before = notebook_hash()
    check_bare()
    check_notebook(reader_cells)
    check_helper_texts(reader_text)
    check_e10(reader_text, reader_cells)
    if not RESULTS[0][2] or not RESULTS[1][2] or not RESULTS[2][2] or not RESULTS[3][2]:
        sys.exit(1)
    check_messages()

    session = tempfile.mkdtemp(prefix="part4-ref-")
    local = None
    probes = {}
    try:
        local, passes, probes = run_reference(session)
    except Exception as exc:
        record(3, "reference run local", False, str(exc))
        check_word_evidence(None)
    else:
        check_reference(local, passes[0], passes[1], reader_text)
        check_word_evidence(passes[0] if passes else None)
        if local is not None and not failed_cells(local):
            check_what(local, probes, reader_text)
            check_s1_s8(probes)

    check_colab()
    check_restart()
    check_parts()
    check_fast_stops()
    ambiguity_lines()
    check_second_session()
    check_restart_window()
    check_finish_idle()
    check_breaks()
    check_details_sessions()
    check_scope(before_hash=before)
    guard = outside_notebook_guard()
    record(28, "needs_part outside IPython does nothing", guard)
    check_portable()
    check_render(local)

    if local is not None and not failed_cells(local):
        measured = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--measure"], cwd=ROOT)
        record(29, "fresh-process timings", measured.returncode == 0)
    else:
        record(29, "fresh-process timings", False, "reference run did not finish")

    check_release()
    print("HASH", before, flush=True)
    failed = [item for item in RESULTS if not item[2]]
    print("RESULT_COUNT", len(RESULTS), "FAILED", len(failed), flush=True)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
