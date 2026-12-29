# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 5 guided notebook.

From rag/part5, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to reader copy v14>"
"""

import argparse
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = "0cbf113d083b2d01f0ef56693d9a42f40a4dbcbf"
D013_BASELINE = "303173c2428b12e2a066dfb39c63b659d10baff1"
COMMIT1 = "1e50b58c05e2ae887641869bad4b05e7ea83dd0f"
RUN1 = "c55b2b40adc5ab29d72d6fd6b70b5320bbbd28ad"
PUBLISHED = "5757c744a0722c75a80ad53d0bafa24efaf212ef"
READER_V14 = "19df3619ab2155e4198ddb9edbdd499b930c95fc7a0ca8941c4c6b0d7bdfcb47"
UX_TEXT_CELLS = [1, 2, 4, 6, 9, 11, 13, 15, 17, 22, 24, 27, 31, 34, 37, 42, 44, 46, 49, 51, 53, 57, 60, 62, 65]
RELEASE_CELLS = [3, 6, 10, 28, 42, 43]
RELEASE_CODE_CELLS = [3, 10, 28, 43]
# Authorized Phase 1 notebook cells beyond the published rag-v1.1 release.
# Cell 42 is already in RELEASE_CELLS. This list is not taken from the observed diff.
PHASE1_CELLS = [1, 2, 4, 53, 57, 60]
# Authorized Phase 2 notebook cells beyond rag-v1.2. Declared from the approved edits,
# not from the observed diff.
PHASE2_CELLS = [1, 3, 5, 42, 43, 60]
PHASE2_CODE_CELLS = [3, 5, 43]
STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}
SHOW_CHUNK_GUIDANCE = (
    'Add the setting of the table this id comes from, copied from the cell that made the table, '
    'for example show_chunk("troubleshooting-guide#10", ("recursive", 500, 0)). '
    "The same id can be a different chunk under another setting. Then run this cell again."
)
SHOW_CHUNK_UNKNOWN = (
    "There is no chunk {id} under {setting}. Copy an id from a table made with that setting. "
    "Then run this cell again."
)
STOP2_COMPARE = (
    "Compare with your sentence: in the project's recorded results, a larger "
    "recursive chunk size still missed the answer, while fixed-size cuts put "
    "the policy paragraph with nearby sections and returned it in the top three. "
    "Overlap left the answer's chunk and its score unchanged but changed what "
    "ranked around it. If your tables differ, compare your Before and After rows "
    "to explain what changed."
)
STOP1_COMPARE = (
    "Compare with your sentence: two of the three chunks returned mention "
    "the WH-1000 by name. The paragraph with the answer never does, and "
    "the search ranked it lower."
)
STOP1_BLOCK = (
    "**Stop point 1.** This is a good place to pause. You have run a real embedding "
    "model and a real search, and explained a miss."
)
NINE_SETTINGS = (
    ("fixed", 250, 0),
    ("fixed", 250, 100),
    ("fixed", 500, 0),
    ("fixed", 500, 100),
    ("fixed", 1000, 0),
    ("fixed", 1000, 100),
    ("recursive", 250, 0),
    ("recursive", 500, 0),
    ("recursive", 1000, 0),
)
_NO_HISTORY = (
    "No main reference with shared history. Use a full clone "
    "made with git clone --branch part5-guided-pilot."
)


def _tools_dir():
    """The shared exporter in this repository, found from this file."""
    return Path(__file__).resolve().parents[3] / "tools"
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
        preamble.append("sys.path.insert(0, r'%s')" % str(ROOT))
        preamble.append(
            "import guided.live as _live_route\n"
            "_live_route.route_for_tests(r'%s', r'%s', ['yes'] * 40)"
            % (test_url, FAKE_KEY)
        )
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
        checks = notebook.cells[2].source.split('\nif "google.colab" in sys.modules:\n')[0]
        notebook.cells[2].source = checks.replace(
            "/content/try-it-yourself-" + RELEASE_TAG, ROOT.parents[1].as_posix()
        ) + (
            "\nimport sys\nfrom pathlib import Path\n"
            "exercise = Path(r'%s')\n"
            "sys.path.insert(0, str(exercise))\n"
            "require_part5_helpers()\n"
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
    parser.add_argument("--release-scope", help="file with the approved base and exact paths of a release")
    args = parser.parse_args()
    use_release_scope(parser, args.release_scope, ROOT.parents[1])
    os.environ.pop("PART5_GUIDED_CONFIRM", None)
    reader_cells = parse_reader_copy(Path(args.reader_copy).read_text(encoding="utf-8"))
    helpers = subprocess.run(
        ["git", "rev-parse", "HEAD:rag/part5/guided"],
        cwd=_repo(),
        capture_output=True,
        text=True,
    ).stdout.strip()
    reader_cells = [
        (kind, source.replace("__HELPERS__", helpers)) for kind, source in reader_cells
    ]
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
    try:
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
    except Exception as exc:
        record(5, "restart", False, "Notebook run could not start. " + str(exc).splitlines()[0])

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
            "Part 4 added no request to your attempt record.",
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
            "Key found for gemini",
            "Connection confirmed.",
            "Attempts used:",
            "The chunk with the answer scored lowest",
            "states the period",
        ]
        missing_prints = [item for item in prints if item not in text]
        if "The reasoned solution" in text:
            missing_prints.append("reasoned solution still printed")
        record(7, "printed text", not missing_prints, "missing " + ", ".join(missing_prints))
        record(
            14,
            "truthful labels",
            "Stand-in" in text and "answer(s)" not in text.lower(),
        )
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
    run_closure_checks(reader_cells, local, args.reader_copy)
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
        if path.startswith("rag/part5/") or path.startswith("tools/"):
            continue
        if in_release_scope(path):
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
    connect_index = next(i for i, cell in enumerate(notebook.cells) if "connect_model(provider)" in cell.source)
    with client.setup_kernel():
        for index in range(0, ask_index + 1):
            client.execute_cell(notebook.cells[index], index)
        for _ in range(3):
            client.execute_cell(notebook.cells[connect_index], connect_index)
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
        connect_index = next(
            index
            for index, cell in enumerate(notebook.cells)
            if "connect_model(provider)" in cell.source
        )
        with client.setup_kernel():
            for index in range(0, ask_default + 1):
                client.execute_cell(notebook.cells[index], index)
            for _ in range(2):
                client.execute_cell(notebook.cells[connect_index], connect_index)
                client.execute_cell(notebook.cells[ask_default], ask_default)
            for index in range(ask_default + 1, ask_changed + 1):
                client.execute_cell(notebook.cells[index], index)
            client.execute_cell(notebook.cells[connect_index], connect_index)
            client.execute_cell(notebook.cells[ask_changed], ask_changed)
            client.execute_cell(notebook.cells[connect_index], connect_index)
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
        and first.count(STOP_LINE["next"]) == 1
        and "Traceback" not in first
        and "Your turn: " + yours not in first
        and second.count("Git is not installed, and it is needed") == 1
        and second.count(STOP_LINE["problem"]) == 1
        and "Traceback" not in second
        and "Problem: Git is not installed" not in second
    )


def _allow_sends(live, url, count=24):
    live.route_for_tests(url, FAKE_KEY, ["yes"] * count)


def _fresh_connection(live):
    """The state a completed connect leaves for the route registered now."""
    live._PROVIDER = "gemini"
    live._KEY = FAKE_KEY
    live._CONNECTION = live._connection_record()


def _arm_requests(session, url):
    import guided.live as live
    import guided.setup as setup

    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live._chunks_for = lambda qid, setting: [{"id": "return-policy#1", "text": "sample"}]
    _allow_sends(live, url)
    _fresh_connection(live)
    live._CONFIRMED = True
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
            "live.route_for_tests(os.environ.get('PART5_GUIDED_TEST_BASE_URL') or 'http://127.0.0.1:9/v1', os.environ['PART5_GUIDED_GETPASS'], ['yes'] * 8)\n"
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = os.environ['PART5_GUIDED_GETPASS']\n"
            "live._CONNECTION = live._connection_record()\n"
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
        and STOP_LINE["problem"] in text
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
            _allow_sends(live, stand.url)
            _fresh_connection(live)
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
        "Part 4 added no request to your attempt record." in first
        and "Part 4 added no request to your attempt record." not in second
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
        and "The notebook's attempt record shows no live request for this session." in text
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
            _code_index(notebook, "connect_model(provider)"),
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
            and "Attempts used: 6 of 6. A restart keeps this count. Answers: 6. Failed: 0." in shown
            and "Traceback" not in shown
            and "Live answers received in this session: 0" in text
            and "Stored answers shown again: 6" in text
            and "Time to first model answer: not reached" in text
            and "You received " not in text
            and "The notebook's attempt record shows no live request for this session. 6 stored answers were shown again." in text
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
            _code_index(notebook, "connect_model(provider)"),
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
            and "Attempts used: 6 of 6. A restart keeps this count. Answers: 0. Failed: 6." in ask
            and "Shown again" not in ask
            and "continue with Step 3.5" in ask
            and "Type yes" not in ask
            and "Traceback" not in ask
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
    origin = datetime.fromisoformat(events[0]["time"])
    got = datetime.fromisoformat(ready["time"])
    whole = max(0, int((got - origin).total_seconds()))
    hours, mins = divmod(whole // 60, 60)
    expect = str(hours) + ":" + f"{mins:02d}"
    shown = ""
    for line in text.splitlines():
        if line.strip().startswith("Time to Ready:"):
            shown = line.strip().split("Time to Ready:", 1)[1].strip()
    setups = [event for event in saved if event.get("event") == "setup"]
    if shared_id:
        same_session = len({event.get("session_id") for event in setups}) == 1 and setups[0].get("session_id")
    else:
        same_session = not setups[0].get("session_id") and bool(setups[1].get("session_id"))
    ok = (
        ("Started: " + events[0]["time"].replace("T", " ")) in text
        and shown.startswith(expect + " elapsed")
        and len(setups) == 2
        and same_session
    )
    if not ok:
        print(label, "span", span, "expect", expect, "setups", setups)
        print(text[:800])
    return ok


def check_r5():
    """The Part 0 restart continues the session, including a log with no ids.

    The restart in these logs is five minutes old, inside the 30 minute window.
    Time to Ready is hours and minutes and still includes that earlier setup.
    """
    from datetime import datetime, timedelta

    origin = datetime.now().replace(microsecond=0) - timedelta(minutes=5)
    setup = origin.isoformat(timespec="seconds")
    restart = (origin + timedelta(seconds=4)).isoformat(timespec="seconds")
    with_id = [
        {"event": "setup", "time": setup, "session_id": "restart-session"},
        {"event": "restart_needed", "time": restart, "session_id": "restart-session"},
    ]
    without_id = [
        {"event": "setup", "time": setup},
        {"event": "restart_needed", "time": restart},
    ]
    return _restart_continued(with_id, "R5 id", True) and _restart_continued(without_id, "R5 plain", False)


def _wait_until_logged_second_passes(recorded):
    """Setup times are stored to the second. Wait so the next setup cannot share that second.

    Both Step 0.1 runs can finish inside one second. Those equal times would
    fail the distinct-timestamp check even when the start time was kept.
    The check still requires the two times to differ.
    """
    from datetime import datetime

    deadline = time.monotonic() + 3
    while datetime.now().isoformat(timespec="seconds") <= recorded:
        if time.monotonic() >= deadline:
            break
        time.sleep(0.05)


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
        logged = json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
        first_setup_time = next(event["time"] for event in logged if event.get("event") == "setup")
        _wait_until_logged_second_passes(first_setup_time)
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
    sys.path.insert(0, str(_tools_dir()))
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
    sys.path.insert(0, str(_tools_dir()))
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
            "live.route_for_tests(os.environ.get('PART5_GUIDED_TEST_BASE_URL') or 'http://127.0.0.1:9/v1', os.environ['PART5_GUIDED_GETPASS'], ['yes'] * 8)\n"
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = os.environ['PART5_GUIDED_GETPASS']\n"
            "live._CONNECTION = live._connection_record()\n"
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
            "live.route_for_tests(os.environ.get('PART5_GUIDED_TEST_BASE_URL') or 'http://127.0.0.1:9/v1', os.environ['PART5_GUIDED_GETPASS'], ['yes'] * 8)\n"
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = os.environ['PART5_GUIDED_GETPASS']\n"
            "live._CONNECTION = live._connection_record()\n"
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


def _repo():
    return Path(__file__).resolve().parents[3]


def _stamp(value):
    return value.isoformat(timespec="seconds")


def _arm_live(session, url):
    import guided.live as live
    import guided.setup as setup

    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    os.environ.pop("PART5_GUIDED_CONFIRM", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live._chunks_for = lambda qid, setting: [{"id": "return-policy#1", "text": "sample"}]
    live.route_for_tests(url, FAKE_KEY, [])
    _fresh_connection(live)
    live._CONFIRMED = False
    return live, setup


def _request_row(number, setting="recursive-500-0", outcome="pending", kind="live"):
    row = {
        "setting": setting,
        "number": number,
        "time": "2026-12-17T10:00:%02d" % number,
        "kind": kind,
        "provider": "gemini",
        "model": "gemini-test",
        "outcome": outcome,
        "session_id": "earlier",
    }
    if outcome == "ok":
        row["text"] = "stored answer " + str(number)
    if outcome == "error":
        row["error_type"] = "AuthenticationError"
        row["status"] = 401
    return row


def _caught_ask(live, setting=("recursive", 500, 0), expectation="because", timeout=5):
    from guided.setup import GuidedStop

    shown = []
    live.show_plain = lambda text, box=shown: box.append(str(text))
    live.show_markdown = lambda text, box=shown: box.append(str(text))
    try:
        live.ask_model("Q1", setting, expectation, _timeout=timeout)
        stopped = ""
    except GuidedStop as exc:
        stopped = str(exc)
    return stopped + "\n" + "\n".join(shown)


def _summary_field(text, label):
    prefix = label + ":"
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped.split(prefix, 1)[1].strip()
    return ""


def _finish_prepared(events, requests):
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part5-opening-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART5_GUIDED_CONFIRM", None)
    os.environ.pop("PART5_GUIDED_TEST_BASE_URL", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    sid = setup.current_session_id()
    prepared_events = []
    for event in events:
        item = dict(event)
        if item.get("session_id") == "THIS":
            item["session_id"] = sid
        prepared_events.append(item)
    prepared = []
    for record_item in requests:
        item = dict(record_item)
        if item.get("session_id") == "THIS":
            item["session_id"] = sid
        prepared.append(item)
    if prepared_events:
        _write_json(session, "part5_pilot_log.json", prepared_events)
    if prepared:
        _write_json(session, "part5_pilot_requests.json", prepared)
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish("", "", "")
    finally:
        checks.show_markdown = real
    return "\n".join(shown)


def _record_check(number, name, fn):
    try:
        result = fn()
    except Exception as exc:
        line = str(exc).splitlines()
        record(number, name, False, line[0] if line else type(exc).__name__)
        return
    if isinstance(result, tuple):
        ok, detail = result
        record(number, name, bool(ok), "" if ok else str(detail))
        if ok and detail:
            print(str(number) + " evidence " + str(detail), flush=True)
        return
    record(number, name, bool(result))


def check_t1():
    """A restart five minutes old keeps one session, including the earlier setup."""
    import guided.setup as setup
    from datetime import datetime, timedelta

    session = tempfile.mkdtemp(prefix="part5-t1-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART5_GUIDED_TEST_BASE_URL", None)
    origin = datetime.now().replace(microsecond=0) - timedelta(minutes=5)
    _write_json(
        session,
        "part5_pilot_log.json",
        [
            {
                "event": "setup",
                "time": _stamp(origin),
                "session_id": "kept-id",
            },
            {
                "event": "restart_needed",
                "time": _stamp(origin + timedelta(seconds=4)),
                "session_id": "kept-id",
            },
        ],
    )
    setup.reset_kernel_for_tests()
    continued = setup.current_session_id() == "kept-id"
    setup.log_event("ready")
    import guided.checks as checks

    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda item, box=shown: box.append(item)
    try:
        checks.finish("", "", "")
    finally:
        checks.show_markdown = real
    summary = "\n".join(shown)
    ready = _summary_field(summary, "Time to Ready")
    saved = json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
    sessions = {event.get("session_id") for event in saved}
    ok = (
        continued
        and sessions == {"kept-id"}
        and ready.startswith("0:05 elapsed")
        and "Started: " + _stamp(origin).replace("T", " ") in summary
    )
    return ok, ready


def check_t2():
    """A restart 31 minutes old is a new session. Old points are not reached."""
    import guided.checks as checks
    import guided.setup as setup
    from datetime import datetime, timedelta

    session = tempfile.mkdtemp(prefix="part5-t2-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART5_GUIDED_TEST_BASE_URL", None)
    old = datetime.now().replace(microsecond=0) - timedelta(minutes=31)
    _write_json(
        session,
        "part5_pilot_log.json",
        [
            {"event": "setup", "time": _stamp(old - timedelta(minutes=1)), "session_id": "old-id"},
            {"event": "ready", "time": _stamp(old), "session_id": "old-id"},
            {"event": "restart_needed", "time": _stamp(old), "session_id": "old-id"},
            {
                "event": "first_search",
                "time": _stamp(old),
                "session_id": "old-id",
                "question": "Q1",
            },
        ],
    )
    setup.reset_kernel_for_tests()
    new_id = setup.current_session_id()
    setup.log_event("setup", project_commit="x", exercise_commit="x")
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish("", "", "")
    finally:
        checks.show_markdown = real
    summary = "\n".join(shown)
    today = datetime.now().strftime("%Y-%m-%d")
    points = (
        "Time to Ready",
        "Time to first search",
        "Time to stop point 1",
        "Time to stop point 2",
        "Key setup time",
        "Time to first model answer",
    )
    ok = (
        new_id != "old-id"
        and _summary_field(summary, "Started").startswith(today)
        and all(_summary_field(summary, label) == "not reached" for label in points)
    )
    return ok, _summary_field(summary, "Started")


def check_t3():
    from datetime import datetime, timedelta

    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=24)), "session_id": "THIS"},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=23)), "session_id": "THIS"},
        {
            "event": "stop_point",
            "number": 1,
            "sentence": "before the gap",
            "time": _stamp(base - timedelta(minutes=20)),
            "session_id": "THIS",
        },
        {
            "event": "stop_point",
            "number": 2,
            "sentence": "after the gap",
            "time": _stamp(base),
            "session_id": "THIS",
        },
    ]
    summary = _finish_prepared(events, [])
    later = _summary_field(summary, "Time to stop point 2")
    closing = _summary_field(summary, "Estimated active learning time")
    ready = _summary_field(summary, "Time to Ready")
    ok = (
        later.startswith("0:24 elapsed")
        and "estimated active 0:04" in later
        and "1 break of 0:20" in closing
        and "estimated active" not in ready
    )
    return ok, later + " | " + closing


def check_t4():
    from datetime import datetime, timedelta

    base = datetime.now().replace(microsecond=0)
    summary = _finish_prepared(
        [
            {"event": "setup", "time": _stamp(base - timedelta(minutes=10)), "session_id": "THIS"},
            {"event": "ready", "time": _stamp(base - timedelta(minutes=10)), "session_id": "THIS"},
            {
                "event": "stop_point",
                "number": 2,
                "sentence": "short",
                "time": _stamp(base),
                "session_id": "THIS",
            },
        ],
        [],
    )
    boundary = _finish_prepared(
        [
            {"event": "setup", "time": _stamp(base - timedelta(minutes=16)), "session_id": "THIS"},
            {
                "event": "stop_point",
                "number": 2,
                "sentence": "boundary",
                "time": _stamp(base - timedelta(minutes=1)),
                "session_id": "THIS",
            },
        ],
        [],
    )
    stop2 = _summary_field(summary, "Time to stop point 2")
    closing = _summary_field(summary, "Estimated active learning time")
    edge = _summary_field(boundary, "Time to stop point 2")
    ok = (
        stop2 == "0:10 elapsed"
        and "estimated active" not in stop2
        and closing.endswith("(no break left out)")
        and "estimated active" not in edge
        and _summary_field(boundary, "Estimated active learning time").endswith("(no break left out)")
    )
    return ok, stop2 + " | " + closing


def check_t5():
    from datetime import datetime, timedelta

    base = datetime.now().replace(microsecond=0)
    early = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=30)), "session_id": "THIS"},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=29)), "session_id": "THIS"},
    ]
    later = early + [
        {
            "event": "stop_point",
            "number": 1,
            "sentence": "after a gap",
            "time": _stamp(base),
            "session_id": "THIS",
        }
    ]
    without = _summary_field(_finish_prepared(early, []), "Time to Ready")
    with_gap = _summary_field(_finish_prepared(later, []), "Time to Ready")
    return without == with_gap == "0:01 elapsed", without + " / " + with_gap


def check_t6():
    from datetime import datetime, timedelta

    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=4)), "session_id": "THIS"},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=3)), "session_id": "THIS"},
        {"event": "first_search", "time": _stamp(base - timedelta(minutes=2)), "session_id": "THIS"},
        {
            "event": "stop_point",
            "number": 1,
            "sentence": "one",
            "time": _stamp(base - timedelta(minutes=2)),
            "session_id": "THIS",
        },
        {
            "event": "stop_point",
            "number": 2,
            "sentence": "two",
            "time": _stamp(base - timedelta(minutes=1)),
            "session_id": "THIS",
        },
        {"event": "connect", "result": "ok", "time": _stamp(base - timedelta(minutes=1)), "session_id": "THIS"},
    ]
    requests = [
        {
            "setting": "recursive-500-0",
            "number": 1,
            "time": _stamp(base),
            "kind": "live",
            "provider": "gemini",
            "model": "gemini-test",
            "outcome": "ok",
            "text": "answer",
            "session_id": "THIS",
        }
    ]
    summary = _finish_prepared(events, requests)
    labels = (
        "Time to Ready",
        "Time to first search",
        "Time to stop point 1",
        "Time to stop point 2",
        "Key setup time",
        "Time to first model answer",
        "Estimated active learning time",
    )
    values = [_summary_field(summary, label) for label in labels]
    ok = all(value and ("elapsed" in value or "estimated" in value or "(no break" in value) for value in values)
    return ok, " | ".join(values)


def check_t7():
    """Last step 18 minutes after setup, then a 2:02 gap before finish, twice."""
    import guided.checks as checks
    import guided.setup as setup
    from datetime import datetime, timedelta

    session = tempfile.mkdtemp(prefix="part5-t7-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART5_GUIDED_TEST_BASE_URL", None)
    setup.reset_kernel_for_tests()
    base = datetime.now().replace(microsecond=0)
    last = base - timedelta(minutes=122)
    setup_at = last - timedelta(minutes=18)
    middle = setup_at + timedelta(minutes=9)
    sid_holder = []

    def events():
        return [
            {"event": "setup", "time": _stamp(setup_at), "session_id": sid_holder[0]},
            {"event": "ready", "time": _stamp(middle), "session_id": sid_holder[0]},
            {
                "event": "stop_point",
                "number": 2,
                "sentence": "done",
                "time": _stamp(last),
                "session_id": sid_holder[0],
            },
        ]

    setup.mark_for_tests(fetched=True, ready=True)
    sid_holder.append(setup.current_session_id())
    _write_json(session, "part5_pilot_log.json", events())
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish("", "", "")
        first = "\n".join(shown)
        shown.clear()
        checks.finish("", "", "")
        second = "\n".join(shown)
    finally:
        checks.show_markdown = real
    one = _summary_field(first, "Estimated active learning time")
    two = _summary_field(second, "Estimated active learning time")
    ok = one == two and one.startswith("0:18 ") and "1 break of 2:02" in one
    return ok, one + " / " + two


def check_t8():
    by_name = {item[1]: item[2] for item in RESULTS}
    ok = (
        by_name.get("R1 rerun summary")
        and by_name.get("R2 second session")
        and by_name.get("R8 baseline log")
    )
    return bool(ok), "R1 R2 R8"


def check_q1():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-q1-")
    try:
        live, _setup = _arm_live(session, stand.url)
        _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
        text = _caught_ask(live) if False else ""
        shown = []
        live.show_plain = lambda item, box=shown: box.append(item)
        live._attempts_line()
        import guided.checks as checks

        summary = []
        real = checks.show_markdown
        checks.show_markdown = lambda item, box=summary: box.append(item)
        try:
            checks.finish("", "", "")
        finally:
            checks.show_markdown = real
        blob = "\n".join(shown + summary)
        records = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
        ok = (
            len(stand.requests) == 0
            and records[0]["outcome"] == "unknown"
            and "Unknown: 1." in blob
            and "Outcome unknown: 1" in blob
            and "Answers: 0. Failed: 0. Unknown: 1." in blob
            and text == ""
        )
        return ok, "unknown " + records[0]["outcome"]
    finally:
        stand.close()


def check_q_runs(times):
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 4).start()
    session = tempfile.mkdtemp(prefix="part5-qrun-")
    live, _setup = _arm_live(session, stand.url)
    _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
    try:
        texts = [_caught_ask(live) for _ in range(times)]
    finally:
        stand.close()
    phrase = "An earlier request for this step was interrupted"
    return len(stand.requests) == 0 and all(phrase in text and "Nothing was sent, and no attempt was used." in text for text in texts)


def check_q2():
    return check_q_runs(1)


def check_q3():
    return check_q_runs(3)


def check_q4():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-q4-")
    live, _setup = _arm_live(session, stand.url)
    _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        _caught_ask(live)
        records = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
    finally:
        stand.close()
        os.environ.pop("PART5_GUIDED_CONFIRM", None)
    outcomes = [item.get("outcome") for item in records]
    ok = len(stand.requests) == 1 and outcomes.count("unknown") == 1 and outcomes.count("ok") == 1
    return ok, " ".join(outcomes)


def check_q5_again():
    """After a confirmed answer, the next run shows it again and does not send."""
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 2).start()
    session = tempfile.mkdtemp(prefix="part5-q5-")
    live, _setup = _arm_live(session, stand.url)
    _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        _caught_ask(live)
        live.route_for_tests(stand.url, FAKE_KEY, ["no"])
        again = _caught_ask(live)
        records = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
    finally:
        stand.close()
        os.environ.pop("PART5_GUIDED_CONFIRM", None)
    ok = (
        len(stand.requests) == 1
        and "Nothing was sent this time." in again
        and "An earlier request for this step was interrupted" in again
        and "Nothing was sent, and no attempt was used." in again
        and sum(1 for item in records if item.get("outcome") == "ok") == 1
        and sum(1 for item in records if item.get("outcome") == "unknown") == 1
    )
    return ok, "requests " + str(len(stand.requests))


def check_q6():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 2).start()
    session = tempfile.mkdtemp(prefix="part5-q6-")
    live, _setup = _arm_live(session, stand.url)
    _write_json(
        session,
        "part5_pilot_requests.json",
        [_request_row(1, "recursive-500-0"), _request_row(2, "fixed-1000-100")],
    )
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        _caught_ask(live, ("recursive", 500, 0))
        live.route_for_tests(stand.url, FAKE_KEY, ["no"])
        other = _caught_ask(live, ("fixed", 1000, 100))
        records = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
    finally:
        stand.close()
        os.environ.pop("PART5_GUIDED_CONFIRM", None)
    outcomes = [item.get("outcome") for item in records]
    ok = (
        len(stand.requests) == 1
        and outcomes.count("unknown") == 2
        and outcomes.count("ok") == 1
        and "An earlier request for this step was interrupted" in other
        and "Nothing was sent, and no attempt was used." in other
        and "Type yes and press Enter" in other
    )
    return ok, "requests " + str(len(stand.requests))


def check_q7():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-q7-")
    live, _setup = _arm_live(session, stand.url)
    rows = [_request_row(number, outcome="error") for number in range(1, 4)]
    _write_json(session, "part5_pilot_requests.json", rows)
    try:
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
        with_yes = _caught_ask(live)
        live.route_for_tests(stand.url, FAKE_KEY, ["no"])
        without = _caught_ask(live)
    finally:
        stand.close()
        os.environ.pop("PART5_GUIDED_CONFIRM", None)
    ok = (
        len(stand.requests) == 0
        and "continue with Step 3.5" in with_yes
        and "continue with Step 3.5" in without
        and "Type yes and press Enter" not in with_yes
        and "Type yes and press Enter" not in without
    )
    return ok, "requests " + str(len(stand.requests))


def check_setting_caps():
    """Three attempts on one setting do not give the other setting a fourth."""
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 5).start()
    session = tempfile.mkdtemp(prefix="part5-caps-")
    live, _setup = _arm_live(session, stand.url)
    rows = [_request_row(1, outcome="unknown")]
    rows.extend(_request_row(number, outcome="error") for number in (2, 3))
    _write_json(session, "part5_pilot_requests.json", rows)
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        blocked = _caught_ask(live, ("recursive", 500, 0))
        _caught_ask(live, ("fixed", 1000, 100))
        extra = _caught_ask(live, ("fixed", 1000, 100))
        still = _caught_ask(live, ("recursive", 500, 0))
        records = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
    finally:
        stand.close()
        os.environ.pop("PART5_GUIDED_CONFIRM", None)
    default = [item for item in records if item.get("setting") == "recursive-500-0"]
    changed = [item for item in records if item.get("setting") == "fixed-1000-100"]
    ok = (
        len(stand.requests) == 3
        and len(default) == 3
        and len(changed) == 3
        and "continue with Step 3.5" in blocked
        and "continue with Step 3.5" in still
        and "Attempts used: 6 of 6" in extra
    )
    return ok, "default " + str(len(default)) + " changed " + str(len(changed))


def check_q8():
    from fake_provider import StandIn
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-q8-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "os.environ['PART5_GUIDED_SESSION_DIR'] = r'%s'\n"
            "os.environ['PART5_GUIDED_TEST_BASE_URL'] = r'%s'\n"
            "os.environ.pop('PART5_GUIDED_CONFIRM', None)\n"
            "sys.path.insert(0, r'%s')\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.reset_kernel_for_tests()\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live.route_for_tests(r'%s', r'%s', [])\n"
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = %r\n"
            "live._CONNECTION = live._connection_record()\n"
            "live._chunks_for = lambda qid, setting: [{'id': 'x', 'text': 'y'}]\n"
            % (session, stand.url, str(ROOT), source, stand.url, FAKE_KEY, FAKE_KEY)
        ),
        new_code("live.ask_model('Q1', ('recursive', 500, 0), 'because')\n"),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    os.environ.pop("PART5_GUIDED_CONFIRM", None)
    client = NotebookClient(
        notebook,
        timeout=180,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    stopped = False
    try:
        with client.setup_kernel():
            client.execute_cell(notebook.cells[0], 0)
            try:
                client.execute_cell(notebook.cells[1], 1)
            except CellExecutionError:
                stopped = True
    finally:
        stand.close()
    ask_text = output_text(notebook.cells[1])
    ok = (
        stopped
        and len(stand.requests) == 0
        and ask_text.count("An earlier request for this step was interrupted") == 1
        and ask_text.count("Nothing was sent, and no attempt was used.") == 1
        and ask_text.count(STOP_LINE["next"]) == 1
        and "Traceback" not in ask_text
        and not notebook.cells[2].get("outputs")
    )
    return ok, "stopped " + str(stopped)


def check_q9():
    from fake_provider import StandIn

    stand = StandIn(["timeout", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-q9-")
    live, _setup = _arm_live(session, stand.url)
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        first = _caught_ask(live, timeout=1)
        records = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
        blocked = _caught_ask(live, timeout=1)
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
        _fresh_connection(live)
        second = _caught_ask(live, timeout=1)
        after = json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
    finally:
        stand.close()
    ok = (
        "the request timed out" in first
        and records
        and records[0]["outcome"] == "error"
        and "unknown" not in [item.get("outcome") for item in after]
        and "No model is connected" in blocked
        and len(stand.requests) >= 2
        and after[-1]["outcome"] == "ok"
        and "interrupted" not in second.lower()
    )
    return ok, "outcomes " + " ".join(item.get("outcome", "") for item in after)


def check_q10():
    from fake_provider import StandIn

    hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER", "Bearer ")
    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part5-q10-")
    try:
        live, _setup = _arm_live(session, stand.url)
        _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
        blob = _caught_ask(live)
        for name in ("part5_pilot_log.json", "part5_pilot_requests.json"):
            blob += (Path(session) / name).read_text(encoding="utf-8")
        ok = all(item not in blob for item in hidden) and "the provider rejected the key" not in blob
        # The interrupted block itself has no key. The confirmed send may fail
        # with the fixed reason, which is allowed, and still must hide the key.
        ok = all(item not in blob for item in hidden)
        return ok, "clean" if ok else "leaked"
    finally:
        stand.close()
        os.environ.pop("PART5_GUIDED_CONFIRM", None)


def check_q11():
    """Typed yes sends one request. Any other input, including Enter, sends none."""
    import time
    from queue import Empty

    from fake_provider import StandIn
    from jupyter_client import KernelManager

    def once(typed):
        stand = StandIn(["ok"]).start()
        session = tempfile.mkdtemp(prefix="part5-q11-")
        source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
        _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
        code = "\n".join(
            [
                "import os, sys",
                "os.environ['PART5_GUIDED_SESSION_DIR'] = %r" % session,
                "os.environ['PART5_GUIDED_TEST_BASE_URL'] = %r" % stand.url,
                "os.environ.pop('PART5_GUIDED_CONFIRM', None)",
                "print('CONFIRM_ABSENT' if 'PART5_GUIDED_CONFIRM' not in os.environ else 'CONFIRM_SET')",
                "sys.path.insert(0, %r)" % str(ROOT),
                "sys.path.insert(0, %r)" % source,
                "import guided.live as live",
                "import guided.setup as setup",
                "setup.reset_kernel_for_tests()",
                "setup.mark_for_tests(fetched=True, ready=True)",
                "live.route_for_tests(%r, %r, None)" % (stand.url, FAKE_KEY),
                "live._PROVIDER = 'gemini'",
                "live._KEY = %r" % FAKE_KEY,
                "live._CONNECTION = live._connection_record()",
                "live._chunks_for = lambda qid, setting: [{'id': 'x', 'text': 'y'}]",
                "live.ask_model('Q1', ('recursive', 500, 0), 'because')",
                "print('ASK_DONE')",
            ]
        )
        km = KernelManager(kernel_name="python3")
        km.start_kernel(cwd=str(ROOT))
        kc = km.client()
        kc.start_channels()
        output = []
        inputs = 0
        try:
            kc.wait_for_ready(timeout=60)
            msg_id = kc.execute(code, allow_stdin=True, store_history=False)
            deadline = time.monotonic() + 90
            idle = False
            while time.monotonic() < deadline and not idle:
                try:
                    stdin = kc.get_stdin_msg(timeout=0.1)
                except Empty:
                    stdin = None
                if stdin and stdin.get("msg_type") == "input_request":
                    inputs += 1
                    kc.input(typed)
                try:
                    iopub = kc.get_iopub_msg(timeout=0.1)
                except Empty:
                    continue
                if iopub.get("parent_header", {}).get("msg_id") != msg_id:
                    continue
                kind = iopub.get("msg_type")
                if kind == "stream":
                    output.append(str(iopub.get("content", {}).get("text", "")))
                elif kind == "error":
                    output.append("\n".join(iopub.get("content", {}).get("traceback", [])))
                elif kind == "status" and iopub.get("content", {}).get("execution_state") == "idle":
                    idle = True
            blob = "".join(output)
            real = "CONFIRM_ABSENT" in blob and "CONFIRM_SET" not in blob
            return len(stand.requests), inputs, real, blob
        finally:
            stand.close()
            kc.stop_channels()
            km.shutdown_kernel(now=True)

    yes_n, yes_in, yes_real, yes_blob = once("yes")
    no_n, no_in, no_real, _no_blob = once("no")
    empty_n, empty_in, empty_real, _empty_blob = once("")
    ok = (
        yes_n == 1
        and yes_in == 1
        and yes_real
        and no_n == 0
        and no_in == 1
        and no_real
        and empty_n == 0
        and empty_in == 1
        and empty_real
    )
    detail = "yes %s/%s, other %s/%s, enter %s/%s" % (yes_n, yes_in, no_n, no_in, empty_n, empty_in)
    if not ok:
        detail += " " + yes_blob[-300:].replace("\n", " ")
    return ok, detail


def _live_row(number, outcome, session="THIS", setting="recursive-500-0"):
    row = _request_row(number, setting, outcome, "live")
    row["session_id"] = session
    return row


def check_o1():
    cases = [
        (
            "You sent 2 requests to a model in this session, and no answer was received.",
            [],
            [_live_row(1, "error"), _live_row(2, "error", setting="fixed-1000-100")],
        ),
        (
            "You sent 1 request to a model in this session, and no answer was received.",
            [],
            [_live_row(1, "unknown")],
        ),
        (
            "You sent 1 request to a model in this session, and no answer was received. "
            "1 stored answer was shown again.",
            [
                {
                    "event": "shown_again",
                    "setting": "recursive-500-0",
                    "number": 1,
                    "session_id": "THIS",
                    "time": "2026-12-17T12:05:00",
                }
            ],
            [_live_row(1, "ok", session="earlier"), _live_row(2, "error")],
        ),
        (
            "You received 1 live answer in this session. For 1 other request, no answer was received.",
            [],
            [_live_row(1, "ok"), _live_row(2, "error", setting="fixed-1000-100")],
        ),
    ]
    for expected, events, requests in cases:
        summary = _finish_prepared(events, requests)
        denies = "did not call a model" in summary or "No model call was made" in summary
        if expected not in summary or denies:
            return False, summary[:500]
    return True, cases[0][0]


def check_o2():
    summary = _finish_prepared(
        [{"event": "setup", "session_id": "THIS", "time": "2026-12-17T12:00:00"}],
        [],
    )
    expected = "The notebook's attempt record shows no live request for this session."
    return expected in summary, expected if expected in summary else summary[:400]


def check_o3():
    from fake_provider import StandIn
    import guided.checks as checks
    import guided.live as live
    import guided.setup as setup

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-o3-")
    recording = Path(tempfile.mkdtemp(prefix="part5-o3-rec-")) / "recorded_live_run.json"
    recording.write_text('{"status": "NOT RECORDED"}\n', encoding="utf-8")
    saved_path = live.RECORDING_PATH
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    setup.get_project()
    setup.mark_for_tests(fetched=True, ready=True)
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    live.RECORDING_PATH = recording
    try:
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        live.connect_model("gemini")
        live.show_recorded_run()
        summary = []
        real = checks.show_markdown
        checks.show_markdown = lambda text, box=summary: box.append(text)
        try:
            checks.finish("", "", "")
        finally:
            checks.show_markdown = real
        text = "\n".join(summary)
        viewed = [
            event
            for event in json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
            if event.get("event") == "recorded_run_viewed"
        ]
        ok = (
            shown[-1:] == ["No recorded run is available yet. Continue with Part 4. It needs no key."]
            and not viewed
            and "You viewed a recorded run." not in text
            and "Recorded run viewed: no" in text
            and len(stand.requests) == 0
        )
        return ok, "views " + str(len(viewed))
    finally:
        live.RECORDING_PATH = saved_path
        stand.close()


def check_c1_context():
    import traceback

    from fake_provider import StandIn
    from guided.setup import GuidedStop

    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part5-c1-")
    try:
        live, _setup = _arm_live(session, stand.url)
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 4)
        try:
            live.ask_model("Q1", ("recursive", 500, 0), "because", 5)
        except GuidedStop as exc:
            stopped = exc
        else:
            return False, "no stop"
        if stopped.__context__ is not None or stopped.__cause__ is not None:
            return False, "context set"
        text = "".join(traceback.format_exception(stopped))
        fragments = [FAKE_KEY[index:index + 6] for index in range(len(FAKE_KEY) - 5)]
        body_words = ["bad", "Bearer", FAKE_KEY, "fixt****9f3c", "LEAKMARKER"]
        leaked = [item for item in body_words + fragments if item and item in text]
        if leaked:
            return False, "leaked"
        return True, "no context and no cause"
    finally:
        stand.close()


def check_c2_existing():
    by_name = {item[1]: item[2] for item in RESULTS}
    ok = by_name.get("request cap") and by_name.get("credential protection")
    return bool(ok), "cap and credentials"


def check_p1():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-p1-")
    try:
        _earlier_complete(session)
        # Keep only the three default answers so one step is run three times.
        records = [
            item
            for item in json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
            if item.get("setting") == "recursive-500-0"
        ]
        _write_json(session, "part5_pilot_requests.json", records)
        os.environ["PART5_GUIDED_SESSION_DIR"] = session
        os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
        notebook = prepare(session, "local", test_url=stand.url)
        indexes = _part0_and_finish(notebook)
        ask = _code_index(notebook, 'ask_model("Q1", ("recursive", 500, 0)')
        indexes = indexes[:-1] + [
            _code_index(notebook, "connect_model(provider)"),
            _code_index(notebook, 'expect_default = "'),
            ask,
            ask,
            ask,
            indexes[-1],
        ]
        before = len(stand.requests)
        _execute_some(notebook, indexes)
        text = _finish_text(notebook)
        ok = (
            len(stand.requests) == before
            and "Stored answers shown again: 3" in text
            and "Live answers received in this session: 0" in text
            and "Attempts used: 3 of 6" in text
            and "The notebook's attempt record shows no live request for this session. 3 stored answers were shown again." in text
        )
        return ok, "stored line"
    finally:
        stand.close()


def check_p2():
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part5-p2-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART5_GUIDED_TEST_BASE_URL", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    sid = "earlier-session"
    events = [
        {"event": "setup", "time": "2026-01-01T00:00:00", "session_id": sid},
        {
            "event": "labels",
            "time": "2026-01-01T00:04:00",
            "session_id": sid,
            "setting": "recursive-500-0",
            "labels": ["cited", "cited", "cited"],
        },
    ]
    records = [_request_row(number, outcome="ok") for number in range(1, 4)]
    for item in records:
        item["session_id"] = sid
        item["kind"] = "live"
    _write_json(session, "part5_pilot_log.json", events)
    _write_json(session, "part5_pilot_requests.json", records)
    setup.reset_kernel_for_tests()
    setup.log_event("setup", project_commit="x", exercise_commit="x")
    setup.log_event("ready")
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish("", "", "")
    finally:
        checks.show_markdown = real
    summary = "\n".join(shown)
    ok = "Execution level: Not yet at Search complete" in summary
    return ok, _summary_field(summary, "Execution level")


def check_p3():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-p3-")
    live, _setup = _arm_live(session, stand.url)
    try:
        _write_json(
            session,
            "part5_pilot_requests.json",
            [_request_row(number, outcome="error") for number in range(1, 4)],
        )
        default = _caught_ask(live, ("recursive", 500, 0))
        import guided.checks as checks

        try:
            checks.compare_labels(("recursive", 500, 0), ["", "", ""])
            default_label = ""
        except Exception as exc:
            default_label = str(exc)
        _write_json(
            session,
            "part5_pilot_requests.json",
            [_request_row(number, "fixed-1000-100", "error") for number in range(1, 4)],
        )
        changed = _caught_ask(live, ("fixed", 1000, 100))
        try:
            checks.compare_labels(("fixed", 1000, 100), ["", "", ""])
            changed_label = ""
        except Exception as exc:
            changed_label = str(exc)
    finally:
        stand.close()
    ok = (
        len(stand.requests) == 0
        and default.endswith("continue with Step 3.5. To see a recorded run, run show_recorded_run().")
        or "continue with Step 3.5" in default
    )
    ok = (
        len(stand.requests) == 0
        and "continue with Step 3.5" in default
        and "There are no answers to label for this setting yet" not in default_label
        and "Continue with Step 3.5." in default_label
        and "go to Part 4" in changed
        and "Go to Part 4." in changed_label
    )
    return ok, "default label checked"


def check_p4():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-p4-")
    live, _setup = _arm_live(session, stand.url)
    rows = [_request_row(1, outcome="ok")]
    rows.extend(_request_row(number, outcome="error") for number in (2, 3))
    _write_json(session, "part5_pilot_requests.json", rows)
    try:
        text = _caught_ask(live)
    finally:
        stand.close()
    ok = (
        len(stand.requests) == 0
        and "Nothing was sent this time." in text
        and "Attempts used:" in text
        and "Answers received: 1." in text
    )
    return ok, "answers received 1"


def check_p5():
    import subprocess

    import guided.checks as checks
    import guided.setup as setup
    from guided.setup import GuidedStop

    session = tempfile.mkdtemp(prefix="part5-p5-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART5_GUIDED_TEST_BASE_URL", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    real_has = checks._has_q5
    real_run = subprocess.run
    real_plain = setup.show_plain
    checks._has_q5 = lambda: True

    def run_case(code, output):
        def fake(args, **kwargs):
            return subprocess.CompletedProcess(args, code, stdout=output, stderr="ERR_SHOULD_STAY_HIDDEN")

        subprocess.run = fake
        try:
            checks.run_project(("recursive", 500, 0))
            message = ""
        except GuidedStop as exc:
            message = str(exc)
        shown = []
        setup.show_plain = lambda text, box=shown: box.append(text)
        setup.show_details()
        setup.show_plain = real_plain
        detail = "\n".join(shown)
        logged = (Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8")
        return message, detail, logged

    try:
        failed_message, failed_detail, failed_log = run_case(3, "SECRET_OUTPUT")
        provider_message, provider_detail, provider_log = run_case(0, "Generator: gemini\nSECRET_OUTPUT")
        work_part5 = checks._work_dir() / "part5"
        work_part5.mkdir(parents=True, exist_ok=True)
        planted = work_part5 / ".env"
        planted.write_text("GENERATION_PROVIDER=ollama\n", encoding="utf-8")
        started = {"n": 0}

        def counting(args, **kwargs):
            started["n"] += 1
            return subprocess.CompletedProcess(args, 0, stdout="Generator: disabled\n", stderr="")

        subprocess.run = counting
        try:
            checks.run_project(("recursive", 500, 0))
            env_message = ""
        except GuidedStop as exc:
            env_message = str(exc)
        planted.unlink()
    finally:
        checks._has_q5 = real_has
        subprocess.run = real_run
        setup.show_plain = real_plain
    hidden = "SECRET_OUTPUT" not in failed_message + failed_detail + failed_log
    hidden = hidden and "SECRET_OUTPUT" not in provider_message + provider_detail + provider_log
    hidden = hidden and "ERR_SHOULD_STAY_HIDDEN" not in failed_log + provider_log
    ok = (
        hidden
        and "Traceback" not in failed_message
        and "Traceback" not in provider_message
        and "The project's command did not finish." in failed_message
        and "The project's command did not confirm that model providers are off, and this step is search only." in provider_message
        and "Then run Step 4.2 again." not in provider_message
        and "model provider turned on" not in provider_message
        and "Exit code: 3" in failed_detail
        and "Exit code: 0" in provider_detail
        and "SECRET_OUTPUT" not in failed_detail
        and started["n"] == 0
        and "The working copy holds an entry named .env" in env_message
        and "was not started" in env_message
    )
    return ok, "exit codes only"


def check_p6():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 2).start()
    session = tempfile.mkdtemp(prefix="part5-p6-")
    live, _setup = _arm_live(session, stand.url)
    _write_json(session, "part5_pilot_requests.json", [_request_row(1)])
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        first = _caught_ask(live)
        live.route_for_tests(stand.url, FAKE_KEY, ["no"])
        second = _caught_ask(live)
    finally:
        stand.close()
        os.environ.pop("PART5_GUIDED_CONFIRM", None)
    ok = (
        len(stand.requests) == 1
        and "This step has one attempt left. Run it again to send it." in first
        and "An earlier request for this step was interrupted" in second
        and "Nothing was sent, and no attempt was used." in second
    )
    return ok, "one request then a block"


def check_p7():
    from fake_provider import StandIn

    stand = StandIn(["500"]).start()
    session = tempfile.mkdtemp(prefix="part5-p7-")
    live, setup = _arm_live(session, stand.url)
    try:
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 4)
        _caught_ask(live, ("recursive", 500, 0), "PRED_DEFAULT")
        _write_json(
            session,
            "part5_pilot_requests.json",
            json.loads((Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8"))
            + [_request_row(2, "fixed-1000-100")],
        )
        os.environ.pop("PART5_GUIDED_CONFIRM", None)
        _caught_ask(live, ("fixed", 1000, 100), "PRED_CHANGED")
    finally:
        stand.close()
    import guided.checks as checks

    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish("", "", "")
    finally:
        checks.show_markdown = real
    summary = "\n".join(shown)
    ok = "3.3: PRED_DEFAULT" in summary and "3.6: PRED_CHANGED" in summary
    return ok, "both predictions"


def check_p8():
    from datetime import datetime, timedelta

    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=3)), "session_id": "THIS"},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=2)), "session_id": "THIS"},
    ]
    requests = [
        {
            "setting": "recursive-500-0",
            "number": 1,
            "time": _stamp(base),
            "kind": "stand-in",
            "provider": "gemini",
            "model": "gemini-test",
            "outcome": "ok",
            "text": "an answer",
            "session_id": "THIS",
        }
    ]
    summary = _finish_prepared(events, requests)
    value = _summary_field(summary, "Time to first model answer")
    ok = "elapsed" in value and value != "not reached"
    return ok, value


def check_p9():
    bad = []
    for path in (ROOT / "guided").iterdir():
        if path.suffix not in {".py", ".json", ".md"}:
            continue
        if "(s)" in path.read_text(encoding="utf-8"):
            bad.append(path.name)
    notebook = load_nb()
    for index, cell in enumerate(notebook.cells, start=1):
        if "(s)" in cell_text(cell):
            bad.append("cell " + str(index))
    return not bad, ", ".join(bad)


def _setting_label(setting):
    return str(setting[0]) + "-" + str(setting[1]) + "-" + str(setting[2])


def _ready_helpers():
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part5-d013-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART5_GUIDED_TEST_BASE_URL", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    return session, setup


def _capture_call(fn, *args, **kwargs):
    import guided.checks as checks
    import guided.setup as setup
    import guided.show as show
    from guided.setup import GuidedStop

    shown = []

    def keep(text, box=shown):
        box.append(str(text))

    originals = (
        (show, "show_markdown", show.show_markdown),
        (show, "show_plain", show.show_plain),
        (checks, "show_markdown", checks.show_markdown),
        (checks, "show_plain", checks.show_plain),
        (setup, "show_markdown", setup.show_markdown),
        (setup, "show_plain", setup.show_plain),
    )
    for module, name, _real in originals:
        setattr(module, name, keep)
    kind = "ok"
    stopped = ""
    try:
        fn(*args, **kwargs)
    except GuidedStop as exc:
        kind = "stop"
        stopped = str(exc)
    except TypeError:
        kind = "typeerror"
        stopped = "TypeError"
    except Exception as exc:
        kind = "error"
        stopped = type(exc).__name__
    finally:
        for module, name, real in originals:
            setattr(module, name, real)
    return kind, stopped, "\n".join(shown)


def _chunk_record(chunk_id, setting):
    import corpus

    texts = corpus.load_source_texts()
    records = corpus.chunk_records(texts, "raw", *setting)
    record = next(item for item in records if item["id"] == chunk_id)
    source = texts[record["file"]]
    return record, source[record["start"]:record["end"]], corpus.chunk_text(texts, record)


def _shown_chunk_ok(chunk_id, setting):
    import guided.show as show

    record, sliced, full = _chunk_record(chunk_id, setting)
    kind, _stopped, text = _capture_call(show.show_chunk, chunk_id, setting)
    first = text.splitlines()[0] if text else ""
    name = _setting_label(setting)
    ok = (
        kind == "ok"
        and sliced == full
        and full in text
        and str(len(full)) in text
        and first == "**" + chunk_id + "** under " + name
        and "Traceback" not in text
    )
    return ok, record, full, text


def check_a1():
    _ready_helpers()
    samples = [
        ("troubleshooting-guide#10", ("recursive", 500, 0), "step 1.7"),
        ("troubleshooting-guide#10", ("recursive", 500, 0), "step 2.1 before"),
        ("troubleshooting-guide#7", ("recursive", 1000, 0), "step 2.1 after"),
        ("return-policy#1", ("fixed", 1000, 0), "step 2.2 after"),
        ("return-policy#1", ("fixed", 1000, 100), "step 2.3 after"),
        ("warranty-terms#1", ("recursive", 500, 0), "step 4.3 default"),
        ("warranty-terms#1", ("fixed", 1000, 100), "step 4.3 changed"),
        ("troubleshooting-guide#1", ("recursive", 250, 0), "other recorded"),
    ]
    notes = []
    for chunk_id, setting, label in samples:
        ok, _record, _full, _text = _shown_chunk_ok(chunk_id, setting)
        if not ok:
            notes.append(label)
    left_id = "firmware-changelog#4"
    left_ok, left_record, left_text, _shown = _shown_chunk_ok(left_id, ("recursive", 500, 0))
    right_ok, right_record, right_text, _shown = _shown_chunk_ok(left_id, ("recursive", 1000, 0))
    part2 = (
        left_ok
        and right_ok
        and (left_record["start"], left_record["end"]) != (right_record["start"], right_record["end"])
        and left_text != right_text
        and len(left_text) != len(right_text)
    )
    step43_left_ok, step43_left, step43_left_text, _shown = _shown_chunk_ok(
        "warranty-terms#1", ("recursive", 500, 0)
    )
    step43_right_ok, step43_right, step43_right_text, _shown = _shown_chunk_ok(
        "warranty-terms#1", ("fixed", 1000, 100)
    )
    step43 = (
        step43_left_ok
        and step43_right_ok
        and (step43_left["start"], step43_left["end"]) != (step43_right["start"], step43_right["end"])
        and step43_left_text != step43_right_text
        and len(step43_left_text) != len(step43_right_text)
    )
    ok = not notes and part2 and step43
    detail = "samples ok; part2 collision firmware-changelog#4; step 4.3 warranty-terms#1 bounds differ"
    if notes:
        detail = "failed " + ", ".join(notes)
    elif not part2:
        detail = "part 2 collision failed"
    elif not step43:
        detail = "step 4.3 collision failed"
    return ok, detail


def check_a2():
    _ready_helpers()
    import guided.show as show

    bad = []
    for setting in NINE_SETTINGS:
        kind, _stopped, text = _capture_call(show.show_chunk, "troubleshooting-guide#1", setting)
        first = text.splitlines()[0] if text else ""
        if kind != "ok" or first != "**troubleshooting-guide#1** under " + _setting_label(setting):
            bad.append(_setting_label(setting))
    return not bad, "nine settings" if not bad else ",".join(bad)


def check_a3():
    _ready_helpers()
    import corpus
    import guided.show as show

    texts = corpus.load_source_texts()
    records = corpus.chunk_records(texts, "raw", "recursive", 500, 0)
    record = next(item for item in records if item["id"] == "troubleshooting-guide#10")
    chunk = corpus.chunk_text(texts, record)
    cases = [
        ("id alone", lambda: show.show_chunk("troubleshooting-guide#10")),
        ("none", lambda: show.show_chunk("troubleshooting-guide#10", None)),
        ("empty tuple", lambda: show.show_chunk("troubleshooting-guide#10", ())),
        ("quoted name", lambda: show.show_chunk("troubleshooting-guide#10", "fixed-1000-100")),
        ("three chars", lambda: show.show_chunk("troubleshooting-guide#10", "abc")),
        ("two values", lambda: show.show_chunk("troubleshooting-guide#10", ("recursive", 500))),
        ("four values", lambda: show.show_chunk("troubleshooting-guide#10", ("recursive", 500, 0, 1))),
    ]
    notes = []
    for label, call in cases:
        kind, stopped, text = _capture_call(call)
        blob = stopped + "\n" + text
        if (
            kind != "stop"
            or SHOW_CHUNK_GUIDANCE not in blob
            or chunk in blob
            or "Traceback" in blob
            or "TypeError" in blob
            or "under recursive-500-0" in blob
        ):
            notes.append(label)
    kind, stopped, text = _capture_call(
        show.show_chunk, "troubleshooting-guide#10", ("recursive", 500, 100)
    )
    blob = stopped + "\n" + text
    unrecorded = (
        kind == "stop"
        and "That setting is not recorded." in blob
        and chunk not in blob
        and "Traceback" not in blob
    )
    if not unrecorded:
        notes.append("unrecorded")
    return not notes, "guidance and not-recorded" if not notes else ",".join(notes)


def check_a4():
    _ready_helpers()
    import guided.show as show

    kind, stopped, text = _capture_call(
        show.show_chunk, "no-such-file#99", ("recursive", 500, 0)
    )
    blob = stopped + "\n" + text
    expected = SHOW_CHUNK_UNKNOWN.format(id="no-such-file#99", setting="recursive-500-0")
    ok = (
        kind == "stop"
        and expected in blob
        and "troubleshooting-guide#10" not in blob
        and "characters" not in blob
        and "Traceback" not in blob
    )
    return ok, "named id and setting"


def check_a5(reader_cells):
    notebook = load_nb()
    cell27 = cell_text(notebook.cells[26])
    cell31 = cell_text(notebook.cells[30])
    cell62 = cell_text(notebook.cells[61])
    checks_text = (ROOT / "guided" / "checks.py").read_text(encoding="utf-8")
    show_text = (ROOT / "guided" / "show.py").read_text(encoding="utf-8")
    ok = (
        "the setting from Step 1.6: the chunker, the size and the overlap" in cell27
        and "copied from that call with its parentheses" in cell31
        and "The name above the table is a label, not something to pass." in cell31
        and "copied from the `run_project` lines above, as in Step 1.8." in cell62
        and 'show_markdown("**" + names + "**")' in show_text
        and 'show_markdown("**" + name + "**")' in checks_text
    )
    return ok, "cells 27, 31 and 62; tables name their setting"


def check_a6():
    session, _setup = _ready_helpers()
    import guided.checks as checks

    kind, stopped, text = _capture_call(checks.checkpoint, 2, "")
    empty = kind == "stop" and "Fill in the empty quotes" in (stopped + text) and STOP2_COMPARE not in text
    kind, stopped, text = _capture_call(checks.checkpoint, 2, "the method mattered")
    parts = [item for item in text.split("\n") if item]
    order = (
        kind == "ok"
        and STOP2_COMPARE in text
        and "**Stop point 2.**" in text
        and "**Going on now?** Part 3 shows how a real model answers." in text
        and text.find(STOP2_COMPARE) < text.find("**Stop point 2.**") < text.find("**Going on now?** Part 3 shows how a real model answers.")
    )
    return empty and order, "empty first; comparison then stop then Next"


def check_a7():
    session, setup = _ready_helpers()
    import guided.checks as checks

    _write_json(
        session,
        "part5_pilot_log.json",
        [
            {
                "event": "task_checked",
                "time": "2026-12-19T10:00:00",
                "result": "pass",
                "rows": {"recursive-500-0": [{"id": "other#1", "rank": 1}]},
                "session_id": setup.current_session_id(),
            }
        ],
    )
    kind, _stopped, text = _capture_call(checks.checkpoint, 2, "overlap moved it")
    ok = (
        kind == "ok"
        and STOP2_COMPARE in text
        and "in the project's recorded results" in STOP2_COMPARE
        and "0.436" not in STOP2_COMPARE
        and "rank " not in STOP2_COMPARE
        and STOP2_COMPARE.endswith(
            "If your tables differ, compare your Before and After rows to explain what changed."
        )
    )
    return ok, "same recorded comparison"


def check_a8():
    session, setup = _ready_helpers()
    import guided.checks as checks

    kind, _stopped, text = _capture_call(checks.checkpoint, 1, "the answer never names the product")
    events = [
        event
        for event in setup.read_events()
        if event.get("event") == "stop_point" and event.get("number") == 1
    ]
    ok = (
        kind == "ok"
        and STOP1_COMPARE in text
        and STOP1_BLOCK in text
        and len(events) == 1
    )
    kind2, _stopped, text2 = _capture_call(checks.checkpoint, 1, "the answer never names the product")
    events2 = [
        event
        for event in setup.read_events()
        if event.get("event") == "stop_point" and event.get("number") == 1
    ]
    ok = ok and kind2 == "ok" and STOP1_BLOCK in text2 and len(events2) == 2
    return ok, "stop point 1 text and one event per run"


def check_a9():
    notebook = load_nb()
    shown = subprocess.run(
        ["git", "show", D013_BASELINE + ":rag/part5/part5_guided.ipynb"],
        cwd=_repo(),
        capture_output=True,
    )
    if shown.returncode != 0:
        return False, "baseline notebook unreadable"
    import nbformat

    baseline = nbformat.reads(shown.stdout.decode("utf-8"), as_version=4)
    cell59 = cell_text(notebook.cells[58]) == cell_text(baseline.cells[58])
    session = tempfile.mkdtemp(prefix="part5-a9-")
    prepared = prepare(session, "local", fills=True)
    # Preamble sits at 0, so original Cell 8 is index 8 and Cell 23 is index 23.
    execute_indexes(prepared, list(range(0, 24)))
    text8 = output_text(prepared.cells[8])
    text23 = output_text(prepared.cells[23])
    same_output = (
        "Embedding model minishlab/potion-base-8M loaded." in text8
        and "45" in text23
        and "Traceback" not in text8
        and "Traceback" not in text23
    )
    _ready_helpers()
    import guided.checks as checks
    import guided.live as live

    real_answers = live.answers_for
    live.answers_for = lambda name: [{"text": "stand-in answer", "kind": "stand-in"}]
    try:
        kind, stopped, text = _capture_call(
            checks.compare_labels, ("recursive", 500, 0), ["lacks", "", ""]
        )
    finally:
        live.answers_for = real_answers
    labels_ok = kind == "ok" and "Traceback" not in (stopped + text)
    return cell59 and same_output and labels_ok, "cells 8 and 23, cell 59, unused labels"


def check_a10():
    session, setup = _ready_helpers()
    import guided.checks as checks
    import guided.show as show

    before = list(setup.read_requests())
    _capture_call(show.show_chunk, "troubleshooting-guide#10", ("recursive", 500, 0))
    _capture_call(checks.checkpoint, 1, "the answer never names the product")
    _capture_call(checks.checkpoint, 2, "the method mattered")
    after = list(setup.read_requests())
    show_src = (ROOT / "guided" / "show.py").read_text(encoding="utf-8")
    baseline_show = subprocess.run(
        ["git", "show", D013_BASELINE + ":rag/part5/guided/show.py"],
        cwd=_repo(),
        capture_output=True,
        text=True,
    ).stdout
    missing = []
    for needle in ("def compare(", "def show_top3(", "def build_search(", "def _rows_for("):
        if needle not in show_src or needle not in baseline_show:
            missing.append(needle)
    # Later Batch 2 commits may change other helpers. Retrieval stays, and these
    # two helpers still send nothing.
    ok = not missing and before == after
    return ok, "retrieval helpers stay; show_chunk and checkpoint send nothing"


def check_d01208(notebook):
    if notebook is None:
        return False, "no local run"
    text = combined(notebook)
    needed = [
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
    ]
    missing = [item for item in needed if item not in text]
    return not missing, "expected values hold" if not missing else "missing " + ", ".join(missing)


def _prompt_hash(messages):
    return hashlib.sha256(
        json.dumps(messages, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _arm_real_live(session, url):
    import importlib

    import guided.live as live
    import guided.setup as setup

    # Earlier checks stub _chunks_for. H1 needs the real retrieval for each setting.
    live = importlib.reload(live)
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    os.environ.pop("PART5_GUIDED_CONFIRM", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    setup.get_project()
    setup.mark_for_tests(fetched=True, ready=True)
    _allow_sends(live, url)
    _fresh_connection(live)
    live._CONFIRMED = False
    return live, setup


def check_h1():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 6).start()
    session = tempfile.mkdtemp(prefix="part5-h1-")
    try:
        live, setup = _arm_real_live(session, stand.url)
        _caught_ask(live, ("recursive", 500, 0))
        _caught_ask(live, ("fixed", 1000, 100))
        records = setup.read_requests()
    finally:
        stand.close()
    if len(records) != 6 or len(stand.requests) != 6:
        return False, "records %s requests %s" % (len(records), len(stand.requests))
    hashes = {"recursive-500-0": set(), "fixed-1000-100": set()}
    for record, sent in zip(records, stand.requests):
        messages = sent.get("body", {}).get("messages")
        expected = _prompt_hash(messages)
        if record.get("prompt") != expected:
            return False, "hash mismatch for record " + str(record.get("number"))
        hashes.setdefault(record.get("setting"), set()).add(record.get("prompt"))
    default_hashes = hashes.get("recursive-500-0", set())
    changed_hashes = hashes.get("fixed-1000-100", set())
    ok = (
        len(default_hashes) == 1
        and len(changed_hashes) == 1
        and default_hashes != changed_hashes
        and all(record.get("prompt") for record in records)
    )
    detail = "default %s changed %s" % (
        next(iter(default_hashes), ""),
        next(iter(changed_hashes), ""),
    )
    return ok, detail


def check_h2():
    session = tempfile.mkdtemp(prefix="part5-h2-")
    live, setup = _arm_live(session, "http://127.0.0.1:9/v1")
    stored = [
        {
            "setting": "recursive-500-0",
            "number": 1,
            "time": "2026-12-20T10:00:01",
            "kind": "stand-in",
            "provider": "gemini",
            "model": "stand-in",
            "outcome": "ok",
            "text": "stored answer 1",
            "session_id": "earlier",
        },
        {
            "setting": "recursive-500-0",
            "number": 2,
            "time": "2026-12-20T10:00:02",
            "kind": "stand-in",
            "provider": "gemini",
            "model": "stand-in",
            "outcome": "pending",
            "session_id": "earlier",
        },
    ]
    _write_json(session, "part5_pilot_requests.json", stored)
    try:
        text = _caught_ask(live)
        records = setup.read_requests()
    except Exception as exc:
        return False, type(exc).__name__
    unknown = [item for item in records if item.get("outcome") == "unknown"]
    ok = (
        "stored answer 1" in text
        and "Nothing was sent this time." in text
        and len(records) == 2
        and len(unknown) == 1
        and "prompt" not in records[0]
        and "Traceback" not in text
        and "An earlier request for this step was interrupted" in text
    )
    return ok, "old request file still reads"


def check_h3():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 6).start()
    session = tempfile.mkdtemp(prefix="part5-h3-")
    try:
        live, setup = _arm_real_live(session, stand.url)
        _caught_ask(live, ("recursive", 500, 0))
        _caught_ask(live, ("fixed", 1000, 100))
        first = len(stand.requests)
        _caught_ask(live, ("recursive", 500, 0))
        second = len(stand.requests)
        records = setup.read_requests()
        blob = json.dumps(records)
    finally:
        stand.close()
    leaked = FAKE_KEY in blob or any(FAKE_KEY in str(item.get("prompt", "")) for item in records)
    ok = first == 6 and second == 6 and not leaked and all("prompt" in item for item in records)
    return ok, "requests %s then %s" % (first, second)


def check_n1(reader_cells, reader_path):
    import nbformat

    current = load_nb()
    shown = subprocess.run(
        ["git", "show", COMMIT1 + ":rag/part5/part5_guided.ipynb"],
        cwd=_repo(),
        capture_output=True,
    )
    if shown.returncode != 0:
        return False, "commit 1 notebook unreadable"
    baseline = nbformat.reads(shown.stdout.decode("utf-8"), as_version=4)
    diffs = []
    code_diffs = []
    for index, (cell, old) in enumerate(zip(current.cells, baseline.cells), start=1):
        if cell_text(cell) != cell_text(old) or cell.cell_type != old.cell_type:
            diffs.append(index)
            if cell.cell_type == "code" or old.cell_type == "code":
                code_diffs.append(index)
    run1 = subprocess.run(
        ["git", "show", RUN1 + ":rag/part5/part5_guided.ipynb"],
        cwd=_repo(),
        capture_output=True,
    )
    if run1.returncode != 0:
        return False, "run 1 notebook unreadable"
    previous = nbformat.reads(run1.stdout.decode("utf-8"), as_version=4)
    run1_diffs = []
    for index, (cell, old) in enumerate(zip(current.cells, previous.cells), start=1):
        if cell_text(cell) != cell_text(old) or cell.cell_type != old.cell_type:
            run1_diffs.append(index)
    published = subprocess.run(
        ["git", "show", PUBLISHED + ":rag/part5/part5_guided.ipynb"],
        cwd=_repo(),
        capture_output=True,
    )
    if published.returncode != 0:
        return False, "published notebook unreadable"
    published_nb = nbformat.reads(published.stdout.decode("utf-8"), as_version=4)
    published_run1_diffs = []
    for index, (cell, old) in enumerate(zip(published_nb.cells, previous.cells), start=1):
        if cell_text(cell) != cell_text(old) or cell.cell_type != old.cell_type:
            published_run1_diffs.append(index)
    same = len(current.cells) == len(reader_cells)
    if same:
        for cell, (kind, source) in zip(current.cells, reader_cells):
            expected = "markdown" if kind == "MD" else "code"
            if cell.cell_type != expected or cell_text(cell) != source:
                same = False
            if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
                same = False
    digest = hashlib.sha256(Path(reader_path).read_bytes()).hexdigest()
    show_src = (ROOT / "guided" / "show.py").read_text(encoding="utf-8")
    printed = (
        "Copy an id from a table made with that setting." in show_src
        and "Try troubleshooting-guide#10" not in show_src
        and "under this setting. Try" not in show_src
    )
    _ready_helpers()
    import guided.checks as checks
    import guided.show as show

    _kind, stopped, text = _capture_call(show.show_chunk, "troubleshooting-guide#10")
    guidance = SHOW_CHUNK_GUIDANCE in (stopped + "\n" + text)
    _kind, _stopped, stop2 = _capture_call(checks.checkpoint, 2, "the method mattered")
    _kind, _stopped, stop1 = _capture_call(checks.checkpoint, 1, "the answer never names the product")
    printed = printed and guidance and STOP2_COMPARE in stop2 and STOP1_BLOCK in stop1
    next_line = "**Going on now?** Part 3 shows how a real model answers. You can read recorded answers with no key, or ask with your own. With little time, go to Part 4. It needs no key."
    printed = printed and next_line in stop2 and STOP_LINE["next"] not in stop2
    expected_diffs = sorted(set(UX_TEXT_CELLS) | set(RELEASE_CELLS) | set(PHASE2_CELLS))
    expected_run1_diffs = sorted(set(RELEASE_CELLS) | set(PHASE1_CELLS) | set(PHASE2_CELLS))
    expected_code_diffs = sorted(set(RELEASE_CODE_CELLS) | set(PHASE2_CODE_CELLS))
    ok = (
        same
        and diffs == expected_diffs
        and code_diffs == expected_code_diffs
        and published_run1_diffs == RELEASE_CELLS
        and run1_diffs == expected_run1_diffs
        and digest == READER_V14
        and printed
    )
    return ok, "diffs " + ",".join(str(item) for item in diffs)


def _git(repo, args):
    return subprocess.run(args, cwd=str(repo), capture_output=True, text=True)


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
    """Tracked files, shared history with main, and the working tree."""
    repo = Path(repo) if repo is not None else _repo()
    if RELEASE_SCOPE is not None:
        return release_scope_report(repo, _no_history(repo))
    listed = _git(repo, ["git", "ls-files"])
    if listed.returncode != 0:
        return False, "git ls-files failed"
    allowed = {".gitignore", "LICENSE", "README.md"}
    bad_tracked = []
    for line in listed.stdout.splitlines():
        path = line.strip().replace("\\", "/")
        if not path or path in allowed or path.startswith("rag/part5/") or path.startswith("tools/"):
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
        if path.startswith("rag/part5/") or path.startswith("tools/"):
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
    bad_hist = [path for path in paths if not (path.startswith("rag/part5/") or path.startswith("tools/"))]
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


def _clone_for_scope(source, dest):
    """Clone this branch. Create a temporary main only when the source has none."""
    source = Path(source)
    branch = _branch_name(source)
    if not branch:
        return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr=_no_history(source))
    created = _temporary_main(source)
    try:
        return subprocess.run(
            ["git", "clone", "--branch", branch, str(source), str(dest)],
            capture_output=True,
            text=True,
        )
    finally:
        if created:
            _git(source, ["git", "branch", "-D", "main"])


def _clone_shallow(source, dest, branch):
    """Shallow clone of the branch under test, with origin/main present."""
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


def check_s13():
    ok, detail = check_scope()
    if not ok or "refs/" not in detail:
        return False, detail
    source = _repo()
    branch = _branch_name(source)
    if not branch:
        return False, _no_history(source)
    parent = Path(tempfile.mkdtemp(prefix="part5-s13-"))
    dest = parent / "clone"
    cloned = _clone_for_scope(source, dest)
    if cloned.returncode != 0:
        return False, "clone failed"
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
        return False, "could not branch main"
    checked = _git(dest, ["git", "checkout", "main"])
    if checked.returncode != 0:
        return False, "could not checkout main"
    only = dest / "main-only.txt"
    only.write_text("only on main\n", encoding="utf-8")
    committed = _commit_file(dest, only, "Commit only on main")
    back = _git(dest, ["git", "checkout", branch])
    if committed.returncode != 0 or back.returncode != 0:
        return False, "main-only commit failed"
    same, heads = _same_head(source, dest)
    if not same:
        return False, heads
    still_ok, still_detail = check_scope(dest)
    if not still_ok or "main-only.txt" in still_detail:
        return False, still_detail
    return True, branch + " " + heads + "; " + detail + "; clone " + fresh_detail


def check_s14():
    source = _repo()
    branch = _branch_name(source)
    if not branch:
        return False, _no_history(source)
    parent = Path(tempfile.mkdtemp(prefix="part5-s14-"))
    shallow = parent / "shallow"
    cloned = _clone_shallow(source, shallow, branch)
    if cloned.returncode != 0:
        return False, "shallow clone failed"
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
        return False, shallow_detail
    fresh = parent / "fresh"
    cloned = _clone_for_scope(source, fresh)
    if cloned.returncode != 0:
        return False, "fresh clone failed"
    same, fresh_heads = _same_head(source, fresh)
    if not same:
        return False, fresh_heads
    outside = fresh / "rag" / "part2" / "outside.txt"
    # Combined checkouts already contain rag/part2. Reuse that directory
    # and still add a fresh outside.txt for the negative scope check.
    outside.parent.mkdir(parents=True, exist_ok=True)
    if outside.exists():
        return False, "outside.txt already exists"
    outside.write_text("outside the exercise\n", encoding="utf-8")
    committed = _commit_file(fresh, outside, "Add a file outside the exercise")
    if committed.returncode != 0:
        return False, "outside commit failed"
    ok, detail = check_scope(fresh)
    if ok or "rag/part2/outside.txt" not in detail:
        return False, detail
    return True, branch + " " + heads + "; shallow failed; named rag/part2/outside.txt"


def _git_blob(path):
    relative = path.relative_to(_repo()).as_posix()
    shown = subprocess.run(
        ["git", "show", "HEAD:" + relative],
        cwd=_repo(),
        capture_output=True,
    )
    if shown.returncode != 0:
        return path.read_bytes()
    diff = subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--", relative],
        cwd=_repo(),
    )
    if diff.returncode != 0:
        return path.read_bytes()
    return shown.stdout


def _text_for_paths(path, data):
    if path.suffix == ".ipynb":
        import nbformat

        notebook = nbformat.reads(data.decode("utf-8"), as_version=4)
        return "\n".join(cell_text(cell) for cell in notebook.cells)
    return data.decode("utf-8")


def _path_marks(text):
    slash = chr(92)
    escaped = re.escape(slash)
    cleaned = re.sub(escaped + "[n\"']", "", text).replace(slash + slash, "")
    drive = re.search("(?<![A-Za-z])[A-Za-z]:" + escaped + "[A-Za-z]", text)
    return slash in cleaned or drive is not None


def _approved_nul_split():
    return "others.split(" + chr(34) + chr(92) + "0" + chr(34) + ")"


def _allow_cell3_nul_split(path, cell_index, text):
    """Drop the one approved Cell 3 split, and only when that cell is judged alone."""
    if Path(path).resolve() != NOTEBOOK.resolve():
        return text
    if cell_index != 2:
        return text
    needle = _approved_nul_split()
    if text.count(needle) != 1:
        return text
    return text.replace(needle, "", 1)


def _portable_names():
    names = []
    for name in (os.environ.get("USERNAME", ""), Path.home().name):
        if name and name not in names:
            names.append(name)
    try:
        import getpass

        user = getpass.getuser()
    except Exception:
        user = ""
    if user and user not in names:
        names.append(user)
    return [name for name in names if len(name) > 3]


def check_portable():
    names = _portable_names()
    windows = []
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if "Windows (PowerShell):" in readme and "macOS and Linux:" in readme:
        windows.append(readme.split("Windows (PowerShell):", 1)[1].split("macOS and Linux:", 1)[0])
    bad = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or ".venv" in path.parts or ".source" in path.parts or ".session" in path.parts:
            continue
        if path.suffix not in {".py", ".md", ".ipynb", ".txt", ".json", ".gitignore"} and path.name != ".gitignore":
            continue
        data = _git_blob(path)
        if b"\r" in data:
            bad.append(path.name + " cr")
        text = _text_for_paths(path, data)
        sample = text
        if path.suffix == ".ipynb":
            import nbformat

            notebook = nbformat.reads(data.decode("utf-8"), as_version=4)
            sample = "\n".join(
                _allow_cell3_nul_split(path, index, cell_text(cell))
                for index, cell in enumerate(notebook.cells)
            )
        if path.name == "README.md":
            for block in windows:
                sample = sample.replace(block, "")
        visible = text.replace("gursharanmakol", "")
        named = any(name in visible for name in names)
        if path.name == "verify_guided.py":
            slash = chr(92)
            marker = "C:" + slash + "Important"
            drive = re.search("[A-Za-z]:" + slash + "[A-Za-z]", text)
            if named or marker in text or drive:
                bad.append(path.name)
            continue
        marked = _path_marks(sample)
        if path.suffix == ".ipynb":
            slash = chr(92)
            drive = re.search("(?<![A-Za-z])[A-Za-z]:" + re.escape(slash) + "[A-Za-z]", text)
            marked = marked or drive is not None
        if marked or named:
            bad.append(path.name)
    return not bad, ", ".join(bad)


def _fixture_marked(path, cell_index, text):
    names = _portable_names()
    judged = _allow_cell3_nul_split(path, cell_index, text)
    visible = text.replace("gursharanmakol", "")
    named = any(name in visible for name in names)
    slash = chr(92)
    drive = re.search("(?<![A-Za-z])[A-Za-z]:" + re.escape(slash) + "[A-Za-z]", text)
    return _path_marks(judged) or named or drive is not None


def check_pf1():
    notebook = NOTEBOOK
    markdown = ROOT / "README.md"
    cell3 = cell_text(load_nb().cells[2])
    approved = _approved_nul_split()
    line = "        p for p in " + approved + " if p.endswith(runnable)"
    slash = chr(92)
    drive = "C:" + slash + "Users" + slash + "example" + slash + "notes.txt"
    bare = "data" + slash + "chunks.txt"
    other = "items.split(" + chr(34) + chr(92) + "0" + chr(34) + ")"
    names = _portable_names()
    cases = [
        ("a", notebook, 2, cell3, False),
        ("b", notebook, 2, line, False),
        ("c", notebook, 2, line + "\n" + drive, True),
        ("d", notebook, 2, line + "\n" + bare, True),
        ("e", notebook, 2, line.replace(approved, other), True),
        ("f", notebook, 2, line + "\n" + line, True),
        ("g", notebook, 3, line, True),
        ("h", markdown, 2, line, True),
    ]
    results = []
    ok = True
    for label, path, index, text, expect_marked in cases:
        marked = _fixture_marked(path, index, text)
        passed = marked is expect_marked
        outcome = "rejected, marked" if marked else "accepted, no mark"
        print("PF1 " + label + " " + ("pass" if passed else "FAIL") + " " + outcome, flush=True)
        results.append(label + " " + ("pass" if passed else "FAIL"))
        ok = ok and passed
    if not names:
        print("PF1 i skipped _portable_names() is empty on this machine", flush=True)
        results.append("i skipped")
    else:
        marked = _fixture_marked(notebook, 2, line + "\n" + names[0])
        passed = marked is True
        outcome = "rejected, marked" if marked else "accepted, no mark"
        print("PF1 i " + ("pass" if passed else "FAIL") + " " + outcome, flush=True)
        results.append("i " + ("pass" if passed else "FAIL"))
        ok = ok and passed
    return ok, "; ".join(results)


def _checklist():
    by_name = {item[1]: item[2] for item in RESULTS}

    def has(*names):
        return all(by_name.get(name) for name in names)

    lines = [
        ("1", has("helpers load bare")),
        ("2", has("notebook equals reader copy")),
        ("3", has("reference run local", "reference run simulated colab", "rerun")),
        ("4", has("each part alone")),
        ("5", None),
        ("6", has("recorded results")),
        ("7", has("stops", "blocking stops", "restart")),
        ("8", has("isolation", "scope check")),
        (
            "9",
            has(
                "request cap",
                "unknown is reported and keeps its attempt",
                "each setting keeps its own three attempts",
            ),
        ),
        ("10", has("zero requests outside part 3", "credential protection", "no key exposure")),
        ("11", has("truthful labels")),
        ("12", None),
        ("13", has("R9 summary format", "R10 header logo")),
        ("14", None),
        ("15", has("R11 feedback message", "R7 show_details session")),
        ("16", has("R10 header logo")),
        (
            "17",
            has(
                "R1 rerun summary",
                "R2 second session",
                "restart within 30 minutes continues the session",
                "restart after 30 minutes is a new session",
                "a 20 minute gap is elapsed and not active time",
                "a 10 minute gap leaves nothing out",
            ),
        ),
        (
            "18",
            has(
                "unknown is reported and keeps its attempt",
                "typed yes sends one request",
                "run all without input stops once",
                "timeout is a failure and the next run sends",
            ),
        ),
    ]
    print("CHECKLIST", flush=True)
    for number, ok in lines:
        if ok is None:
            print(number + " by review", flush=True)
            continue
        print(number + " " + ("pass" if ok else "fail"), flush=True)


RELEASE_URL = "https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_TAG = "rag-v1.3"
RELEASE_PART = "rag/part5"
RELEASE_PROBLEM_LINE = (
    "Stopped by a problem. The message above says how to fix it and what to run again."
)
RELEASE_RENDERED = []
RELEASE_CLONE = "git clone --branch rag-v1.3 https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_DETACHED = (
    'Git reports that the copy is in "detached HEAD" state. '
    "That is expected: you have the fixed release rag-v1.3."
)
SCAN_PATTERNS = (
    ("AIza", re.compile(r"AIza[0-9A-Za-z_-]{20,}")),
    ("sk-", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("bearer", re.compile(r"bearer\s+[A-Za-z0-9._~+/=-]{8,}", re.I)),
    ("api-key-assign", re.compile(r"(api[_-]?key|secret|token|password)\s*[:=]\s*\S{8,}", re.I)),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github-pat", re.compile(r"github_pat_")),
    ("slack", re.compile(r"xox[abprs]-")),
    ("windows-users", re.compile(r"[a-z]:\\users\\", re.I)),
    ("slash-users", re.compile(r"/users/", re.I)),
    ("slash-home", re.compile(r"/home/", re.I)),
    ("dot-session", re.compile(r"\.session")),
    ("pilot-requests", re.compile(r"_pilot_requests")),
    ("session-id", re.compile(r"session_id")),
)


def release_git(*args, cwd=None):
    return subprocess.run(
        list(args), cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


def release_cell3_source():
    source = cell_text(load_nb().cells[2])
    lines = [line for line in source.splitlines() if not line.startswith("get_project()")]
    return "\n".join(lines) + "\n"


def make_release_repo(root):
    src = os.path.join(root, "src")
    head = release_git("git", "-C", str(_repo()), "rev-parse", "HEAD")
    os.makedirs(src)
    release_git("git", "init", "-q", src)
    release_git("git", "-C", src, "fetch", "-q", str(_repo()), head)
    release_git("git", "-C", src, "checkout", "-q", "FETCH_HEAD")
    for key, value in (("user.email", "t@t"), ("user.name", "t")):
        release_git("git", "-C", src, "config", key, value)
    release_git("git", "-C", src, "checkout", "-q", "-b", "release-src")
    release_git("git", "-C", src, "tag", "-a", RELEASE_TAG, "-m", "r")
    helpers = release_git("git", "-C", src, "rev-parse", "HEAD:" + RELEASE_PART + "/guided")
    readme = os.path.join(src, "rag", "part5", "README.md")
    with open(readme, "a", encoding="utf-8") as handle:
        handle.write("readme 2\n")
    release_git("git", "-C", src, "commit", "-qam", "readme only")
    other_same_tree = release_git("git", "-C", src, "rev-parse", "HEAD")
    init = os.path.join(src, "rag", "part5", "guided", "__init__.py")
    planted = (
        "import os\n"
        "open(os.environ['MARKER'], 'w').write('ran')\n"
        "from guided.checks import checkpoint, finish\n"
        "from guided.setup import get_project, show_details\n"
        "from guided.live import show_recorded_run\n"
    )
    with open(init, "w", encoding="utf-8") as handle:
        handle.write(planted)
    release_git("git", "-C", src, "commit", "-qam", "different helper")
    other_tree = release_git("git", "-C", src, "rev-parse", "HEAD")
    release_git("git", "-C", src, "checkout", "-q", RELEASE_TAG)
    return src, helpers, other_same_tree, other_tree


def install_release_standins(shown):
    sys.modules["google"] = types.ModuleType("google")
    sys.modules["google.colab"] = types.ModuleType("google.colab")
    display_mod = types.ModuleType("IPython.display")
    display_mod.Markdown = lambda text: text
    display_mod.display = lambda text: shown.append(text)
    sys.modules["IPython.display"] = display_mod


class FailingLsFiles:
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
    source,
    marker,
    preload_guided_from=None,
    preload_module=None,
    probe=None,
    fail_ls_files=False,
    rewrite=None,
):
    content_fwd = content.replace("\\", "/")
    code = release_cell3_source().replace("/content/", content_fwd + "/")
    cfg = os.path.join(content, "gitconfig")
    target = (rewrite or source).replace("\\", "/")
    with open(cfg, "w", encoding="utf-8") as handle:
        handle.write(
            '[url "%s"]\n\tinsteadOf = %s\n[advice]\n\tdetachedHead = false\n'
            % (target, RELEASE_URL)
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
                    path.replace("\\", "/").endswith("try-it-yourself-rag-v1.3/rag/part5")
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
    return os.path.join(content, "try-it-yourself-rag-v1.3")


def run_release_case(name, expect_outcome, expect_kind, fn):
    root = tempfile.mkdtemp(prefix="part5-release-")
    content = os.path.join(root, "content")
    os.makedirs(content)
    try:
        src, helpers, same_tree, other_tree = make_release_repo(root)
        marker = os.path.join(root, "marker")
        outcome, kind, ran, extra = fn(
            root, content, src, helpers, same_tree, other_tree, marker
        )
        ok = (
            outcome.startswith(expect_outcome)
            and kind == expect_kind
            and not ran
            and extra
        )
        detail = "outcome=%s problem=%s marker=%s extra=%s" % (outcome, kind, ran, extra)
        record(name, name, ok, "" if ok else detail)
    except Exception as exc:
        record(name, name, False, " ".join(str(exc).split()) or type(exc).__name__)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def rr1(root, content, src, helpers, same_tree, other_tree, marker):
    out = run_release_cell(content, src, marker)
    return out + (os.path.isdir(release_home(content)),)


def rr2(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    home = release_home(content)
    os.makedirs(os.path.join(home, "rag", "part5", ".source", "x", "part5"), exist_ok=True)
    with open(os.path.join(home, "rag", "part5", ".source", "x", "part5", "corpus.py"), "w") as handle:
        handle.write("x=1\n")
    os.makedirs(os.path.join(home, "rag", "part5", "guided", "__pycache__"), exist_ok=True)
    with open(
        os.path.join(home, "rag", "part5", "guided", "__pycache__", "setup.cpython-312.pyc"),
        "wb",
    ) as handle:
        handle.write(b"\0")
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr3(root, content, src, helpers, same_tree, other_tree, marker):
    old = os.path.join(content, "try-it-yourself")
    release_git("git", "clone", "-q", src, old)
    release_git("git", "-C", old, "checkout", "-q", other_tree)
    before = release_snapshot(old)
    out = run_release_cell(content, src, marker)
    return out + (release_snapshot(old) == before,)


def rr4(root, content, src, helpers, same_tree, other_tree, marker):
    home = release_home(content)
    release_git("git", "clone", "-q", src, home)
    release_git("git", "-C", home, "checkout", "-q", other_tree)
    before = release_snapshot(home)
    out = run_release_cell(content, src, marker)
    return out + (release_snapshot(home) == before,)


def rr5(root, content, src, helpers, same_tree, other_tree, marker):
    home = release_home(content)
    os.makedirs(home)
    out = run_release_cell(content, src, marker)
    return out + (os.listdir(home) == [],)


def rr6(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    path = os.path.join(release_home(content), "rag", "part5", "README.md")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("edit\n")
    out = run_release_cell(content, src, marker)
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return out + (text.endswith("edit\n"),)


def rr7a(root, content, src, helpers, same_tree, other_tree, marker):
    home = release_home(content)
    release_git("git", "clone", "-q", src, home)
    release_git("git", "-C", home, "checkout", "-q", same_tree)
    release_git("git", "-C", home, "tag", "-f", RELEASE_TAG, same_tree)
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr7b(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    home = release_home(content)
    release_git(
        "git", "-C", home, "-c", "user.email=t@t", "-c", "user.name=t",
        "tag", "-f", "-a", RELEASE_TAG, "-m", "other", "HEAD",
    )
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr8(root, content, src, helpers, same_tree, other_tree, marker):
    other = os.path.join(root, "otherpart")
    os.makedirs(os.path.join(other, "guided"))
    with open(os.path.join(other, "guided", "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write('def get_project():\n    return "other"\n')
    out = run_release_cell(content, src, marker, preload_guided_from=other)
    return out + (True,)


def rr13a(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    path = os.path.join(release_home(content), "rag", "part5", "json.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("open(__import__('os').environ['MARKER'],'w').write('ran')\n")
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr13b(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    path = os.path.join(release_home(content), "rag", "part5", "json.pyc")
    with open(path, "wb") as handle:
        handle.write(b"\0")
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr14(root, content, src, helpers, same_tree, other_tree, marker):
    out = run_release_cell(content, os.path.join(root, "missing-repo"), marker)
    return out + (not os.path.exists(release_home(content)),)


def rr2b(root, content, src, helpers, same_tree, other_tree, marker):
    content_fwd = content.replace("\\", "/")
    code = release_cell3_source().replace("/content/", content_fwd + "/")
    cfg = os.path.join(content, "gitconfig")
    with open(cfg, "w", encoding="utf-8") as handle:
        handle.write('[url "%s"]\n\tinsteadOf = %s\n' % (src.replace("\\", "/"), RELEASE_URL))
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
                "google", "google.colab", "IPython.display",
            ):
                del sys.modules[key]
        sys.modules.update(saved_guided)
        sys.path[:] = saved_path
        os.environ.clear()
        os.environ.update(old_env)
    outcome = "ok" if outcomes == ["ok", "ok"] else str(outcomes)
    kind = None if not shown else "?"
    return outcome, kind, os.path.exists(marker), True


def rr7c(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    home = release_home(content)
    release_git("git", "-C", home, "fetch", "-q", src, same_tree)
    release_git("git", "-C", home, "checkout", "-q", same_tree)
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr15(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    out = run_release_cell(content, src, marker, fail_ls_files=True)
    return out + (True,)


def rr16a(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    path = os.path.join(release_home(content), "rag", "part5", "my helper.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr16b(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    path = os.path.join(release_home(content), "rag", "part5", "\u00fcber.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr17(root, content, src, helpers, same_tree, other_tree, marker):
    run_release_cell(content, src, marker)
    home = release_home(content)
    with open(os.path.join(home, "rag", "part5", "notes file.txt"), "w", encoding="utf-8") as handle:
        handle.write("notes\n")
    os.makedirs(os.path.join(home, "rag", "part5", ".source", "a b"), exist_ok=True)
    with open(os.path.join(home, "rag", "part5", ".source", "a b", "c d.py"), "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, src, marker)
    return out + (True,)


def rr18(root, content, src, helpers, same_tree, other_tree, marker):
    other = os.path.join(root, "otherpart")
    os.makedirs(os.path.join(other, "guided"))
    with open(os.path.join(other, "guided", "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write('def get_project():\n    return "other"\n')
    seen = []
    out = run_release_cell(content, src, marker, preload_guided_from=other, probe=seen)
    return out + (seen == [False],)


def rr19(root, content, src, helpers, same_tree, other_tree, marker):
    out = run_release_cell(content, src, marker, preload_module=types.ModuleType("guided"))
    return out + (True,)


def rr20(root, content, src, helpers, same_tree, other_tree, marker):
    seen = []
    out_c = run_release_cell(content, os.path.join(root, "missing-repo"), marker)
    seen.append((out_c[1], list(RELEASE_RENDERED)))
    other = os.path.join(root, "otherpart")
    os.makedirs(os.path.join(other, "guided"))
    with open(os.path.join(other, "guided", "__init__.py"), "w", encoding="utf-8") as handle:
        handle.write('def get_project():\n    return "other"\n')
    out_b = run_release_cell(content, src, marker, preload_guided_from=other)
    seen.append((out_b[1], list(RELEASE_RENDERED)))
    run_release_cell(content, src, marker)
    path = os.path.join(release_home(content), "rag", "part5", "README.md")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("edit\n")
    out_a = run_release_cell(content, src, marker)
    seen.append((out_a[1], list(RELEASE_RENDERED)))
    ok = seen == [
        ("C", [RELEASE_PROBLEM_LINE]),
        ("B", [RELEASE_PROBLEM_LINE]),
        ("A", [RELEASE_PROBLEM_LINE]),
    ]
    return "SetupStop", "A", False, ok


def run_release_checks():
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


def check_rs1():
    root = tempfile.mkdtemp(prefix="part5-rs1-")
    content = os.path.join(root, "content")
    os.makedirs(content)
    try:
        src, helpers, _same, _other = make_release_repo(root)
        marker = os.path.join(root, "marker")
        outcome, kind, ran = run_release_cell(
            content, src, marker, rewrite=Path(src).as_uri()
        )
        home = release_home(content)
        shallow = subprocess.run(
            ["git", "-C", home, "rev-parse", "--is-shallow-repository"],
            capture_output=True, text=True,
        ).stdout.strip()
        count = subprocess.run(
            ["git", "-C", home, "rev-list", "--count", "HEAD"],
            capture_output=True, text=True,
        ).stdout.strip()
        head = subprocess.run(
            ["git", "-C", home, "rev-parse", "HEAD"],
            capture_output=True, text=True,
        ).stdout.strip()
        tagged = subprocess.run(
            ["git", "-C", src, "rev-parse", RELEASE_TAG + "^{commit}"],
            capture_output=True, text=True,
        ).stdout.strip()
        source = release_cell3_source()
        ok = (
            outcome == "ok"
            and kind is None
            and not ran
            and shallow == "true"
            and count == "1"
            and head == tagged
            and "from guided import *" in source
        )
        return ok, "shallow %s count %s" % (shallow, count)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def check_helpers_value():
    source = cell_text(load_nb().cells[2])
    match = re.search(r'^HELPERS = "([0-9a-f]{40})"$', source, re.M)
    found = match.group(1) if match else ""
    expected = subprocess.run(
        ["git", "rev-parse", "HEAD:rag/part5/guided"],
        cwd=_repo(),
        capture_output=True,
        text=True,
    ).stdout.strip()
    return found == expected and bool(found), found


def check_readme_release():
    current = (ROOT / "README.md").read_text(encoding="utf-8")
    previous = subprocess.run(
        ["git", "show", RUN1 + ":rag/part5/README.md"],
        cwd=_repo(),
        capture_output=True,
        text=True,
    ).stdout
    old_clone = "git clone https://github.com/aiinpracticehub/try-it-yourself.git"
    expected = previous.replace(old_clone, RELEASE_CLONE)
    marker = "jupyter notebook part5_guided.ipynb\n```\n\nThe notebook's first two steps"
    expected = expected.replace(
        marker,
        "jupyter notebook part5_guided.ipynb\n```\n\n" + RELEASE_DETACHED + "\n\nThe notebook's first two steps",
        1,
    )
    clone_ok = current.count(RELEASE_CLONE) == 2
    paragraph_ok = RELEASE_DETACHED in current
    same_rest = current.replace("\r\n", "\n") == expected.replace("\r\n", "\n")
    return clone_ok and paragraph_ok and same_rest, "clone lines and paragraph"


def _decoded_strings(value):
    found = []
    if isinstance(value, str):
        found.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_decoded_strings(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_decoded_strings(item))
    return found


def scan_recording_payload(payload, serialized):
    """RC2 scan: decoded strings first, then the serialized file. Portable."""
    if not isinstance(payload, dict):
        return False, "schema"
    answers = payload.get("answers")
    if not isinstance(answers, dict):
        return False, "schema"
    for text in _decoded_strings(payload):
        if not isinstance(text, str):
            return False, "type"
        if text.strip() == "":
            return False, "empty"
        for char in text:
            if char in ("\n", "\t"):
                continue
            if ord(char) < 32 or ord(char) == 127:
                return False, "control"
        for name, pattern in SCAN_PATTERNS:
            if pattern.search(text):
                return False, name
    for name, pattern in SCAN_PATTERNS:
        if pattern.search(serialized):
            return False, "serialized " + name
    return True, "pass"


def _recording_schema_ok(payload):
    if list(payload) != ["status", "provider", "model", "date", "answers"]:
        return False
    answers = payload.get("answers")
    if list(answers) != ["recursive-500-0", "fixed-1000-100"]:
        return False
    if payload.get("status") != "RECORDED" or payload.get("provider") != "gemini":
        return False
    if payload.get("date") != "December 20, 2026":
        return False
    for setting in ("recursive-500-0", "fixed-1000-100"):
        texts = answers.get(setting)
        if not isinstance(texts, list) or len(texts) != 3:
            return False
        if any(not isinstance(item, str) or item == "" for item in texts):
            return False
    return True


def check_rc1():
    path = ROOT / "guided" / "recorded_live_run.json"
    raw = path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    expected = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    project_on_path()
    import generation

    os.environ.pop("GEMINI_MODEL", None)
    model_ok = (
        payload.get("model") == generation.model_name("gemini")
        and payload.get("model") == "gemini-3.5-flash-lite"
    )
    ok = raw == expected and _recording_schema_ok(payload) and model_ok
    return ok, "shape"


def check_rc2():
    path = ROOT / "guided" / "recorded_live_run.json"
    raw = path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    committed_ok = _recording_schema_ok(payload)
    scan_ok, scan_detail = scan_recording_payload(payload, raw)
    record("RC2 committed file", "recording scan", committed_ok and scan_ok, scan_detail)

    slash = chr(92)
    windows = "C:" + slash + "Users" + slash + "example" + slash + "notes.txt"
    fixtures = (
        ("RC2 windows path", {"status": "RECORDED", "provider": "gemini", "model": "gemini-3.5-flash-lite", "date": "December 20, 2026", "answers": {"recursive-500-0": [windows, "ok", "ok"], "fixed-1000-100": ["ok", "ok", "ok"]}}, False),
        ("RC2 nul", {"status": "RECORDED", "provider": "gemini", "model": "gemini-3.5-flash-lite", "date": "December 20, 2026", "answers": {"recursive-500-0": ["a\0b", "ok", "ok"], "fixed-1000-100": ["ok", "ok", "ok"]}}, False),
        ("RC2 escape", {"status": "RECORDED", "provider": "gemini", "model": "gemini-3.5-flash-lite", "date": "December 20, 2026", "answers": {"recursive-500-0": ["a\x1bb", "ok", "ok"], "fixed-1000-100": ["ok", "ok", "ok"]}}, False),
        ("RC2 blank", {"status": "RECORDED", "provider": "gemini", "model": "gemini-3.5-flash-lite", "date": "December 20, 2026", "answers": {"recursive-500-0": ["   ", "ok", "ok"], "fixed-1000-100": ["ok", "ok", "ok"]}}, False),
        ("RC2 synthetic AIza", {"status": "RECORDED", "provider": "gemini", "model": "gemini-3.5-flash-lite", "date": "December 20, 2026", "answers": {"recursive-500-0": ["AIza" + ("x" * 24), "ok", "ok"], "fixed-1000-100": ["ok", "ok", "ok"]}}, False),
        ("RC2 newline and tab", {"status": "RECORDED", "provider": "gemini", "model": "gemini-3.5-flash-lite", "date": "December 20, 2026", "answers": {"recursive-500-0": ["line\nand\ttab", "ok", "ok"], "fixed-1000-100": ["ok", "ok", "ok"]}}, True),
    )
    for name, fixture, expect_ok in fixtures:
        serialized = json.dumps(fixture, ensure_ascii=False, indent=2) + "\n"
        ok, detail = scan_recording_payload(fixture, serialized)
        record(name, name, ok is expect_ok, detail)


def check_rc3():
    from fake_provider import StandIn
    import guided.checks as checks
    import guided.live as live
    import guided.setup as setup

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-rc3-")
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
    os.environ.pop("PART5_GUIDED_GETPASS", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    setup.get_project()
    setup.mark_for_tests(fetched=True, ready=True)
    live._PROVIDER = ""
    live._KEY = ""
    shown = []
    live.show_markdown = lambda text, box=shown: box.append(str(text))
    live.show_plain = lambda text, box=shown: box.append(str(text))
    try:
        live.show_recorded_run()
        payload = json.loads((ROOT / "guided" / "recorded_live_run.json").read_text(encoding="utf-8"))
        expected = []
        for setting in ("recursive-500-0", "fixed-1000-100"):
            for index, text in enumerate(payload["answers"][setting], start=1):
                expected.append(
                    "**Recorded** gemini, gemini-3.5-flash-lite, December 20, 2026. "
                    + setting + " " + str(index) + ".\n\n" + text
                )
        expected.append("These answers were recorded earlier. Showing them sent no request to a model. Continue with Part 4.")
        summary = []
        real = checks.show_markdown
        checks.show_markdown = lambda text, box=summary: box.append(text)
        try:
            checks.finish("", "", "")
        finally:
            checks.show_markdown = real
        finish_text = "\n".join(summary)
        events = json.loads((Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8"))
        viewed = [event for event in events if event.get("event") == "recorded_run_viewed"]
        ok = (
            shown == expected
            and len(viewed) == 1
            and len(stand.requests) == 0
            and "You viewed recorded answers. The notebook's attempt record shows no live request for this session." in finish_text
            and "Recorded run viewed: yes" in finish_text
        )
        return ok, "blocks " + str(len(shown) - 1)
    finally:
        stand.close()


def check_e400():
    from fake_provider import StandIn
    import nbformat

    stand = StandIn(["400"]).start()
    session = tempfile.mkdtemp(prefix="part5-e400-")
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.get_project()\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live.route_for_tests(os.environ.get('PART5_GUIDED_TEST_BASE_URL') or 'http://127.0.0.1:9/v1', os.environ['PART5_GUIDED_GETPASS'], ['yes'] * 8)\n"
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = os.environ['PART5_GUIDED_GETPASS']\n"
            "live._CONNECTION = live._connection_record()\n"
            "live.ask_model('Q1', ('recursive', 500, 0), 'because', _timeout=5)\n"
            % str(ROOT)
        )
    ]
    saved = {
        key: os.environ.get(key)
        for key in (
            "PART5_GUIDED_SESSION_DIR",
            "PART5_GUIDED_TEST_BASE_URL",
            "PART5_GUIDED_GETPASS",
            "PART5_GUIDED_CONFIRM",
        )
    }
    os.environ["PART5_GUIDED_SESSION_DIR"] = session
    os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
    os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
    os.environ.pop("PART5_GUIDED_CONFIRM", None)
    details = []
    try:
        execute_indexes(notebook, [0])
        import guided.setup as setup

        setup.show_plain = lambda line, box=details: box.append(line)
        setup.show_details()
        records = setup.read_requests()
        log = (Path(session) / "part5_pilot_log.json").read_text(encoding="utf-8")
        request_blob = (Path(session) / "part5_pilot_requests.json").read_text(encoding="utf-8")
        committed = (ROOT / "part5_guided.ipynb").read_text(encoding="utf-8")
        text = output_text(notebook.cells[0])
        executed = nbformat.writes(notebook)
        blob = text + executed + log + request_blob + "\n".join(details) + committed
        hidden = (FAKE_KEY, "E400MARKER", "API key not valid", "API_KEY_INVALID", "Bearer ")
        leaked = [item for item in hidden if item in blob]
        ok = (
            "the provider reported an error (status 400)" in text
            and "rejected the key" not in text
            and text.count(STOP_LINE["problem"]) == 1
            and len(records) == 1
            and records[0].get("outcome") == "error"
            and records[0].get("status") == 400
            and "text" not in records[0]
            and "Attempts used: 1 of 6. A restart keeps this count. Answers: 0. Failed: 1." in text
            and len(stand.requests) == 1
            and not leaked
        )
        return ok, "status 400"
    finally:
        stand.close()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def check_phase2():
    """Focused rag-v1.3 consent, failure, reset, dotenv and masking checks."""
    from fake_provider import StandIn
    import getpass
    import guided.checks as checks
    import guided.live as live
    import guided.setup as setup
    from guided.setup import GuidedStop

    stand = StandIn(["ok", "401", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part5-phase2-")
    saved = {
        key: os.environ.get(key)
        for key in (
            "PART5_GUIDED_SESSION_DIR",
            "PART5_GUIDED_TEST_BASE_URL",
            "PART5_GUIDED_GETPASS",
            "PART5_GUIDED_CONFIRM",
        )
    }
    real_local = live._local_secret
    real_getpass = getpass.getpass
    lookups = {"n": 0}

    def counting_secret():
        lookups["n"] += 1
        return FAKE_KEY

    try:
        os.environ["PART5_GUIDED_SESSION_DIR"] = session
        os.environ["PART5_GUIDED_TEST_BASE_URL"] = stand.url
        os.environ["PART5_GUIDED_GETPASS"] = FAKE_KEY
        os.environ["PART5_GUIDED_CONFIRM"] = "yes"
        setup.reset_kernel_for_tests()
        setup.mark_for_tests(fetched=True, ready=True)
        project_on_path()
        live.end_connection()
        live.clear_test_route()
        live._chunks_for = lambda qid, setting: [{"id": "return-policy#1", "text": "sample"}]
        live._local_secret = counting_secret

        live.route_for_tests(stand.url, FAKE_KEY, [])
        try:
            live.connect_model("gemini")
            return False, "cancel connect continued"
        except GuidedStop as exc:
            canceled = str(exc)
        if lookups["n"] or live._KEY or live._PROVIDER or len(stand.requests):
            return False, "cancel connect used a key or sent"
        if "Canceled. This step did not ask for your key or connect to a model. Nothing was sent." not in canceled:
            return False, "cancel text"

        live.route_for_tests(stand.url, FAKE_KEY, ["y"])
        try:
            live.connect_model("gemini")
            return False, "y accepted"
        except GuidedStop:
            pass
        if lookups["n"]:
            return False, "y looked up a key"

        def boom(prompt):
            raise KeyboardInterrupt()

        live.clear_test_route()
        getpass.getpass = boom
        try:
            live.connect_model("gemini")
            return False, "interrupt continued"
        except GuidedStop as exc:
            interrupted = str(exc)
        finally:
            getpass.getpass = real_getpass
        if lookups["n"] or "Nothing was sent." not in interrupted:
            return False, "interrupt used a key"

        live.route_for_tests(stand.url, FAKE_KEY, [" Yes "])
        live.connect_model("gemini")
        if live._PROVIDER != "gemini" or lookups["n"]:
            return False, "yes connect"

        live.route_for_tests(stand.url, FAKE_KEY, ["y"])
        refused = _caught_ask(live)
        if len(stand.requests) or "Nothing was sent, and no attempt was used." not in refused:
            return False, "request cancel"

        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        sent = _caught_ask(live)
        if len(stand.requests) != 1 or "No further request was sent" not in sent:
            return False, "yes send"

        live.end_connection()
        stored = _caught_ask(live)
        if len(stand.requests) != 1 or "Nothing was sent this time." not in stored:
            return False, "stored without connection"

        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        _fresh_connection(live)
        failed = _caught_ask(live, ("fixed", 1000, 100))
        if live._KEY or live._PROVIDER or "The connection has ended" not in failed:
            return False, "401 kept the connection"
        blocked = _caught_ask(live, ("fixed", 1000, 100))
        if len(stand.requests) != 2 or "No model is connected" not in blocked:
            return False, "send after 401"

        setup.reset_ready_state()
        live.end_connection()
        try:
            live.ask_model("Q1", ("recursive", 500, 0), "because")
            return False, "reset stayed ready"
        except GuidedStop as exc:
            reset_text = str(exc)
        if "Part 0 is not finished" not in reset_text:
            return False, "reset text"

        setup.mark_for_tests(fetched=True, ready=True)
        live.clear_test_route()
        _fresh_connection(live)
        getpass.getpass = lambda prompt: ""
        try:
            shortcut = _caught_ask(live)
        finally:
            getpass.getpass = real_getpass
        if len(stand.requests) != 2 or "Nothing was sent, and no attempt was used." not in shortcut:
            return False, "environment shortcut sent"

        sys.modules.pop("generation", None)
        prompt = live._system_prompt()
        if not prompt or "generation" in sys.modules:
            return False, "generation imported for the instruction"

        work = checks._work_dir() / "part5"
        work.mkdir(parents=True, exist_ok=True)
        planted = work / ".env"
        planted.write_text("GENERATION_PROVIDER=ollama\n", encoding="utf-8")
        real_has = checks._has_q5
        checks._has_q5 = lambda: True
        try:
            checks.run_project(("recursive", 500, 0))
            return False, ".env start"
        except GuidedStop as exc:
            env_text = str(exc)
        finally:
            checks._has_q5 = real_has
            planted.unlink(missing_ok=True)
        if "was not started" not in env_text:
            return False, ".env text"

        old = "ended-key-9f3c"
        live._KEY = old
        live.end_connection()
        masked = setup.scrub("keep " + old + " hidden")
        if old in masked or "[redacted]" not in masked:
            return False, "ended key visible"
        blob = ""
        for name in ("part5_pilot_log.json", "part5_pilot_requests.json"):
            path = Path(session) / name
            if path.exists():
                blob += path.read_text(encoding="utf-8")
        if "asked" in blob or "confirmed" in blob or old in blob or FAKE_KEY in blob:
            return False, "consent or key written"

        _write_json(
            session,
            "part5_pilot_requests.json",
            [_request_row(number, outcome="error") for number in range(1, 4)],
        )
        live._PROVIDER = "gemini"
        live._KEY = FAKE_KEY
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 4)
        before = len(stand.requests)
        rerun = _caught_ask(live)
        if len(stand.requests) != before or "Skip Step 3.4" not in rerun:
            return False, "W2 zero-answer rerun"
        return True, "consent failure reset dotenv masking"
    finally:
        live._local_secret = real_local
        getpass.getpass = real_getpass
        live.clear_test_route()
        stand.close()
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def check_test_route():
    """The test stand-in accepts this computer only. Registers routes; sends nothing."""
    project_on_path()
    import guided.live as live

    local = (
        "http://127.0.0.1:9/v1",
        "https://127.0.0.1:9/v1",
        "http://localhost:9/v1",
        "https://localhost/v1",
    )
    refused = (
        "http://127.0.0.1.example.invalid/v1",
        "http://localhost.example.invalid/v1",
        "http://localhost@example.invalid/v1",
        "http://127.0.0.1:9@example.invalid/v1",
        "http://127.0.0.10:9/v1",
        "https://example.invalid/v1",
        "http://0.0.0.0:9/v1",
        "ftp://127.0.0.1/v1",
        "127.0.0.1:9/v1",
        "http://[",
        "http://localhost:port/v1",
        "http://127.0.0.1:99999/v1",
        "",
    )
    try:
        for url in refused:
            live.clear_test_route()
            try:
                live.route_for_tests(url, FAKE_KEY, ["yes"])
            except ValueError:
                if live._TEST_ROUTE is not None:
                    return False, "a refused address left a route: " + url
                continue
            return False, "accepted " + url
        answers = ["yes"]
        for url in local:
            live.clear_test_route()
            live.route_for_tests(url, FAKE_KEY, answers)
            if live._TEST_ROUTE != {"url": url, "key": FAKE_KEY, "answers": answers}:
                return False, "local address not stored: " + url
            if live._TEST_ROUTE["answers"] is answers:
                return False, "scripted answers not copied"
        kept = dict(live._TEST_ROUTE)
        try:
            live.route_for_tests(refused[0], FAKE_KEY, ["yes"])
        except ValueError:
            pass
        if live._TEST_ROUTE != kept:
            return False, "a refused address replaced the active route"
        return True, "%d local accepted, %d refused" % (len(local), len(refused))
    finally:
        live.clear_test_route()


# Focused rag-v1.3 correction checks. Each makes its connections with route_for_tests
# and connect_model, uses invented keys, and sends to loopback servers or mocks only.
TAIL_LINE = "To ask for another answer, run this cell again. You decide before each request."
NOT_CONNECTED = "No model is connected"
READER_KEY = "reader-live-key-5b1e"
ANSWER_TEXT = "The context does not contain the answer."


class _Recorder:
    """A loopback server that keeps every header and body. It answers, or redirects."""

    def __init__(self, status=200, location=""):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        requests = self.requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8", "replace")
                requests.append({"path": self.path, "headers": str(self.headers), "body": body,
                                 "authorization": self.headers.get("Authorization", "")})
                data = b""
                if status == 200:
                    reply = {"choices": [{"message": {"content": ANSWER_TEXT}}]}
                    data = json.dumps(reply).encode("utf-8")
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST

            def log_message(self, fmt, *args):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d/v1" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _Focus:
    """A ready helper session with captured output. Everything it changes is put back."""

    MODULES = ("google", "google.colab", "google.colab.userdata", "generation")

    def __enter__(self):
        import getpass

        import guided.live as live
        import guided.setup as setup

        self.live, self.setup, self.shown = live, setup, []
        self._env = dict(os.environ)
        self._getpass = getpass.getpass
        self._modules = {name: sys.modules.get(name) for name in self.MODULES}
        self._path = list(sys.path)
        self._live = dict(vars(live))
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            os.environ.pop(name, None)
        project_on_path()
        self.session()
        show = lambda text, box=self.shown: box.append(str(text))
        live.show_plain = live.show_markdown = show
        live._chunks_for = lambda qid, setting: [{"id": "return-policy#1", "text": "sample"}]
        return self

    def session(self):
        """A new, ready session folder with no connection and no test route."""
        os.environ["PART5_GUIDED_SESSION_DIR"] = tempfile.mkdtemp(prefix="part5-focus-")
        self.setup.reset_kernel_for_tests()
        self.setup.mark_for_tests(fetched=True, ready=True)
        self.live.clear_test_route()
        self.live.end_connection()
        del self.shown[:]

    def typing(self, *steps):
        """Stand in for hidden input. A step is text, an exception, or a callable."""
        import getpass

        queue, labels = list(steps), []

        def read(label="", *args, **kwargs):
            labels.append(label)
            step = queue.pop(0) if queue else ""
            if isinstance(step, BaseException):
                raise step
            return step() if callable(step) else step

        getpass.getpass = read
        return labels

    def echo_fallback(self, reads):
        """What getpass does when it cannot hide input: warn, then read visibly."""
        import getpass
        import warnings

        def step():
            warnings.warn("cannot hide input", getpass.GetPassWarning)
            reads.append("read visibly")
            return "yes"

        return step

    def connect_test(self, url, *answers, provider="gemini"):
        self.live.route_for_tests(url, FAKE_KEY, ["yes"] + list(answers))
        self.live.connect_model(provider)

    def connect_live(self, provider="gemini"):
        self.typing("yes", READER_KEY)
        self.live.connect_model(provider)

    def connected(self):
        return bool(self.live._PROVIDER or self.live._KEY)

    def ask(self, setting=("recursive", 500, 0)):
        """The stop message, or an empty string when the step ran to its end."""
        from guided.setup import GuidedStop

        try:
            self.live.ask_model("Q1", setting, "because", _timeout=5)
        except GuidedStop as exc:
            return str(exc)
        return ""

    def spy_send(self):
        """Replace the send, so a wrong send is counted and nothing leaves this computer."""
        sent = []

        def send(*args, **kwargs):
            sent.append(args)
            return "spy answer"

        self.live._send = send
        return sent

    def __exit__(self, *exc):
        import getpass

        getpass.getpass = self._getpass
        self.live.clear_test_route()
        self.live.end_connection()
        for name in ("show_plain", "show_markdown", "_chunks_for", "_send", "_local_secret",
                     "log_event", "write_requests"):
            setattr(self.live, name, self._live[name])
        for name, module in self._modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        sys.path[:] = self._path
        os.environ.clear()
        os.environ.update(self._env)
        return False


def _stops(fn, *args):
    from guided.setup import GuidedStop

    try:
        fn(*args)
    except GuidedStop as exc:
        return str(exc)
    return ""


def check_route_rules():
    """One strict predicate for a test address. A refusal changes nothing."""
    slash = chr(92)
    accepted = (
        ("  http://127.0.0.1:65535/v1  ", "http://127.0.0.1:65535/v1"),
        ("HTTP://LocalHost/v1", "HTTP://LocalHost/v1"),
        ("http://127.0.0.1", "http://127.0.0.1"),
        ("http://localhost:1/v1/", "http://localhost:1/v1/"),
    )
    refused = (
        "http://127.0.0.1:0/v1",
        "http://127.0.0.1:65536/v1",
        "http://127.0.0.1:/v1",
        "http://user@127.0.0.1:9/v1",
        "http://user:word@localhost/v1",
        "http://example.invalid" + slash + "@127.0.0.1/v1",
        "http://127.0.0.1" + slash + "@example.invalid/v1",
        "http://127.0.0.1:9" + slash + "v1",
        "http://127.0.0.1:9/v1?next=1",
        "http://127.0.0.1:9/v1#part",
        "http://127.0.0.1:9/v 1",
        "http://127.0.0.1:9/v1\t/x",
        "http://local\nhost:9/v1",
        "http://127.1:9/v1",
        "http://[::1]:9/v1",
        "http://localhost.:9/v1",
    )
    with _Focus() as focus:
        live = focus.live
        for given, stored in accepted:
            live.route_for_tests(given, FAKE_KEY, ("yes", "no"))
            if live._TEST_ROUTE != {"url": stored, "key": FAKE_KEY, "answers": ["yes", "no"]}:
                return False, "accepted address not stored: " + given
        stand = _Recorder()
        try:
            focus.session()
            focus.connect_test(stand.url, "yes")
            route = dict(live._TEST_ROUTE, answers=list(live._TEST_ROUTE["answers"]))
            bad = [(url, FAKE_KEY, ["no"]) for url in refused]
            bad += [(stand.url, "abc", ["no"]), (stand.url, "", ["no"]), (stand.url, FAKE_KEY, "no")]
            for url, key, answers in bad:
                try:
                    live.route_for_tests(url, key, answers)
                except ValueError:
                    pass
                else:
                    return False, "accepted " + repr((url, key, answers))
                if live._TEST_ROUTE != route or live._PROVIDER != "gemini" or live._KEY != FAKE_KEY:
                    return False, "a refusal changed state: " + repr(url)
            focus.ask()
            if len(stand.requests) != 1:
                return False, "the kept connection did not send once"
        finally:
            stand.close()
    return True, "%d accepted, %d refused, state kept" % (len(accepted), len(bad))


def check_mode_separation():
    """Test and live state never share a connection, a key or a destination."""
    stand = _Recorder()
    other = _Recorder()
    try:
        with _Focus() as focus:
            live = focus.live
            real_send = live._send
            sent = focus.spy_send()
            # Live to test: the reader key must not survive the new route.
            focus.connect_live()
            live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
            if focus.connected():
                return False, "live connection survived a new test route"
            if NOT_CONNECTED not in focus.ask() or sent:
                return False, "sent after live to test"
            # Test to live: the test connection must not reach a provider.
            focus.session()
            focus.connect_test(stand.url)
            live.clear_test_route()
            focus.typing("yes")
            if focus.connected() or NOT_CONNECTED not in focus.ask() or sent:
                return False, "test connection survived clearing the route"
            # Same fixture keeps the test connection, a different one ends it.
            focus.session()
            focus.connect_test(stand.url)
            live.route_for_tests(stand.url, FAKE_KEY, ["no"])
            if live._PROVIDER != "gemini":
                return False, "replenished answers ended the same test connection"
            for url, key in ((stand.url, "fixture-key-other"), (other.url, FAKE_KEY)):
                focus.session()
                focus.connect_test(stand.url)
                live.route_for_tests(url, key, ["yes"])
                if focus.connected() or NOT_CONNECTED not in focus.ask() or sent:
                    return False, "connection survived a changed route or key"
            # A state no connect made is not a connection, even on the same route.
            focus.session()
            live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
            live._PROVIDER, live._KEY = "gemini", READER_KEY
            live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
            if focus.connected() or NOT_CONNECTED not in focus.ask() or sent:
                return False, "replenished answers reused a connection with no test record"
            # A route that became invalid is refused again at send, with no attempt.
            focus.session()
            focus.connect_test(stand.url, "yes")
            live._TEST_ROUTE["url"] = "http://example.invalid/v1"
            record = getattr(live, "_CONNECTION", None)
            if record is not None:
                record["url"] = live._TEST_ROUTE["url"]
            if NOT_CONNECTED not in focus.ask() or sent or focus.setup.read_requests() or focus.connected():
                return False, "an invalid route was not stopped at send"

            # Simulated Colab with reader secrets everywhere: none reaches the stand-in.
            live._send = real_send
            focus.session()
            looked = []
            userdata = types.ModuleType("google.colab.userdata")
            userdata.get = lambda name: looked.append(name) or "reader-colab-secret-7c2"
            colab = types.ModuleType("google.colab")
            colab.userdata = userdata
            google = types.ModuleType("google")
            google.colab = colab
            sys.modules.update({"google": google, "google.colab": colab, "google.colab.userdata": userdata})
            live._local_secret = lambda: looked.append("local prompt") or "reader-typed-7c2"
            os.environ.update({
                "GEMINI_API_KEY": "reader-env-gemini-7c2",
                "OPENAI_API_KEY": "reader-env-openai-7c2",
                "OPENAI_ADMIN_KEY": "reader-env-admin-7c2",
                "OPENAI_BASE_URL": other.url,
                "OPENAI_ORG_ID": "reader-env-org-7c2",
                "OPENAI_PROJECT_ID": "reader-env-project-7c2",
                "OPENAI_CUSTOM_HEADERS": "Authorization: Bearer reader-env-header-7c2\nX-Reader: reader-env-extra-7c2",
                "HTTP_PROXY": other.url[:-3],
            })
            for name in ("NO_PROXY", "no_proxy"):
                os.environ.pop(name, None)
            before = len(stand.requests)
            focus.connect_test(stand.url, "yes", "no")
            focus.ask()
            got = stand.requests[before:]
            blob = "".join(item["headers"] + item["body"] for item in got + other.requests)
            if len(got) != 1 or other.requests or looked:
                return False, "stand-in %d, elsewhere %d, secret lookups %d" % (len(got), len(other.requests), len(looked))
            if got[0]["authorization"] != "Bearer " + FAKE_KEY or "reader-" in blob:
                return False, "a reader secret reached the stand-in"
            if os.environ.get("OPENAI_ORG_ID") != "reader-env-org-7c2" or "OPENAI_CUSTOM_HEADERS" not in os.environ:
                return False, "environment not restored"
    finally:
        stand.close()
        other.close()
    return True, "modes, routes, keys and simulated Colab stay apart"


def check_consent_bound():
    """One yes sends one request, to what it named. Live addresses are fixed."""
    import openai

    stand = _Recorder()
    try:
        with _Focus() as focus:
            live = focus.live

            def reconnect():
                live.end_connection()
                focus.typing("yes")
                live.connect_model("gemini")

            changes = {
                "another test key": lambda: live.route_for_tests(stand.url, "fixture-key-other", None),
                "route cleared": live.clear_test_route,
                "provider": lambda: setattr(live, "_PROVIDER", "openai"),
                "model": lambda: os.environ.__setitem__("GEMINI_MODEL", "changed-model"),
                "reconnected": reconnect,
            }
            for name, change in changes.items():
                focus.session()
                os.environ.pop("GEMINI_MODEL", None)
                live.route_for_tests(stand.url, FAKE_KEY, None)
                focus.typing("yes")
                live.connect_model("gemini")

                def agree(change=change):
                    change()
                    return "yes"

                focus.typing(agree)
                message = focus.ask()
                if stand.requests or focus.setup.read_requests() or focus.connected() or NOT_CONNECTED not in message:
                    return False, "a yes carried over after: " + name

            # Live addresses for every provider, with a fake client.
            import generation

            urls = {
                "openai": "https://api.openai.com/v1",
                "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
                "ollama": "http://localhost:11434/v1",
            }
            real_client = openai.OpenAI
            made = []

            class Fake:
                def __init__(self, **kwargs):
                    self.kwargs, self.calls = kwargs, []
                    made.append(self)
                    self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

                def create(self, **kwargs):
                    self.calls.append(kwargs)
                    message = types.SimpleNamespace(content="fake answer")
                    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])

            openai.OpenAI = Fake
            try:
                for provider, url in urls.items():
                    focus.session()
                    os.environ["OPENAI_BASE_URL"] = stand.url
                    del made[:]
                    focus.typing("yes", READER_KEY)
                    live.connect_model(provider)
                    model = generation.model_name(provider)
                    focus.typing("yes", "")
                    focus.ask()
                    if len(made) != 1 or len(made[0].calls) != 1:
                        return False, provider + ": not one request"
                    kwargs = made[0].kwargs
                    client = kwargs.get("http_client")
                    wanted_key = "ollama" if provider == "ollama" else READER_KEY
                    if (kwargs.get("base_url") != url or kwargs.get("api_key") != wanted_key
                            or kwargs.get("max_retries") != 0 or made[0].calls[0].get("model") != model):
                        return False, provider + ": wrong destination, key, retries or model"
                    if client is None or client.follow_redirects or not client.is_closed:
                        return False, provider + ": redirects followed or client left open"
            finally:
                openai.OpenAI = real_client

            # A redirect from a live address: a mock transport sees one request only.
            import httpx2

            real_http = openai.DefaultHttpxClient
            seen = []

            def redirect(request):
                seen.append(str(request.url))
                return httpx2.Response(307, headers={"Location": "https://elsewhere.invalid/v1/chat/completions"})

            openai.DefaultHttpxClient = lambda **kwargs: real_http(transport=httpx2.MockTransport(redirect), **kwargs)
            try:
                for provider, url in urls.items():
                    focus.session()
                    del seen[:]
                    focus.typing("yes", READER_KEY)
                    live.connect_model(provider)
                    focus.typing("yes")
                    message = focus.ask()
                    if seen != [url.rstrip("/") + "/chat/completions"] or focus.connected():
                        return False, provider + ": redirect reached " + " ".join(seen)
                    if "the request failed. It used one of your attempts" not in message:
                        return False, provider + ": redirect message"
            finally:
                openai.DefaultHttpxClient = real_http

        # A real redirect on this computer, followed by nothing.
        with _Focus() as focus:
            for status in (301, 302, 303, 307, 308):
                target = _Recorder()
                first = _Recorder(status, target.url + "/chat/completions")
                try:
                    focus.session()
                    focus.connect_test(first.url, "yes", "yes")
                    message = focus.ask()
                    again = focus.ask()
                    records = focus.setup.read_requests()
                finally:
                    first.close()
                    target.close()
                if target.requests or len(first.requests) != 1 or focus.connected():
                    return False, "%d was followed or resent" % status
                if (len(records) != 1 or records[0].get("outcome") != "error"
                        or "the request failed" not in message or NOT_CONNECTED not in again):
                    return False, "%d was not a failed attempt" % status

        # The import of generation leaves dotenv loading as it found it.
        with _Focus() as focus:
            folder = Path(tempfile.mkdtemp(prefix="part5-dotenv-"))
            source = ROOT / ".source" / "rag-in-practice-samples" / "part5" / "generation.py"
            shutil.copy(source, folder / "generation.py")
            (folder / ".env").write_text("GEMINI_MODEL=model-from-env-file\n", encoding="utf-8")
            sys.path.insert(0, str(folder))
            for previous in (None, "kept-value"):
                os.environ.pop("GEMINI_MODEL", None)
                os.environ.pop("PYTHON_DOTENV_DISABLED", None)
                if previous is not None:
                    os.environ["PYTHON_DOTENV_DISABLED"] = previous
                sys.modules.pop("generation", None)
                module = focus.live._import_generation()
                if Path(module.__file__).resolve().parent != folder.resolve():
                    return False, "the disposable generation.py was not imported"
                if "GEMINI_MODEL" in os.environ or os.environ.get("PYTHON_DOTENV_DISABLED") != previous:
                    return False, ".env loaded or setting not restored"
            shutil.rmtree(folder, ignore_errors=True)
    finally:
        stand.close()
    return True, "consent bound, fixed addresses, no redirects"


def check_hidden_input():
    """Input that cannot be hidden, or is canceled, never counts as yes or as a key."""
    import warnings

    stand = _Recorder()
    try:
        with _Focus() as focus:
            live, reads = focus.live, []
            filters = list(warnings.filters)
            cases = (
                (focus.echo_fallback(reads), False), (EOFError(), False), (KeyboardInterrupt(), False),
                (OSError(), False), ("", False), ("y", False), ("yes please", False), ("  YeS ", True),
            )
            for step, expected in cases:
                focus.typing(step)
                if live.confirm("Question", "Instruction") is not expected:
                    return False, "confirm gave %s for %r" % (not expected, step)
            if reads or warnings.filters != filters:
                return False, "visible input was read or the warning filters changed"
            for step in (focus.echo_fallback(reads), EOFError(), KeyboardInterrupt(), OSError(), ""):
                focus.session()
                focus.connect_live()
                focus.typing("yes", step)
                message = _stops(live.connect_model, "gemini")
                if "No key was entered." not in message or focus.connected():
                    return False, "key entry %r left %r" % (step, message)
            if reads or focus.setup.read_requests():
                return False, "a key was read visibly or an attempt used"
            focus.session()
            live.route_for_tests(stand.url, FAKE_KEY, None)
            focus.typing("yes")
            live.connect_model("gemini")
            for step in (focus.echo_fallback(reads), EOFError(), KeyboardInterrupt(), "", "y"):
                focus.typing(step)
                if "Nothing was sent, and no attempt was used." not in focus.ask():
                    return False, "send after %r" % (step,)
            if reads or stand.requests or focus.setup.read_requests():
                return False, "canceled send used input, sent or counted"
    finally:
        stand.close()
    return True, "warning, errors and cancel are refusals"


def check_connect_cleanup():
    """A failure after the key is obtained leaves no key or provider behind."""
    stand = _Recorder()
    try:
        with _Focus() as focus:
            live, setup = focus.live, focus.setup
            real_log, real_show, real_write = live.log_event, live.show_plain, live.write_requests
            for where in ("logging", "display"):
                for error in (OSError, KeyboardInterrupt):
                    for mode in ("test", "live"):
                        focus.session()
                        live.log_event, live.show_plain = real_log, real_show

                        def failing_log(kind, error=error, **fields):
                            if kind == "connect":
                                raise error()
                            return real_log(kind, **fields)

                        def failing_show(text, error=error):
                            if str(text).startswith("Key found"):
                                raise error()
                            real_show(text)

                        if where == "logging":
                            live.log_event = failing_log
                        else:
                            live.show_plain = failing_show
                        key = FAKE_KEY if mode == "test" else READER_KEY
                        try:
                            if mode == "test":
                                focus.connect_test(stand.url)
                            else:
                                focus.connect_live()
                        except error:
                            pass
                        else:
                            return False, where + " failure was swallowed"
                        if focus.connected() or key in setup.scrub("x " + key + " y"):
                            return False, "%s %s %s left a key or unmasked it" % (mode, where, error.__name__)
            live.log_event, live.show_plain = real_log, real_show

            # Recording a failed request fails too.
            refusing = _Recorder(401)
            try:
                def failing_write(records):
                    if records and records[-1].get("outcome") == "error":
                        raise OSError("disk")
                    real_write(records)

                def failing_log(kind, **fields):
                    if kind == "request":
                        raise KeyboardInterrupt()
                    return real_log(kind, **fields)

                for name, broken, error in (("write_requests", failing_write, OSError),
                                            ("log_event", failing_log, KeyboardInterrupt)):
                    focus.session()
                    live.write_requests, live.log_event = real_write, real_log
                    focus.connect_test(refusing.url, "yes")
                    setattr(live, name, broken)
                    try:
                        live.ask_model("Q1", ("recursive", 500, 0), "because", 5)
                    except error as exc:
                        if exc.__context__ is not None or exc.__cause__ is not None:
                            return False, "the provider failure travels with the error"
                    else:
                        return False, "a failed record was swallowed"
                    if focus.connected() or len(setup.read_requests()) != 1:
                        return False, "failed record left a connection or lost the attempt"
            finally:
                refusing.close()
            live.write_requests, live.log_event = real_write, real_log

            # Both setup resets end the connection, and a new connect works.
            for reset in (setup.reset_setup_state, setup.reset_ready_state):
                focus.session()
                focus.connect_test(stand.url)
                reset()
                if focus.connected():
                    return False, reset.__name__ + " kept the connection"
            setup.mark_for_tests(fetched=True, ready=True)
            focus.connect_test(stand.url, "yes", "no")
            focus.ask()
            if [item.get("outcome") for item in setup.read_requests()] != ["ok"]:
                return False, "reconnect did not send"
    finally:
        stand.close()
    return True, "no key left, failures propagate, resets disconnect"


def check_answers_once():
    """Each new answer appears once, before the next question, also when a send fails."""
    from fake_provider import StandIn

    stand = StandIn(["ok", "500"]).start()
    try:
        with _Focus() as focus:
            focus.connect_test(stand.url, "yes", "yes")
            del focus.shown[:]
            focus.ask()
            answers = [i for i, text in enumerate(focus.shown) if ANSWER_TEXT in text]
            questions = [i for i, text in enumerate(focus.shown) if text.startswith("Send one request")]
            if len(answers) != 1 or len(questions) != 2 or not questions[0] < answers[0] < questions[1]:
                return False, "answers at %s, questions at %s" % (answers, questions)
            del focus.shown[:]
            message = focus.ask()
            again = [text for text in focus.shown if ANSWER_TEXT in text]
            if len(again) != 1 or "Nothing was sent this time." not in again[0]:
                return False, "stored answer not replayed once"
            if "No model is connected, so no new request was sent." not in message or len(stand.requests) != 2:
                return False, "replay sent or lost its stop"
    finally:
        stand.close()
    return True, "one display, stored replay kept"


def check_cancel_tail():
    """A later canceled send keeps the answers and ends with the approved tail."""
    stand = _Recorder()
    try:
        with _Focus() as focus:
            live = focus.live
            start = "No further request was sent, and no attempt was used for it. "
            focus.connect_test(stand.url, "yes", "no")
            message = focus.ask()
            if not message.endswith(start + TAIL_LINE):
                return False, "tail: " + message
            focus.session()
            live.route_for_tests(stand.url, FAKE_KEY, None)
            focus.typing("yes")
            live.connect_model("gemini")
            focus.typing("yes", focus.echo_fallback([]))
            del focus.shown[:]
            message = focus.ask()
            records = focus.setup.read_requests()
            if not message.endswith(start + TAIL_LINE) or [item.get("outcome") for item in records] != ["ok"]:
                return False, "unavailable input after an answer: " + message
            if sum(ANSWER_TEXT in text for text in focus.shown) != 1:
                return False, "the retained answer was not shown once"
            focus.session()
            focus.connect_test(stand.url, "no")
            message = focus.ask()
            if not message.endswith("Nothing was sent, and no attempt was used. To be asked again, run this cell again."):
                return False, "zero-answer cancel changed: " + message
    finally:
        stand.close()
    return True, "tail, counts and retained answer"


def check_cell3_ownership():
    """Step 0.1 resets this release's Part 5 helpers and never calls anyone else's."""
    guard = cell_text(load_nb().cells[2]).split('RELEASE = "rag-v1.3"')[0]
    # Colab's folder under this computer's own root: /content/... on Linux and macOS, and a drive path
    # on Windows, where Python 3.13 no longer counts "/content/..." as absolute.
    release = os.path.join(ROOT.anchor, "content", "try-it-yourself-rag-v1.3", "rag", "part5", "guided")
    here = str(ROOT / "guided")
    elsewhere = str(Path(tempfile.mkdtemp(prefix="part5-own-")) / "rag" / "part5" / "guided")
    names = ("guided.setup", "guided.live", "google.colab")
    saved = {name: sys.modules.get(name) for name in names}
    cwd = os.getcwd()

    def run(colab, setup_folder, live_folder):
        called = []
        for name, folder, reset in (("guided.setup", setup_folder, "reset_setup_state"),
                                    ("guided.live", live_folder, "end_connection")):
            module = types.ModuleType(name)
            if folder:
                module.__file__ = os.path.join(folder, name.split(".")[1] + ".py")
            setattr(module, reset, lambda reset=reset, box=called: box.append(reset))
            sys.modules[name] = module
        if colab:
            sys.modules["google.colab"] = types.ModuleType("google.colab")
        else:
            sys.modules.pop("google.colab", None)
        exec(compile(guard, "cell3-guard", "exec"), {"__name__": "__cell__"})
        return called

    both = ["reset_setup_state", "end_connection"]
    cases = (
        ("local, own", False, here, here, both),
        ("colab, this release", True, release, release, both),
        ("local, another folder", False, elsewhere, elsewhere, []),
        ("local, another part", False, str(ROOT.parent / "part2" / "guided"), None, []),
        ("colab, another part", True, release.replace("part5", "part2"), release.replace("part5", "part2"), []),
        ("colab, another release", True, release.replace("v1.3", "v1.2"), release.replace("v1.3", "v1.2"), []),
        ("colab, not the release folder", True, here, here, []),
        ("own setup, other live", False, here, elsewhere, ["reset_setup_state"]),
        ("no module file", False, None, None, []),
        # Resolves to the own folder from here, but is not absolute, so it must not be called.
        ("local, relative path to own files", False, "guided", "guided", []),
    )
    try:
        os.chdir(ROOT)
        for label, colab, setup_folder, live_folder, expected in cases:
            found = run(colab, setup_folder, live_folder)
            if found != expected:
                return False, "%s called %s" % (label, found)
    finally:
        os.chdir(cwd)
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    # The setup resets do not call a connection that another exercise holds.
    import guided.setup as setup

    called = []
    stranger = types.ModuleType("guided.live")
    stranger.__file__ = os.path.join(elsewhere, "live.py")
    stranger.end_connection = lambda: called.append("end_connection")
    kept = sys.modules.get("guided.live")
    state = (setup._fetched, setup._ready)
    sys.modules["guided.live"] = stranger
    try:
        setup.reset_setup_state()
        setup.reset_ready_state()
    finally:
        setup._fetched, setup._ready = state
        if kept is None:
            sys.modules.pop("guided.live", None)
        else:
            sys.modules["guided.live"] = kept
    if called:
        return False, "a reset called another exercise's connection"
    failures, runs = _complete_cell_cases()
    if failures:
        return False, "%d of %d complete-cell cases: %s" % (len(failures), runs, "; ".join(failures))
    return True, "%d guard cases, %d complete-cell and direct-entry cases" % (len(cases), runs)


HELPER_CALLS = (
    "reset_setup_state", "reset_ready_state", "end_connection", "get_project",
    "show_requirements", "install_requirements", "require_ready",
)


class _Offline:
    """Run the complete setup cells with no network, no git, no pip and no kernel.

    Sentinel modules stand for another exercise's helpers and count every call.
    """

    def __init__(self):
        self.foreign_calls = []
        self.commands = []
        self.connections = []
        self.shown = []
        self.namespace = {}

    def __enter__(self):
        import importlib.metadata
        import socket
        import warnings

        self._env = dict(os.environ)
        self._cwd = os.getcwd()
        self._path = list(sys.path)
        self._modules = {
            name: module for name, module in sys.modules.items()
            if name == "guided" or name.startswith("guided.")
        }
        self._other = {
            name: sys.modules.get(name)
            for name in ("subprocess", "google", "google.colab", "IPython.display")
        }
        self._version = importlib.metadata.version
        self._connect = (socket.socket.connect, socket.socket.connect_ex)
        self._warnings = warnings.catch_warnings()
        self._warnings.__enter__()
        self.folder = Path(tempfile.mkdtemp(prefix="part5-own-"))
        self.marker = self.folder / "imported.txt"

        fake = types.ModuleType("subprocess")
        fake.run = self._command
        sys.modules["subprocess"] = fake
        display = types.ModuleType("IPython.display")
        display.Markdown = lambda text: text
        display.display = self.shown.append
        sys.modules["IPython.display"] = display
        real = self._version
        importlib.metadata.version = lambda name: (
            "offline" if name in ("model2vec", "numpy", "openai", "python-dotenv") else real(name)
        )

        def refused(sock, address, box=self.connections):
            box.append(str(address))
            raise OSError("offline")

        socket.socket.connect = socket.socket.connect_ex = refused
        return self

    def __exit__(self, *exc):
        import importlib.metadata
        import socket

        self._drop_helpers()
        sys.modules.update(self._modules)
        for name, module in self._other.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        importlib.metadata.version = self._version
        socket.socket.connect, socket.socket.connect_ex = self._connect
        self._warnings.__exit__(*exc)
        os.chdir(self._cwd)
        sys.path[:] = self._path
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.folder, ignore_errors=True)
        return False

    def _drop_helpers(self):
        for name in list(sys.modules):
            if name == "guided" or name.startswith("guided."):
                del sys.modules[name]

    def _command(self, args, *unused, **kwargs):
        """git and pip stand-in. Nothing runs."""
        words = [str(word) for word in args]
        self.commands.append(words)
        out = ""
        if "ls-remote" in words:
            out = "" if self.unreachable else "1" * 40 + "\trefs/tags/" + RELEASE_TAG
        elif "rev-parse" in words:
            if "--short" in words:
                out = "1111111"
            elif words[-1].startswith("HEAD:"):
                out = re.search(r'^HELPERS = "([0-9a-f]{40}|__HELPERS__)"$', self.source(2), re.M).group(1)
            elif ".source" in " ".join(words):
                out = SOURCE
            else:
                out = "1" * 40
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

    def reset(self, colab=False, cwd=None):
        """A new kernel: no helpers loaded, only the chosen folder's helpers on the path."""
        import importlib

        self._drop_helpers()
        for name in ("google", "google.colab"):
            sys.modules.pop(name, None)
        if colab:
            sys.modules["google"] = types.ModuleType("google")
            sys.modules["google.colab"] = types.ModuleType("google.colab")
        here = os.path.normcase(str(ROOT))
        sys.path[:] = [item for item in self._path if os.path.normcase(os.path.abspath(item or ".")) != here]
        if not colab:
            sys.path.insert(0, str(cwd or ROOT))
        os.chdir(cwd or (self.folder if colab else ROOT))
        os.environ["PART5_GUIDED_SESSION_DIR"] = tempfile.mkdtemp(dir=self.folder)
        importlib.invalidate_caches()
        del self.foreign_calls[:], self.commands[:], self.connections[:], self.shown[:]
        if self.marker.exists():
            self.marker.unlink()
        self.colab, self.unreachable, self.namespace = colab, False, {"__name__": "__cell__"}

    def source(self, index):
        text = cell_text(load_nb().cells[index])
        here = ROOT.parents[1].as_posix()
        text = text.replace('"/content/try-it-yourself-" + RELEASE\n', '"%s"\n' % here)
        return text.replace("/content/try-it-yourself-" + RELEASE_TAG, here)

    def run(self, index):
        """The exception type name of a complete cell, or "ok"."""
        try:
            exec(compile(self.source(index), "cell%d" % (index + 1), "exec"), self.namespace)
        except Exception as exc:
            return type(exc).__name__
        return "ok"

    def count(self, word):
        return sum(1 for words in self.commands if word in words)

    def sentinel(self, name, folder=None):
        """A loaded module of another exercise. Every helper call on it is counted."""
        folder = Path(folder or self.folder / "other" / "guided")
        leaf = name.partition(".")[2] or "__init__"
        module = types.ModuleType(name)
        module.__file__ = str(folder / (leaf + ".py"))
        if name == "guided":
            module.__path__ = [str(folder)]
            module.__all__ = []
        for call in HELPER_CALLS:
            setattr(module, call, lambda *a, call=call, **k: self.foreign_calls.append(name + "." + call))
        return module

    def on_disk(self, folder):
        """Another exercise's helpers on disk. Importing any of them leaves a mark."""
        package = Path(folder) / "guided"
        package.mkdir(parents=True)
        body = "open(%r, 'a').write('imported')\n" % str(self.marker)
        for leaf in ("__init__", "setup", "live", "checks", "show"):
            (package / (leaf + ".py")).write_text(body, encoding="utf-8")
        return package

    def load_own(self):
        import importlib

        if self.colab:
            sys.path.insert(0, str(ROOT))  # as a finished Step 0.1 leaves it
        for name in ("guided", "guided.setup", "guided.live", "guided.checks"):
            importlib.import_module(name)
        return sys.modules["guided"], sys.modules["guided.setup"], sys.modules["guided.live"]

    def helpers_loaded(self):
        return {name: module for name, module in sys.modules.items()
                if name == "guided" or name.startswith("guided.")}

    def quiet(self):
        """Nothing foreign ran, and nothing was installed, fetched or sent."""
        return (not self.foreign_calls and not self.marker.exists() and not self.connections
                and not self.count("pip") and not self.count("clone") and not self.count("fetch"))


