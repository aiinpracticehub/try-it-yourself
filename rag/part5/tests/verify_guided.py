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
CONTACT_LINE = (
    "Still stuck? Write to hello@aiinpracticehub.com. "
    "Please leave out API keys, passwords and other private details."
)
FEEDBACK_MESSAGE = (
    "**Questions or feedback?** If something did not work, or you see a way to improve "
    "this exercise, write to [hello@aiinpracticehub.com](mailto:hello@aiinpracticehub.com). "
    "We would love to hear from you. Please leave out API keys, passwords and other private details."
)
LOGO_LINE_SHA = "a3e496ebaa93b083a095f2217892d5e8789f7ed3ef6726a229ee2422b32eb63f"
LOGO_PNG_SHA = "de8916f5ca133d774394e1f2d9a98cbfd19232f7159ea4ceb7a9d914a62973c5"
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
            "Attempts used:",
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
    record(33, "R1 rerun summary", _guard(check_r1, stand.url))
    record(34, "R2 second session", _guard(check_r2))
    record(35, "R3 stored answers", _guard(check_r3))
    record(36, "R4 cap across sessions", _guard(check_r4))
    record(37, "R5 part 0 restart", _guard(check_r5))
    record(38, "R6 setup rerun", _guard(check_r6))
    record(39, "R7 show_details session", _guard(check_r7, local))
    record(40, "R8 baseline log", _guard(check_r8))
    record(41, "R9 summary format", _guard(check_r9, local))
    record(42, "R10 header logo", _guard(check_r10))
    record(43, "R11 feedback message", _guard(check_r11))
    record(44, "R12 credential summary", _guard(check_r12))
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
    # show_details has to run in the kernel that recorded the problem.
    # A later kernel is a new session and must not see it.
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    client = NotebookClient(
        probe,
        timeout=180,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    stopped = None
    shown = ""
    with client.setup_kernel():
        try:
            client.execute_cell(probe.cells[0], 0)
        except CellExecutionError:
            stopped = 0
        if stopped == 0:
            client.execute_cell(probe.cells[2], 2)
            shown = output_text(probe.cells[2])
    problem_text = output_text(probe.cells[0])
    ran_later = bool(probe.cells[1].get("outputs"))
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


def _detail_body(text):
    """Problem detail with the contact line removed. None when the line is missing."""
    lines = text.splitlines()
    if not lines or lines[-1] != CONTACT_LINE:
        return None
    return "\n".join(lines[:-1]).strip()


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
    bodies = [_detail_body(item) for item in details]
    if len(phrases) != 6 or any(item not in phrases[index] for index, item in enumerate(expected)):
        print("SIX", list(zip(expected, phrases)))
        print("DETAILS", details)
    connection = bodies[3] if len(bodies) > 3 and bodies[3] else ""
    return (
        len(phrases) == 6
        and all(item in phrases[index] for index, item in enumerate(expected))
        and len(bodies) == 6
        and bodies[0] == "AuthenticationError status 401"
        and bodies[1] == "RateLimitError status 429"
        and bodies[2] == "APITimeoutError"
        and connection != ""
        and "status" not in connection
        and bodies[4] is not None
        and "status 500" in bodies[4]
        and "echo" not in bodies[4].lower()
        and bodies[5] == "PermissionDeniedError status 403"
        and all(FAKE_KEY not in item for item in details)
        and all(text.splitlines()[-1] == CONTACT_LINE for text in details)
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


def _guard(fn, *args):
    try:
        return bool(fn(*args))
    except Exception:
        import traceback

        traceback.print_exc()
        return False


def _code_index(notebook, needle):
    return next(
        index
        for index, cell in enumerate(notebook.cells)
        if cell.cell_type == "code" and needle in cell.source
    )


def _write_json(folder, name, payload):
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    (path / name).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _run_notebook(notebook, session, url=""):
    from nbclient import NotebookClient

    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    if url:
        os.environ["PART5_GUIDED_TEST_BASE_URL"] = url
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
    return notebook


def _summary_lines(text, prefix):
    found = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            found.append(stripped)
    return found


def _time_lines(text):
    found = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Time to") or stripped.startswith("Key setup time:"):
            found.append(stripped)
    return found


def _finish_text(notebook):
    index = _code_index(notebook, "finish(what_failed")
    return output_text(notebook.cells[index])


def _part0_and_finish(notebook):
    return [
        0,
        _code_index(notebook, "get_project()"),
        _code_index(notebook, "install_requirements()"),
        _code_index(notebook, "finish(what_failed"),
    ]


def _execute_some(notebook, indexes):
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


def _earlier_complete(session):
    sid = "earlier-session"
    events = [
        {"event": "setup", "time": "2026-01-01T00:00:00", "session_id": sid},
        {"event": "ready", "time": "2026-01-01T00:00:20", "session_id": sid},
        {
            "event": "prediction",
            "time": "2026-01-01T00:01:00",
            "session_id": sid,
            "step": "1.5",
            "text": "EARLIER_PREDICTION",
        },
        {"event": "first_search", "time": "2026-01-01T00:01:10", "session_id": sid, "question": "Q1"},
        {
            "event": "stop_point",
            "time": "2026-01-01T00:02:00",
            "session_id": sid,
            "number": 1,
            "sentence": "EARLIER_SENTENCE",
        },
        {
            "event": "comparison",
            "time": "2026-01-01T00:02:40",
            "session_id": sid,
            "before": ["recursive", 500, 0],
            "after": ["recursive", 1000, 0],
        },
        {
            "event": "comparison",
            "time": "2026-01-01T00:02:50",
            "session_id": sid,
            "before": ["recursive", 1000, 0],
            "after": ["fixed", 1000, 0],
        },
        {
            "event": "comparison",
            "time": "2026-01-01T00:03:00",
            "session_id": sid,
            "before": ["fixed", 1000, 0],
            "after": ["fixed", 1000, 100],
        },
        {
            "event": "stop_point",
            "time": "2026-01-01T00:03:10",
            "session_id": sid,
            "number": 2,
            "sentence": "EARLIER_SENTENCE_2",
        },
        {"event": "connect", "time": "2026-01-01T00:04:00", "session_id": sid, "result": "ok"},
        {
            "event": "q5_added",
            "time": "2026-01-01T00:05:00",
            "session_id": sid,
            "phrases": ["12 months", "date of delivery"],
            "requests": 6,
        },
        {"event": "task_checked", "time": "2026-01-01T00:05:30", "session_id": sid, "result": "pass"},
        {"event": "finish", "time": "2026-01-01T00:06:00", "session_id": sid, "level": "Complete"},
    ]
    records = []
    for setting, start in (("recursive-500-0", 1), ("fixed-1000-100", 4)):
        for offset in range(3):
            records.append(
                {
                    "setting": setting,
                    "number": start + offset,
                    "time": "2026-01-01T00:04:%02d" % (10 + start + offset),
                    "kind": "live",
                    "provider": "gemini",
                    "model": "gemini-test",
                    "outcome": "ok",
                    "text": "stored answer " + setting + " " + str(offset),
                    "session_id": sid,
                }
            )
    _write_json(session, "part5_pilot_log.json", events)
    _write_json(session, "part5_pilot_requests.json", records)


def check_r1(url):
    """One prediction and one stop point, run again, replace their lines only."""
    from nbclient import NotebookClient

    session = tempfile.mkdtemp(prefix="part5-r1-")
    notebook = prepare(session, "local", test_url=url)
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    pred = _code_index(notebook, 'prediction_1 = "')
    score = _code_index(notebook, "show_scores(")
    stop = _code_index(notebook, "checkpoint(1,")
    finish_i = _code_index(notebook, "finish(what_failed")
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
        if failed_cells(notebook):
            print("R1 first run failed", failed_cells(notebook)[:2])
            return False
        before = output_text(notebook.cells[finish_i])
        notebook.cells[pred].source = notebook.cells[pred].source.replace(
            'prediction_1 = "the chunk labeled all"',
            'prediction_1 = "a different prediction"',
        )
        notebook.cells[stop].source = notebook.cells[stop].source.replace(
            'why_missed = "The answer never names the product."',
            'why_missed = "a new sentence about the miss"',
        )
        for index in (pred, score, stop, finish_i):
            client.execute_cell(notebook.cells[index], index)
    after = output_text(notebook.cells[finish_i])
    lines = [line.strip() for line in after.splitlines()]
    ok = (
        _time_lines(before) == _time_lines(after)
        and len(_time_lines(after)) == 6
        and lines.count("1.5: a different prediction") == 1
        and "the chunk labeled all" not in after
        and lines.count("Stop point 1: a new sentence about the miss") == 1
        and "The answer never names the product." not in after
        and lines.count("1.7: no, the paragraph does not name the product") == 1
        and lines.count("Stop point 2: The chunking method mattered. Size and overlap did not.") == 1
    )
    if not ok:
        print("R1 BEFORE", _time_lines(before))
        print("R1 AFTER", _time_lines(after))
        print("R1 LINES", [line for line in lines if line[:1].isdigit() or line.startswith("Stop point")])
    return ok


def check_r2():
    """A new session over a finished log reports only what this session did."""
    session = tempfile.mkdtemp(prefix="part5-r2-")
    _earlier_complete(session)
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    notebook = prepare(session, "local", fills=False)
    _execute_some(notebook, _part0_and_finish(notebook))
    text = _finish_text(notebook)
    events = json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
    new_setup = [
        event
        for event in events
        if event.get("event") == "setup" and event.get("session_id") != "earlier-session"
    ]
    started = new_setup[0]["time"].replace("T", " ") if new_setup else ""
    points = (
        "Time to first search: not reached",
        "Time to stop point 1: not reached",
        "Time to stop point 2: not reached",
        "Key setup time: not reached",
        "Time to first model answer: not reached",
    )
    # Part 0 did finish, so Time to Ready is this session's span, not "not reached".
    ok = (
        len(new_setup) == 1
        and ("Started: " + started) in text
        and "Started: 2026-01-01" not in text
        and "Time to Ready: not reached" not in text
        and "Time to Ready:" in text
        and all(point in text for point in points)
        and "EARLIER_PREDICTION" not in text
        and "EARLIER_SENTENCE" not in text
        and "1.5:" not in text
        and "Stop point 1:" not in text
        and "Live answers received in this session: 0" in text
        and "You received " not in text
        and "Attempts used: 6 of 6" in text
        and "Answers received: 6" in text
        and "You did not call a model. The search ran on this machine." in text
    )
    if not ok:
        print("R2", started)
        print(text[:1500])
    return ok


def check_r3():
    """Stored answers are shown again and are not a live call of this session."""
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 4).start()
    session = tempfile.mkdtemp(prefix="part5-r3-")
    try:
        _earlier_complete(session)
        os.environ["PART5_GUIDED_SESSION_DIR"] = session
        os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
        notebook = prepare(session, "local", test_url=stand.url)
        before = len(stand.requests)
        indexes = _part0_and_finish(notebook)
        indexes = indexes[:-1] + [
            _code_index(notebook, "connect_model()"),
            _code_index(notebook, 'expect_default = "'),
            _code_index(notebook, 'ask_model("Q1", ("recursive", 500, 0)'),
            _code_index(notebook, 'expect_changed = "'),
            _code_index(notebook, 'ask_model("Q1", ("fixed", 1000, 100)'),
            indexes[-1],
        ]
        _execute_some(notebook, indexes)
        text = _finish_text(notebook)
        shown = "\n".join(
            output_text(notebook.cells[index])
            for index in indexes
            if "ask_model(" in notebook.cells[index].source
        )
        records = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
        ok = (
            len(stand.requests) == before
            and len(records) == 6
            and all(item.get("session_id") == "earlier-session" for item in records)
            and shown.count("Shown again from ") == 6
            and "Nothing was sent this time." in shown
            and "Attempts used: 6 of 6, across all sessions. Answers: 6. Failed: 0." in shown
            and "Traceback" not in shown
            and "Live answers received in this session: 0" in text
            and "Stored answers shown again: 6" in text
            and "Time to first model answer: not reached" in text
            and "You received " not in text
            and "No model call was made in this session. 6 stored answer(s) were shown again." in text
        )
        if not ok:
            print("R3 server", len(stand.requests), "records", len(records))
            print(shown[:800])
            print(text[:800])
        return ok
    finally:
        stand.close()


def check_r4():
    """A used cap stays used, and a prompt with no stored answer is not sent."""
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 4).start()
    session = tempfile.mkdtemp(prefix="part5-r4-")
    try:
        records = []
        for number in range(1, 7):
            records.append(
                {
                    "setting": "recursive-500-0",
                    "number": number,
                    "time": "2026-01-01T00:00:0" + str(number),
                    "kind": "live",
                    "provider": "gemini",
                    "model": "gemini-test",
                    "outcome": "error",
                    "error_type": "AuthenticationError",
                    "status": 401,
                    "session_id": "earlier-session",
                }
            )
        _write_json(session, "part5_pilot_requests.json", records)
        _write_json(
            session,
            "part5_pilot_log.json",
            [{"event": "finish", "time": "2026-01-01T00:01:00", "session_id": "earlier-session"}],
        )
        os.environ["PART5_GUIDED_SESSION_DIR"] = session
        os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
        notebook = prepare(session, "local", test_url=stand.url)
        indexes = [
            0,
            _code_index(notebook, "get_project()"),
            _code_index(notebook, "install_requirements()"),
            _code_index(notebook, "connect_model()"),
            _code_index(notebook, 'expect_default = "'),
            _code_index(notebook, 'ask_model("Q1", ("recursive", 500, 0)'),
        ]
        _execute_some(notebook, indexes)
        ask = output_text(notebook.cells[indexes[-1]])
        saved = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
        errors = failed_cells(notebook)
        ok = (
            len(stand.requests) == 0
            and len(saved) == 6
            and "Attempts used: 6 of 6, across all sessions. Answers: 0. Failed: 6." in ask
            and "Shown again" not in ask
            and not errors
        )
        if not ok:
            print("R4", len(stand.requests), len(saved), errors[:1])
            print(ask[:800])
        return ok
    finally:
        stand.close()


