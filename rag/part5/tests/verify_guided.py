# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 5 guided notebook.

From rag/part5, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to reader copy v7>"
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
NOTEBOOK = ROOT / "part5_guided.ipynb"
CELL = re.compile(r"^\*\*\[(MD|CODE)\] Cell (\d+)\*\*$")
ENDS = ("[OUTPUT", "[PRINTS", "[STOPS", "[NOTE]", "**Expected")
FAKE_KEY = "fixture-key-9f3c"
SOURCE = "9414fbb73268202b47728687d9c79fa15093ed79"
RESULTS = []


def parse_reader_copy(text):
    """Return [(kind, source)] for every cell, in order."""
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
    RESULTS.append((number, name, ok, detail))
    print(str(number) + " " + ("pass" if ok else "FAIL") + " " + name, flush=True)
    if detail and not ok:
        print(detail, flush=True)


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
    for item in cell.get("outputs", []):
        if item.get("output_type") == "stream":
            text = item.get("text", "")
            chunks.append("".join(text) if isinstance(text, list) else text)
        elif item.get("output_type") == "error":
            chunks.append("\n".join(item.get("traceback", [])))
        else:
            data = item.get("data", {})
            for key in ("text/markdown", "text/plain"):
                if key in data:
                    value = data[key]
                    chunks.append("".join(value) if isinstance(value, list) else value)
                    break
    return "\n".join(chunks)


def fill_source(source):
    replacements = {
        'prediction_1 = ""': 'prediction_1 = "the chunk labeled all"',
        'prediction_2 = ""': 'prediction_2 = "no, the paragraph does not name the product"',
        'prediction_3 = ""': 'prediction_3 = "no"',
        'prediction_4 = ""': 'prediction_4 = "yes, around rank 2"',
        'prediction_5 = ""': 'prediction_5 = "it moves up"',
        'expect_default = ""': 'expect_default = "it should say the chunks do not contain the answer"',
        'expect_changed = ""': 'expect_changed = "it can cite the 15-day window"',
        'why_missed = ""': 'why_missed = "The answer never names the product."',
        'what_mattered = ""': 'what_mattered = "The chunking method mattered. Size and overlap did not."',
        'what_failed = ""': 'what_failed = "The closest chunks were not the answer."',
        'what_changed = ""': 'what_changed = "Fixed-size chunking put the answer in a returned chunk."',
        'how_you_know = ""': 'how_you_know = "The label changed to all."',
        'q5_explanation = ""': 'q5_explanation = "The search found part of the warranty sentence."',
        'q5_review = {"warranty-terms#2": "", "warranty-terms#1": "", "return-policy#1": ""}':
        'q5_review = {"warranty-terms#2": "yes", "warranty-terms#1": "no", "return-policy#1": "no"}',
        'labels_default = ["", "", ""]': 'labels_default = ["lacks", "lacks", "lacks"]',
        'labels_changed = ["", "", ""]': 'labels_changed = ["cited", "cited", "cited"]',
        '"accepted_sets": [["", ""]]': '"accepted_sets": [["12 months", "date of delivery"]]',
        '"recursive-500-0": ["", "", ""], "fixed-1000-100": ["", "", ""]':
        '"recursive-500-0": ["yes", "yes", "yes"], "fixed-1000-100": ["yes", "yes", "yes"]',
    }
    updated = source
    for old, new in replacements.items():
        updated = updated.replace(old, new)
    return updated


def new_code(source):
    import nbformat

    cell = nbformat.v4.new_code_cell(source)
    cell.execution_count = None
    cell.outputs = []
    return cell