def _complete_cell_cases():
    from importlib.machinery import ModuleSpec

    failures, runs = [], []

    def check(label, ok, detail=""):
        runs.append(label)
        if not ok:
            failures.append(label + (" (" + detail + ")" if detail else ""))

    def state(box, outcomes):
        return "%s foreign=%d imported=%s pip=%d" % (
            "/".join(outcomes), len(box.foreign_calls), box.marker.exists(), box.count("pip"))

    with _Offline() as box:
        # A clean start and a rerun, local and simulated Colab.
        for colab in (False, True):
            where = "colab" if colab else "local"
            box.reset(colab=colab)
            for attempt in ("clean start", "rerun"):
                del box.commands[:]
                outcomes = [box.run(2), box.run(4)]
                check("%s %s" % (where, attempt),
                      outcomes == ["ok", "ok"] and box.count("pip") == 2 and not box.foreign_calls
                      and not box.connections and not box.count("clone"), state(box, outcomes))

        # Stale names in the notebook do not survive a valid run.
        box.reset()
        stale = box.sentinel("guided")
        for name in HELPER_CALLS + ("require_part5_helpers", "reset_part5_helpers"):
            box.namespace[name] = getattr(stale, name, lambda *a, **k: box.foreign_calls.append("stale"))
        outcomes = [box.run(2), box.run(4)]
        check("stale globals", outcomes == ["ok", "ok"] and not box.foreign_calls, state(box, outcomes))

        def refused(label, colab, arrange, cwd=None, message="", keeps_connection=None):
            """Step 0.1 stops, Step 0.2 then stops too, and nothing else happens."""
            box.reset(colab=colab, cwd=cwd)
            own_live = arrange()
            before = box.helpers_loaded()
            outcomes = [box.run(2)]
            stopped_text = " ".join(box.shown)
            outcomes.append(box.run(4))
            after = box.helpers_loaded()
            ok = outcomes == ["SetupStop", "SetupStop"] and box.quiet() and message in stopped_text
            ok = ok and all(after.get(name) is module for name, module in before.items())
            if own_live is not None:
                ok = ok and own_live._KEY == ""
            check(("colab " if colab else "local ") + label, ok, state(box, outcomes))

        def arrange_foreign():
            for name in ("guided", "guided.setup", "guided.live"):
                sys.modules[name] = box.sentinel(name)

        def mixed(change):
            def arrange():
                parent, setup, live = box.load_own()
                live._KEY = FAKE_KEY
                change(parent, setup, live)
                return live
            return arrange

        def replace_child(name):
            def change(parent, setup, live):
                sys.modules["guided." + name] = box.sentinel("guided." + name)
            return change

        def parent_attribute(parent, setup, live):
            parent.checks = box.sentinel("guided.checks")

        def extra_child(parent, setup, live):
            sys.modules["guided.extra"] = box.sentinel("guided.extra")

        def file_of(value):
            def change(parent, setup, live):
                module = box.sentinel("guided.checks")
                if value is None:
                    del module.__file__
                else:
                    module.__file__ = value
                sys.modules["guided.checks"] = parent.checks = module
            return change

        def spec_of(origin):
            def change(parent, setup, live):
                checks = sys.modules["guided.checks"]
                checks.__spec__ = ModuleSpec("guided.checks", None, origin=origin)
            return change

        def second_path(parent, setup, live):
            parent.__path__.append(str(box.folder / "other" / "guided"))

        def blocked_parent():
            sys.modules["guided"] = None

        other_checkout = box.folder / "checkout" / "rag" / "part5" / "guided"

        def loaded_elsewhere():
            for name in ("guided", "guided.setup", "guided.live"):
                sys.modules[name] = box.sentinel(name, other_checkout)

        def resolved_elsewhere():
            sys.path.insert(0, str(box.folder / "shadow"))

        box.on_disk(box.folder / "shadow")
        for colab in (False, True):
            restart = "Restart session" if colab else "Restart the kernel"
            refused("foreign parent loaded", colab, arrange_foreign, message=restart)
            refused("own parent, other live", colab, mixed(replace_child("live")), message=restart)
            refused("own parent, other setup", colab, mixed(replace_child("setup")), message=restart)
            refused("other module on the parent", colab, mixed(parent_attribute), message=restart)
            refused("extra module", colab, mixed(extra_child), message=restart)
            refused("no __file__", colab, mixed(file_of(None)))
            refused("relative __file__", colab, mixed(file_of("guided/checks.py")))
            refused("no spec origin", colab, mixed(spec_of(None)))
            refused("other spec origin", colab, mixed(spec_of(str(box.folder / "checks.py"))))
            refused("second package path", colab, mixed(second_path))
            refused("blocked parent", colab, blocked_parent)
            refused("different checkout loaded", colab, loaded_elsewhere, message=restart)
        refused("different checkout first on the path", False, resolved_elsewhere, message="rag/part5")

        # A wrong working directory, with another exercise's helpers or with none.
        wrong = box.folder / "wrong"
        box.on_disk(wrong)
        empty = box.folder / "empty"
        empty.mkdir()
        refused("wrong folder with another exercise", False, lambda: None, cwd=wrong, message="rag/part5")
        refused("wrong folder, nothing to import", False, lambda: None, cwd=empty, message="rag/part5")
        refused("wrong folder, helpers loaded elsewhere", False, arrange_foreign, cwd=wrong)

        # Step 0.2 with no Step 0.1, and after a Step 0.1 that could not reach GitHub.
        for colab in (False, True):
            box.reset(colab=colab)
            outcomes = [box.run(4)]
            check("%s step 0.2 alone" % ("colab" if colab else "local"),
                  outcomes == ["Part5Stop"] and box.quiet() and not box.helpers_loaded(),
                  state(box, outcomes))
        box.reset(colab=True)
        box.unreachable = True
        outcomes = [box.run(2), box.run(4)]
        check("colab step 0.2 after no GitHub",
              outcomes == ["SetupStop", "SetupStop"] and box.quiet() and not box.helpers_loaded(),
              state(box, outcomes))

        # Direct entry into the setup helpers.
        for label, name in (("other live", "guided.live"), ("other setup", "guided.setup"),
                            ("other parent", "guided"), ("other checks", "guided.checks")):
            for entry in ("get_project", "show_requirements", "install_requirements", "require_ready"):
                box.reset()
                parent, setup, live = box.load_own()
                setup.mark_for_tests(fetched=True, ready=True)
                live._KEY = FAKE_KEY
                sys.modules[name] = box.sentinel(name)
                try:
                    getattr(setup, entry)()
                    outcome = "ran"
                except setup.GuidedStop:
                    outcome = "stopped"
                except Exception as exc:
                    outcome = type(exc).__name__
                ok = outcome == "stopped" and box.quiet()
                # A step that resets setup also ends this exercise's own connection.
                if entry in ("get_project", "install_requirements") and name != "guided":
                    ok = ok and live._KEY == ""
                check("direct %s, %s" % (entry, label), ok, state(box, [outcome]))
    return failures, len(runs)