def _restart_continued(events, label, shared_id):
    session = tempfile.mkdtemp(prefix="part5-r5-")
    _write_json(session, "part5_pilot_log.json", events)
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    notebook = prepare(session, "local", fills=False)
    _execute_some(notebook, _part0_and_finish(notebook))
    text = _finish_text(notebook)
    saved = json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
    from datetime import datetime

    ready = next(event for event in saved if event.get("event") == "ready")
    origin = datetime.fromisoformat("2026-12-16T01:00:00")
    got = datetime.fromisoformat(ready["time"])
    expect = max(0, int((got - origin).total_seconds()))
    shown = ""
    for line in text.splitlines():
        if line.strip().startswith("Time to Ready:"):
            shown = line.strip().split("Time to Ready:", 1)[1].strip()
    minutes, seconds = shown.split(":")
    span = int(minutes) * 60 + int(seconds)
    setups = [event for event in saved if event.get("event") == "setup"]
    if shared_id:
        same_session = len({event.get("session_id") for event in setups}) == 1 and setups[0].get("session_id")
    else:
        same_session = not setups[0].get("session_id") and bool(setups[1].get("session_id"))
    ok = (
        "Started: 2026-12-16 01:00:00" in text
        and shown != "not reached"
        and span == expect
        and len(setups) == 2
        and same_session
    )
    if not ok:
        print(label, "span", span, "expect", expect, "setups", setups)
        print(text[:800])
    return ok