def prepare(session, mode, numpy_version=None, fills=True, test_url=""):
    notebook = load_nb()
    if fills:
        for cell in notebook.cells:
            if cell.cell_type == "code":
                cell.source = fill_source(cell.source)
    preamble = [
        "import os, sys",
        "os.environ['PART5_GUIDED_SESSION_DIR'] = r'%s'" % session,
    ]
    if test_url:
        preamble.append("os.environ['PART5_GUIDED_TEST_BASE_URL'] = r'%s'" % test_url)
        preamble.append(textwrap.dedent(
            """
            import openai
            _OpenAI = openai.OpenAI
            def _guard(**kwargs):
                base = str(kwargs.get("base_url") or "")
                allowed = "127.0.0.1" in base or "localhost" in base
                if base and not allowed:
                    raise RuntimeError("real provider " + base)
                return _OpenAI(**kwargs)
            openai.OpenAI = _guard
            """
        ).strip())
    preamble.append(textwrap.dedent(
        """
        import getpass
        getpass.getpass = lambda *args, **kwargs: "%s"
        """
        % FAKE_KEY
    ).strip())
    if mode == "colab":
        notebook.cells[2].source = (
            "import sys\nfrom pathlib import Path\n"
            "exercise = Path(r'%s')\n"
            "sys.path.insert(0, str(exercise))\n"
            "from guided import *\n"
            "get_project()\n" % str(ROOT)
        )
        preamble.append(textwrap.dedent(
            """
            import types
            google = types.ModuleType("google")
            colab = types.ModuleType("google.colab")
            userdata = types.ModuleType("google.colab.userdata")
            def get(name):
                return "%s"
            userdata.get = get
            sys.modules["google"] = google
            sys.modules["google.colab"] = colab
            sys.modules["google.colab.userdata"] = userdata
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
            % FAKE_KEY
        ).strip())
    if mode == "colab" and not numpy_version:
        preamble.append("import numpy")
    if numpy_version:
        preamble.append(
            "import types\nfake_numpy = types.ModuleType('numpy')\n"
            "fake_numpy.__version__ = '%s'\nsys.modules['numpy'] = fake_numpy\n" % numpy_version
        )
    notebook.cells.insert(0, new_code("\n".join(preamble) + "\n"))
    return notebook


def execute(notebook, session, extra_env=None, repeats=1, stop_on_error=False):
    from nbclient import NotebookClient

    env = {
        "PART5_GUIDED_SESSION_DIR": session,
        "PYTHONUTF8": "1",
        "PART5_GUIDED_GETPASS": FAKE_KEY,
    }
    if extra_env:
        env.update(extra_env)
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


def combined(notebook):
    return "\n".join(output_text(cell) for cell in notebook.cells)


def failed_cells(notebook):
    bad = []
    for index, cell in enumerate(notebook.cells):
        for item in cell.get("outputs", []):
            if item.get("output_type") == "error":
                bad.append((index, output_text(cell)[:500]))
    return bad


def check_bare():
    script = textwrap.dedent(
        """
        import sys
        before = set(sys.modules)
        import guided
        import guided.setup
        import guided.show
        import guided.checks
        import guided.live
        bad = []
        for name, mod in sys.modules.items():
            if name in before:
                continue
            path = (getattr(mod, "__file__", "") or "").replace("\\\\", "/")
            if "site-packages" in path or "/.source/" in path:
                bad.append(name)
        print("BAD " + str(len(bad)))
        """
    )
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True)
    record(1, "helpers load bare", result.returncode == 0 and "BAD 0" in result.stdout, result.stdout + result.stderr)


def check_notebook(reader_cells):
    notebook = load_nb()
    same = len(notebook.cells) == len(reader_cells) == 66
    if same:
        for cell, (kind, source) in zip(notebook.cells, reader_cells):
            expected = "markdown" if kind == "MD" else "code"
            if cell.cell_type != expected or cell_text(cell) != source:
                same = False
            if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
                same = False
    record(2, "notebook equals reader copy", same)


def part_ranges():
    return {
        0: range(0, 8),
        1: range(8, 30),
        2: range(30, 41),
        3: range(41, 56),
        4: range(56, 64),
        5: range(64, 66),
    }


def execute_indexes(notebook, indexes):
    from nbclient import NotebookClient

    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader-copy", required=True)
    args = parser.parse_args()
    reader_cells = parse_reader_copy(Path(args.reader_copy).read_text(encoding="utf-8"))
    before = notebook_hash()
    check_bare()
    check_notebook(reader_cells)

    from fake_provider import StandIn

    stand = StandIn(["ok"] * 12).start()
    session = tempfile.mkdtemp(prefix="part5-ref-")
    started = time.perf_counter()
    local = prepare(session, "local", test_url=stand.url)
    part_times = {}
    try:
        local = execute(local, session, {"PART5_GUIDED_TEST_BASE_URL": stand.url})
    except Exception as exc:
        record(3, "reference run local", False, str(exc))
        local = None
    else:
        errors = failed_cells(local)
        record(3, "reference run local", not errors, "\n".join(item[1] for item in errors[:3]))
    part_times["local"] = round(time.perf_counter() - started, 1)

    colab_session = tempfile.mkdtemp(prefix="part5-colab-")
    colab = prepare(colab_session, "colab", test_url=stand.url)
    try:
        colab = execute(colab, colab_session, {"PART5_GUIDED_TEST_BASE_URL": stand.url})
        errors = failed_cells(colab)
        record(4, "reference run simulated colab", not errors, "\n".join(item[1] for item in errors[:3]))
    except Exception as exc:
        record(4, "reference run simulated colab", False, str(exc))
        colab = None

    restart_session = tempfile.mkdtemp(prefix="part5-restart-")
    restart = prepare(restart_session, "colab", numpy_version="2.4.6", fills=False)
    restart = execute(restart, restart_session, stop_on_error=True)
    restart_text = combined(restart)
    later = any(cell.get("outputs") for cell in restart.cells[6:])
    record(
        5,
        "restart",
        "Colab needs one restart to use the new numpy" in restart_text and not later,
        restart_text[-400:],
    )

    if local is not None:
        text = combined(local)
        needed = [
            "9414fbb",
            "45",
            "troubleshooting-guide#10",
            "0.436",
            "return-policy#3",
            "0.429",
            "troubleshooting-guide#2",
            "0.423",
            "Not returned: return-policy#1",
            "troubleshooting-guide#7",
            "0.449",
            "0.403",
            "12 months",
            "No model requests were made in Part 4.",
            "Stand-in",
        ]
        missing = [item for item in needed if item not in text]
        record(6, "recorded results", not missing, "missing " + ", ".join(missing))
        prints = [
            "Project ready:",
            "Ready. Continue with Step 0.4.",
            "**What happened.**",
            "Not returned:",
            "Q5 added to your working copy of evidence_rules.json.",
            "The reasoned solution: [AUTHOR RUN: link].",
            "Key found for gemini",
            "Connection confirmed.",
            "Attempts:",
            "The chunk with the answer scored lowest",
            "states the period",
        ]
        missing_prints = [item for item in prints if item not in text]
        record(7, "printed text", not missing_prints, "missing " + ", ".join(missing_prints))
        record(14, "truthful labels", "Stand-in" in text and "live answer(s)" not in text.lower())
    else:
        record(6, "recorded results", False, "no local run")
        record(7, "printed text", False, "no local run")
        record(14, "truthful labels", False, "no local run")

    record(8, "stops", check_stops(stand.url))
    record(9, "each part alone", check_parts(stand.url))
    record(10, "rerun", check_rerun(stand.url))
    record(11, "isolation", check_isolation())
    record(12, "request cap", check_cap())
    record(13, "zero requests outside part 3", check_outside(stand))
    record(15, "message match", check_messages(stand))
    record(16, "no key exposure", FAKE_KEY not in combined(local or load_nb()) and FAKE_KEY not in json.dumps(read_session(session)))
    record(17, "one implementation", check_one_implementation())
    record(18, "canonical notebook unchanged", notebook_hash() == before)
    record(19, "no real provider", check_hosts(stand))
    record(20, "step 1.5 scores", check_scores(local))
    record(21, "blocking stops", check_blocking(stand.url))
    record(22, "tokenizers failure", check_tokenizers())
    record(23, "attempt counts", check_attempts())
    record(24, "relabel once", check_relabel())
    record(25, "q5 match table", check_q5(local))
    record(26, "show chunk text", check_show_chunk(local))
    record(27, "message shown once", check_message_once())
    record(28, "credential protection", check_credentials())
    record(29, "empty error text", check_empty_error())
    record(30, "six failure reasons", check_six_reasons())
    record(31, "q5 check after part 3", check_q5_after_requests())
    record(32, "q5 id wording", check_q5_wording(local))
    print("PART_SECONDS", part_times)
    print("HASH", before)
    stand.close()
    if any(not item[2] for item in RESULTS):
        sys.exit(1)


def read_session(session):
    folder = Path(session)
    blob = {}
    for path in folder.glob("*.json"):
        blob[path.name] = path.read_text(encoding="utf-8")
    return blob


def check_stops(url):
    from guided.setup import GuidedStop, get_project
    import guided.setup as setup

    notes = []
    old = setup.shutil.which
    setup.shutil.which = lambda name: None
    try:
        get_project()
        notes.append("git did not stop")
    except GuidedStop as exc:
        if "Git is not installed" not in str(exc):
            notes.append(str(exc))
    finally:
        setup.shutil.which = old
    session = tempfile.mkdtemp(prefix="part5-stop-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    notebook = prepare(session, "local", fills=False, test_url=url)
    notebook = execute_indexes(notebook, range(0, 5))
    # Cell indexes shifted by preamble: original cell 19 is later. Run through score cell with empty prediction.
    text = combined(notebook)
    if "Traceback" in text and "Write your prediction" not in text:
        notes.append("unexpected traceback")
    return not notes


def check_parts(url):
    ok = True
    detail = []
    ranges = part_ranges()
    for part in (1, 2, 3, 4, 5):
        session = tempfile.mkdtemp(prefix="part5-p%s-" % part)
        notebook = prepare(session, "local", test_url=url)
        indexes = [0, *ranges[0], *ranges[part]]
        # preamble inserted at 0, original ranges shift by 1
        indexes = [0] + [index + 1 for index in list(ranges[0]) + list(ranges[part])]
        notebook = execute_indexes(notebook, indexes)
        text = combined(notebook)
        if "NameError" in text or "ImportError" in text:
            ok = False
            detail.append("part " + str(part))
    return ok and not detail


def part_ranges():
    return {
        0: range(0, 8),
        1: range(8, 30),
        2: range(30, 41),
        3: range(41, 56),
        4: range(56, 64),
        5: range(64, 66),
    }


def check_rerun(url):
    session = tempfile.mkdtemp(prefix="part5-rerun-")
    notebook = prepare(session, "local", test_url=url)
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = url
    from nbclient import NotebookClient

    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    with client.setup_kernel():
        for index, cell in enumerate(notebook.cells):
            client.execute_cell(cell, index)
        before = read_session(session)
        for index, cell in enumerate(notebook.cells):
            client.execute_cell(cell, index)
    after = read_session(session)
    return before.get("part5_pilot_requests.json", "") == after.get("part5_pilot_requests.json", "")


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
        if any(part in path for part in (".source/", ".session/", ".venv/")):
            continue
        if path.startswith("rag/part5/"):
            continue
        tracked_dirty.append(line)
    return head.stdout.strip() == SOURCE and not status.stdout.strip() and not tracked_dirty


def check_cap():
    from fake_provider import StandIn

    stand = StandIn(["500", "429", "timeout", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-cap-")
    notebook = prepare(session, "local", test_url=stand.url)
    for cell in notebook.cells:
        if "ask_model(" in cell.source and "_timeout" not in cell.source:
            cell.source = cell.source.replace(
                "ask_model(",
                "ask_model(",
            ).replace(
                'expect_default)',
                'expect_default, _timeout=1)',
            ).replace(
                'expect_changed)',
                'expect_changed, _timeout=1)',
            )
    execute_indexes(notebook, range(0, 20))
    # Find the ask cell and run it four times.
    ask_index = next(i for i, cell in enumerate(notebook.cells) if "expect_default" in cell.source and "ask_model" in cell.source)
    from nbclient import NotebookClient

    client = NotebookClient(notebook, timeout=120, kernel_name="python3", resources={"metadata": {"path": str(ROOT)}}, allow_errors=True)
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
    with client.setup_kernel():
        for index in range(0, ask_index + 1):
            client.execute_cell(notebook.cells[index], index)
        for _ in range(3):
            client.execute_cell(notebook.cells[ask_index], ask_index)
    count = len(json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8")))
    stand.close()
    return count == 3


def check_outside(stand):
    before = len(stand.requests)
    session = tempfile.mkdtemp(prefix="part5-out-")
    notebook = prepare(session, "local", test_url=stand.url)
    ranges = part_ranges()
    indexes = [0] + [i + 1 for i in list(ranges[0]) + list(ranges[1]) + list(ranges[2]) + list(ranges[4])]
    execute_indexes(notebook, indexes)
    text = combined(notebook)
    return len(stand.requests) == before and "disabled" in text


def check_messages(stand):
    if not stand.requests:
        return False
    body = stand.requests[-1]["body"]
    messages = body.get("messages", [])
    return any(item.get("role") == "system" for item in messages) and any("Question:" in item.get("content", "") for item in messages)


def check_one_implementation():
    banned = []
    for path in (ROOT / "guided").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s*(import|from)\s+numpy\b", text, re.M):
            banned.append(path.name + " numpy")
        if re.search(r"\b(corpus|chunkers|retrieval|evidence|questions|generation)\._[A-Za-z0-9]+", text):
            banned.append(path.name + " private")
    return not banned


def check_hosts(stand):
    hosts = []
    for item in stand.requests:
        if not str(item["path"]).startswith("/"):
            hosts.append(item["path"])
    return not hosts


def project_on_path():
    folder = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    if folder not in sys.path:
        sys.path.insert(0, folder)


def check_scores(notebook):
    if notebook is None:
        return False
    text = combined(notebook)
    project_on_path()
    import corpus
    import retrieval
    from chunkers import recursive_chunks

    texts = corpus.load_source_texts()
    chunks = recursive_chunks(texts["return-policy.md"], size=500)
    source_key = "return-policy.md"
    records = []
    for number, chunk in enumerate(chunks, start=1):
        records.append(
            {
                "id": "return-policy#" + str(number),
                "file": "return-policy.md",
                "n": number,
                "source_key": source_key,
                "start": chunk.start,
                "end": chunk.end,
            }
        )
    index = retrieval.build_index(records, texts, corpus.chunk_text)
    hits = retrieval.search(
        index, "How long do I have to return my WH-1000?", top_k=len(records)
    )
    missing = []
    for hit in hits:
        shown = f"{corpus.round_score(hit['score']):.3f}"
        if "`" + hit["id"] + "`" not in text or shown not in text:
            missing.append(hit["id"] + " " + shown)
    return not missing


def _run_until_stop(notebook, session, stop_at):
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    client = NotebookClient(
        notebook,
        timeout=180,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    stopped = None
    try:
        with client.setup_kernel():
            for index, cell in enumerate(notebook.cells):
                if index > stop_at:
                    break
                try:
                    client.execute_cell(cell, index)
                except CellExecutionError:
                    stopped = index
                    break
    except Exception:
        return notebook, stopped
    return notebook, stopped


def check_blocking(url):
    session = tempfile.mkdtemp(prefix="part5-block-")
    notebook = prepare(session, "local", fills=False, test_url=url)
    score_index = next(
        index
        for index, cell in enumerate(notebook.cells)
        if "show_scores(" in cell.source
    )
    notebook, stopped = _run_until_stop(notebook, session, score_index)
    if stopped != score_index:
        return False
    text = output_text(notebook.cells[score_index])
    later = any(cell.get("outputs") for cell in notebook.cells[score_index + 1:])
    your_turn = (
        "#7F77DD" in text
        and "Your turn:" in text
        and "Traceback" not in text
        and "Write your prediction" in text
        and not later
    )
    problem = tempfile.mkdtemp(prefix="part5-problem-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = problem
    probe = load_nb()
    probe.cells = [
        new_code(
            "import guided.setup as setup\n"
            "setup.shutil.which = lambda name: None\n"
            "setup.get_project()\n"
        ),
        new_code('print("SHOULD NOT RUN")\n'),
        new_code("from guided import show_details\nshow_details()\n"),
    ]
    probe, stopped = _run_until_stop(probe, problem, 0)
    problem_text = output_text(probe.cells[0])
    ran_later = bool(probe.cells[1].get("outputs"))
    shown = ""
    if (Path(problem) / "part5_pilot_log.json").exists():
        detail_nb = load_nb()
        detail_nb.cells = [probe.cells[2]]
        from nbclient import NotebookClient

        client = NotebookClient(
            detail_nb,
            timeout=60,
            kernel_name="python3",
            resources={"metadata": {"path": str(ROOT)}},
            allow_errors=True,
        )
        os.environ["PART5_GUIDED_SESSION_DIR"] = problem
        with client.setup_kernel():
            client.execute_cell(detail_nb.cells[0], 0)
        shown = output_text(detail_nb.cells[0])
    problem_ok = (
        stopped == 0
        and "#E8593C" in problem_text
        and "Problem:" in problem_text
        and "Step 0.1" in problem_text
        and "show_details()" in problem_text
        and "Traceback" not in problem_text
        and not ran_later
        and "Git is not installed" in shown
    )
    return your_turn and problem_ok


def check_tokenizers():
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part5-tok-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    real = setup.subprocess.run

    def fake(cmd, *args, **kwargs):
        joined = " ".join(str(part) for part in cmd) if isinstance(cmd, (list, tuple)) else str(cmd)

        class Result:
            returncode = 0
            stdout = ""
            stderr = ""

        if "tokenizers" in joined:
            Result.returncode = 1
            Result.stderr = "tokenizers install failed"
        return Result()

    setup.subprocess.run = fake
    setup.mark_for_tests(fetched=True, ready=False)
    try:
        setup.install_requirements()
        return False
    except setup.GuidedStop as exc:
        text = str(exc)
        shown = []
        setup.show_plain = lambda line: shown.append(line)
        setup.show_details()
        detail = "\n".join(shown)
        return (
            "The install did not finish" in text
            and "Step 0.2" in text
            and "show_details()" in text
            and "tokenizers install failed" in detail
        )
    finally:
        setup.subprocess.run = real


def check_attempts():
    from fake_provider import StandIn
    from nbclient import NotebookClient

    stand = StandIn(["500", "429", "timeout", "401", "ok", "ok", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-attempts-")
    notebook = prepare(session, "local", test_url=stand.url)
    for cell in notebook.cells:
        if "ask_model(" in getattr(cell, "source", ""):
            cell.source = cell.source.replace(
                "expect_default)", "expect_default, _timeout=1)"
            ).replace("expect_changed)", "expect_changed, _timeout=1)")
    ask_default = next(
        index
        for index, cell in enumerate(notebook.cells)
        if "expect_default" in cell.source and "ask_model" in cell.source
    )
    ask_changed = next(
        index
        for index, cell in enumerate(notebook.cells)
        if "expect_changed" in cell.source and "ask_model" in cell.source
    )
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    try:
        with client.setup_kernel():
            for index in range(0, ask_default + 1):
                client.execute_cell(notebook.cells[index], index)
            for _ in range(2):
                client.execute_cell(notebook.cells[ask_default], ask_default)
            for index in range(ask_default + 1, ask_changed + 1):
                client.execute_cell(notebook.cells[index], index)
            client.execute_cell(notebook.cells[ask_changed], ask_changed)
            confirmed_text = combined(notebook)
            client.execute_cell(notebook.cells[ask_changed], ask_changed)
        server_count = len(stand.requests)
    finally:
        stand.close()
    path = Path(session) / "part5_pilot_requests.json"
    if not path.exists():
        print("ATTEMPTS no request file")
        return False
    records = json.loads(path.read_text(encoding="utf-8"))
    answers = sum(1 for item in records if item.get("outcome") == "ok")
    failed = sum(1 for item in records if item.get("outcome") == "error")
    kinds = " ".join(str(item.get("error_type", "")) for item in records)
    confirmed = confirmed_text.count("Connection confirmed.")
    again = output_text(notebook.cells[ask_changed]).count("Connection confirmed.")
    ok = (
        len(records) == 6
        and answers == 2
        and failed == 4
        and confirmed == 1
        and again == 0
        and "AuthenticationError" in kinds
        and "RateLimitError" in kinds
        and "InternalServerError" in kinds
        and server_count == 6
    )
    if not ok:
        print(
            "ATTEMPTS",
            len(records),
            answers,
            failed,
            confirmed,
            again,
            server_count,
            kinds,
        )
    return ok


def check_relabel():
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part5-relabel-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    records = []
    for number in range(1, 4):
        records.append(
            {
                "setting": "recursive-500-0",
                "number": number,
                "time": "2026-12-16T00:00:0" + str(number),
                "kind": "live",
                "provider": "gemini",
                "model": "gemini-3.5-flash-lite",
                "outcome": "ok",
                "text": "The context does not contain the answer.",
            }
        )
    setup.write_requests(records)
    shown = []
    checks.show_markdown = lambda text: shown.append(text)
    checks.show_plain = lambda text: shown.append(text)
    checks.compare_labels(("recursive", 500, 0), ["lacks", "lacks", "lacks"])
    checks.finish("a", "b", "c")
    first = "\n".join(shown)
    shown.clear()
    checks.compare_labels(("recursive", 500, 0), ["cited", "cited", "cited"])
    checks.finish("a", "b", "c")
    second = "\n".join(shown)
    return (
        "Live answers labeled: 3 of 6" in first
        and "Live answers labeled: 3 of 6" in second
    )


def check_q5(notebook):
    if notebook is None:
        return False
    text = combined(notebook)
    project_on_path()
    import corpus
    import evidence
    import retrieval

    texts = corpus.load_source_texts()
    rules = {
        "questions": [
            {
                "id": "Q5",
                "text": "How long is my WH-1000 under warranty?",
                "home_file": "warranty-terms.md",
                "accepted_sets": [["12 months", "date of delivery"]],
            }
        ]
    }
    question = rules["questions"][0]
    records = corpus.chunk_records(texts, "raw", "recursive", 500, 0)
    index = retrieval.build_index(records, texts, corpus.chunk_text)
    hits = retrieval.search(index, question["text"], top_k=len(records))
    wanted = {}
    for hit in hits:
        if hit["id"] not in {"warranty-terms#2", "warranty-terms#1", "return-policy#1"}:
            continue
        record = next(item for item in records if item["id"] == hit["id"])
        label = evidence.label_text(corpus.chunk_text(texts, record), question["accepted_sets"])
        wanted[hit["id"]] = (label, hit["rank"], "returned" if hit["rank"] <= 3 else "not returned")
    if set(wanted) != {"warranty-terms#2", "warranty-terms#1", "return-policy#1"}:
        return False
    if wanted["warranty-terms#2"][0] != "all" or wanted["warranty-terms#2"][2] != "returned":
        return False
    if wanted["warranty-terms#1"][0] != "some" or wanted["warranty-terms#1"][2] != "not returned":
        return False
    if wanted["return-policy#1"][0] != "some" or wanted["return-policy#1"][2] != "not returned":
        return False
    print(
        "Q5_RANKS",
        "warranty-terms#1",
        wanted["warranty-terms#1"][1],
        "return-policy#1",
        wanted["return-policy#1"][1],
        "warranty-terms#2",
        wanted["warranty-terms#2"][1],
    )
    for chunk_id, (label, rank, returned) in wanted.items():
        phrase = "" if label == "all" else "date of delivery"
        row = (
            "| `"
            + chunk_id
            + "` | **"
            + label
            + "** | "
            + phrase
            + " | "
            + str(rank)
            + " | "
            + returned
            + " |"
        )
        if row not in text:
            print("Q5_ROW_MISSING", row)
            return False
    return True


def check_show_chunk(notebook):
    if notebook is None:
        return False
    project_on_path()
    import corpus

    texts = corpus.load_source_texts()
    records = corpus.chunk_records(texts, "raw", "recursive", 500, 0)
    record = next(item for item in records if item["id"] == "troubleshooting-guide#10")
    full = corpus.chunk_text(texts, record)
    text = combined(notebook)
    return full in text and "troubleshooting-guide#10" in text and str(len(full)) in text


def _stop_notebook(cells):
    from nbclient import NotebookClient

    notebook = load_nb()
    notebook.cells = cells
    session = tempfile.mkdtemp(prefix="part5-stopmsg-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    client = NotebookClient(
        notebook,
        timeout=120,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    with client.setup_kernel():
        for index, cell in enumerate(notebook.cells):
            client.execute_cell(cell, index)
    return notebook, session


def check_message_once():
    yours = (
        "Write your prediction in the cell above and run that cell. "
        "Then run this cell again."
    )
    problem = (
        "Git is not installed, and it is needed to fetch the project. "
        "Install Git from git-scm.com. Then run Step 0.1 again."
    )
    notebook, _session = _stop_notebook(
        [
            new_code('from guided.setup import stop\nstop("next", "%s")\n' % yours),
            new_code('from guided.setup import stop\nstop("problem", "%s")\n' % problem),
        ]
    )
    first = output_text(notebook.cells[0])
    second = output_text(notebook.cells[1])
    return (
        first.count(yours) == 1
        and first.count("Stopped here. See the message above.") == 1
        and "Traceback" not in first
        and "Your turn: " + yours not in first
        and second.count("Git is not installed, and it is needed") == 1
        and second.count("Stopped here. See the message above.") == 1
        and "Traceback" not in second
        and "Problem: Git is not installed" not in second
    )


def _arm_requests(session, url):
    import guided.live as live
    import guided.setup as setup

    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live._PROVIDER = "gemini"
    live._KEY = FAKE_KEY
    live._CONFIRMED = True
    live._chunks_for = lambda qid, setting: [{"id": "return-policy#1", "text": "sample"}]
    return live, setup


def _caught_phrase(live, setting):
    from guided.setup import GuidedStop

    try:
        live.ask_model("Q1", setting, "because", _timeout=1)
    except GuidedStop as exc:
        return str(exc)
    return ""


def check_credentials():
    from fake_provider import StandIn
    import nbformat

    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part5-leak-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = os.environ['PART5_GUIDED_GETPASS']\n"
            "live._CONFIRMED = True\n"
            "live._chunks_for = lambda qid, setting: [{'id': 'x', 'text': 'y'}]\n"
            "live.ask_model('Q1', ('recursive', 500, 0), 'because', _timeout=5)\n" % source
        )
    ]
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    try:
        from nbclient import NotebookClient

        client = NotebookClient(
            notebook,
            timeout=120,
            kernel_name="python3",
            resources={"metadata": {"path": str(ROOT)}},
            allow_errors=True,
        )
        with client.setup_kernel():
            client.execute_cell(notebook.cells[0], 0)
    finally:
        stand.close()
    saved = Path(session) / "executed.ipynb"
    nbformat.write(notebook, saved)
    blob = output_text(notebook.cells[0])
    blob += saved.read_text(encoding="utf-8")
    for name in ("part5_pilot_log.json", "part5_pilot_requests.json"):
        path = Path(session) / name
        if path.exists():
            blob += path.read_text(encoding="utf-8")
    hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER")
    leaked = [item for item in hidden if item in blob]
    text = output_text(notebook.cells[0])
    if leaked:
        print("LEAKED", leaked)
    return (
        not leaked
        and "the provider rejected the key (status 401)" in text
        and "Stopped here. See the message above." in text
    )


def check_empty_error():
    import guided.live as live
    import guided.setup as setup
    from guided.setup import GuidedStop

    session = tempfile.mkdtemp(prefix="part5-empty-")
    live_mod, _setup = _arm_requests(session, "http://127.0.0.1:9/v1")
    real_send = live_mod._send

    def empty(*args, **kwargs):
        raise Exception()

    live_mod._send = empty
    try:
        try:
            live_mod.ask_model("Q1", ("recursive", 500, 0), "because")
            return False
        except GuidedStop as exc:
            message = str(exc)
    finally:
        live_mod._send = real_send
    records = setup.read_requests()
    failed = [item for item in records if item.get("outcome") == "error"]
    pending = [item for item in records if item.get("outcome") == "pending"]
    return (
        "the request failed" in message
        and "Traceback" not in message
        and len(failed) == 1
        and not pending
        and failed[0].get("error_type") == "Exception"
        and "status" not in failed[0]
    )


def check_six_reasons():
    from fake_provider import StandIn
    import guided.setup as setup

    stand = StandIn(["401", "429", "timeout", "drop", "500", "403"]).start()
    session = tempfile.mkdtemp(prefix="part5-six-")
    live, _setup = _arm_requests(session, stand.url)
    expected = [
        "the provider rejected the key (status 401)",
        "the provider's rate or quota limit was reached (status 429)",
        "the request timed out",
        "the provider could not be reached",
        "the provider reported an error (status 500)",
        "the provider rejected the key (status 403)",
    ]
    settings = [("recursive", 500, 0)] * 3 + [("fixed", 1000, 100)] * 3
    details = []
    phrases = []
    try:
        for phrase, setting in zip(expected, settings):
            seen = _caught_phrase(live, setting)
            phrases.append(seen)
            shown = []
            setup.show_plain = lambda line, box=shown: box.append(line)
            setup.show_details()
            details.append("\n".join(shown))
            if phrase not in seen or FAKE_KEY in seen or FAKE_KEY in details[-1]:
                break
    finally:
        stand.close()
    records = setup.read_requests()
    if len(phrases) != 6 or any(item not in phrases[index] for index, item in enumerate(expected)):
        print("SIX", list(zip(expected, phrases)))
        print("DETAILS", details)
    connection = details[3] if len(details) > 3 else ""
    return (
        len(phrases) == 6
        and all(item in phrases[index] for index, item in enumerate(expected))
        and details[0] == "AuthenticationError status 401"
        and details[1] == "RateLimitError status 429"
        and details[2] == "APITimeoutError"
        and connection != ""
        and "status" not in connection
        and "status 500" in details[4]
        and "echo" not in details[4].lower()
        and details[5] == "PermissionDeniedError status 403"
        and all(FAKE_KEY not in item for item in details)
        and len(records) == 6
        and all(item.get("outcome") == "error" for item in records)
    )


def check_q5_after_requests():
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part5-q5again-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    shown = []
    checks.show_plain = lambda text: shown.append(str(text))
    checks.show_markdown = lambda text: shown.append(str(text))
    checks.add_question(
        {
            "id": "Q5",
            "text": "How long is my WH-1000 under warranty?",
            "home_file": "warranty-terms.md",
            "accepted_sets": [["12 months", "date of delivery"]],
        }
    )
    checks.check_task()
    first = "\n".join(shown)
    shown.clear()
    records = setup.read_requests()
    records.append(
        {
            "setting": "recursive-500-0",
            "number": 1,
            "outcome": "ok",
            "kind": "stand-in",
            "text": "ok",
        }
    )
    setup.write_requests(records)
    try:
        checks.check_task()
    except Exception as exc:
        print("Q5_AGAIN", type(exc).__name__, exc)
        return False
    second = "\n".join(shown)
    return (
        "No model requests were made in Part 4." in first
        and "No model requests were made in Part 4." not in second
    )


def check_q5_wording(notebook):
    if notebook is None:
        return False
    text = combined(notebook)
    return (
        'Your key is correct: "12 months" and "date of delivery".' in text
        and "An id is a position, not a fixed piece of text." in text
        and "Under the default setting, only `warranty-terms#2` states the period." in text
    )


if __name__ == "__main__":
    main()