def check_masking():
    """Every part of every matching key is masked, however the keys overlap."""
    import hashlib

    mask = "[redacted]"
    names = ("OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY")
    failures, runs = [], []

    with _Focus() as focus:
        live, setup = focus.live, focus.setup
        ended = list(live._ENDED_KEYS)
        real_plain = setup.show_plain

        def arrange(current=(), dropped=()):
            del live._ENDED_KEYS[:]
            for name in names:
                os.environ.pop(name, None)
            live._KEY = ""
            for key in dropped:
                live._KEY = key
                live.end_connection()
            for name, key in zip(names, current):
                os.environ[name] = key

        def check(label, text, wanted, current=(), dropped=()):
            arrange(current, dropped)
            runs.append(label)
            found = setup.scrub(text)
            if found != wanted:
                # Name the case only. No key or text is printed.
                failures.append(label)

        outer, inner = "inv-head-CORE-tail", "CORE"
        left, right = "inv-left-SHARED", "SHARED-right-inv"
        joined = "inv-left-SHARED-right-inv"
        around = "before {} after"
        try:
            for label, pair in (("outer first", (outer, inner)), ("inner first", (inner, outer))):
                check("nested, current, " + label, around.format(outer), around.format(mask), current=pair)
                check("nested, dropped, " + label, around.format(outer), around.format(mask), dropped=pair)
                check("nested, mixed, " + label, around.format(outer), around.format(mask),
                      current=pair[:1], dropped=pair[1:])
            for label, pair in (("left first", (left, right)), ("right first", (right, left))):
                check("partial, current, " + label, around.format(joined), around.format(mask), current=pair)
                check("partial, dropped, " + label, around.format(joined), around.format(mask), dropped=pair)
                check("partial, mixed, " + label, around.format(joined), around.format(mask),
                      current=pair[:1], dropped=pair[1:])
            check("repeated", "a {0} b {0}{0} c".format(outer),
                  "a {0} b {0}{0} c".format(mask), current=(outer,))
            check("self overlap, current", "x abababab y", around.replace("before", "x").replace("after", "y").format(mask),
                  current=("abab",))
            check("self overlap, dropped", "x ababab y", "x " + mask + " y", dropped=("abab",))
            check("adjacent", "%s%s." % (left, inner), mask + mask + ".", current=(left, inner))
            check("literal mask text", "%s %s %s" % (mask, outer, mask),
                  "%s %s %s" % (mask, mask, mask), current=(outer,))
            check("key inside the mask word", "x redacted y", "x " + mask + " y", current=("redacted",))
            check("mask not rescanned", "%s redacted" % outer, "%s %s" % (mask, mask),
                  current=(outer,), dropped=("redacted",))
            check("benign text", "nothing to hide: inv-head", "nothing to hide: inv-head", current=(outer,))
            check("long input", "ab" * 3000, mask, current=("abab",))
            check("empty", "", "", current=(outer,), dropped=(inner,))

            # Failure output, the log, show_details and request records.
            arrange(current=(left,), dropped=(right,))
            runs.append("failure output")
            session = Path(os.environ["PART5_GUIDED_SESSION_DIR"])
            shown = []
            setup.show_plain = lambda line, box=shown: box.append(str(line))
            real_block, real_notebook = setup.show_block, setup._in_notebook
            setup._in_notebook = lambda: False
            try:
                try:
                    setup.stop("problem", "failed with " + joined, detail="detail " + joined)
                except setup.GuidedStop as exc:
                    shown.append(str(exc))
                setup.show_details()
                setup.write_requests([{"text": joined, "rows": [joined]}])
            finally:
                setup.show_block, setup._in_notebook = real_block, real_notebook
                setup.show_plain = real_plain
            blob = "".join(shown)
            blob += (session / "part5_pilot_log.json").read_text(encoding="utf-8")
            blob += (session / "part5_pilot_requests.json").read_text(encoding="utf-8")
            if mask not in blob or any(part in blob for part in ("inv-", "SHARED", "-right", "left-")):
                failures.append("failure output")
            if any(hashlib.sha256(part.encode()).hexdigest() in blob for part in (left, right)):
                failures.append("fingerprint in output")
        finally:
            live._ENDED_KEYS[:] = ended
            live._KEY = ""
    if failures:
        return False, "%d of %d masking cases: %s" % (len(failures), len(runs), "; ".join(failures))
    return True, "%d masking cases" % len(runs)