def check_r5():
    """The Part 0 restart continues the session, including a log with no ids."""
    with_id = [
        {"event": "setup", "time": "2026-12-16T01:00:00", "session_id": "restart-session"},
        {"event": "restart_needed", "time": "2026-12-16T01:00:04", "session_id": "restart-session"},
    ]
    without_id = [
        {"event": "setup", "time": "2026-12-16T01:00:00"},
        {"event": "restart_needed", "time": "2026-12-16T01:00:04"},
    ]
    return _restart_continued(with_id, "R5 id", True) and _restart_continued(without_id, "R5 plain", False)


def check_r6():
    """Running Step 0.1 again in the same kernel keeps the summary clock."""
    from nbclient import NotebookClient

    session = tempfile.mkdtemp(prefix="part5-r6-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    notebook = prepare(session, "local", fills=False)
    get_i = _code_index(notebook, "get_project()")
    install_i = _code_index(notebook, "install_requirements()")
    finish_i = _code_index(notebook, "finish(what_failed")
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    with client.setup_kernel():
        for index in (0, get_i, install_i, finish_i):
            client.execute_cell(notebook.cells[index], index)
        first = output_text(notebook.cells[finish_i])
        client.execute_cell(notebook.cells[get_i], get_i)
        client.execute_cell(notebook.cells[finish_i], finish_i)
    second = output_text(notebook.cells[finish_i])
    events = json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
    setups = [event for event in events if event.get("event") == "setup"]
    def started_at(text):
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("Started:"):
                return stripped.split("Finished:")[0].strip()
        return ""

    first_started = started_at(first)
    second_started = started_at(second)
    ok = (
        len(setups) == 2
        and setups[0]["time"] != setups[1]["time"]
        and setups[0].get("session_id") == setups[1].get("session_id")
        and first_started == second_started
        and first_started == "Started: " + setups[0]["time"].replace("T", " ")
        and _time_lines(first) == _time_lines(second)
        and "Time to Ready: not reached" not in first
    )
    if not ok:
        print("R6", first_started, second_started, setups)
    return ok


def _contact_kernel(source, session):
    notebook = load_nb()
    notebook.cells = [new_code(source)]
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    return _run_notebook(notebook, session)


def check_r7(local):
    """An earlier problem stays out of this session. The contact line ends show_details."""
    session = tempfile.mkdtemp(prefix="part5-r7-")
    _write_json(
        session,
        "part5_pilot_log.json",
        [
            {
                "event": "problem",
                "time": "2026-01-01T00:00:00",
                "message": "old",
                "detail": "OLD_PROBLEM_DETAIL",
            }
        ],
    )
    quiet = _contact_kernel(
        "import os\n"
        "os.environ['PART5_GUIDED_SESSION_DIR'] = r'%s'\n"
        "from guided.setup import show_details\n"
        "show_details()\n" % session,
        session,
    )
    quiet_text = output_text(quiet.cells[0])
    same = tempfile.mkdtemp(prefix="part5-r7b-")
    problem = _contact_kernel(
        "import os\n"
        "os.environ['PART5_GUIDED_SESSION_DIR'] = r'%s'\n"
        "from guided.setup import stop, show_details\n"
        "try:\n"
        "    stop('problem', 'The install did not finish. Then run Step 0.2 again.')\n"
        "except Exception:\n"
        "    pass\n"
        "show_details()\n" % same,
        same,
    )
    problem_text = output_text(problem.cells[0])
    notebook_text = NOTEBOOK.read_text(encoding="utf-8")
    helpers = ""
    for path in (ROOT / "guided").glob("*.py"):
        helpers += path.read_text(encoding="utf-8")
    full = combined(local) if local is not None else ""
    quiet_lines = quiet_text.splitlines()
    problem_lines = [line for line in problem_text.splitlines() if line.strip()]
    ok = (
        quiet_lines[-1] == CONTACT_LINE
        and "No problem has been recorded in this session." in quiet_text
        and "OLD_PROBLEM_DETAIL" not in quiet_text
        and problem_lines[-1] == CONTACT_LINE
        and "The install did not finish" in problem_text
        and CONTACT_LINE not in notebook_text
        and helpers.count(CONTACT_LINE) == 1
        and CONTACT_LINE not in full
    )
    if not ok:
        print("R7 QUIET", quiet_text)
        print("R7 PROBLEM", problem_text[-400:])
    return ok


def check_r8():
    """A baseline log with no session ids loads and counts as an earlier session."""
    session = tempfile.mkdtemp(prefix="part5-r8-")
    events = [
        {"event": "setup", "time": "2020-01-01T00:00:00"},
        {"event": "ready", "time": "2020-01-01T00:00:10"},
        {"event": "prediction", "time": "2020-01-01T00:01:00", "step": "1.5", "text": "BASELINE_PREDICTION"},
        {"event": "first_search", "time": "2020-01-01T00:01:10", "question": "Q1"},
        {"event": "stop_point", "time": "2020-01-01T00:02:00", "number": 1, "sentence": "BASELINE_SENTENCE"},
        {"event": "finish", "time": "2020-01-01T00:03:00", "level": "Search complete"},
    ]
    records = [
        {
            "setting": "recursive-500-0",
            "number": 1,
            "time": "2020-01-01T00:04:00",
            "kind": "live",
            "outcome": "ok",
            "text": "old answer",
        },
        {
            "setting": "recursive-500-0",
            "number": 2,
            "time": "2020-01-01T00:04:01",
            "kind": "live",
            "outcome": "error",
        },
    ]
    _write_json(session, "part5_pilot_log.json", events)
    _write_json(session, "part5_pilot_requests.json", records)
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os\n"
            "os.environ['PART5_GUIDED_SESSION_DIR'] = r'%s'\n"
            "from guided.checks import finish\n"
            "finish('', '', '')\n" % session
        )
    ]
    ran = _run_notebook(notebook, session)
    text = output_text(ran.cells[0])
    saved = json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
    ok = (
        not failed_cells(ran)
        and "BASELINE_PREDICTION" not in text
        and "BASELINE_SENTENCE" not in text
        and "Started: 2020-01-01" not in text
        and "Started: not reached" in text
        and "Execution level: Not yet at Search complete" in text
        and "Live answers received in this session: 0" in text
        and "You received " not in text
        and "Attempts used: 2 of 6" in text
        and "Answers received: 1" in text
        and "Attempts failed: 1" in text
        and len(saved) == len(events) + 1
        and "session_id" not in saved[0]
        and saved[-1].get("session_id")
    )
    if not ok:
        print("R8", text[:1000])
    return ok