# Invented settings that must never reach a request. None is a real value.
CONFLICTING = {
    "OPENAI_CUSTOM_HEADERS": "Authorization: " + "Bearer " + "planted-auth\nX-Planted: planted-extra",
    "OPENAI_ORG_ID": "planted-org",
    "OPENAI_PROJECT_ID": "planted-project",
    "OPENAI_API_KEY": "planted-envkey",
    "OPENAI_ADMIN_KEY": "planted-admin",
    "OPENAI_BASE_URL": "https://planted-base.invalid/v1",
    "GEMINI_API_KEY": "planted-gemini",
}
LIVE_URLS = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "ollama": "http://localhost:11434/v1",
}
SDK_SETTINGS = ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID")


def check_prepared_request():
    """The installed SDK's final request carries the chosen key and nothing inherited."""
    import httpx2
    import openai

    real_http = openai.DefaultHttpxClient
    seen, status, failures = [], [200], []

    def answer(request):
        seen.append(request)
        if status[0] != 200:
            return httpx2.Response(status[0], headers={"Location": "https://elsewhere.invalid/v1/chat/completions"})
        return httpx2.Response(200, json={"choices": [{"message": {"content": ANSWER_TEXT}}]})

    openai.DefaultHttpxClient = lambda **kwargs: real_http(transport=httpx2.MockTransport(answer), **kwargs)
    try:
        with _Focus() as focus:
            live = focus.live
            import generation

            for provider, url in LIVE_URLS.items():
                for code_returned in (200, 307):
                    focus.session()
                    os.environ.update(CONFLICTING)
                    os.environ.pop("OPENAI_MODEL", None)
                    status[0] = code_returned
                    del seen[:]
                    focus.typing("yes", READER_KEY)
                    live.connect_model(provider)
                    model = generation.model_name(provider)
                    focus.typing("yes", "")
                    focus.ask()
                    label = "%s %d" % (provider, code_returned)
                    if len(seen) != 1:
                        failures.append("%s: %d attempts" % (label, len(seen)))
                        continue
                    request = seen[0]
                    body = json.loads(request.content)
                    wanted = "ollama" if provider == "ollama" else READER_KEY
                    everything = str(request.url) + str(request.headers.multi_items()) + request.content.decode("utf-8")
                    problems = []
                    if request.headers.get_list("authorization") != ["Bearer " + wanted]:
                        problems.append("credential")
                    if request.method != "POST" or str(request.url) != url.rstrip("/") + "/chat/completions":
                        problems.append("destination")
                    if body.get("model") != model or sorted(body) != ["messages", "model"]:
                        problems.append("body")
                    if any(name in request.headers for name in ("openai-organization", "openai-project", "x-planted")):
                        problems.append("custom or billing header")
                    if "planted-" in everything:
                        problems.append("inherited value")
                    if {name: os.environ.get(name) for name in CONFLICTING} != CONFLICTING:
                        problems.append("environment")
                    if code_returned != 200 and focus.connected():
                        problems.append("redirect kept the connection")
                    if problems:
                        failures.append(label + ": " + ", ".join(problems))
    finally:
        openai.DefaultHttpxClient = real_http
    if failures:
        return False, "; ".join(failures)
    return True, "chosen key, address and model only, one attempt, no redirect"


class _FailingEnviron:
    """os.environ that raises KeyboardInterrupt at the chosen change."""

    def __init__(self, action, nth, after=False):
        self.plan, self.count = (action, nth, after), 0

    def _change(self, action, apply):
        wanted, nth, after = self.plan
        if action == wanted:
            self.count += 1
            if self.count == nth:
                if after:
                    apply()
                raise KeyboardInterrupt()
        return apply()

    def __contains__(self, name):
        return name in os.environ

    def __getitem__(self, name):
        return os.environ[name]

    def __setitem__(self, name, value):
        os.environ[name] = value

    def __delitem__(self, name):
        self._change("delete", lambda: os.environ.__delitem__(name))

    def pop(self, name, *default):
        return self._change("delete", lambda: os.environ.pop(name, *default))

    def get(self, name, default=None):
        return os.environ.get(name, default)

    def update(self, values):
        self._change("restore", lambda: os.environ.update(values))


def check_environment_restored():
    """Values, absent and empty settings come back after success, failure and interrupts."""
    import httpx2
    import openai

    real_http, real_client = openai.DefaultHttpxClient, openai.OpenAI
    states = {
        "values": {name: "planted-" + str(index) for index, name in enumerate(SDK_SETTINGS)},
        "absent": {},
        "empty": {name: "" for name in SDK_SETTINGS},
        "mixed": {SDK_SETTINGS[0]: "X-Planted: planted-extra", SDK_SETTINGS[1]: ""},
    }
    failures, runs, during, mode = [], [], [], ["ok"]

    def arrange(planted):
        for name in SDK_SETTINGS:
            os.environ.pop(name, None)
        os.environ.update(planted)

    def answer(request):
        if mode[0] == "error":
            raise httpx2.ConnectError("offline")
        if mode[0] == "interrupt":
            raise KeyboardInterrupt()
        return httpx2.Response(200, json={"choices": [{"message": {"content": ANSWER_TEXT}}]})

    def build(**kwargs):
        during.append([name for name in SDK_SETTINGS if name in os.environ])
        if mode[0] == "building":
            raise KeyboardInterrupt()
        return real_http(transport=httpx2.MockTransport(answer), **kwargs)

    def construct(**kwargs):
        if mode[0] == "constructing":
            raise KeyboardInterrupt()
        return real_client(**kwargs)

    openai.DefaultHttpxClient, openai.OpenAI = build, construct
    try:
        with _Focus() as focus:
            live = focus.live
            real_os = live.os
            try:
                for label, planted in states.items():
                    for provider, url in LIVE_URLS.items():
                        for outcome in ("ok", "error", "interrupt", "building", "constructing"):
                            focus.session()
                            arrange(planted)
                            mode[0] = outcome
                            del during[:]
                            focus.typing("yes", READER_KEY)
                            live.connect_model(provider)
                            focus.typing("yes", "")
                            before = dict(os.environ)
                            try:
                                focus.ask()
                                raised = False
                            except KeyboardInterrupt:
                                raised = True
                            runs.append(outcome)
                            case = "%s %s %s" % (label, provider, outcome)
                            if dict(os.environ) != before:
                                failures.append(case + " restore")
                            if raised != (outcome in ("interrupt", "building", "constructing")):
                                failures.append(case + " propagation")
                            if during != [[]]:
                                failures.append(case + " visible during construction")
                    for point in (("delete", 1), ("delete", 2), ("delete", 3), ("restore", 1)):
                        for after in (False, True):
                            if point[1] > len(planted) and point[0] == "delete":
                                continue
                            arrange(planted)
                            mode[0] = "ok"
                            before = dict(os.environ)
                            live.os = types.SimpleNamespace(environ=_FailingEnviron(*point, after=after))
                            try:
                                live._new_client(False, api_key=READER_KEY, base_url=LIVE_URLS["openai"])[1].close()
                                raised = False
                            except KeyboardInterrupt:
                                raised = True
                            finally:
                                live.os = real_os
                            runs.append("interrupted change")
                            case = "%s interrupt at %s %d %s" % (label, point[0], point[1], "after" if after else "before")
                            if not raised:
                                failures.append(case + " never reached")
                            if dict(os.environ) != before:
                                failures.append(case + " lost a value")
            finally:
                live.os = real_os
    finally:
        openai.DefaultHttpxClient, openai.OpenAI = real_http, real_client
    if failures:
        shown = "; ".join(failures[:12])
        return False, "%d problems in %d cases: %s" % (len(failures), len(runs), shown)
    return True, "%d cases, settings restored exactly" % len(runs)