def _lines_are_separate(html):
    start = html.find("This session")
    if start < 0:
        return False
    window = html[start:start + 1200]
    if "Time to Ready:" not in window or "Time to first search:" not in window:
        return False
    for line in window.splitlines():
        if "Time to Ready:" in line and "Time to first search:" in line:
            return False
    return True


def check_r9(local):
    """The summary heading, the absent phrase, and one line per summary line."""
    if local is None:
        return False
    blob = NOTEBOOK.read_text(encoding="utf-8")
    for path in (ROOT / "guided").glob("*.py"):
        blob += "\n" + path.read_text(encoding="utf-8")
    full = combined(local)
    if "feedback form" in blob.lower() or "feedback form" in full.lower():
        return False
    if "Your session summary" not in full:
        print("R9 heading missing")
        return False
    import nbformat

    folder = Path(tempfile.mkdtemp(prefix="part5-r9-"))
    executed = folder / "executed.ipynb"
    nbformat.write(local, executed)
    sys.path.insert(0, r"C:\Important\try-it-yourself-guided-export")
    from export_html import export_html

    pages = []
    for theme in ("light", "dark"):
        path = export_html(executed, folder / (theme + ".html"), theme)
        pages.append(path.read_text(encoding="utf-8"))
    ok = all(_lines_are_separate(page) for page in pages) and all(
        "Your session summary" in page for page in pages
    )
    if not ok:
        print("R9 html separate", [_lines_are_separate(page) for page in pages])
    return ok