def check_env_headers_and_proxy():
    """Environment headers reach no provider. A stand-in send ignores the proxy."""
    import httpx2
    import openai

    names = ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID")
    planted = {
        "OPENAI_CUSTOM_HEADERS": "X-Planted: planted-extra-41d",
        "OPENAI_ORG_ID": "planted-org-41d",
        "OPENAI_PROJECT_ID": "planted-project-41d",
    }
    stand = _Recorder()
    proxy = _Recorder()
    real_http = openai.DefaultHttpxClient
    made, seen = [], []

    def answer(request):
        seen.append(" ".join(request.headers.values()))
        return httpx2.Response(200, json={"choices": [{"message": {"content": ANSWER_TEXT}}]})

    def client(**kwargs):
        made.append(dict(kwargs))
        if mock[0]:
            kwargs["transport"] = httpx2.MockTransport(answer)
        return real_http(**kwargs)

    mock = [False]
    try:
        with _Focus() as focus:
            live = focus.live
            os.environ.update(planted)
            os.environ["HTTP_PROXY"] = proxy.url[:-3]
            os.environ.pop("NO_PROXY", None)
            os.environ.pop("no_proxy", None)
            openai.DefaultHttpxClient = client
            for provider in ("gemini", "openai", "ollama"):
                focus.session()
                del made[:]
                before = len(stand.requests)
                focus.connect_test(stand.url, "yes", "no", provider=provider)
                focus.ask()
                got = stand.requests[before:]
                if len(got) != 1 or proxy.requests:
                    return False, provider + " stand-in send went through the proxy"
                if "planted-" in got[0]["headers"] or got[0]["authorization"] != "Bearer " + FAKE_KEY:
                    return False, provider + " stand-in send carried an environment header"
                if made != [{"follow_redirects": False, "trust_env": False}]:
                    return False, "stand-in client options " + repr(made)
            os.environ.pop("HTTP_PROXY")
            mock[0] = True
            for provider in ("openai", "gemini", "ollama"):
                focus.session()
                del made[:], seen[:]
                focus.typing("yes", READER_KEY)
                live.connect_model(provider)
                focus.typing("yes", "")
                focus.ask()
                # Ollama stays on this computer: no proxy setting applies.
                options = {"follow_redirects": False}
                if provider == "ollama":
                    options["trust_env"] = False
                if len(seen) != 1 or made != [options]:
                    return False, provider + " live client options " + repr(made)
                kept = [mark in seen[0] for mark in ("planted-extra", "planted-org", "planted-project")]
                if any(kept) or READER_KEY not in seen[0] and provider != "ollama":
                    return False, provider + " live environment headers " + repr(kept)
            if {name: os.environ.get(name) for name in names} != planted:
                return False, "environment not restored exactly"

            # Absent settings stay absent.
            for name in names:
                os.environ.pop(name)
            focus.session()
            focus.typing("yes", READER_KEY)
            live.connect_model("gemini")
            focus.typing("yes", "")
            focus.ask()
            if any(name in os.environ for name in names):
                return False, "an absent setting was created"
    finally:
        openai.DefaultHttpxClient = real_http
        stand.close()
        proxy.close()
    return True, "no environment header to any provider, no proxy for the stand-in"


def check_interrupted_send():
    """An interrupted send, or a failure after an answer, keeps the connection."""
    stand = _Recorder()
    try:
        with _Focus() as focus:
            live, setup = focus.live, focus.setup

            def interrupted(*args, **kwargs):
                raise KeyboardInterrupt()

            focus.connect_test(stand.url, "yes")
            live._send = interrupted
            try:
                live.ask_model("Q1", ("recursive", 500, 0), "because", 5)
            except KeyboardInterrupt:
                pass
            else:
                return False, "interrupt swallowed"
            outcomes = [item.get("outcome") for item in setup.settle_unknown()]
            if live._PROVIDER != "gemini" or live._KEY != FAKE_KEY or outcomes != ["unknown"]:
                return False, "interrupted send: " + " ".join(outcomes)
            live._send = focus._live["_send"]

            def failing(*args, **kwargs):
                raise OSError("after the answer")

            for name, outcome in (("write_requests", "unknown"), ("show_markdown", "ok")):
                focus.session()
                focus.connect_test(stand.url, "yes")
                real = getattr(live, name)
                if name == "write_requests":
                    def broken(records, real=real):
                        if records[-1].get("outcome") == "ok":
                            raise OSError("after the answer")
                        real(records)
                else:
                    broken = failing
                setattr(live, name, broken)
                try:
                    live.ask_model("Q1", ("recursive", 500, 0), "because", 5)
                except OSError:
                    pass
                else:
                    return False, name + " failure swallowed"
                finally:
                    setattr(live, name, real)
                outcomes = [item.get("outcome") for item in setup.settle_unknown()]
                if live._PROVIDER != "gemini" or outcomes != [outcome]:
                    return False, name + " failure: " + " ".join(outcomes)
    finally:
        stand.close()
    return True, "connection kept, attempt counted"