def _logo_line(source):
    return next(line for line in source.splitlines() if 'alt="Logo"' in line)


def check_r10():
    """Cell 1 carries the logo line once, on the same line as the Hub name."""
    import base64

    notebook = load_nb()
    raw = NOTEBOOK.read_text(encoding="utf-8")
    source = cell_text(notebook.cells[0])
    line = _logo_line(source)
    logo, rest = line.split("&nbsp;", 1)
    logo_line = logo + "&nbsp;"
    digest = hashlib.sha256(logo_line.encode("utf-8")).hexdigest()
    encoded = re.search(r"base64,([A-Za-z0-9+/=]+)", logo_line)
    png = base64.b64decode(encoded.group(1))
    text_cells = "\n".join(cell_text(cell) for cell in notebook.cells if cell.cell_type == "markdown")
    http_image = bool(re.search(r"""<img[^>]*src=["']http""", text_cells)) or bool(
        re.search(r"""!\[[^\]]*\]\(http""", text_cells)
    )
    folder = Path(tempfile.mkdtemp(prefix="part5-r10-"))
    sys.path.insert(0, r"C:\Important\try-it-yourself-guided-export")
    from export_html import export_html

    counts = []
    for theme in ("light", "dark"):
        path = export_html(NOTEBOOK, folder / (theme + ".html"), theme)
        counts.append(path.read_text(encoding="utf-8").count('alt="Logo"'))
    ok = (
        source.count('alt="Logo"') == 1
        and rest.startswith(" **AI in Practice Hub**")
        and digest == LOGO_LINE_SHA
        and len(png) == 989
        and hashlib.sha256(png).hexdigest() == LOGO_PNG_SHA
        and '"attachments"' not in raw
        and "<svg" not in text_cells
        and not http_image
        and counts == [1, 1]
    )
    if not ok:
        print("R10", digest, len(png), counts, rest[:30])
    return ok


def check_r11():
    """The feedback message is once, in the last text cell, before the copyright line."""
    notebook = load_nb()
    text_cells = [cell for cell in notebook.cells if cell.cell_type == "markdown"]
    last = cell_text(text_cells[-1])
    whole = "\n".join(cell_text(cell) for cell in notebook.cells)
    ok = (
        whole.count(FEEDBACK_MESSAGE) == 1
        and FEEDBACK_MESSAGE in last
        and last.index(FEEDBACK_MESSAGE) < last.index("© 2026 AI in Practice Hub")
    )
    if not ok:
        print("R11 count", whole.count(FEEDBACK_MESSAGE))
    return ok


def _forbidden(blob):
    hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER")
    return [item for item in hidden if item in blob]


def check_r12():
    """A rejected key and an empty error stay out of the summary, details and logs."""
    from fake_provider import StandIn
    import nbformat

    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part5-r12-")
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
        ),
        new_code(
            "from guided.checks import finish\n"
            "from guided.setup import show_details\n"
            "finish('', '', '')\n"
            "show_details()\n"
        ),
    ]
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    try:
        ran = _run_notebook(notebook, session, stand.url)
    finally:
        stand.close()
    rejected_out = output_text(ran.cells[0]) + "\n" + output_text(ran.cells[1])
    rejected = rejected_out
    for name in ("part5_pilot_log.json", "part5_pilot_requests.json"):
        path = Path(session) / name
        if path.exists():
            rejected += "\n" + path.read_text(encoding="utf-8")
    empty_session = tempfile.mkdtemp(prefix="part5-r12b-")
    empty_nb = load_nb()
    empty_nb.cells = [
        new_code(
            "import os, sys\n"
            "sys.path.insert(0, r'%s')\n"
            "os.environ['PART5_GUIDED_SESSION_DIR'] = r'%s'\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "from guided.setup import GuidedStop, show_details\n"
            "from guided.checks import finish\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = os.environ['PART5_GUIDED_GETPASS']\n"
            "live._CONFIRMED = True\n"
            "live._chunks_for = lambda qid, setting: [{'id': 'x', 'text': 'y'}]\n"
            "def empty(*args, **kwargs):\n"
            "    raise Exception()\n"
            "live._send = empty\n"
            "try:\n"
            "    live.ask_model('Q1', ('recursive', 500, 0), 'because')\n"
            "except GuidedStop:\n"
            "    pass\n"
            "finish('', '', '')\n"
            "show_details()\n" % (source, empty_session)
        )
    ]
    empty_ran = _run_notebook(empty_nb, empty_session)
    empty_out = output_text(empty_ran.cells[0])
    empty = empty_out
    for name in ("part5_pilot_log.json", "part5_pilot_requests.json"):
        path = Path(empty_session) / name
        if path.exists():
            empty += "\n" + path.read_text(encoding="utf-8")
    leaked = _forbidden(rejected) + _forbidden(empty)
    saved = Path(session) / "executed.ipynb"
    nbformat.write(ran, saved)
    leaked += _forbidden(saved.read_text(encoding="utf-8"))
    ok = (
        not leaked
        and "Your session summary" in output_text(ran.cells[1])
        and "Your session summary" in empty_out
        and output_text(ran.cells[1]).strip().splitlines()[-1] == CONTACT_LINE
        and empty_out.strip().splitlines()[-1] == CONTACT_LINE
        and "the provider rejected the key" in output_text(ran.cells[0])
        and "the request failed" in empty_out
        and "LEAKMARKER" not in rejected
    )
    if not ok:
        print("R12 leaked", leaked)
        print("R12 TAIL", output_text(ran.cells[1])[-300:])
        print("R12 EMPTY", empty[-300:])
    return ok


if __name__ == "__main__":
    main()