def check_placeholders():
    found = []
    for needle in ("[AUTHOR RUN", "__HELPERS__"):
        result = subprocess.run(
            [
                "git", "grep", "-F", "-n", needle, "HEAD", "--",
                "rag/part5/part5_guided.ipynb", "rag/part5/guided", "rag/part5/README.md",
            ],
            cwd=_repo(),
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            found.append(needle)
        elif result.returncode == 1:
            continue
        else:
            err = (result.stderr or result.stdout or "").strip().splitlines()
            return False, err[-1] if err else "git grep failed"
    return not found, "none" if not found else ",".join(found)


def run_closure_checks(reader_cells, local, reader_path):
    _record_check("T1", "restart within 30 minutes continues the session", check_t1)
    _record_check("T2", "restart after 30 minutes is a new session", check_t2)
    _record_check("T3", "a 20 minute gap is elapsed and not active time", check_t3)
    _record_check("T4", "a 10 minute gap leaves nothing out", check_t4)
    _record_check("T5", "a point before a gap keeps its time", check_t5)
    _record_check("T6", "every summary time is labeled", check_t6)
    _record_check("T7", "finish twice leaves the same break", check_t7)
    _record_check("T8", "rerun, second session and stale log", check_t8)
    _record_check("Q1", "unknown is reported and keeps its attempt", check_q1)
    _record_check("Q2", "interrupted step sends nothing", check_q2)
    _record_check("Q3", "repeated runs send nothing", check_q3)
    _record_check("Q4", "typed yes sends one request", check_q4)
    _record_check("Q5", "stored answer is shown and nothing is sent", check_q5_again)
    _record_check("Q6", "confirmation does not carry to the other setting", check_q6)
    _record_check("Q7", "cap reached sends nothing", check_q7)
    _record_check("Qcap", "each setting keeps its own three attempts", check_setting_caps)
    _record_check("Q8", "run all without input stops once", check_q8)
    _record_check("Q9", "timeout is a failure and the next run sends", check_q9)
    _record_check("Q10", "interrupted block hides the key", check_q10)
    _record_check("Q11", "typed confirmation through standard input", check_q11)
    _record_check("O1", "opening sentences stay truthful", check_o1)
    _record_check("O2", "a session with no request says so", check_o2)
    _record_check("O3", "no recording is not a view", check_o3)
    _record_check("C1", "stop has no provider context", check_c1_context)
    _record_check("C2", "existing cap and credential checks", check_c2_existing)
    _record_check("P1", "stored answers counted once per session", check_p1)
    _record_check("P2", "an idle session is not generation partial", check_p2)
    _record_check("P3", "three failed attempts name where to go", check_p3)
    _record_check("P4", "one answer and two failures", check_p4)
    _record_check("P5", "a failed project command is a problem block", check_p5)
    _record_check("P6", "one confirmation sends one request", check_p6)
    _record_check("P7", "predictions are kept when nothing is answered", check_p7)
    _record_check("P8", "time to first answer starts at setup", check_p8)
    _record_check("P9", "reader text has no parenthetical plural", check_p9)
    _record_check("A1", "chunk text matches the named setting", check_a1)
    _record_check("A2", "show_chunk names the setting", check_a2)
    _record_check("A3", "a missing or unreadable setting gets guidance", check_a3)
    _record_check("A4", "an unknown id names the setting and no fixed id", check_a4)
    _record_check("A5", "tables and steps identify the setting", lambda: check_a5(reader_cells))
    _record_check("A6", "stop point 2 prints comparison then the stop", check_a6)
    _record_check("A7", "stop point 2 comparison stays the recorded text", check_a7)
    _record_check("A8", "stop point 1 is unchanged", check_a8)
    _record_check("A9", "first-use additions change no behavior", check_a9)
    _record_check("A10", "only the allowed files and helpers changed", check_a10)
    _record_check("D12-08", "reader copy expected values still hold", lambda: check_d01208(local))
    _record_check("N1", "notebook matches reader copy rag-v1.3", lambda: check_n1(reader_cells, reader_path))
    _record_check("H1", "each request record stores the prompt hash", check_h1)
    _record_check("H2", "a request file without prompt still reads", check_h2)
    _record_check("H3", "request count and credential checks stay the same", check_h3)
    _record_check("S13", "scope check", check_s13)
    _record_check("S14", "shallow clone and an outside path", check_s14)
    if RELEASE_SCOPE is not None:
        _record_check("RSCOPE", "release scope controls", lambda: release_scope_controls(ROOT.parents[1], _no_history(ROOT.parents[1])))
    _record_check("V3", "portable paths", check_portable)
    _record_check("PF1", "portable-path allowance fixtures", check_pf1)
    run_release_checks()
    _record_check("RS1", "genuine shallow clone", check_rs1)
    _record_check("HELPERS", "Cell 3 helpers tree", check_helpers_value)
    _record_check("README", "release clone lines", check_readme_release)
    _record_check("RC1", "recording shape", check_rc1)
    check_rc2()
    _record_check("RC3", "recorded run display", check_rc3)
    _record_check("E400", "gemini http 400", check_e400)
    _record_check("P2X", "phase 2 consent failure reset dotenv masking", check_phase2)
    _record_check("RT1", "test route accepts local addresses only", check_test_route)
    _record_check("RT2", "strict route rules and a refusal keeps state", check_route_rules)
    _record_check("SEP1", "test and live connections stay apart", check_mode_separation)
    _record_check("CON1", "one consent one request to a fixed address", check_consent_bound)
    _record_check("HID1", "hidden input or nothing", check_hidden_input)
    _record_check("CLN1", "a failure leaves no connection", check_connect_cleanup)
    _record_check("ANS1", "each answer shown once", check_answers_once)
    _record_check("CAN1", "cancel tail keeps counts and answers", check_cancel_tail)
    _record_check("OWN1", "Step 0.1 calls only its own helpers", check_cell3_ownership)
    _record_check("ENV1", "environment headers and proxy", check_env_headers_and_proxy)
    _record_check("ENV2", "prepared request carries only the chosen credential", check_prepared_request)
    _record_check("ENV3", "SDK settings restored after errors and interrupts", check_environment_restored)
    _record_check("MASK1", "overlapping keys are fully masked", check_masking)
    _record_check("INT1", "interrupted send keeps the connection", check_interrupted_send)
    _record_check("placeholders", "no author placeholders", check_placeholders)
    _checklist()


if __name__ == "__main__":
    main()
