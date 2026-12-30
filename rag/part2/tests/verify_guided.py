# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 2 guided notebook.

From rag/part2, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to reader copy v8>"
"""

import argparse
import base64
import contextlib
import getpass
import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import types
import warnings
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
NOTEBOOK = ROOT / "part2_guided.ipynb"
CELL = re.compile(r"^\*\*\[(MD|CODE)\] Cell (\d+)\*\*$")
ENDS = ("[OUTPUT", "[PRINTS", "[STOPS", "[NOTE]", "**Expected")
FAKE_KEY = "fixture-key-9f3c"
SOURCE = "9414fbb73268202b47728687d9c79fa15093ed79"
CONTACT = (
    "Still stuck? Write to hello@aiinpracticehub.com. "
    "Please leave out API keys, passwords and other private details."
)
FEEDBACK = (
    "**Questions or feedback?** If something did not work, or you see a way to improve this exercise, "
    "write to [hello@aiinpracticehub.com](mailto:hello@aiinpracticehub.com). "
    "We would love to hear from you. Please leave out API keys, passwords and other private details."
)
LOGO_LINE_SHA = "a3e496ebaa93b083a095f2217892d5e8789f7ed3ef6726a229ee2422b32eb63f"
READER_V6_SHA = "a6adf9ef4e565da1e46285cf9544842fb0074e124a88f6b31d3b61737f93a7de"
PUBLISHED_COMMIT = "5757c744a0722c75a80ad53d0bafa24efaf212ef"
PHASE1_COMMIT = "7b42aaffb8e9aa8ec3d762c00a7718b27a8be42b"
BASELINE_TO_PUBLISHED = [1, 2, 3, 4, 6, 7, 9, 12, 15, 17, 18, 19, 21, 22, 25, 32]
RUN1_TO_PUBLISHED = [3, 17, 18]
PUBLISHED_TO_PHASE1 = [1, 2, 3, 4, 9, 15, 17, 30, 32]
PHASE1_TO_CURRENT = [1, 3, 5, 12, 17, 18]
RUN1_TO_CURRENT = [1, 2, 3, 4, 5, 9, 12, 15, 17, 18, 30, 32]
BASELINE_TO_CURRENT = [1, 2, 3, 4, 5, 6, 7, 9, 12, 15, 17, 18, 19, 21, 22, 25, 30, 32]
# The lists above end at rag-v1.3. These three compare the same old notebooks with this one directly.
# Labels are one-based positions in the old notebook.
PHASE1_TO_PHASE3 = [1, 2, 3, 4, 5, 6, 12, 15, 16, 17, 18, 19, 22, 23, 26, 27, 28, 30, 31]
RUN1_TO_PHASE3 = [1, 2, 3, 4, 5, 6, 9, 12, 15, 16, 17, 18, 19, 22, 23, 26, 27, 28, 30, 31, 32]
BASELINE_TO_PHASE3 = [1, 2, 3, 4, 5, 6, 7, 9, 12, 15, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 28, 30, 31, 32]
STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}
_NO_HISTORY = (
    "No main reference with shared history. Use a full clone "
    "made with git clone --branch publish-part2."
)
PNG_SHA = "de8916f5ca133d774394e1f2d9a98cbfd19232f7159ea4ceb7a9d914a62973c5"
LOG_NAME = "part2_pilot_log.json"
REQUEST_NAME = "part2_pilot_requests.json"
QUESTION = "How long do I have to return my WH-1000?"
INSTRUCTION = "You are a TechNova product support assistant. Answer the customer's question."
INTERRUPTED = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your four attempts. Nothing has been sent now."
)
INTERRUPTED_CAP = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your four attempts. You have used your four attempts, so "
    "nothing can be sent. To see a recorded run, go back to Recorded answers at the start of Part 2."
)
PART1_STOP = (
    "Part 2 continues from Part 1, and Part 1 has not run in this session. "
    "Run Steps 1.1 to 1.3, then run this cell again."
)
# One shared exporter for every exercise. Its path is the repository root,
# so the same check runs on Windows, macOS and Ubuntu.
EXPORTER = ROOT.parents[1] / "tools" / "export_html.py"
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
    RESULTS.append((number, name, bool(ok), detail))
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
            for key in ("text/markdown", "text/plain", "text/html"):
                if key in data:
                    value = data[key]
                    chunks.append("".join(value) if isinstance(value, list) else value)
                    break
    return "\n".join(chunks)


def fill_source(source):
    replacements = {
        'prediction_alone = ""': 'prediction_alone = "it will guess or decline"',
        'prediction_with = ""': 'prediction_with = "it will give the 15-day window"',
        'prediction_changed = ""': 'prediction_changed = "it will say 20 days"',
        'difference = ""': 'difference = "the second prompt carries the passage"',
        'what_changed = ""': 'what_changed = "only the passage changed"',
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
        "os.environ['PART2_GUIDED_SESSION_DIR'] = r'%s'" % session,
    ]
    if test_url:
        preamble.append(textwrap.dedent(
            """
            import builtins
            if not hasattr(builtins, "_part2_real_import"):
                builtins._part2_real_import = builtins.__import__
            def _route_after_import(name, *args, _real_import=builtins._part2_real_import, **kwargs):
                module = _real_import(name, *args, **kwargs)
                if name in ("guided", "guided.live"):
                    try:
                        import guided.live as live
                        if getattr(live, "_TEST", None) is None:
                            live.route_for_tests(r"%s", "%s", ["yes"] * 40)
                    except Exception:
                        pass
                return module
            builtins.__import__ = _route_after_import
            import openai
            if not hasattr(openai, "_part2_real_openai"):
                openai._part2_real_openai = openai.OpenAI
            def _guard(_real_openai=openai._part2_real_openai, **kwargs):
                base = str(kwargs.get("base_url") or "")
                allowed = "127.0.0.1" in base or "localhost" in base
                if base and not allowed:
                    raise RuntimeError("real provider " + base)
                return _real_openai(**kwargs)
            openai.OpenAI = _guard
            """
            % (test_url, FAKE_KEY)
        ).strip())
    preamble.append(textwrap.dedent(
        """
        import getpass
        def _fake_getpass(prompt=""):
            if "API key" in str(prompt):
                return "%s"
            return "yes"
        getpass.getpass = _fake_getpass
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
        "PART2_GUIDED_SESSION_DIR": session,
        "PYTHONUTF8": "1",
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


def execute_indexes(notebook, indexes):
    from nbclient import NotebookClient

    os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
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


def combined(notebook):
    return "\n".join(output_text(cell) for cell in notebook.cells)


def failed_cells(notebook):
    bad = []
    for index, cell in enumerate(notebook.cells):
        for item in cell.get("outputs", []):
            if item.get("output_type") == "error":
                bad.append((index, output_text(cell)[:800]))
    return bad


def part_ranges():
    return {0: range(0, 6), 1: range(6, 16), 2: range(16, 33), 3: range(33, 35)}


def project_on_path():
    folder = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    if folder not in sys.path:
        sys.path.insert(0, folder)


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


def helpers_tree():
    result = subprocess.run(
        ["git", "rev-parse", "HEAD:rag/part2/guided"],
        cwd=ROOT.parents[1],
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def reader_cells_with_helpers(reader_cells):
    helpers = helpers_tree()
    filled = []
    for kind, source in reader_cells:
        filled.append((kind, source.replace("__HELPERS__", helpers)))
    return filled


def check_notebook(reader_cells):
    notebook = load_nb()
    expected_cells = reader_cells_with_helpers(reader_cells)
    same = len(notebook.cells) == len(expected_cells) == 35
    if same:
        for cell, (kind, source) in zip(notebook.cells, expected_cells):
            expected = "markdown" if kind == "MD" else "code"
            if cell.cell_type != expected or cell_text(cell) != source:
                same = False
            if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
                same = False
    record(2, "notebook equals reader copy", same)


def read_log(session):
    path = Path(session) / "part2_pilot_log.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def span_seconds(events, start_kind, end_kind):
    start = next((event["time"] for event in events if event.get("event") == start_kind), "")
    end = next((event["time"] for event in events if event.get("event") == end_kind), "")
    if not start or not end:
        return None
    first = datetime.fromisoformat(start)
    second = datetime.fromisoformat(end)
    return round((second - first).total_seconds(), 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader-copy", required=True)
    parser.add_argument("--release-scope", help="file with the approved base and exact paths of a release")
    args = parser.parse_args()
    use_release_scope(parser, args.release_scope, ROOT.parents[1])
    reader_cells = parse_reader_copy(Path(args.reader_copy).read_text(encoding="utf-8"))
    before = notebook_hash()
    check_bare()
    check_notebook(reader_cells)

    from fake_provider import StandIn

    stand = StandIn(["ok"] * 12).start()
    session = tempfile.mkdtemp(prefix="part2-ref-")
    local = prepare(session, "local", test_url=stand.url)
    try:
        local = execute(local, session, {"PART2_GUIDED_TEST_BASE_URL": stand.url})
    except Exception as exc:
        record(3, "reference run local", False, str(exc))
        local = None
    else:
        errors = failed_cells(local)
        record(3, "reference run local", not errors, "\n".join(item[1] for item in errors[:2]))
    local_requests = list(stand.requests)

    colab_session = tempfile.mkdtemp(prefix="part2-colab-")
    colab = prepare(colab_session, "colab", test_url=stand.url)
    try:
        colab = execute(colab, colab_session, {"PART2_GUIDED_TEST_BASE_URL": stand.url})
        errors = failed_cells(colab)
        record(4, "reference run simulated colab", not errors, "\n".join(item[1] for item in errors[:2]))
    except Exception as exc:
        record(4, "reference run simulated colab", False, str(exc))

    restart_session = tempfile.mkdtemp(prefix="part2-restart-")
    restart = prepare(restart_session, "colab", numpy_version="2.4.6", fills=False)
    try:
        restart = execute(restart, restart_session, stop_on_error=True)
        restart_text = combined(restart)
        later = any(cell.get("outputs") for cell in restart.cells[6:])
        record(
            5,
            "restart",
            "Colab already loaded a different version of NumPy" in restart_text
            and "If Colab asks you to restart again, stop and keep the message." in restart_text and not later,
            restart_text[-300:],
        )
    except Exception as exc:
        record(5, "restart", False, "the notebook run could not start: " + str(exc).splitlines()[0])

    text = combined(local) if local is not None else ""
    needed = [
        "Project ready:",
        "Ready. Continue with Part 1.",
        "return-policy#1",
        "0.403",
        "0.378",
        "0.337",
        "**Instruction**",
        "Connection confirmed.",
        "Stand-in",
        "**Stop point 1.**",
        "**Stop point 2.**",
        "**Your session summary**",
        "Attempts used:",
        "A restart keeps this count",
        "15-day",
        "Search complete",
    ]
    missing = [item for item in needed if item not in text]
    record(6, "printed text", local is not None and not missing, "missing " + ", ".join(missing))
    record(
        13,
        "truthful labels",
        "Stand-in" in text
        and "You received " not in text
        and "live answer(s)" not in text.lower()
        and "stand-in answer(s)" not in text.lower()
        and "You saw 3 stand-in answers. No live model call was made." in text,
    )

    record(7, "stops shown once", check_stops())
    record(8, "each part after part 0", check_parts(stand.url))
    record(9, "rerun", check_rerun(stand.url))
    record(10, "isolation", check_isolation())
    scope_ok, scope_detail = check_scope()
    record("S13scope", "scope is rag/part2 and tools", scope_ok, scope_detail)
    record(11, "request cap", check_cap())
    record(12, "zero requests in parts 0 and 1", check_outside(stand))
    record(14, "credential protection", check_credentials())
    record(15, "empty error text", check_empty_error())
    record(16, "six failure reasons", check_six_reasons())
    record(17, "no numpy or private names", check_one_implementation())
    record(18, "canonical notebook unchanged", notebook_hash() == before)
    record(19, "no real provider", check_hosts(stand))
    record(20, "A find results", check_find(text))
    record(21, "B prompts differ by the passage", check_prompts(text))
    record(22, "C changed passage leaves the source", check_changed(text))
    record(23, "F three requests", check_three_requests(local_requests))
    record(24, "D repeat and fifth attempt", check_repeat())
    record(25, "E what happened by label", check_what(text))
    if local is not None:
        events = read_log(session)
        part0 = span_seconds(events, "setup", "ready")
        part1 = span_seconds(events, "ready", "stop_point")
        # stop_point matches the first event of that name, which is stop point 1.
        print("PART0_SECONDS", part0)
        print("PART1_SECONDS", part1)
    check_regressions(local)
    check_timing()
    check_questions()
    _record_pair("O1", "summary names a sent request that got no answer", check_o1())
    _record_pair("O2", "a session with no request says no call was made", check_o2())
    _record_pair("O3", "a missing recording is not a viewed run", check_o3())
    _record_pair("C1", "a failed request stop carries no provider exception", check_c1())
    record("C2", "existing cap and credential checks still pass", any(item[0] == 11 and item[2] for item in RESULTS) and any(item[0] == 14 and item[2] for item in RESULTS))
    _record_pair("W1", "what happened prints only for the exercise prompts", check_w1(local_requests))
    _record_pair("W2", "stop point 2 has two forms", check_w2())
    _record_pair("P1", "Part 2 without Part 1 stops cleanly", check_p1(stand.url))
    record("P2", "each part after part 0 also covers skipped Part 1", any(item[0] == 8 and item[2] for item in RESULTS))
    _record_pair("S13", "scope passes here and in a fresh clone", check_s13_fresh())
    _record_pair("S14", "shallow clone and an outside path fail scope", check_s14())
    if RELEASE_SCOPE is not None:
        _record_pair("RSCOPE", "release scope controls", release_scope_controls(ROOT.parents[1], _NO_HISTORY))
    record("V3", "the test file holds no drive path and no user name", check_v3())
    record("S13files", "portable files", check_portable())
    check_pf1()
    _record_pair("N1", "notebook and printed texts match reader copy v8", check_n1(args.reader_copy, reader_cells))
    _record_pair("P3MAP", "the comparison notices each planted change", check_phase3_controls(reader_cells))
    _record_pair("P3REPLAY", "recorded answers add one event and change nothing", check_phase3_replay())
    _record_pair("P3WORDS", "redirects, key line and key answer", check_phase3_words())
    _record_pair("P3ROUTE", "recorded answers after setup alone and the full no-key route", check_phase3_routes())
    _record_pair("P3LITERAL", "answers and sentences are shown as typed characters", check_phase3_literal())
    check_release()
    _record_pair("RS1", "genuine shallow clone reaches Cell 3 import", check_rs1())
    _record_pair("HELPERS", "Cell 3 HELPERS equals the guided tree", check_helpers_value())
    _record_pair("README", "release clone lines and detached HEAD paragraph", check_readme_release())
    _record_pair("RC1", "recording shape", check_rc1())
    check_rc2()
    _record_pair("RC3", "recorded display sends no request", check_rc3())
    _record_pair("E400", "Gemini HTTP 400 is a generic problem", check_e400())
    _record_pair("placeholders", "no author-run or helpers placeholder", check_placeholders())
    check_phase2()
    check_corrections()
    stand.close()
    _checklist()
    if any(not item[2] for item in RESULTS):
        sys.exit(1)


def check_stops():
    session = tempfile.mkdtemp(prefix="part2-stop-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    notebook = load_nb()
    notebook.cells = [
        new_code(
            'from guided.setup import stop\n'
            'stop("next", "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it.")\n'
        ),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    client = NotebookClient(
        notebook,
        timeout=120,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=False,
    )
    try:
        with client.setup_kernel():
            try:
                client.execute_cell(notebook.cells[0], 0)
            except CellExecutionError:
                pass
    except Exception as exc:
        return False
    text = output_text(notebook.cells[0])
    later = bool(notebook.cells[1].get("outputs"))
    yours = (
        text.count("There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it.") == 1
        and text.count(STOP_LINE["next"]) == 1
        and "Traceback" not in text
        and not later
    )
    problem = load_nb()
    problem.cells = [
        new_code(
            "import guided.setup as setup\n"
            "setup.shutil.which = lambda name: None\n"
            "setup.get_project()\n"
        )
    ]
    client = NotebookClient(
        problem,
        timeout=120,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    with client.setup_kernel():
        client.execute_cell(problem.cells[0], 0)
    problem_text = output_text(problem.cells[0])
    return (
        yours
        and problem_text.count("Git is not installed") == 1
        and problem_text.count(STOP_LINE["problem"]) == 1
        and "Traceback" not in problem_text
        and "show_details()" in problem_text
    )


def check_parts(url):
    ranges = part_ranges()
    session = tempfile.mkdtemp(prefix="part2-p1-")
    notebook = prepare(session, "local", test_url=url)
    indexes = [0] + [index + 1 for index in list(ranges[0]) + list(ranges[1])]
    notebook = execute_indexes(notebook, indexes)
    text = combined(notebook)
    part1 = "NameError" not in text and "ImportError" not in text
    session2 = tempfile.mkdtemp(prefix="part2-p2-")
    notebook2 = prepare(session2, "local", test_url=url)
    indexes2 = [0] + [index + 1 for index in list(ranges[0]) + list(ranges[1]) + list(ranges[2])]
    notebook2 = execute_indexes(notebook2, indexes2)
    text2 = combined(notebook2)
    part2 = "NameError" not in text2 and "ImportError" not in text2
    session3 = tempfile.mkdtemp(prefix="part2-p2-skip-")
    notebook3 = prepare(session3, "local", test_url=url)
    part0 = list(range(0, 6))
    ask_at = find_prepared(notebook3, 'ask("question alone"')
    indexes3 = [0] + [index + 1 for index in part0] + [ask_at]
    notebook3 = execute_indexes(notebook3, indexes3)
    text3 = output_text(notebook3.cells[ask_at])
    skipped = (
        PART1_STOP in text3
        and "NameError" not in text3
        and "Traceback" not in text3
        and STOP_LINE["next"] in text3
    )
    return part1 and part2 and skipped


def check_rerun(url):
    session = tempfile.mkdtemp(prefix="part2-rerun-")
    notebook = prepare(session, "local", test_url=url)
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    os.environ["PART2_GUIDED_TEST_BASE_URL"] = url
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
        request_file = Path(session) / "part2_pilot_requests.json"
        if not request_file.exists():
            return False
        before = request_file.read_text(encoding="utf-8")
        for index, cell in enumerate(notebook.cells):
            client.execute_cell(cell, index)
    after_file = Path(session) / "part2_pilot_requests.json"
    if not after_file.exists():
        return False
    after = after_file.read_text(encoding="utf-8")
    return before == after and before.count('"outcome": "ok"') == 3


def check_isolation():
    project = ROOT / ".source" / "rag-in-practice-samples"
    head = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"], capture_output=True, text=True)
    repo = ROOT.parents[1]
    hub = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    outside = []
    for line in hub.stdout.splitlines():
        path = line.split(maxsplit=1)[-1].replace("\\", "/")
        if path.startswith("rag/part2/") or path.startswith("tools/"):
            continue
        if ".source/" in path or ".session/" in path or ".venv/" in path:
            continue
        if in_release_scope(path):
            continue
        outside.append(line)
    return head.stdout.strip() == SOURCE and not status.stdout.strip() and not outside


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
    """Tracked files, shared history with main, and the working tree.

    A fresh clone has origin/main and no local main. History is the diff
    from the merge base to HEAD, so a later commit on main alone does not
    appear. No shared history is a failure, never a skip.
    """
    repo = Path(repo) if repo is not None else ROOT.parents[1]
    if RELEASE_SCOPE is not None:
        return release_scope_report(repo, _NO_HISTORY)
    listed = _git(repo, ["git", "ls-files"])
    if listed.returncode != 0:
        return False, "git ls-files failed"
    allowed = {".gitignore", "LICENSE", "README.md"}
    bad_tracked = []
    for line in listed.stdout.splitlines():
        path = line.strip().replace("\\", "/")
        if not path or path in allowed or path.startswith("rag/part2/") or path.startswith("tools/"):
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
        if path.startswith("rag/part2/") or path.startswith("tools/"):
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
        return False, _NO_HISTORY
    diff = _git(repo, ["git", "diff", "--name-only", base, "HEAD"])
    if diff.returncode != 0:
        return False, _NO_HISTORY
    paths = [line.strip().replace("\\", "/") for line in diff.stdout.splitlines() if line.strip()]
    bad_hist = [path for path in paths if not (path.startswith("rag/part2/") or path.startswith("tools/"))]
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


def check_cap():
    from fake_provider import StandIn

    stand = StandIn(["500", "429", "timeout", "401", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-cap-")
    live, _setup = _arm(session, stand.url)
    try:
        for number in range(5):
            messages = [
                {"role": "system", "content": "You are a TechNova product support assistant. Answer the customer's question."},
                {"role": "user", "content": "question " + str(number)},
            ]
            _caught(live, "question alone", messages)
            used = read_request_file(session) or []
            if not live._PROVIDER and len(used) < 4:
                live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
                live.connect_model("gemini")
        count = len(stand.requests)
        records = json.loads((Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8"))
    finally:
        stand.close()
    return count == 4 and len(records) == 4


def check_outside(stand):
    before = len(stand.requests)
    session = tempfile.mkdtemp(prefix="part2-out-")
    notebook = prepare(session, "local", test_url=stand.url)
    ranges = part_ranges()
    indexes = [0] + [index + 1 for index in list(ranges[0]) + list(ranges[1])]
    execute_indexes(notebook, indexes)
    return len(stand.requests) == before


def check_credentials():
    from fake_provider import StandIn
    import nbformat

    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part2-leak-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live.route_for_tests(r'%s', 'fixture-key-' + '9f3c', ['yes'] * 8)\n"
            "live._open_connection('gemini', 'fixture-key-' + '9f3c')\n"
            "messages = [{'role': 'system', 'content': 'instruction'}, {'role': 'user', 'content': 'question'}]\n"
            "live.ask('question alone', messages, 'because', _timeout=5)\n"
            % (source, stand.url)
        )
    ]
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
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
    blob = output_text(notebook.cells[0]) + nbformat.writes(notebook)
    for name in ("part2_pilot_log.json", "part2_pilot_requests.json"):
        path = Path(session) / name
        if path.exists():
            blob += path.read_text(encoding="utf-8")
    hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER")
    text = output_text(notebook.cells[0])
    return (
        all(item not in blob for item in hidden)
        and "the provider rejected the key (status 401)" in text
        and STOP_LINE["problem"] in text
    )


def _arm(session, url):
    import guided.live as live
    import guided.setup as setup

    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live.clear_test_route()
    if url:
        live.route_for_tests(url, FAKE_KEY, ["yes"] * 20)
    live._open_connection("gemini", FAKE_KEY)
    return live, setup


def _caught(live, label, messages):
    from guided.setup import GuidedStop

    try:
        live.ask(label, messages, "because", _timeout=1)
    except GuidedStop as exc:
        return str(exc)
    return ""


def check_empty_error():
    import guided.setup as setup
    from guided.setup import GuidedStop

    session = tempfile.mkdtemp(prefix="part2-empty-")
    live, _setup = _arm(session, "http://127.0.0.1:9/v1")
    real = live._send

    def empty(*args, **kwargs):
        raise Exception()

    live._send = empty
    try:
        try:
            live.ask(
                "question alone",
                [{"role": "system", "content": "instruction"}, {"role": "user", "content": "question"}],
                "because",
            )
            return False
        except GuidedStop as exc:
            message = str(exc)
    finally:
        live._send = real
    records = setup.read_requests()
    failed = [item for item in records if item.get("outcome") == "error"]
    pending = [item for item in records if item.get("outcome") == "pending"]
    return "the request failed" in message and "Traceback" not in message and len(failed) == 1 and not pending


def check_six_reasons():
    from fake_provider import StandIn
    import guided.setup as setup

    stand = StandIn(["401", "429", "timeout", "drop"]).start()
    phrases = [
        "the provider rejected the key (status 401)",
        "the provider's rate or quota limit was reached (status 429)",
        "the request timed out",
        "the provider could not be reached",
    ]
    seen = []
    details = []
    try:
        for index, phrase in enumerate(phrases):
            session = tempfile.mkdtemp(prefix="part2-six-")
            live, _setup = _arm(session, stand.url)
            messages = [
                {"role": "system", "content": "instruction"},
                {"role": "user", "content": "question " + str(index)},
            ]
            text = _caught(live, "question alone", messages)
            seen.append(text)
            shown = []
            setup.show_plain = lambda line, box=shown: box.append(line)
            setup.show_details()
            details.append("\n".join(shown))
            if phrase not in text or FAKE_KEY in text:
                break
    finally:
        stand.close()
    # The other two reasons are classified without reading provider text.
    import guided.live as live

    class InternalServerError(Exception):
        status_code = 500

    provider, _name, _status = live._classify(InternalServerError())
    other, _name, _status = live._classify(Exception())
    return (
        len(seen) == 4
        and all(phrases[index] in seen[index] for index in range(4))
        and details[0].splitlines()[0] == "AuthenticationError status 401"
        and details[1].splitlines()[0] == "RateLimitError status 429"
        and details[2].splitlines()[0] == "APITimeoutError"
        and "status" not in details[3].splitlines()[0]
        and all(item.splitlines()[-1] == CONTACT for item in details)
        and provider == "the provider reported an error (status 500)"
        and other == "the request failed"
        and all(FAKE_KEY not in item for item in details)
    )


def check_one_implementation():
    banned = []
    for path in (ROOT / "guided").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s*(import|from)\s+numpy\b", text, re.M):
            banned.append(path.name)
        if re.search(r"\b(corpus|chunkers|retrieval|evidence|questions|generation)\._[A-Za-z0-9]+", text):
            banned.append(path.name + " private")
    return not banned


def check_hosts(stand):
    return all(str(item["path"]).startswith("/") for item in stand.requests)


def check_find(text):
    if "return-policy#1" not in text or "0.403" not in text:
        return False
    project_on_path()
    import corpus
    import retrieval

    texts = corpus.load_source_texts()
    records = corpus.chunk_records(texts, "raw", "fixed", 1000, 100)
    index = retrieval.build_index(records, texts, corpus.chunk_text)
    hits = retrieval.search(index, "How long do I have to return my WH-1000?", top_k=3)
    expected = [("return-policy#1", "0.403"), ("troubleshooting-guide#4", "0.378"), ("return-policy#2", "0.337")]
    for hit, (chunk_id, score) in zip(hits, expected):
        shown = f"{corpus.round_score(hit['score']):.3f}"
        if hit["id"] != chunk_id or shown != score or shown not in text:
            return False
    record = next(item for item in records if item["id"] == "return-policy#1")
    full = corpus.chunk_text(texts, record)
    return full in text


def check_prompts(text):
    instruction = "You are a TechNova product support assistant. Answer the customer's question."
    question = "How long do I have to return my WH-1000?"
    # Display wrap can split the instruction; the sent messages stay unchanged.
    flat = " ".join(text.split())
    return flat.count(instruction) >= 2 and flat.count(question) >= 2 and "Context:" in text


def check_changed(text):
    project = ROOT / ".source" / "rag-in-practice-samples" / "data" / "return-policy.md"
    policy = project.read_text(encoding="utf-8")
    return (
        "20-day return window" in text
        and "15-day return window" in policy
        and "20-day" not in policy
    )


def check_three_requests(requests):
    if len(requests) < 3:
        return False
    bodies = [item["body"] for item in requests[:3]]
    models = [body.get("model") for body in bodies]
    systems = [body["messages"][0]["content"] for body in bodies]
    users = [body["messages"][1]["content"] for body in bodies]
    question = "How long do I have to return my WH-1000?"
    return (
        len(set(models)) == 1
        and len(set(systems)) == 1
        and all(question in item for item in users)
        and "Context:" not in users[0]
        and "15-day" in users[1]
        and "20-day" in users[2]
        and "15-day" not in users[2]
    )


def check_repeat():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 4).start()
    session = tempfile.mkdtemp(prefix="part2-repeat-")
    live, _setup = _arm(session, stand.url)
    base = [
        {"role": "system", "content": "You are a TechNova product support assistant. Answer the customer's question."},
        {"role": "user", "content": "How long do I have to return my WH-1000?"},
    ]
    changed = [
        base[0],
        {"role": "user", "content": "Context:\n20-day return window\n\nQuestion: How long do I have to return my WH-1000?"},
    ]
    try:
        _caught(live, "question alone", base)
        _caught(live, "question alone", base)
        _caught(live, "changed passage", changed)
        first = len(stand.requests)
        for number in range(3):
            extra = [base[0], {"role": "user", "content": "extra " + str(number)}]
            _caught(live, "question alone", extra)
        second = len(stand.requests)
    finally:
        stand.close()
    return first == 2 and second == 4


def _arm(session, url):
    import guided.live as live
    import guided.setup as setup

    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live.clear_test_route()
    if url:
        live.route_for_tests(url, FAKE_KEY, ["yes"] * 20)
    live._open_connection("gemini", FAKE_KEY)
    return live, setup


def check_what(text):
    return (
        "This prompt carried no policy text." in text
        and "it matches the passage supplied in the prompt" in text
        and "you changed a copy of the passage in the prompt" in text
    )


TIME_LABELS = (
    "Time to Ready",
    "Time to first search",
    "Time to stop point 1",
    "Key setup time",
    "Time to first model answer",
    "Time to stop point 2",
)


def find_prepared(notebook, snippet):
    found = [index for index, cell in enumerate(notebook.cells) if snippet in cell_text(cell)]
    if len(found) != 1:
        raise RuntimeError(snippet + " found " + str(found))
    return found[0]


def summary_field(text, label):
    prefix = label + ": "
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped[len(prefix):]
    return ""


def time_lines(text):
    return tuple(summary_field(text, label) for label in TIME_LABELS)


def started_clock(text):
    return summary_field(text, "Started").split("   Finished:")[0].strip()


def execute_indexes_open(notebook, groups):
    """Run groups of cells in one kernel. Return each group's last-cell output."""
    from nbclient import NotebookClient

    os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    captured = []
    with client.setup_kernel():
        for indexes in groups:
            for index in indexes:
                client.execute_cell(notebook.cells[index], index)
            captured.append(output_text(notebook.cells[indexes[-1]]))
    return captured


def check_regressions(local):
    try:
        check_r1_and_r6()
        check_r2_and_r3()
        check_r4()
        check_r5()
        check_r7(local)
        check_r8()
        check_r9_r10_r11(local)
        check_r12()
        check_r13()
        check_r14()
        check_r15()
    except Exception as exc:
        record("R", "regression harness", False, str(exc))


def check_r1_and_r6():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 6).start()
    session = tempfile.mkdtemp(prefix="part2-r1-")
    detail = ""
    ok = False
    try:
        notebook = prepare(session, "local", test_url=stand.url)
        finish_at = find_prepared(notebook, "finish()")
        project_at = find_prepared(notebook, "get_project()")
        install_at = find_prepared(notebook, "install_requirements()")
        predict_at = find_prepared(notebook, "prediction_alone =")
        ask_at = find_prepared(notebook, 'ask("question alone"')
        stop_at = find_prepared(notebook, "checkpoint(1, difference)")
        from nbclient import NotebookClient

        os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
        os.environ["PART2_GUIDED_SESSION_DIR"] = session
        os.environ["PART2_GUIDED_TEST_BASE_URL"] = stand.url
        client = NotebookClient(
            notebook,
            timeout=600,
            kernel_name="python3",
            resources={"metadata": {"path": str(ROOT)}},
            allow_errors=True,
        )
        with client.setup_kernel():
            for index in range(len(notebook.cells)):
                client.execute_cell(notebook.cells[index], index)
            errors = failed_cells(notebook)
            first = output_text(notebook.cells[finish_at])
            client.execute_cell(notebook.cells[project_at], project_at)
            client.execute_cell(notebook.cells[finish_at], finish_at)
            after_setup = output_text(notebook.cells[finish_at])
            # Step 0.1 now ends readiness, so Step 0.2 must finish before a later cell can rerun.
            client.execute_cell(notebook.cells[install_at], install_at)
            notebook.cells[predict_at].source = 'prediction_alone = "a second prediction written on the rerun"\n'
            notebook.cells[stop_at].source = (
                'difference = "only the passage is new"\ncheckpoint(1, difference)\n'
            )
            for index in (predict_at, ask_at, stop_at, finish_at):
                client.execute_cell(notebook.cells[index], index)
            after_rerun = output_text(notebook.cells[finish_at])
        requests = json.loads((Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8"))
        events = read_log(session)
        sessions = {event.get("session") for event in events}
        setups = [event for event in events if event.get("event") == "setup"]
        same_times = time_lines(first) == time_lines(after_setup) == time_lines(after_rerun)
        same_start = started_clock(first) == started_clock(after_setup) == started_clock(after_rerun)
        r6 = (
            not errors
            and same_times
            and same_start
            and "not reached" not in summary_field(after_setup, "Time to Ready")
            and "it will guess or decline" in after_setup
            and len(sessions) == 1
            and len(setups) >= 2
            and started_clock(after_setup) == _clock(setups[0]["time"])
        )
        r1 = (
            r6
            and after_rerun.count("a second prediction written on the rerun") == 1
            and "it will guess or decline" not in after_rerun
            and after_rerun.count("it will give the 15-day window") == 1
            and after_rerun.count("it will say 20 days") == 1
            and after_rerun.count("only the passage is new") == 1
            and "the second prompt carries the passage" not in after_rerun
            and after_rerun.count("only the passage changed") == 1
            and len(requests) == 3
        )
        record("R6", "rerun step 0.1 keeps the summary", r6, "times " + str(time_lines(after_setup)))
        record("R1", "rerun replaces one step and keeps times", r1, after_rerun[-500:])
        ok = True
    except Exception as exc:
        detail = str(exc)
    finally:
        stand.close()
    if not ok:
        record("R6", "rerun step 0.1 keeps the summary", False, detail)
        record("R1", "rerun replaces one step and keeps times", False, detail)


def _clock(value):
    return str(value).replace("T", " ")


def _write_json(folder, name, payload):
    Path(folder, name).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def check_r2_and_r3():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 4).start()
    earlier = tempfile.mkdtemp(prefix="part2-earlier-")
    session = tempfile.mkdtemp(prefix="part2-r2-")
    detail = ""
    ok = False
    try:
        built = prepare(earlier, "local", test_url=stand.url)
        execute(built, earlier, {"PART2_GUIDED_TEST_BASE_URL": stand.url})
        if failed_cells(built):
            raise RuntimeError(failed_cells(built)[0][1][:400])
        events = read_log(earlier)
        requests = json.loads((Path(earlier) / "part2_pilot_requests.json").read_text(encoding="utf-8"))
        if len(requests) != 3:
            raise RuntimeError("earlier attempts " + str(len(requests)))
        for event in events:
            if event.get("event") == "prediction":
                event["text"] = "EARLIER_PREDICTION"
            if event.get("event") == "stop_point":
                event["sentence"] = "EARLIER_SENTENCE"
        for record_item in requests:
            record_item["kind"] = "live"
        _write_json(session, "part2_pilot_log.json", events)
        _write_json(session, "part2_pilot_requests.json", requests)
        fresh = StandIn(["ok"] * 4).start()
        try:
            notebook = prepare(session, "local", test_url=fresh.url)
            finish_at = find_prepared(notebook, "finish()")
            part0 = list(range(0, find_prepared(notebook, "install_requirements()") + 1))
            request_steps = [
                find_prepared(notebook, "results = find(question)"),
                find_prepared(notebook, "context = results[0].text"),
                find_prepared(notebook, "def make_prompt"),
                find_prepared(notebook, "prompt_alone = make_prompt"),
                find_prepared(notebook, "connect_model(provider)"),
                find_prepared(notebook, "prediction_alone ="),
                find_prepared(notebook, 'ask("question alone"'),
                find_prepared(notebook, "prediction_with ="),
                find_prepared(notebook, 'ask("with the passage"'),
                find_prepared(notebook, "context_changed = context.replace"),
                find_prepared(notebook, "prediction_changed ="),
                find_prepared(notebook, 'ask("changed passage"'),
                finish_at,
            ]
            from nbclient import NotebookClient

            os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
            client = NotebookClient(
                notebook,
                timeout=600,
                kernel_name="python3",
                resources={"metadata": {"path": str(ROOT)}},
                allow_errors=True,
            )
            with client.setup_kernel():
                for index in part0 + [finish_at]:
                    client.execute_cell(notebook.cells[index], index)
                part0_summary = output_text(notebook.cells[finish_at])
                before = len(fresh.requests)
                for index in request_steps:
                    client.execute_cell(notebook.cells[index], index)
                again = output_text(notebook.cells[finish_at])
            today = datetime.now().strftime("%Y-%m-%d")
            later_points = (
                "Time to first search",
                "Time to stop point 1",
                "Key setup time",
                "Time to first model answer",
                "Time to stop point 2",
            )
            ready = summary_field(part0_summary, "Time to Ready")
            r2 = (
                started_clock(part0_summary).startswith(today)
                and "2020" not in part0_summary
                and "EARLIER_PREDICTION" not in part0_summary
                and "EARLIER_SENTENCE" not in part0_summary
                and re.fullmatch(r"\d+:\d\d elapsed", ready) is not None
                and all(summary_field(part0_summary, label) == "not reached" for label in later_points)
                and summary_field(part0_summary, "New live answers received") == "0"
                and summary_field(part0_summary, "Attempts used") == "3 of 4"
                and summary_field(part0_summary, "Execution level") == "Not yet at Search complete"
                and "question alone: not reached" in part0_summary
            )
            shown_cells = [
                output_text(notebook.cells[index])
                for index in request_steps
                if 'ask("' in cell_text(notebook.cells[index])
            ]
            kept = json.loads((Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8"))
            r3 = (
                r2
                and len(fresh.requests) == before
                and len(kept) == 3
                and all("Shown again from" in text and "Nothing was sent this time." in text for text in shown_cells)
                and summary_field(again, "New live answers received") == "0"
                and summary_field(again, "Earlier answers shown again") == "3"
                and summary_field(again, "Time to first model answer") == "not reached"
                and summary_field(again, "Attempts used") == "3 of 4"
                and "You received " not in again
                and again.count("No model call was made in this session. 3 stored answers were shown again.") == 1
            )
            record("R2", "second session reports only its own Part 0", r2, part0_summary[-600:])
            record("R3", "stored answers are shown and not sent", r3, again[-600:])
            ok = True
        finally:
            fresh.close()
    except Exception as exc:
        detail = str(exc)
    finally:
        stand.close()
    if not ok:
        record("R2", "second session reports only its own Part 0", False, detail)
        record("R3", "stored answers are shown and not sent", False, detail)


def check_r4():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-r4-")
    try:
        records = []
        for number in range(4):
            records.append(
                {
                    "number": number + 1,
                    "time": "2020-01-15T10:00:0" + str(number),
                    "kind": "live",
                    "provider": "gemini",
                    "model": "gemini-test",
                    "outcome": "error",
                    "prompt": "earlier-prompt-" + str(number),
                    "label": "question alone",
                    "session": "earlier",
                    "error_type": "AuthenticationError",
                    "status": 401,
                }
            )
        _write_json(session, "part2_pilot_requests.json", records)
        _write_json(session, "part2_pilot_log.json", [{"event": "finish", "time": "2020-01-15T10:00:00", "session": "earlier"}])
        live, _setup = _arm(session, stand.url)
        messages = [
            {"role": "system", "content": "a prompt with no stored answer"},
            {"role": "user", "content": "brand new question"},
        ]
        text = _caught(live, "question alone", messages)
        kept = json.loads((Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8"))
        ok = (
            "You have used your four attempts. To see a recorded run, go back to Recorded answers at the start of Part 2." in text
            and len(stand.requests) == 0
            and len(kept) == 4
        )
        record("R4", "cap blocks a new session", ok, text)
    finally:
        stand.close()


def check_r5():
    session = tempfile.mkdtemp(prefix="part2-r5-")
    first = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    execute_indexes(first, [0, find_prepared(first, "get_project()"), find_prepared(first, "install_requirements()")])
    events = read_log(session)
    if not events or events[-1].get("event") != "restart_needed" or not events[-1].get("session"):
        record("R5", "Part 0 restart continues the session", False, str(events[-1] if events else "empty"))
        return
    restart_at = datetime.fromisoformat(events[-1]["time"])
    for event in events:
        if event.get("event") == "setup":
            event["time"] = (restart_at - timedelta(minutes=5, seconds=30)).replace(microsecond=0).isoformat(timespec="seconds")
    _write_json(session, "part2_pilot_log.json", events)
    second = prepare(session, "colab", fills=False)
    project_at = find_prepared(second, "get_project()")
    install_at = find_prepared(second, "install_requirements()")
    finish_at = find_prepared(second, "finish()")
    execute_indexes(second, [0, project_at, install_at, finish_at])
    summary = output_text(second.cells[finish_at])
    done = read_log(session)
    sessions = {event.get("session") for event in done}
    ready = summary_field(summary, "Time to Ready")
    clock = ready.split()[0] if ready else ""
    minutes = -1
    if ":" in clock:
        hours, mins = clock.split(":", 1)
        minutes = int(hours) * 60 + int(mins)
    ok = (
        len(sessions) == 1
        and events[-1]["session"] in sessions
        and minutes >= 5
        and "elapsed" in ready
        and any(event.get("event") == "ready" and event.get("session") == events[-1]["session"] for event in done)
    )
    record("R5", "Part 0 restart continues the session", ok, summary[-400:] or output_text(second.cells[install_at])[-400:])


def check_r7(local):
    session = tempfile.mkdtemp(prefix="part2-r7-")
    _write_json(
        session,
        "part2_pilot_log.json",
        [
            {
                "event": "problem",
                "time": "2020-01-15T10:00:00",
                "session": "earlier",
                "message": "old problem",
                "detail": "EARLIER_PROBLEM_DETAIL",
            }
        ],
    )
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os\n"
            "os.environ['PART2_GUIDED_SESSION_DIR'] = r'%s'\n"
            "from guided.setup import show_details, log_event\n"
            "show_details()\n" % session
        )
    ]
    execute_indexes(notebook, [0])
    quiet = output_text(notebook.cells[0]).strip().splitlines()
    notebook.cells.append(
        new_code(
            "log_event('problem', message='now', detail='THIS_SESSION_DETAIL')\n"
            "show_details()\n"
        )
    )
    execute_indexes(notebook, [0, 1])
    # A second kernel would be a new session. Re-execute both cells in one kernel
    # so the problem logged above belongs to the session show_details is reading.
    noisy = output_text(notebook.cells[1]).strip().splitlines()
    ordinary = _details_after(
        lambda setup: setup.log_event("problem", message="old problem", detail="EARLIER_PROBLEM_DETAIL")
    )
    import guided.setup as setup_mod

    helper_text = {
        path.name: path.read_text(encoding="utf-8") for path in (ROOT / "guided").glob("*.py")
    }
    notebook_text = NOTEBOOK.read_text(encoding="utf-8")
    run_text = combined(local) if local is not None else ""
    elsewhere = []
    if CONTACT in notebook_text:
        elsewhere.append("notebook")
    if CONTACT in run_text:
        elsewhere.append("run")
    for name, text in helper_text.items():
        if name != "setup.py" and "Still stuck?" in text:
            elsewhere.append(name)
    ok = (
        ordinary == ["No problem has been recorded in this session.", CONTACT]
        and quiet == ["No problem has been recorded in this session.", *WITHHELD.splitlines(), CONTACT]
        and "EARLIER_PROBLEM_DETAIL" not in "\n".join(quiet + noisy)
        and noisy == [*WITHHELD.splitlines(), "THIS_SESSION_DETAIL", CONTACT]
        and noisy.count(CONTACT) == 1
        and setup_mod.CONTACT_LINE == CONTACT
        and not elsewhere
    )
    detail = "quiet=" + " | ".join(quiet) + " noisy=" + " | ".join(noisy) + " elsewhere=" + ",".join(elsewhere)
    record("R7", "show_details is this session and ends with the contact line", ok, detail)


def check_r8():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-r8-")
    try:
        live, setup = _arm(session, stand.url)
        messages = [
            {"role": "system", "content": "baseline instruction"},
            {"role": "user", "content": "baseline question"},
        ]
        prompt_key = live._prompt_key(messages)
        _write_json(
            session,
            "part2_pilot_log.json",
            [
                {"event": "setup", "time": "2020-01-15T10:00:00"},
                {"event": "prediction", "time": "2020-01-15T10:00:01", "label": "question alone", "text": "BASELINE_PREDICTION"},
                {"event": "problem", "time": "2020-01-15T10:00:02", "message": "old", "detail": "BASELINE_DETAIL"},
                {"event": "finish", "time": "2020-01-15T10:00:03", "level": "Complete"},
            ],
        )
        records = [
            {
                "number": 1,
                "time": "2020-01-15T10:00:04",
                "kind": "live",
                "provider": "gemini",
                "model": "gemini-test",
                "outcome": "ok",
                "prompt": prompt_key,
                "label": "question alone",
                "text": "stored baseline answer",
            }
        ]
        for number in range(2, 5):
            records.append(
                {
                    "number": number,
                    "time": "2020-01-15T10:00:0" + str(number),
                    "kind": "live",
                    "provider": "gemini",
                    "model": "gemini-test",
                    "outcome": "error",
                    "prompt": "baseline-miss-" + str(number),
                    "label": "question alone",
                    "error_type": "Exception",
                }
            )
        _write_json(session, "part2_pilot_requests.json", records)
        setup.reset_kernel_for_tests()
        loaded = setup.read_events()
        if len(loaded) != 4:
            raise RuntimeError("baseline log did not load")
        import guided.checks as checks

        shown = []
        real_markdown = checks.show_markdown
        checks.show_markdown = lambda text: shown.append(text)
        try:
            checks.finish()
        finally:
            checks.show_markdown = real_markdown
        summary = "\n".join(shown)
        lines = []
        real_plain = setup.show_plain
        setup.show_plain = lambda text: lines.append(text)
        try:
            setup.show_details()
        finally:
            setup.show_plain = real_plain
        again = []
        real_live = (live.show_plain, live.show_markdown, live.show_labeled)
        live.show_plain = live.show_markdown = again.append
        live.show_labeled = _label_box(again)
        try:
            again.append(_caught(live, "question alone", messages))
        finally:
            live.show_plain, live.show_markdown, live.show_labeled = real_live
        kept = setup.read_requests()
        fresh = [
            {"role": "system", "content": "unseen"},
            {"role": "user", "content": "unseen question"},
        ]
        blocked = _caught(live, "with the passage", fresh)
        kept_after = setup.read_requests()
        ok = (
            "BASELINE_PREDICTION" not in summary
            and "BASELINE_DETAIL" not in summary
            and summary_field(summary, "Attempts used") == "4 of 4"
            and summary_field(summary, "New live answers received") == "0"
            and lines[0] == "No problem has been recorded in this session."
            and lines[-1] == CONTACT
            and lines.count(WITHHELD) == 1
            and "BASELINE_DETAIL" not in "\n".join(lines)
            and "stored baseline answer" not in "\n".join([summary, *lines, *again])
            and "saved a reply for this prompt in a form the notebook can't check" in "\n".join(again)
            and len(kept) == 4
            and len(kept_after) == 4
            and len(stand.requests) == 0
            and "You have used your four attempts" in blocked
            and all("session" not in item for item in kept_after)
        )
        record("R8", "baseline log loads as an earlier session", ok, summary[-400:])
    finally:
        stand.close()


def check_r9_r10_r11(local):
    notebook = load_nb()
    source = cell_text(notebook.cells[0])
    img_lines = [line for line in source.splitlines() if "<img " in line]
    logo_ok = False
    logo_detail = "img lines " + str(len(img_lines))
    if len(img_lines) == 1:
        line = img_lines[0]
        marker = "&nbsp;"
        logo = line[: line.index(marker) + len(marker)] if marker in line else ""
        digest = hashlib.sha256(logo.encode("utf-8")).hexdigest()
        match = re.search(r"base64,([A-Za-z0-9+/=]+)", logo)
        raw = base64.b64decode(match.group(1)) if match else b""
        file_text = NOTEBOOK.read_text(encoding="utf-8")
        markdown = "\n".join(cell_text(cell) for cell in notebook.cells if cell.cell_type == "markdown")
        logo_ok = (
            digest == LOGO_LINE_SHA
            and len(raw) == 989
            and hashlib.sha256(raw).hexdigest() == PNG_SHA
            and line[len(logo):].startswith(" **AI in Practice Hub**")
            and source.count(logo) == 1
            and '"attachments"' not in file_text
            and "<svg" not in markdown
            and 'src="http' not in file_text
            and "src='http" not in file_text
        )
        logo_detail = "sha " + digest + " bytes " + str(len(raw))
    markdown_cells = [cell for cell in notebook.cells if cell.cell_type == "markdown"]
    last = cell_text(markdown_cells[-1])
    whole = "\n".join(cell_text(cell) for cell in notebook.cells)
    feedback_ok = (
        whole.count(FEEDBACK) == 1
        and FEEDBACK in last
        and last.index(FEEDBACK) < last.index("© 2026 AI in Practice Hub")
    )
    record("R11", "feedback message once, before the copyright line", feedback_ok)
    helper_text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "guided").glob("*.py"))
    run_text = combined(local) if local is not None else ""
    phrase_ok = (
        "feedback form" not in whole.lower()
        and "feedback form" not in helper_text.lower()
        and "feedback form" not in run_text.lower()
        and "**Your session summary**" in run_text
    )
    html_ok = False
    html_detail = "no local run"
    if local is not None and EXPORTER.exists():
        import nbformat

        spec = importlib.util.spec_from_file_location("hub_export_html", EXPORTER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        folder = Path(tempfile.mkdtemp(prefix="part2-html-"))
        executed = folder / "executed.ipynb"
        nbformat.write(local, executed)
        html_ok = True
        counts = []
        for theme in ("light", "dark"):
            target = folder / ("part2-" + theme + ".html")
            module.export_html(executed, target, theme)
            html = target.read_text(encoding="utf-8")
            images = re.findall(r"<img\b[^>]*>", html)
            logos = [tag for tag in images if 'alt="Logo"' in tag]
            separate = ("This session\n  Execution level:" in html) or ("This session\r\n  Execution level:" in html)
            counts.append((len(logos), separate, html.count('id="hub-reading-width"'), "feedback form" not in html.lower()))
            if not (len(logos) == 1 and separate and "feedback form" not in html.lower()):
                html_ok = False
                spot = html.find("This session")
                html_detail = html[max(0, spot - 80): spot + 180].replace("\n", "\\n")
        if html_ok:
            html_detail = str(counts)
        logo_ok = logo_ok and html_ok
    elif local is None:
        logo_ok = False
        phrase_ok = False
    record("R10", "header logo line and one Logo image", logo_ok, logo_detail if logo_ok else html_detail)
    record("R9", "session summary heading and one line each", phrase_ok and html_ok, html_detail)


def check_r12():
    from fake_provider import StandIn
    import guided.checks as checks
    import guided.setup as setup

    hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER", "Bearer ")
    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part2-r12-")
    try:
        live, _setup = _arm(session, stand.url)
        blob, summary, details = _reject_and_collect(live, checks, setup)
        for name in ("part2_pilot_log.json", "part2_pilot_requests.json"):
            blob += (Path(session) / name).read_text(encoding="utf-8")
        rejected_ok = all(item not in blob for item in hidden) and "the provider rejected the key" in blob
    finally:
        stand.close()
    session2 = tempfile.mkdtemp(prefix="part2-r12b-")
    live, _setup = _arm(session2, "http://127.0.0.1:9/v1")
    real = live._send

    def empty(*args, **kwargs):
        raise Exception()

    live._send = empty
    try:
        blob2, summary2, details2 = _reject_and_collect(live, checks, setup)
        for name in ("part2_pilot_log.json", "part2_pilot_requests.json"):
            blob2 += (Path(session2) / name).read_text(encoding="utf-8")
        empty_ok = (
            all(item not in blob2 for item in hidden)
            and "the request failed" in blob2
            and details2.splitlines()[0] == "Exception"
            and FAKE_KEY not in summary2
        )
    finally:
        live._send = real
    record(
        "R12",
        "no key or provider text in summary, details or logs",
        rejected_ok and empty_ok,
        "" if rejected_ok and empty_ok else "rejected " + str(rejected_ok) + " empty " + str(empty_ok),
    )


def _reject_and_collect(live, checks, setup):
    shown = []
    real = {
        "live_plain": live.show_plain,
        "live_markdown": live.show_markdown,
        "setup_plain": setup.show_plain,
        "setup_markdown": setup.show_markdown,
        "checks_markdown": checks.show_markdown,
    }
    live.show_plain = lambda text: shown.append(text)
    live.show_markdown = lambda text: shown.append(text)
    setup.show_plain = lambda text: shown.append(text)
    setup.show_markdown = lambda text: shown.append(text)
    checks.show_markdown = lambda text: shown.append(text)
    try:
        messages = [
            {"role": "system", "content": "instruction"},
            {"role": "user", "content": "question"},
        ]
        stopped = _caught(live, "question alone", messages)
        shown.append(stopped)
        checks.finish()
        before = len(shown)
        setup.show_details()
        details = "\n".join(shown[before:])
    finally:
        live.show_plain = real["live_plain"]
        live.show_markdown = real["live_markdown"]
        setup.show_plain = real["setup_plain"]
        setup.show_markdown = real["setup_markdown"]
        checks.show_markdown = real["checks_markdown"]
    summary = "\n".join(shown)
    return summary + "\n" + details, summary, details


def _reader_visible_text():
    """Notebook cells and helper strings a reader can be shown."""
    import ast

    chunks = [cell_text(cell) for cell in load_nb().cells]
    for path in sorted((ROOT / "guided").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                chunks.append(node.value)
    return "\n".join(chunks)


def _without_series_links(text):
    """A series-article link whose text is Part 5 is not a Part 5 step."""

    def markdown(match):
        label = match.group(1)
        if "Part 5" in label and "Part 3" not in label and "Part 4" not in label and "Step" not in label:
            return ""
        return match.group(0)

    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", markdown, text)

    def html(match):
        label = match.group(1)
        if "Part 5" in label and "Part 3" not in label and "Part 4" not in label and "Step" not in label:
            return ""
        return match.group(0)

    return re.sub(r"<a\b[^>]*>(.*?)</a>", html, text, flags=re.I | re.S)


def check_r13():
    """Prompt R1. Part names a reader can see belong to this exercise."""
    ending = "No key? To see a recorded run, go back to Recorded answers at the start of Part 2."
    purpose = "The client used only in Part 2, to call the model."
    live = (ROOT / "guided" / "live.py").read_text(encoding="utf-8")
    setup = (ROOT / "guided" / "setup.py").read_text(encoding="utf-8")
    mentions = sorted(set(re.findall(r"Part [345]", _without_series_links(_reader_visible_text()))))
    messages_ok = live.count(ending) == 2 and "To skip Part 3, run show_recorded_run()." not in live
    row_ok = '"openai": "' + purpose + '",' in setup
    record(
        "R13",
        "prompt R1: reader text names this exercise, not Part 3, 4 or a Part 5 step",
        messages_ok and row_ok and not mentions,
        "" if messages_ok and row_ok and not mentions else "messages " + str(messages_ok) + " row " + str(row_ok) + " " + ", ".join(mentions),
    )


def check_r14():
    """Prompt R2. Three runs of one stored step count as one stored answer."""
    from fake_provider import StandIn

    name = "one stored step three times counts as one stored answer"
    stand = StandIn(["ok"] * 4).start()
    earlier = tempfile.mkdtemp(prefix="part2-r14-earlier-")
    session = tempfile.mkdtemp(prefix="part2-r14-")
    detail = ""
    recorded = False
    try:
        built = prepare(earlier, "local", test_url=stand.url)
        execute(built, earlier, {"PART2_GUIDED_TEST_BASE_URL": stand.url})
        if failed_cells(built):
            raise RuntimeError(failed_cells(built)[0][1][:400])
        events = read_log(earlier)
        requests = json.loads((Path(earlier) / "part2_pilot_requests.json").read_text(encoding="utf-8"))
        if len(requests) != 3:
            raise RuntimeError("earlier attempts " + str(len(requests)))
        for record_item in requests:
            record_item["kind"] = "live"
        _write_json(session, "part2_pilot_log.json", events)
        _write_json(session, "part2_pilot_requests.json", requests)
        fresh = StandIn(["ok"] * 4).start()
        try:
            notebook = prepare(session, "local", test_url=fresh.url)
            finish_at = find_prepared(notebook, "finish()")
            part0 = list(range(0, find_prepared(notebook, "install_requirements()") + 1))
            lead = [
                find_prepared(notebook, "results = find(question)"),
                find_prepared(notebook, "context = results[0].text"),
                find_prepared(notebook, "def make_prompt"),
                find_prepared(notebook, "prompt_alone = make_prompt"),
                find_prepared(notebook, "connect_model(provider)"),
                find_prepared(notebook, "prediction_alone ="),
            ]
            ask_at = find_prepared(notebook, 'ask("question alone"')
            from nbclient import NotebookClient

            os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
            client = NotebookClient(
                notebook,
                timeout=600,
                kernel_name="python3",
                resources={"metadata": {"path": str(ROOT)}},
                allow_errors=True,
            )
            with client.setup_kernel():
                for index in part0 + lead:
                    client.execute_cell(notebook.cells[index], index)
                attempts_before = len(json.loads((Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8")))
                http_before = len(fresh.requests)
                shown_runs = []
                for _ in range(3):
                    client.execute_cell(notebook.cells[ask_at], ask_at)
                    shown_runs.append(output_text(notebook.cells[ask_at]))
                client.execute_cell(notebook.cells[finish_at], finish_at)
                summary = output_text(notebook.cells[finish_at])
            kept = json.loads((Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8"))
            events_now = read_log(session)
            finish_events = [event for event in events_now if event.get("event") == "finish"]
            this_id = finish_events[-1].get("session") if finish_events else ""
            this_shown = [
                event
                for event in events_now
                if event.get("event") == "shown_again" and event.get("session") == this_id
            ]
            passed = (
                attempts_before == 3
                and len(kept) == attempts_before
                and len(fresh.requests) == http_before
                and summary_field(summary, "Earlier answers shown again") == "1"
                and summary_field(summary, "New live answers received") == "0"
                and summary_field(summary, "Attempts used") == "3 of 4"
                and summary.count("No model call was made in this session. 1 stored answer was shown again.") == 1
                and len(this_shown) == 3
                and all("Shown again from" in text and "Nothing was sent this time." in text for text in shown_runs)
            )
            record("R14", name, passed, "" if passed else summary[-500:])
            recorded = True
        finally:
            fresh.close()
    except Exception as exc:
        detail = str(exc)
    finally:
        stand.close()
    if not recorded:
        record("R14", name, False, detail)


def check_r15():
    """Prompt R3. Part 0 alone, over an earlier live run, is not Partial."""
    name = "Part 0 only in a second session is not yet at Search complete"
    session = tempfile.mkdtemp(prefix="part2-r15-")
    try:
        requests = []
        for number, label in enumerate(("question alone", "with the passage", "changed passage"), start=1):
            requests.append(
                {
                    "number": number,
                    "time": "2020-01-15T10:00:0" + str(number),
                    "kind": "live",
                    "provider": "gemini",
                    "model": "gemini-test",
                    "outcome": "ok",
                    "prompt": "earlier-" + label,
                    "label": label,
                    "session": "earlier-session",
                    "text": "earlier answer",
                }
            )
        events = [
            {
                "event": "stop_point",
                "time": "2020-01-15T10:05:00",
                "session": "earlier-session",
                "number": 2,
                "sentence": "EARLIER_SENTENCE",
            }
        ]
        _write_json(session, "part2_pilot_requests.json", requests)
        _write_json(session, "part2_pilot_log.json", events)
        notebook = prepare(session, "local")
        finish_at = find_prepared(notebook, "finish()")
        part0 = list(range(0, find_prepared(notebook, "install_requirements()") + 1))
        execute_indexes(notebook, part0 + [finish_at])
        summary = output_text(notebook.cells[finish_at])
        ready = summary_field(summary, "Time to Ready")
        ok = (
            not failed_cells(notebook)
            and summary_field(summary, "Execution level") == "Not yet at Search complete"
            and "Execution level: Partial" not in summary
            and summary_field(summary, "New live answers received") == "0"
            and summary_field(summary, "Earlier answers shown again") == "0"
            and re.fullmatch(r"\d+:\d\d elapsed", ready) is not None
            and summary_field(summary, "Time to stop point 1") == "not reached"
            and "EARLIER_SENTENCE" not in summary
        )
        record("R15", name, ok, "" if ok else summary[-500:])
    except Exception as exc:
        record("R15", name, False, str(exc))


def _messages(text):
    return [
        {"role": "system", "content": INSTRUCTION},
        {"role": "user", "content": text},
    ]


def _pending(live, text, number=1, outcome="pending", label="question alone"):
    return {
        "number": number,
        "time": "2026-12-17T10:00:00",
        "kind": "stand-in",
        "provider": "gemini",
        "model": "gemini-test",
        "outcome": outcome,
        "prompt": live._prompt_key(_messages(text)),
        "label": label,
        "session": "earlier",
    }


def read_request_file(session):
    path = Path(session) / REQUEST_NAME
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def minutes_of(value):
    clock = value.split()[0]
    if ":" not in clock:
        return -1
    hours, mins = clock.split(":", 1)
    return int(hours) * 60 + int(mins)


def _stamp(moment):
    return moment.replace(microsecond=0).isoformat(timespec="seconds")


def _record_pair(number, name, result):
    ok, detail = result
    record(number, name, ok, "" if ok else detail)
    if ok and detail:
        print(str(number) + " evidence " + detail, flush=True)


# Answer correction 04. What a step says when an older notebook saved text that can't be checked.
WITHHELD = (
    "Some saved text in this exercise's session records, in the folder set with PART2_GUIDED_SESSION_DIR, is in a form "
    "the notebook can't check. The notebook doesn't show it, doesn't count it as an answer and does not delete it. "
    "Attempts already used stay used. Text like this could contain an API key or part of one. To be safe:\n"
    "- Don't share those session records, or an earlier copy of this notebook that shows the reply.\n"
    "- If you have already shared either one, revoke the key you used then at your provider."
)


def _current_answer(messages, label, **facts):
    """One answer as the current notebook saves it. ask() gets it from a loopback stand-in.

    facts replace only number, time, session, kind, provider or model. No caller adds the mark of a checked answer by hand."""
    import guided.setup as setup
    from fake_provider import StandIn

    held = os.environ.get("PART2_GUIDED_SESSION_DIR")
    session = tempfile.mkdtemp(prefix="part2-current-answer-")
    stand = StandIn(["ok"]).start()
    try:
        live, _setup = _arm(session, stand.url)
        _caught(live, label, messages)
        live.clear_test_route()
    finally:
        stand.close()
        if held is None:
            os.environ.pop("PART2_GUIDED_SESSION_DIR", None)
        else:
            os.environ["PART2_GUIDED_SESSION_DIR"] = held
        setup.reset_kernel_for_tests()
    (answer,) = read_request_file(session)
    if answer.get("outcome") != "ok" or set(facts) - {"number", "time", "session", "kind", "provider", "model"}:
        raise RuntimeError("no current answer")
    return {**answer, **facts}


def _details_after(write):
    """What show_details() shows in a new session, after write(setup) made an earlier one in the same folder."""
    import guided.setup as setup

    os.environ["PART2_GUIDED_SESSION_DIR"] = tempfile.mkdtemp(prefix="part2-details-")
    setup.reset_kernel_for_tests()
    write(setup)
    setup.reset_kernel_for_tests()
    shown = []
    real = setup.show_plain
    setup.show_plain = shown.append
    try:
        setup.show_details()
    finally:
        setup.show_plain = real
    return shown


def _live_record(number, outcome, session="THIS", label="question alone", current=True):
    """A prepared attempt. An answer comes from the current notebook, unless current is False: then it is an older one."""
    if outcome == "ok" and current:
        return _current_answer(
            _messages("prompt-" + str(number)), label,
            number=number, time="2026-12-17T12:00:0" + str(number), session=session, kind="live",
        )
    return {
        "number": number,
        "time": "2026-12-17T12:00:0" + str(number),
        "kind": "live",
        "provider": "gemini",
        "model": "gemini-test",
        "outcome": outcome,
        "prompt": "prompt-" + str(number),
        "label": label,
        "session": session,
        "text": "answer" if outcome == "ok" else "",
    }


def _prepared_summary(events, requests):
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part2-prepared-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    os.environ["PART2_GUIDED_TEST_BASE_URL"] = "http://127.0.0.1:9/v1"
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    sid = setup.current_session_id()
    for event in events:
        event["session"] = sid
    for item in requests:
        item["session"] = sid
    _write_json(session, LOG_NAME, events)
    _write_json(session, REQUEST_NAME, requests)
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish()
    finally:
        checks.show_markdown = real
    return "\n".join(shown)


def _finish_prepared(events, requests):
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part2-opening-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART2_GUIDED_CONFIRM", None)
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    sid = setup.current_session_id()
    prepared_events = []
    for event in events:
        item = dict(event)
        if item.get("session") == "THIS":
            item["session"] = sid
        prepared_events.append(item)
    prepared_requests = []
    for record_item in requests:
        item = dict(record_item)
        if item.get("session") == "THIS":
            item["session"] = sid
        prepared_requests.append(item)
    if prepared_events:
        _write_json(session, LOG_NAME, prepared_events)
    if prepared_requests:
        _write_json(session, REQUEST_NAME, prepared_requests)
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    try:
        checks.finish()
    finally:
        checks.show_markdown = real
    return "\n".join(shown)


def _denies_call(summary):
    return "did not call a model" not in summary and "No model call was made" not in summary


def check_timing():
    record("T1", "restart within 5 minutes continues the session", check_t1())
    record("T2", "restart after 31 minutes is a new session", check_t2())
    record("T3", "a 20 minute gap is elapsed and not active time", check_t3())
    record("T4", "a 10 minute gap leaves nothing out", check_t4())
    record("T5", "a point before a gap keeps the same time", check_t5())
    record("T6", "every time is elapsed or estimated", check_t6())
    _record_pair("T7", "idle time before finish is left out twice", check_t7())
    record(
        "T8",
        "rerun, second session and stale log still pass",
        any(item[0] == "R1" and item[2] for item in RESULTS)
        and any(item[0] == "R2" and item[2] for item in RESULTS)
        and any(item[0] == "R8" and item[2] for item in RESULTS),
    )


def _restart_then(age_for_restart=None, backdate_setup=None):
    session = tempfile.mkdtemp(prefix="part2-restart-case-")
    first = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    execute_indexes(
        first,
        [0, find_prepared(first, "get_project()"), find_prepared(first, "install_requirements()")],
    )
    events = read_log(session)
    if not events or events[-1].get("event") != "restart_needed":
        return session, None, ""
    if backdate_setup:
        for event in events:
            if event.get("event") == "setup":
                restart = datetime.fromisoformat(events[-1]["time"])
                event["time"] = _stamp(restart - backdate_setup)
    if age_for_restart is not None:
        events[-1]["time"] = _stamp(datetime.now() - age_for_restart)
    _write_json(session, LOG_NAME, events)
    import guided.setup as setup

    setup.reset_kernel_for_tests()
    second = prepare(session, "colab", fills=False)
    project_at = find_prepared(second, "get_project()")
    install_at = find_prepared(second, "install_requirements()")
    finish_at = find_prepared(second, "finish()")
    execute_indexes(second, [0, project_at, install_at, finish_at])
    return session, events[-1]["session"], output_text(second.cells[finish_at])


def check_t1():
    import guided.setup as setup

    folder = tempfile.mkdtemp(prefix="part2-window-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = folder
    when = _stamp(datetime.now() - timedelta(minutes=5))
    _write_json(folder, LOG_NAME, [{"event": "restart_needed", "time": when, "session": "kept-id"}])
    setup.reset_kernel_for_tests()
    continued = setup.current_session_id() == "kept-id"
    session, old_id, summary = _restart_then(backdate_setup=timedelta(minutes=5, seconds=30))
    done = read_log(session)
    sessions = {event.get("session") for event in done}
    ready = summary_field(summary, "Time to Ready")
    return (
        continued
        and old_id is not None
        and sessions == {old_id}
        and minutes_of(ready) >= 5
        and "elapsed" in ready
        and "not reached" not in ready
    )


def check_t2():
    import guided.setup as setup

    folder = tempfile.mkdtemp(prefix="part2-window-closed-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = folder
    when = _stamp(datetime.now() - timedelta(minutes=31))
    _write_json(folder, LOG_NAME, [{"event": "restart_needed", "time": when, "session": "kept-id"}])
    setup.reset_kernel_for_tests()
    closed = setup.current_session_id() != "kept-id"
    session = tempfile.mkdtemp(prefix="part2-t2-")
    old_id = "kept-id"
    events = [
        {"event": "setup", "time": _stamp(datetime.now() - timedelta(minutes=40)), "session": old_id},
        {"event": "ready", "time": _stamp(datetime.now() - timedelta(minutes=39)), "session": old_id},
        {
            "event": "restart_needed",
            "time": _stamp(datetime.now() - timedelta(minutes=31)),
            "session": old_id,
        },
    ]
    _write_json(session, LOG_NAME, events)
    notebook = prepare(session, "local", fills=False)
    project_at = find_prepared(notebook, "get_project()")
    finish_at = find_prepared(notebook, "finish()")
    execute_indexes(notebook, [0, project_at, finish_at])
    summary = output_text(notebook.cells[finish_at])
    done = read_log(session)
    finish = [event for event in done if event.get("event") == "finish"]
    new_id = finish[-1].get("session") if finish else ""
    today = datetime.now().strftime("%Y-%m-%d")
    later = (
        "Time to Ready",
        "Time to first search",
        "Time to stop point 1",
        "Key setup time",
        "Time to first model answer",
        "Time to stop point 2",
    )
    return (
        closed
        and new_id
        and new_id != old_id
        and started_clock(summary).startswith(today)
        and all(summary_field(summary, label) == "not reached" for label in later)
    )


def check_t3():
    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=24))},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=23))},
        {"event": "stop_point", "number": 1, "sentence": "the passage", "time": _stamp(base - timedelta(minutes=22))},
        {"event": "connect", "result": "ok", "time": _stamp(base - timedelta(minutes=2))},
        {"event": "stop_point", "number": 2, "sentence": "only the passage", "time": _stamp(base)},
    ]
    summary = _prepared_summary(events, [])
    later = summary_field(summary, "Time to stop point 2")
    closing = summary_field(summary, "Estimated active learning time")
    return (
        later.startswith("0:24 elapsed")
        and "estimated active 0:04" in later
        and "1 break of 0:20" in closing
        and "estimated active" not in summary_field(summary, "Time to stop point 1")
    )


def check_t4():
    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=10))},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=10))},
        {"event": "stop_point", "number": 2, "sentence": "short gap", "time": _stamp(base)},
    ]
    summary = _prepared_summary(events, [])
    stop2 = summary_field(summary, "Time to stop point 2")
    closing = summary_field(summary, "Estimated active learning time")
    return (
        stop2 == "0:10 elapsed"
        and "estimated active" not in stop2
        and closing.endswith("(no break left out)")
    )


def check_t5():
    base = datetime.now().replace(microsecond=0)
    before = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=4))},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=3))},
        {"event": "stop_point", "number": 1, "sentence": "the passage", "time": _stamp(base - timedelta(minutes=2))},
    ]
    after = before + [
        {"event": "connect", "result": "ok", "time": _stamp(base)},
    ]
    first = _prepared_summary([dict(item) for item in before], [])
    second = _prepared_summary([dict(item) for item in after], [])
    return summary_field(first, "Time to stop point 1") == summary_field(second, "Time to stop point 1")


def check_t6():
    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=3))},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=2))},
        {"event": "first_search", "time": _stamp(base - timedelta(minutes=1))},
        {"event": "stop_point", "number": 1, "sentence": "the passage", "time": _stamp(base)},
    ]
    summary = _prepared_summary(events, [])
    labels = (
        "Time to Ready",
        "Time to first search",
        "Time to stop point 1",
        "Key setup time",
        "Time to first model answer",
        "Time to stop point 2",
    )
    values = [summary_field(summary, label) for label in labels]
    active = summary_field(summary, "Estimated active learning time")
    labeled = all(value == "not reached" or "elapsed" in value for value in values)
    return labeled and ("estimated" in active or "no break left out" in active)


def check_t7():
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part2-t7-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    sid = setup.current_session_id()
    shown = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=shown: box.append(text)
    first = ""
    second = ""
    closing = ""
    ok = False
    try:
        # finish() keeps the microseconds of the live clock in its end time, and
        # the floating-point subtraction can drop an exact minute to the minute
        # before. This is a known limitation of the estimated-time display in
        # Parts 2 and 6, deferred to a later helpers update as backlog item
        # RAG-B2-TIME-1. The fixed clock keeps this check about break exclusion
        # and does not change the display.
        now = datetime.now().replace(microsecond=0)

        class _FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                if tz is None:
                    return now
                return now.replace(tzinfo=tz)

        checks.datetime = _FixedDateTime
        events = [
            {"event": "setup", "time": _stamp(now - timedelta(hours=2, minutes=20)), "session": sid},
            {"event": "ready", "time": _stamp(now - timedelta(hours=2, minutes=11)), "session": sid},
            {
                "event": "stop_point",
                "number": 1,
                "sentence": "the passage",
                "time": _stamp(now - timedelta(hours=2, minutes=2)),
                "session": sid,
            },
        ]
        _write_json(session, LOG_NAME, events)
        shown.clear()
        checks.finish()
        first = "\n".join(shown)
        shown.clear()
        checks.finish()
        second = "\n".join(shown)
        closing = summary_field(first, "Estimated active learning time")
        ok = (
            closing.startswith("0:18")
            and "1 break of 2:02" in closing
            and summary_field(first, "Estimated active learning time")
            == summary_field(second, "Estimated active learning time")
            and time_lines(first) == time_lines(second)
        )
    finally:
        checks.show_markdown = real
        checks.datetime = datetime
    if checks.datetime is not datetime:
        return False, "datetime class was not restored"
    return ok, closing + " | " + summary_field(second, "Estimated active learning time")


def check_questions():
    record("Q1", "unknown is reported and keeps its attempt", check_q1())
    record("Q2", "first interrupted run sends nothing", check_q_runs(1))
    record("Q3", "three more runs send nothing", check_q_runs(3))
    record("Q4", "typed yes sends one request", check_q4())
    record("Q5", "stored answer is shown and nothing is sent", check_q5())
    record("Q6", "yes does not carry to the other step", check_q6())
    record("Q7", "no ask and no send when the cap is used", check_q7())
    record("Q8", "run all without input stops once", check_q8())
    record("Q9", "timeout is a failure and never unknown", check_q9())
    record("Q10", "no key or provider text in the new block", check_q10())
    _record_pair("Q11", "typed confirmation uses the kernel input", check_q11())


def check_q1():
    session = tempfile.mkdtemp(prefix="part2-q1-")
    live, setup = _arm(session, "http://127.0.0.1:9/v1")
    _write_json(session, REQUEST_NAME, [_pending(live, "question alone prompt")])
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    live.connect_model()
    line = live._attempts_text()
    import guided.checks as checks

    summary = []
    checks.show_markdown = lambda text, box=summary: box.append(text)
    checks.finish()
    blob = "\n".join(shown + summary)
    records = read_request_file(session)
    return (
        "3 of 4 attempts remain." in blob
        and "Unknown: 1." in line
        and "Outcome unknown: 1" in blob
        and records[0]["outcome"] == "unknown"
        and "Answers: 0. Failed: 0. Unknown: 1." in line
    )


def check_q_runs(times):
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 3).start()
    session = tempfile.mkdtemp(prefix="part2-qrun-")
    live, _setup = _arm(session, stand.url)
    messages = _messages("question alone prompt")
    _write_json(session, REQUEST_NAME, [_pending(live, "question alone prompt")])
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    texts = []
    try:
        for _ in range(times):
            shown.clear()
            live.route_for_tests(stand.url, FAKE_KEY, [])
            text = _caught(live, "question alone", messages)
            texts.append(text + "\n" + "\n".join(shown))
    finally:
        stand.close()
    return len(stand.requests) == 0 and all(
        INTERRUPTED in text and "Nothing was sent, and no attempt was used." in text for text in texts
    )


def check_q4():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-q4-")
    live, _setup = _arm(session, stand.url)
    _write_json(session, REQUEST_NAME, [_pending(live, "question alone prompt")])
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        _caught(live, "question alone", _messages("question alone prompt"))
        records = read_request_file(session)
        line = live._attempts_text(records)
    finally:
        stand.close()
        os.environ.pop("PART2_GUIDED_CONFIRM", None)
    outcomes = [item.get("outcome") for item in records]
    return (
        len(stand.requests) == 1
        and outcomes.count("unknown") == 1
        and outcomes.count("ok") == 1
        and "Answers: 1. Failed: 0. Unknown: 1." in line
    )


def check_q5():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-q5-")
    live, _setup = _arm(session, stand.url)
    messages = _messages("question alone prompt")
    _write_json(session, REQUEST_NAME, [_pending(live, "question alone prompt")])
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    live.show_markdown = lambda text, box=shown: box.append(text)
    live.show_labeled = _label_box(shown)
    try:
        _caught(live, "question alone", messages)
        first = len(stand.requests)
        shown.clear()
        _caught(live, "question alone", messages)
        blob = "\n".join(shown)
    finally:
        stand.close()
        os.environ.pop("PART2_GUIDED_CONFIRM", None)
    return first == 1 and len(stand.requests) == 1 and "Shown again from" in blob and "Nothing was sent this time." in blob


def check_q6():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 2).start()
    session = tempfile.mkdtemp(prefix="part2-q6-")
    live, _setup = _arm(session, stand.url)
    first = _messages("passage prompt")
    second = _messages("changed prompt")
    _write_json(
        session,
        REQUEST_NAME,
        [
            _pending(live, "passage prompt", 1, label="with the passage"),
            {
                **_pending(live, "changed prompt", 2, label="changed passage"),
                "prompt": live._prompt_key(second),
                "label": "changed passage",
            },
        ],
    )
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    try:
        _caught(live, "with the passage", first)
        live.route_for_tests(stand.url, FAKE_KEY, ["no"])
        shown = []
        live.show_plain = lambda text, box=shown: box.append(text)
        text = _caught(live, "changed passage", second)
        blob = text + "\n" + "\n".join(shown)
    finally:
        stand.close()
        os.environ.pop("PART2_GUIDED_CONFIRM", None)
    records = read_request_file(session)
    outcomes = [item.get("outcome") for item in records]
    return (
        len(stand.requests) == 1
        and outcomes.count("unknown") == 2
        and outcomes.count("ok") == 1
        and INTERRUPTED in blob
        and "Type yes and press Enter" in blob
        and "Nothing was sent, and no attempt was used." in blob
    )


def check_q7():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-q7-")
    live, _setup = _arm(session, stand.url)
    records = [_pending(live, "question alone prompt", 1)]
    for number in range(2, 5):
        records.append(
            {
                "number": number,
                "time": "2026-12-17T10:00:0" + str(number),
                "kind": "stand-in",
                "provider": "gemini",
                "model": "gemini-test",
                "outcome": "error",
                "prompt": "other-" + str(number),
                "label": "question alone",
                "session": "earlier",
                "error_type": "Exception",
            }
        )
    _write_json(session, REQUEST_NAME, records)
    live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    try:
        text = _caught(live, "question alone", _messages("question alone prompt"))
        with_yes = text + "\n" + "\n".join(shown)
        os.environ.pop("PART2_GUIDED_CONFIRM", None)
        shown.clear()
        text2 = _caught(live, "question alone", _messages("question alone prompt"))
        without = text2 + "\n" + "\n".join(shown)
    finally:
        stand.close()
        os.environ.pop("PART2_GUIDED_CONFIRM", None)
    return (
        len(stand.requests) == 0
        and INTERRUPTED_CAP in with_yes
        and INTERRUPTED_CAP in without
        and "Type yes and press Enter" not in with_yes
        and "Type yes and press Enter" not in without
    )


def check_q8():
    from fake_provider import StandIn
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-q8-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    import guided.live as live

    _write_json(session, REQUEST_NAME, [_pending(live, "question alone prompt")])
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "os.environ['PART2_GUIDED_SESSION_DIR'] = r'%s'\n"
            "os.environ['PART2_GUIDED_TEST_BASE_URL'] = r'%s'\n"
            "os.environ.pop('PART2_GUIDED_CONFIRM', None)\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live.route_for_tests(r'%s', 'fixture-key-9f3c', [])\n"
            "live._open_connection('gemini', 'fixture-key-9f3c')\n" % (session, stand.url, source, stand.url)
        ),
        new_code(
            "messages = [\n"
            "    {'role': 'system', 'content': %r},\n"
            "    {'role': 'user', 'content': 'question alone prompt'},\n"
            "]\n"
            "live.ask('question alone', messages, 'a prediction')\n" % INSTRUCTION
        ),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
    os.environ.pop("PART2_GUIDED_CONFIRM", None)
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
    return (
        stopped
        and len(stand.requests) == 0
        and ask_text.count(INTERRUPTED) == 1
        and ask_text.count("Nothing was sent, and no attempt was used.") == 1
        and ask_text.count(STOP_LINE["next"]) == 1
        and "Traceback" not in ask_text
        and not notebook.cells[2].get("outputs")
    )


def check_q9():
    from fake_provider import StandIn

    stand = StandIn(["timeout", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-q9-")
    live, _setup = _arm(session, stand.url)
    messages = _messages("timeout prompt")
    try:
        first = _caught(live, "question alone", messages)
        records = read_request_file(session)
        blocked_before = len(stand.requests)
        blocked = _caught(live, "question alone", messages)
        blocked_after = len(stand.requests)
        live.route_for_tests(stand.url, FAKE_KEY, ["yes", "yes"])
        live.connect_model("gemini")
        shown = []
        live.show_plain = lambda text, box=shown: box.append(text)
        live.show_markdown = lambda text, box=shown: box.append(text)
        live.show_labeled = _label_box(shown)
        second = _caught(live, "question alone", messages)
        blob = second + "\n" + "\n".join(shown)
        after = read_request_file(session)
    finally:
        stand.close()
    return (
        "the request timed out" in first
        and records
        and records[0]["outcome"] == "error"
        and "unknown" not in [item.get("outcome") for item in records]
        and blocked_after == blocked_before
        and "No model is connected" in blocked
        and len(stand.requests) == 2
        and after[-1]["outcome"] == "ok"
        and "interrupted" not in blob.lower()
    )


def check_q10():
    session = tempfile.mkdtemp(prefix="part2-q10-")
    live, _setup = _arm(session, "http://127.0.0.1:9/v1")
    _write_json(session, REQUEST_NAME, [_pending(live, "confirm leak")])
    live.route_for_tests("http://127.0.0.1:9/v1", FAKE_KEY, ["LEAKMARKER"])
    sent = []
    real_send = live._send
    live._send = lambda *args, **kwargs: sent.append("sent")
    try:
        text = _caught(live, "question alone", _messages("confirm leak"))
        logged = (Path(session) / LOG_NAME).read_text(encoding="utf-8")
        stored = (Path(session) / REQUEST_NAME).read_text(encoding="utf-8")
        hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER", "Bearer ")
        blob = text + logged + stored
        return not sent and "Nothing was sent, and no attempt was used." in text and all(item not in blob for item in hidden)
    finally:
        live._send = real_send
        os.environ.pop("PART2_GUIDED_CONFIRM", None)


def _kernel_confirm(typed):
    from queue import Empty

    from fake_provider import StandIn
    from jupyter_client import KernelManager

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-q11-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    import guided.live as live

    os.environ.pop("PART2_GUIDED_CONFIRM", None)
    _write_json(session, REQUEST_NAME, [_pending(live, "question alone prompt")])
    code = "\n".join(
        [
            "import os, sys",
            "os.environ['PART2_GUIDED_SESSION_DIR'] = %r" % session,
            "os.environ['PART2_GUIDED_TEST_BASE_URL'] = %r" % stand.url,
            "os.environ.pop('PART2_GUIDED_CONFIRM', None)",
            "print('CONFIRM_ABSENT' if 'PART2_GUIDED_CONFIRM' not in os.environ else 'CONFIRM_SET')",
            "sys.path.insert(0, %r)" % str(ROOT),
            "sys.path.insert(0, %r)" % source,
            "import guided.live as live",
            "import guided.setup as setup",
            "setup.reset_kernel_for_tests()",
            "setup.mark_for_tests(fetched=True, ready=True)",
            "live.route_for_tests(%r, %r, None)" % (stand.url, FAKE_KEY),
            "live._open_connection('gemini', %r)" % FAKE_KEY,
            "messages = [",
            "    {'role': 'system', 'content': %r}," % INSTRUCTION,
            "    {'role': 'user', 'content': 'question alone prompt'},",
            "]",
            "live.ask('question alone', messages, 'because')",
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


def check_q11():
    yes_n, yes_in, yes_real, yes_blob = _kernel_confirm("yes")
    no_n, no_in, no_real, _no_blob = _kernel_confirm("no")
    empty_n, empty_in, empty_real, _empty_blob = _kernel_confirm("")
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
        detail += "\n" + yes_blob[-500:]
    return ok, detail


def check_o1():
    cases = [
        (
            [
                "You sent 2 requests to a model in this session, and no answer was received.",
                "Attempts failed: 2",
            ],
            [],
            [_live_record(1, "error"), _live_record(2, "error", label="with the passage")],
        ),
        (
            [
                "You sent 1 request to a model in this session, and no answer was received.",
                "Outcome unknown: 1",
            ],
            [],
            [_live_record(1, "unknown")],
        ),
        (
            [
                "You sent 1 request to a model in this session, and no answer was received. "
                "1 stored answer was shown again.",
                "Attempts failed: 1",
                "Earlier answers shown again: 1",
            ],
            [
                {
                    "event": "shown_again",
                    "label": "question alone",
                    "session": "THIS",
                    "time": "2026-12-17T12:05:00",
                }
            ],
            [
                _live_record(1, "ok", session="earlier", label="question alone"),
                _live_record(2, "error"),
            ],
        ),
        (
            [
                "You received 1 live answer in this session. For 1 other request, no answer was received.",
                "Attempts failed: 1",
            ],
            [],
            [
                _live_record(1, "ok", label="question alone"),
                _live_record(2, "error", label="with the passage"),
            ],
        ),
        # An older notebook saved this answer. It stays hidden, and its attempt stays used.
        (
            ["You sent 1 request to a model in this session, and no answer was received.", "Attempts failed: 1"],
            [],
            [_live_record(1, "ok", current=False)],
        ),
    ]
    for snippets, events, requests in cases:
        summary = _finish_prepared(events, requests)
        if any(snippet not in summary for snippet in snippets) or not _denies_call(summary):
            return False, summary[:800]
    return True, cases[0][0][0]


def check_o2():
    summary = _finish_prepared(
        [{"event": "setup", "session": "THIS", "time": "2026-12-17T12:00:00"}],
        [],
    )
    expected = "You did not call a model. The search ran on this machine."
    if expected not in summary:
        return False, summary[:800]
    return True, expected


def check_o3():
    import guided.checks as checks
    from fake_provider import StandIn

    session = tempfile.mkdtemp(prefix="part2-o3-")
    stand = StandIn(["ok"]).start()
    live, _setup = _arm(session, stand.url)
    live._PROVIDER = ""
    live._KEY = ""
    folder = Path(tempfile.mkdtemp(prefix="part2-o3-rec-"))
    missing = folder / "recorded_live_run.json"
    missing.write_text('{"status": "NOT RECORDED"}\n', encoding="utf-8")
    saved = live.RECORDING_PATH
    live.RECORDING_PATH = missing
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    summary = []
    real = checks.show_markdown
    checks.show_markdown = lambda text, box=summary: box.append(text)
    try:
        live.connect_model()
        live.show_recorded_run()
        checks.finish()
        sent = len(stand.requests)
    finally:
        live.RECORDING_PATH = saved
        checks.show_markdown = real
        stand.close()
    text = "\n".join(summary)
    viewed = [event for event in read_log(session) if event.get("event") == "recorded_run_viewed"]
    ok = (
        shown[-1:] == ["No recorded run is available yet."]
        and not viewed
        and "You viewed recorded answers." not in text
        and sent == 0
    )
    return ok, "recorded events " + str(len(viewed)) + " requests " + str(sent)


def check_c1():
    import traceback

    from fake_provider import StandIn
    from guided.setup import GuidedStop

    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part2-c1-")
    try:
        live, _setup = _arm(session, stand.url)
        try:
            live.ask("question alone", _messages("plain python"), "because", 5)
        except GuidedStop as exc:
            stopped = exc
        else:
            return False, "no stop"
        if stopped.__context__ is not None or stopped.__cause__ is not None:
            return False, "context " + type(stopped.__context__).__name__
        text = "".join(traceback.format_exception(stopped))
        fragments = [FAKE_KEY[index:index + 6] for index in range(len(FAKE_KEY) - 5)]
        body_words = ["bad", "Bearer", FAKE_KEY, "fixt****9f3c", "LEAKMARKER"]
        leaked = [item for item in body_words + fragments if item and item in text]
        if leaked:
            return False, "leaked " + ", ".join(leaked)
        return True, "no context and no cause"
    finally:
        stand.close()


def check_w1(local_requests):
    from fake_provider import StandIn
    import guided.live as live

    found = {}
    for item in local_requests:
        messages = item.get("body", {}).get("messages")
        if not isinstance(messages, list) or len(messages) < 2:
            continue
        content = str(messages[1].get("content") or "")
        if content == QUESTION:
            found["question alone"] = messages
        elif len(content) == 1061 and "15-day return window" in content:
            found["with the passage"] = messages
        elif len(content) == 1061 and "20-day return window" in content:
            found["changed passage"] = messages
    if set(found) != {"question alone", "with the passage", "changed passage"}:
        return False, "prompts " + ",".join(sorted(found))
    stand = StandIn(["ok"] * 6).start()
    session = tempfile.mkdtemp(prefix="part2-w1-")
    try:
        armed, _setup = _arm(session, stand.url)
        shown = []
        armed.show_plain = lambda text, box=shown: box.append(text)
        armed.show_markdown = lambda text, box=shown: box.append(text)
        armed.show_labeled = _label_box(shown)
        blobs = {}
        for label in ("question alone", "with the passage", "changed passage"):
            shown.clear()
            armed.ask(label, found[label], "because")
            blobs[label] = "\n".join(shown)
        others = {}
        for label in ("question alone", "with the passage", "changed passage"):
            changed = [dict(item) for item in found[label]]
            changed[1] = dict(changed[1])
            changed[1]["content"] = "Where is the power button?"
            shown.clear()
            armed.ask(label, changed, "because")
            others[label] = "\n".join(shown)
    finally:
        stand.close()
    ok = all(live._WHAT[label] in blobs[label] for label in blobs) and all(
        "What happened" not in others[label] and "Attempts used:" in others[label] for label in others
    )
    return ok, "changed kept the answer and omitted What happened"


def check_w2():
    import guided.checks as checks

    session = tempfile.mkdtemp(prefix="part2-w2-")
    labels = ("question alone", "with the passage", "changed passage")
    older, answers = (
        [_live_record(number, "ok", label=label, current=current) for number, label in enumerate(labels, start=1)]
        for current in (False, True)
    )
    _arm(session, "")
    shown = []
    real_md = checks.show_markdown
    real_plain = checks.show_plain
    checks.show_markdown = lambda text, box=shown: box.append(text)
    checks.show_plain = lambda text, box=shown: box.append(text)
    real_labeled = checks.show_labeled
    checks.show_labeled = _label_box(shown)
    try:
        checks.checkpoint(2, "Only the passage.")
        none = "\n".join(shown)
        shown.clear()
        _write_json(session, REQUEST_NAME, older)
        checks.checkpoint(2, "Only the passage.")
        hidden = "\n".join(shown)
        shown.clear()
        _write_json(session, REQUEST_NAME, answers)
        checks.checkpoint(2, "Only the passage.")
        all_three = "\n".join(shown)
    finally:
        checks.show_markdown = real_md
        checks.show_plain = real_plain
        checks.show_labeled = real_labeled
    ok = (
        checks._STOP2_OPEN in none
        and checks._STOP2_SENT not in none
        and checks._STOP2_OPEN in hidden
        and checks._STOP2_SENT not in hidden
        and checks._STOP2_SENT in all_three
        and "comparing the answers is still open" not in all_three
    )
    return ok, "second form with no answer; first form with all three"


def check_p1(url):
    session = tempfile.mkdtemp(prefix="part2-p1-skip-")
    notebook = prepare(session, "local", test_url=url)
    part0 = [0] + [index + 1 for index in range(0, 6)]
    ask_at = find_prepared(notebook, 'ask("question alone"')
    execute_indexes(notebook, part0 + [ask_at])
    text = output_text(notebook.cells[ask_at])
    skipped = PART1_STOP in text and "NameError" not in text and "Traceback" not in text
    names = ("question", "context", "make_prompt", "prompt_alone", "prompt_with")
    removed_ok = True
    detail = ""
    part1 = [index + 1 for index in range(6, 16)]
    for missing in names:
        session_n = tempfile.mkdtemp(prefix="part2-p1-name-")
        notebook_n = prepare(session_n, "local", test_url=url)
        ask_n = find_prepared(notebook_n, 'ask("question alone"')
        notebook_n.cells.insert(ask_n, new_code("del " + missing + "\n"))
        execute_indexes(notebook_n, part0 + part1 + [ask_n, ask_n + 1])
        dropped = output_text(notebook_n.cells[ask_n + 1])
        if PART1_STOP not in dropped or "NameError" in dropped or "Traceback" in dropped:
            removed_ok = False
            detail = missing + " " + dropped[-300:]
            break
    session_ok = tempfile.mkdtemp(prefix="part2-p1-ok-")
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    asked = ""
    try:
        notebook_ok = prepare(session_ok, "local", test_url=stand.url)
        connect_at = find_prepared(notebook_ok, "connect_model(provider)")
        pred_at = find_prepared(notebook_ok, "prediction_alone =")
        ask_ok = find_prepared(notebook_ok, 'ask("question alone"')
        execute_indexes(notebook_ok, part0 + part1 + [connect_at, pred_at, ask_ok])
        asked = output_text(notebook_ok.cells[ask_ok])
        continued = "Stand-in" in asked and PART1_STOP not in asked and len(stand.requests) == 1
    finally:
        stand.close()
    ok = skipped and removed_ok and continued
    if not ok and not detail:
        detail = text[-300:] if not skipped else asked[-300:]
    return ok, detail or "skipped Part 1 stops; each missing name stops; Part 1 lets the request run"


def _branch_name(repo):
    result = _git(repo, ["git", "rev-parse", "--abbrev-ref", "HEAD"])
    name = result.stdout.strip()
    if result.returncode != 0 or not name or name == "HEAD":
        return ""
    return name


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
        return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr=_NO_HISTORY)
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


@_with_scope_folder("part2-s13-")
def check_s13_fresh(parent):
    ok, detail = check_scope()
    if not ok or "refs/" not in detail:
        return False, detail
    source = ROOT.parents[1]
    branch = _branch_name(source)
    if not branch:
        return False, _NO_HISTORY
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


@_with_scope_folder("part2-s14-")
def check_s14(parent):
    source = ROOT.parents[1]
    branch = _branch_name(source)
    if not branch:
        return False, _NO_HISTORY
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
    if shallow_ok or shallow_detail != _NO_HISTORY:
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


def _git_blob(path):
    relative = path.relative_to(ROOT.parents[1]).as_posix()
    result = subprocess.run(
        ["git", "show", "HEAD:" + relative],
        cwd=ROOT.parents[1],
        capture_output=True,
    )
    if result.returncode != 0:
        return path.read_bytes()
    return result.stdout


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


def _drive_path_in(text):
    slash = chr(92)
    escaped = re.escape(slash)
    return re.search("(?<![A-Za-z])[A-Za-z]:" + escaped + "[A-Za-z]", text) is not None


# The approved Cell 3 allowance is others.split("\0"): one backslash, then digit zero.
_CELL3_NUL_SPLIT = 'others.split("' + chr(92) + '0")'


def _is_part2_notebook(path):
    try:
        return Path(path).resolve() == NOTEBOOK.resolve()
    except OSError:
        return False


def _strip_cell3_nul_split(path, cell_number, text):
    """Drop the one approved Cell 3 split before leftover-backslash marks.

    The text is returned unchanged unless the file is this part's notebook,
    the text is Cell 3's own text, and the approved string occurs exactly once.
    """
    if not _is_part2_notebook(path):
        return text
    if cell_number != 3:
        return text
    if text.count(_CELL3_NUL_SPLIT) != 1:
        return text
    return text.replace(_CELL3_NUL_SPLIT, "", 1)


def _notebook_marks_text(path, data):
    import nbformat

    notebook = nbformat.reads(data.decode("utf-8"), as_version=4)
    parts = []
    for cell_number, cell in enumerate(notebook.cells, start=1):
        text = cell_text(cell)
        parts.append(_strip_cell3_nul_split(path, cell_number, text))
    return "\n".join(parts)


def _portable_names():
    names = []
    for name in (os.environ.get("USERNAME", ""), Path.home().name, getpass.getuser()):
        if name and name not in names:
            names.append(name)
    return [name for name in names if len(name) > 3]


def _fixture_marked(path, cell_number, text):
    # Markdown and other non-notebook files still go through the helper, which
    # leaves them unchanged because the file is not this part's notebook.
    judged = _strip_cell3_nul_split(path, 3 if cell_number is None else cell_number, text)
    visible = re.sub(r"github\.com/[^/\s]+/", "github.com/", text)
    named = any(name in visible for name in _portable_names())
    return _path_marks(judged) or _drive_path_in(text) or named


def _allow_setup_escapes(path, text):
    """Drop three approved Unicode literals before leftover-backslash marks.

    Only guided/setup.py qualifies. Each literal must stand in its exact approved
    expression and occur once in the file. Everything else stays, also on its line.
    """
    import ast

    if Path(path).resolve() != (ROOT / "guided" / "setup.py").resolve():
        return text
    escape = chr(92) + "u"
    signs = '"' + "".join(escape + code for code in ("115f", "1160", "2800", "3164", "ffa0")) + '"'
    half = '"[' + escape + "d800-" + escape + 'dfff]"'
    mark = '"' + escape + 'fffd"'
    approved = (
        ("_INVISIBLE_SIGNS = " + signs, signs),
        ("_HALF_CHARACTER = re.compile(" + half + ")", half),
        ("_HALF_CHARACTER.sub(" + mark + ', str(text or ""))', mark),
    )
    # Real code only. The same words in a comment or inside a string are not an expression.
    try:
        found = {
            ast.get_source_segment(text, node)
            for node in ast.walk(ast.parse(text))
            if isinstance(node, (ast.Assign, ast.Call))
        }
    except (SyntaxError, ValueError):
        return text
    for expression, literal in approved:
        if expression in found and text.count(literal) == 1:
            text = text.replace(literal, '""', 1)
    return text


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
            bad.append(str(path.name) + " cr")
        text = _text_for_paths(path, data)
        sample = text
        if path.name == "README.md":
            for block in windows:
                sample = sample.replace(block, "")
        visible = re.sub(r"github\.com/[^/\s]+/", "github.com/", sample)
        named = any(name in visible for name in names)
        if path.name == "verify_guided.py":
            if named:
                bad.append(path.name)
            continue
        judged = _allow_setup_escapes(path, sample)
        if path.suffix == ".ipynb":
            judged = _notebook_marks_text(path, data)
        # Name and drive-path checks stay on the unmodified text. The Cell 3
        # allowance applies only before leftover-backslash marks.
        if _path_marks(judged) or _drive_path_in(sample) or named:
            bad.append(path.name)
    return not bad


def check_pf1():
    slash = chr(92)
    approved = 'p for p in others.split("' + slash + '0") if p.endswith(runnable)'
    notebook = load_nb()
    cell3 = cell_text(notebook.cells[2])
    drive = "C:" + slash + "Users" + slash + "example" + slash + "notes.txt"
    bare = "data" + slash + "chunks.txt"
    other_split = 'items.split("' + slash + '0")'
    markdown = ROOT / "README.md"
    fixtures = (
        ("a", "committed Cell 3", NOTEBOOK, 3, cell3, False),
        ("b", "approved line as Cell 3", NOTEBOOK, 3, approved, False),
        ("c", "Cell 3 with a drive path", NOTEBOOK, 3, approved + "\n" + drive, True),
        ("d", "Cell 3 with a bare backslash path", NOTEBOOK, 3, approved + "\n" + bare, True),
        ("e", "Cell 3 with items.split", NOTEBOOK, 3, approved.replace(_CELL3_NUL_SPLIT, other_split), True),
        ("f", "Cell 3 with the approved string twice", NOTEBOOK, 3, approved + "\n" + approved, True),
        ("g", "approved line in another cell", NOTEBOOK, 4, approved, True),
        ("h", "approved line in Markdown", markdown, None, approved, True),
    )
    for letter, label, path, cell_number, text, expect_marked in fixtures:
        marked = _fixture_marked(path, cell_number, text)
        ok = marked is expect_marked
        result = "marked" if marked else "no mark"
        record("PF1", "portable-path allowance fixtures " + letter + " " + label, ok, result)
        if ok:
            print("PF1 evidence " + letter + " " + result, flush=True)
    names = _portable_names()
    if not names:
        record(
            "PF1",
            "portable-path allowance fixtures i skipped: no user name on this machine",
            True,
            "skipped",
        )
        print("PF1 evidence i skipped: no user name on this machine", flush=True)
        return
    marked = _fixture_marked(NOTEBOOK, 3, approved + "\n" + names[0])
    record("PF1", "portable-path allowance fixtures i user name", marked, "marked" if marked else "no mark")
    if marked:
        print("PF1 evidence i marked", flush=True)


def check_v3():
    text = Path(__file__).read_text(encoding="utf-8")
    visible = re.sub(r"github\.com/[^/\s]+/", "github.com/", text)
    names = _portable_names()
    drive = "C:" + chr(92) + "Important"
    slash_drive = "C:" + "/" + "Important"
    if drive in visible or slash_drive in visible:
        return False
    return not any(name in visible for name in names)


def _reader_sentence(line):
    start = line.find("**")
    return line[start:].strip() if start >= 0 else ""


# Phase 3, rag-v1.4. The comparison goes through a hand-written cell map, because two cells are new.
RELEASE_COMMIT = "bde97388431e6d668a229e83c3080291ea2dec6a"  # rag-v1.3
PHASE3_ROUTE = 16  # zero-based position of the route cell, the same in both notebooks
PHASE3_IDS = ("b7c21f04", "e15d9a36")
PHASE3_REPLAY = (
    "# Recorded answers. No key needed. Using your own key? Skip this cell.\n"
    "show_recorded_run()"
)
PHASE3_PAIRS = tuple((at, at) for at in range(0, PHASE3_ROUTE + 1)) + tuple(
    (at, at + 2) for at in range(PHASE3_ROUTE + 1, 33)
)
PHASE3_GO_BACK = "go back to Recorded answers at the start of Part 2"
TO_END = None
# The approved changes. Zero-based position in rag-v1.3: (first words, last words, approved text).
# Empty last words: only the first words are replaced. TO_END: everything to the end of the cell.
PHASE3_EDITS = {
    0: (
        ("Updated December 27, 2026 · Release [rag-v1.3](https://github.com/aiinpracticehub/try-it-yourself/tree/rag-v1.3/rag/part2)", "", "Updated December 29, 2026 · Release [rag-v1.4](https://github.com/aiinpracticehub/try-it-yourself/tree/rag-v1.4/rag/part2)"),
        ("**How to run a cell:**", "nothing you did is lost.", "**How to run a cell:** Click it and press **Shift+Enter**. Follow the steps in order. When you see a choice between recorded and live answers, follow just one route."),
    ),
    1: (
        ("**Look for.** \"Project ready\".", "", "**Look for.** **Project ready** in the output below the cell. It means the project files are available."),
    ),
    2: (
        ("RELEASE = \"rag-v1.3\"", "", "RELEASE = \"rag-v1.4\""),
    ),
    3: (
        ("**Look for.**", TO_END, "**Look for.** **Ready** in the output below the cell. It means setup can continue. After **Ready**, skip Step 0.3 and go to Part 1.\n\nIf Colab asks you to restart, nothing went wrong. Follow Step 0.3. If the cell stops with another message, do what the message says, then run the step it names."),
    ),
    5: (
        ("Colab already had an older numpy", TO_END, "**Nothing went wrong.** Colab already loaded a different version of NumPy, the library this exercise uses for calculations. A restart lets Colab use the version the exercise needs.\n\n1. Save any work you want to keep.\n2. Choose **Runtime → Restart session**.\n3. When Colab reconnects, run **Step 0.1: Get the project** again.\n4. Run **Step 0.2: Install the four packages** again.\n5. Look for **Ready**.\n\nIf Colab asks you to restart again, stop and keep the message."),
    ),
    14: (
        ("### Stop point 1", "", "### 🎯 Stop point 1"),
    ),
    15: (
        ("difference = \"\"", "", "difference = \"\"   # one sentence: what only the second prompt has"),
    ),
    16: (
        ("**Choose how to see the answers.**", TO_END, "**Three words you'll see**\n- **Recorded:** An answer saved from an earlier run. Reading it uses no API key and sends no request.\n- **Key ready:** The notebook found your key. The provider has not yet confirmed that it works.\n- **Live:** An answer received from a request you approved. **Shown again** means the notebook is displaying an earlier answer without sending another request.\n\nAnswers appear as plain text, so you may see symbols such as `**` in them.\n\nRun one cell at a time here. **Run all** can show saved answers before you predict.\n\n**Choose one route**\n- **No API key:** follow **Recorded answers** below.\n- **Your own API key:** skip the next code cell, because it shows the saved answers. Go to Step 2.1. Each cell that calls `ask` asks for your yes before it sends one request to the provider you choose, unless the notebook already has an answer to that prompt.\n\n### Recorded answers\n\nThe author sent these three prompts to a real model on December 20, 2026, and the notebook keeps the answers.\n\n**Predict first.** Decide what you expect before you run the next cell. You don't need to type anything.\n1. What will the model do with the question alone, and no policy text?\n2. What will it answer when the prompt carries the passage?\n3. If the passage says 20 days instead of 15, will the answer change?\n\n**No API key?** Run the recorded answers cell. If you haven't run Part 1 in this session, complete it before Step 2.4. Run only the first code cell in Step 2.4, then go to Stop point 2 and run the final cell."),
    ),
    18: (
        ("**Predict.**", "", "✍️ **Predict.**"),
    ),
    21: (
        ("**Predict.**", "", "✍️ **Predict.**"),
    ),
    22: (
        ("prediction_with = \"\"", "", "prediction_with = \"\"   # one sentence: the answer you expect"),
    ),
    25: (
        ("context_changed = context.replace(\"15-day\", \"20-day\")", "", "needs_part(1)   # stops here if Part 1 has not run in this session\ncontext_changed = context.replace(\"15-day\", \"20-day\")"),
    ),
    26: (
        ("**Predict.**", "", "✍️ **Predict.**"),
    ),
    27: (
        ("prediction_changed = \"\"", "", "prediction_changed = \"\"   # yes or no, and the answer you expect"),
    ),
    29: (
        ("### Stop point 2", "", "### 🎯 Stop point 2"),
    ),
    30: (
        ("what_changed = \"\"", "", "what_changed = \"\"   # one sentence: what changed, and what stayed the same"),
    ),
}
PHASE3_KEY_EDITS = (
    ("If you use Run all, the notebook waits at each question.", "", "If you use Run all, the notebook waits at each question. Your yes to the key does not approve a request. Each request needs its own yes.\n\nThe first cell that can send a request is the **second code cell** in Step 2.2."),
    ("4. Turn on **Notebook access** for it.", "", "4. Turn on **Notebook access** for it.\n\nPaste your API key into the **Value** field in Colab Secrets. Turn on **Notebook access** for this notebook. When the next cell asks for permission, type `yes`. You won't be asked to type your API key into the notebook."),
    ("**Last checked live:**", "\n", "**Last live check:** December 20, 2026, with Gemini, `gemini-3.5-flash-lite`, during an earlier local author test.\n"),
    ("**No key?**", TO_END, "**No key?** Go back to **Recorded answers** at the start of Part 2."),
)


def _cell_source(cell):
    source = cell["source"]
    return "".join(source) if isinstance(source, list) else source


def edited_text(text, edits):
    """Apply each approved block once. A block that is missing or repeated is a problem."""
    for number, (before, after) in enumerate(edits, start=1):
        found = text.count(before)
        if not before or before == after:
            return "", "edit " + str(number) + " changes nothing"
        if found != 1:
            return "", "edit " + str(number) + " block found " + str(found) + " times"
        text = text.replace(before, after, 1)
    return text, ""


def map_problem(pairs, inserted, old_count, new_count):
    """Every old cell once, every new cell once, in order."""
    olds = [old for old, _new in pairs]
    news = [new for _old, new in pairs]
    if olds != list(range(old_count)):
        return "map does not cover the old cells once, in order"
    if news != sorted(set(news)):
        return "map does not keep the order of the new cells"
    if set(news) & set(inserted):
        return "a new cell is both mapped and inserted"
    if sorted(news + list(inserted)) != list(range(new_count)):
        return "map does not cover the new cells once"
    return ""


def release_problem(old, new, pairs, inserted, edits, old_count, new_count):
    """The last release against this notebook. Everything not approved must be identical.

    pairs     ((old position, new position), ...) for every old cell
    inserted  {new position: (cell type, id, exact text)}
    edits     {old position: ((approved old block, approved new block), ...)}
    """
    if len(old["cells"]) != old_count:
        return "old notebook has " + str(len(old["cells"])) + " cells"
    if len(new["cells"]) != new_count:
        return "this notebook has " + str(len(new["cells"])) + " cells"
    problem = map_problem(pairs, inserted, old_count, new_count)
    if problem:
        return problem
    if not set(edits) <= set(range(old_count)):
        return "an edit names no old cell"
    for field in ("metadata", "nbformat", "nbformat_minor"):
        if old[field] != new[field]:
            return "notebook " + field + " changed"
    ids = [cell.get("id") for cell in new["cells"]]
    if None in ids or len(set(ids)) != len(ids):
        return "cell ids are not unique"
    old_ids = {cell.get("id") for cell in old["cells"]}
    for before_at, after_at in pairs:
        before, after = old["cells"][before_at], new["cells"][after_at]
        where = " " + str(before_at) + " -> " + str(after_at)
        if before["cell_type"] != after["cell_type"]:
            return "type changed" + where
        if before.get("id") != after.get("id"):
            return "id changed" + where
        if before["metadata"] != after["metadata"]:
            return "metadata changed" + where
        wanted, problem = edited_text(_cell_source(before), edits.get(before_at, ()))
        if problem:
            return problem + where
        if _cell_source(after) != wanted:
            return ("approved edit differs" if before_at in edits else "unapproved change") + where
    for at, (kind, cell_id, text) in sorted(inserted.items()):
        cell = new["cells"][at]
        if cell["cell_type"] != kind or cell.get("id") != cell_id or cell["metadata"] != {}:
            return "inserted cell " + str(at) + " type, id or metadata"
        if cell_id in old_ids:
            return "inserted cell " + str(at) + " reuses an old id"
        if _cell_source(cell) != text:
            return "inserted cell " + str(at) + " text"
    return ""


def changed_labels(old, new, pairs):
    """One-based labels of the OLD cells whose type or text differs from the mapped cell."""
    changed = []
    for before_at, after_at in pairs:
        before, after = old["cells"][before_at], new["cells"][after_at]
        if before["cell_type"] != after["cell_type"] or _cell_source(before) != _cell_source(after):
            changed.append(before_at + 1)
    return changed


def _phase3_blocks(text, rows):
    """Turn (first words, last words, approved text) into the exact released block and its replacement."""
    blocks = []
    for first, last, approved in rows:
        if text.count(first) != 1:
            return (), "released text found " + str(text.count(first)) + " times: " + first[:40]
        start = text.index(first)
        if last is TO_END:
            end = len(text)
        elif last:
            end = text.index(last, start) + len(last)
        else:
            end = start + len(first)
        blocks.append((text[start:end], approved))
    return tuple(blocks), ""


def _committed_notebook(commit):
    shown = subprocess.run(
        ["git", "show", commit + ":rag/part2/part2_guided.ipynb"], cwd=ROOT.parents[1], capture_output=True
    )
    if shown.returncode != 0:
        raise RuntimeError("notebook missing at " + commit)
    return json.loads(shown.stdout.decode("utf-8"))


def _phase3_expected(release):
    """The approved edits and the two new cells, from the released text."""
    edits = {}
    for at, rows in PHASE3_EDITS.items():
        edits[at], problem = _phase3_blocks(_cell_source(release["cells"][at]), rows)
        if problem:
            raise RuntimeError(problem)
    line = re.search(r'^HELPERS = "[0-9a-f]{40}"$', _cell_source(release["cells"][2]), re.M).group(0)
    edits[2] += ((line, 'HELPERS = "' + helpers_tree() + '"'),)
    route = _cell_source(release["cells"][PHASE3_ROUTE])
    key = route[route.index("### Step 2.1: Add your key (live answers only)"):]
    blocks, problem = _phase3_blocks(key.rstrip("\n"), PHASE3_KEY_EDITS)
    text, again = edited_text(key.rstrip("\n"), blocks)
    if problem or again:
        raise RuntimeError(problem or again)
    text += key[len(key.rstrip("\n")):]
    inserted = {
        PHASE3_ROUTE + 1: ("code", PHASE3_IDS[0], PHASE3_REPLAY),
        PHASE3_ROUTE + 2: ("markdown", PHASE3_IDS[1], text),
    }
    return edits, inserted


def phase3_problem(release, current):
    edits, inserted = _phase3_expected(release)
    return release_problem(release, current, PHASE3_PAIRS, inserted, edits, 33, 35)


def placeholder_problem(reader_cells):
    """The reader copy may leave exactly one value for the build to fill in."""
    found = sum(source.count("__HELPERS__") for _kind, source in reader_cells)
    if found != 1 or 'HELPERS = "__HELPERS__"\n' not in reader_cells[2][1]:
        return "placeholders " + str(found)
    return ""


def check_phase3_controls(reader_cells):
    """The comparison must notice each planted change."""
    release = _committed_notebook(RELEASE_COMMIT)
    current = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    problem = phase3_problem(release, current) or placeholder_problem(reader_cells)
    if problem:
        return False, problem

    def swap(cells, one, two):
        cells[one], cells[two] = cells[two], cells[one]

    def text(cells, at, value):
        cells[at]["source"] = _cell_source(cells[at]) + value

    r = PHASE3_ROUTE
    planted = {
        "unapproved text": lambda cells: text(cells, 7, " "),
        "extra text in an edited cell": lambda cells: text(cells, 1, " "),
        "extra text in the key cell": lambda cells: text(cells, r + 2, " "),
        "changed replay cell": lambda cells: text(cells, r + 1, "\n"),
        "cell type": lambda cells: cells[7].update(cell_type="markdown" if cells[7]["cell_type"] == "code" else "code"),
        "cell id": lambda cells: cells[7].update(id="00000000"),
        "repeated id": lambda cells: cells[r + 1].update(id=cells[7]["id"]),
        "metadata": lambda cells: cells[7]["metadata"].update(tags=["x"]),
        "order": lambda cells: swap(cells, 8, 9),
        "new cells swapped": lambda cells: swap(cells, r + 1, r + 2),
        "a missing cell": lambda cells: cells.pop(7),
        "an extra cell": lambda cells: cells.append(json.loads(json.dumps(cells[-1]))),
    }
    missed = []
    for name, plant in planted.items():
        copy = json.loads(json.dumps(current))
        plant(copy["cells"])
        if not phase3_problem(release, copy):
            missed.append(name)
    second = [(kind, source + ("\n__HELPERS__" if at == 9 else "")) for at, (kind, source) in enumerate(reader_cells)]
    if not placeholder_problem(second):
        missed.append("a second placeholder")
    short = PHASE3_PAIRS[:-1]
    twice = PHASE3_PAIRS[:-1] + ((31, 34),)
    if not map_problem(short, (r + 1, r + 2), 33, 35) or not map_problem(twice, (r + 1, r + 2), 33, 35):
        missed.append("an incomplete map")
    return not missed, "missed " + ", ".join(missed) if missed else str(len(planted) + 3) + " planted changes noticed"


def _label_text(label, body, note=""):
    return label + (" " + note if note else "") + "\n\n" + str(body)


def _label_box(box):
    """Stand in for show_labeled and keep its plain text."""
    return lambda label, body, note="": box.append(_label_text(label, body, note))


def _phase3_connected(live, url):
    live.route_for_tests(url, FAKE_KEY, ["yes"])
    live.connect_model("gemini")


@contextlib.contextmanager
def _phase3_no_input(live, asked):
    """Every way to reach a key or a question records itself and stops the test."""
    import builtins
    import getpass

    def refuse(*args, **kwargs):
        asked.append("asked")
        raise RuntimeError("the replay asked for something")

    saved = [(getpass, "getpass", getpass.getpass), (builtins, "input", builtins.input)]
    for name in ("_colab_secret", "_local_secret", "_send", "connect_model"):
        if hasattr(live, name):
            saved.append((live, name, getattr(live, name)))
    try:
        for owner, name, _real in saved:
            setattr(owner, name, refuse)
        yield
    finally:
        for owner, name, real in saved:
            setattr(owner, name, real)


def check_phase3_replay():
    """Fresh, connected, and after an answer: one viewed event and nothing else."""
    from fake_provider import StandIn
    import guided.live as live
    import guided.setup as setup

    wrong = []
    real = (live.show_plain, live.show_markdown, live.show_labeled)
    for case in ("no connection", "connected", "after an answer"):
        stand = StandIn(["ok"] * 2).start()
        session = tempfile.mkdtemp(prefix="part2-replay-")
        os.environ["PART2_GUIDED_SESSION_DIR"] = session
        shown = []
        live.show_plain = live.show_markdown = shown.append
        live.show_labeled = _label_box(shown)
        try:
            setup.reset_kernel_for_tests()
            setup.mark_for_tests(fetched=True, ready=True)
            project_on_path()
            live.clear_test_route()
            live.end_connection()
            if case != "no connection":
                _phase3_connected(live, stand.url)
            if case == "after an answer":
                live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
                live.ask("question alone", _messages("an earlier prompt"), "because", _timeout=5)
            path = Path(session) / REQUEST_NAME
            record_before = path.read_bytes() if path.exists() else None
            state = (live._PROVIDER, live._KEY, len(stand.requests))
            events = read_log(session)
            shown.clear()
            asked = []
            with _phase3_no_input(live, asked):
                live.show_recorded_run()
            after = read_log(session)
            new = [event.get("event") for event in after[len(events):]]
            record_after = path.read_bytes() if path.exists() else None
            sent = 1 if case == "after an answer" else 0
            if (
                after[: len(events)] != events
                or new != ["recorded_run_viewed"]
                or asked
                or (live._PROVIDER, live._KEY, len(stand.requests)) != state
                or state[2] != sent
                or (case == "after an answer") != (record_before is not None and b'"ok"' in record_before)
                or record_after != record_before
                or len(shown) != 3 + 1
                or not shown[-1].startswith("These answers were saved earlier. Reading them sent no request and used no attempt.")
            ):
                wrong.append(case + " events " + str(new) + " asked " + str(asked))
        finally:
            live.show_plain, live.show_markdown, live.show_labeled = real
            live.clear_test_route()
            live.end_connection()
            stand.close()
    return not wrong, "; ".join(wrong) or "three states, one event each, record unchanged"


def check_phase3_words():
    """Redirects, the key line and the summary's key answer."""
    import ast

    import guided.checks as checks
    import guided.live as live
    import guided.setup as setup
    from guided.setup import GuidedStop

    strings = []
    for name in ("live.py", "checks.py"):
        for node in ast.walk(ast.parse((ROOT / "guided" / name).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                strings.append(node.value)
    pointing = [text for text in strings if PHASE3_GO_BACK in text]
    old = [text for text in strings if "show_recorded_run()" in text]
    if len(pointing) != 12 or old:
        return False, "redirects " + str(len(pointing)) + " old " + str(len(old))
    session = tempfile.mkdtemp(prefix="part2-words-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    shown = []
    real = live.show_plain
    live.show_plain = shown.append
    canceled = ""
    try:
        live.clear_test_route()
        live.end_connection()
        live.route_for_tests("http://127.0.0.1:9/v1", FAKE_KEY, [""])
        try:
            live.connect_model("gemini")
        except GuidedStop as exc:
            canceled = str(exc)
        none = [text for text in shown if "Key ready for" in text]
        shown.clear()
        _phase3_connected(live, "http://127.0.0.1:9/v1")
        ready = [text for text in shown if text.startswith("Key ready for")]
        model = live._MODEL if hasattr(live, "_MODEL") else (ready or ["model . "])[0].split("model ")[1].split(". ")[0]
    finally:
        live.show_plain = real
        live.clear_test_route()
        live.end_connection()
    wanted = (
        "Key ready for Gemini, model " + model + ". This step sent no request. 4 of 4 attempts remain. "
        "The notebook will ask for your permission before each request."
    )

    def connect(provider, result="ok"):
        return {"event": "connect", "provider": provider, "result": result}

    found = (
        checks._key_found([]),
        checks._key_found([connect("gemini", "failed")]),
        checks._key_found([connect("ollama")]),
        checks._key_found([connect("ollama"), connect("openai")]),
    )
    ok = (
        ready == [wanted]
        and not none
        and PHASE3_GO_BACK in canceled
        and found == ("no", "no", "Not applicable", "yes")
    )
    return ok, "11 redirects, key line and key answer" if ok else str((ready, none, canceled, found))


def _phase3_run(cells):
    """Run Part 0, then the named zero-based cells, in one kernel. Return their outputs and the request count."""
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 2).start()
    session = tempfile.mkdtemp(prefix="part2-route-")
    try:
        notebook = prepare(session, "local", test_url=stand.url)
        execute_indexes(notebook, [0] + [at + 1 for at in list(range(0, 6)) + list(cells)])
        return {at: output_text(notebook.cells[at + 1]) for at in cells}, len(stand.requests), read_log(session)
    finally:
        stand.close()


def check_phase3_routes():
    """After setup alone the recorded answers show and Step 2.4 stops kindly. After Part 1 the no-key route ends."""
    replay, step, stop2, last = PHASE3_ROUTE + 1, 27, 32, 34
    out, sent, events = _phase3_run([replay, step])
    names = [event.get("event") for event in events]
    first = (
        out[replay].count("Recorded gemini") == 3
        and "These answers were saved earlier." in out[replay]
        and names.count("recorded_run_viewed") == 1
        and "Part 1 has not run in this session" in out[step]
        and STOP_LINE["next"] in out[step]
        and "NameError" not in out[step]
        and "Traceback" not in out[step]
    )
    route = list(range(6, PHASE3_ROUTE)) + [replay] + [27] + [stop2, last]
    done, later, events = _phase3_run(route)
    blob = "\n".join(done.values())
    names = [event.get("event") for event in events]
    second = (
        "Error" not in blob
        and "Problem:" not in blob
        and "Your turn:" not in blob
        and "Key ready for" not in blob
        and "connect" not in names
        and "Recorded answers viewed: yes" in done[last]
        and "API key found during this session: no" in done[last]
        and "Attempts used: 0 of 4" in done[last]
        and "**Not reached** beside a time means" in done[last]
        and PHASE3_GO_BACK in done[stop2]
        and "**Compare the two.**" in done[stop2]
    )
    ok = first and second and sent == 0 and later == 0
    return ok, "both routes, no request" if ok else str((first, second, sent, later)) + blob[-900:]


def check_phase3_literal():
    """Active-looking text in an answer or a sentence is shown as typed characters, with ended keys masked."""
    hostile = "<script>alert(1)</script><img src=x onerror=alert(2)> [a](javascript:alert(3)) **b** $x$ & ``` end "
    session = tempfile.mkdtemp(prefix="part2-literal-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "os.environ['PART2_GUIDED_SESSION_DIR'] = %r\n"
            "sys.path.insert(0, %r)\n"
            "sys.path.insert(0, %r)\n"
            "import guided.live as live, guided.setup as setup, guided.checks as checks\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live.route_for_tests('http://127.0.0.1:9/v1', %r, ['yes'])\n"
            "live.connect_model('gemini')\n"
            "live.end_connection()\n"
            % (session, str(ROOT), str(ROOT / ".source" / "rag-in-practice-samples" / "part5"), FAKE_KEY)
        ),
        new_code(
            "live._show_answer({'kind': 'live', 'provider': 'gemini', 'model': 'm', 'label': 'x', 'text': %r,"
            " 'time': '2026-12-17T12:00:00'}, True)\n" % (hostile + FAKE_KEY)
        ),
        new_code("checks.checkpoint(1, %r)\n" % (hostile + FAKE_KEY)),
    ]
    execute_indexes(notebook, [0, 1, 2])
    wrong = []
    for at, label in ((1, "Live"), (2, "Your answer")):
        outputs = notebook.cells[at].get("outputs", [])
        blocks = [item["data"] for item in outputs if hostile.strip()[:8] in json.dumps(item.get("data", {}).get("text/plain", ""))]
        everything = json.dumps(outputs)
        if (
            len(blocks) != 1
            or set(blocks[0]) != {"text/html", "text/plain"}
            or not blocks[0]["text/plain"].startswith(label)
            or hostile + "[redacted]" not in blocks[0]["text/plain"]
            or "<script" in blocks[0]["text/html"]
            or "<img" in blocks[0]["text/html"]
            or "<a " in blocks[0]["text/html"]
            or "&lt;script&gt;" not in blocks[0]["text/html"]
            or FAKE_KEY in everything
        ):
            wrong.append(label + " " + everything[:600])
    return not wrong, "; ".join(wrong) or "one literal block each, ended key masked"


def check_n1(reader_path, reader_cells):
    import guided.checks as checks
    import guided.live as live

    digest = hashlib.sha256(Path(reader_path).read_bytes()).hexdigest()
    if digest != READER_V6_SHA:
        return False, "reader hash " + digest
    notebook = load_nb()
    expected_cells = reader_cells_with_helpers(reader_cells)
    if len(notebook.cells) != len(expected_cells):
        return False, "cells " + str(len(notebook.cells))
    for index, (cell, (kind, source)) in enumerate(zip(notebook.cells, expected_cells), start=1):
        expected = "markdown" if kind == "MD" else "code"
        if cell.cell_type != expected or cell_text(cell) != source:
            return False, "cell " + str(index)
        if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
            return False, "outputs in cell " + str(index)
    baseline = subprocess.run(
        ["git", "show", "1fb811a9bfe6c874eb325197b7721a43bc143961:rag/part2/part2_guided.ipynb"],
        cwd=ROOT.parents[1],
        capture_output=True,
    )
    if baseline.returncode != 0:
        return False, "baseline notebook missing"
    published = subprocess.run(
        ["git", "show", PUBLISHED_COMMIT + ":rag/part2/part2_guided.ipynb"],
        cwd=ROOT.parents[1],
        capture_output=True,
    )
    if published.returncode != 0:
        return False, "published notebook missing"
    import nbformat

    release = _committed_notebook(RELEASE_COMMIT)
    release_nb = nbformat.reads(json.dumps(release), as_version=4)
    old = nbformat.reads(baseline.stdout.decode("utf-8"), as_version=4)
    published_nb = nbformat.reads(published.stdout.decode("utf-8"), as_version=4)
    published_from_baseline = [
        index
        for index, (now, then) in enumerate(zip(published_nb.cells, old.cells), start=1)
        if cell_text(now) != cell_text(then)
    ]
    if published_from_baseline != BASELINE_TO_PUBLISHED:
        return False, "published cells differed from baseline " + str(published_from_baseline)
    differed = [
        index
        for index, (now, then) in enumerate(zip(release_nb.cells, old.cells), start=1)
        if cell_text(now) != cell_text(then)
    ]
    if differed != BASELINE_TO_CURRENT:
        return False, "cells differed " + str(differed)
    phase1 = subprocess.run(
        ["git", "show", PHASE1_COMMIT + ":rag/part2/part2_guided.ipynb"],
        cwd=ROOT.parents[1],
        capture_output=True,
    )
    if phase1.returncode != 0:
        return False, "phase 1 notebook missing"
    phase1_nb = nbformat.reads(phase1.stdout.decode("utf-8"), as_version=4)
    published_from_current = [
        index
        for index, (now, then) in enumerate(zip(phase1_nb.cells, published_nb.cells), start=1)
        if cell_text(now) != cell_text(then)
    ]
    if published_from_current != PUBLISHED_TO_PHASE1:
        return False, "cells differed from published " + str(published_from_current)
    phase1_differed = [
        index
        for index, (now, then) in enumerate(zip(release_nb.cells, phase1_nb.cells), start=1)
        if cell_text(now) != cell_text(then)
    ]
    if phase1_differed != PHASE1_TO_CURRENT:
        return False, "cells differed from phase 1 " + str(phase1_differed)
    run1 = subprocess.run(
        ["git", "show", "6364822817846fccf592f472def6bab12da0d93f:rag/part2/part2_guided.ipynb"],
        cwd=ROOT.parents[1],
        capture_output=True,
    )
    if run1.returncode != 0:
        return False, "run 1 notebook missing"
    previous = nbformat.reads(run1.stdout.decode("utf-8"), as_version=4)
    published_from_run1 = [
        index
        for index, (now, then) in enumerate(zip(published_nb.cells, previous.cells), start=1)
        if cell_text(now) != cell_text(then)
    ]
    if published_from_run1 != RUN1_TO_PUBLISHED:
        return False, "published cells differed from 6364822 " + str(published_from_run1)
    run1_differed = [
        index
        for index, (now, then) in enumerate(zip(release_nb.cells, previous.cells), start=1)
        if cell_text(now) != cell_text(then)
    ]
    if run1_differed != RUN1_TO_CURRENT:
        return False, "cells differed from 6364822 " + str(run1_differed)
    current = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    problem = phase3_problem(release, current) or placeholder_problem(reader_cells)
    if problem:
        return False, problem
    for name, commit, wanted_labels in (
        ("baseline", "1fb811a9bfe6c874eb325197b7721a43bc143961", BASELINE_TO_PHASE3),
        ("phase 1", PHASE1_COMMIT, PHASE1_TO_PHASE3),
        ("6364822", "6364822817846fccf592f472def6bab12da0d93f", RUN1_TO_PHASE3),
    ):
        before = _committed_notebook(commit)
        found = changed_labels(before, current, PHASE3_PAIRS)
        if len(before["cells"]) != 33 or found != wanted_labels:
            return False, "direct from " + name + " " + str(found)
    reader = Path(reader_path).read_text(encoding="utf-8")
    wanted = {}
    for line in reader.splitlines():
        if line.startswith("[PRINTS] **What happened.** This prompt carried no policy text"):
            wanted["alone"] = _reader_sentence(line)
        elif line.startswith("[PRINTS] **What happened.** Compare the answer"):
            wanted["with"] = _reader_sentence(line)
        elif line.startswith("[PRINTS] **What happened.** This was an experiment"):
            wanted["changed"] = _reader_sentence(line)
        elif line.startswith("[PRINTS, when all three prompts"):
            wanted["sent"] = _reader_sentence(line)
        elif line.startswith("[PRINTS, otherwise] **Stop point 2.**"):
            wanted["open"] = _reader_sentence(line)
    ok = (
        wanted.get("alone") == live._WHAT["question alone"]
        and wanted.get("with") == live._WHAT["with the passage"]
        and wanted.get("changed") == live._WHAT["changed passage"]
        and wanted.get("sent") == checks._STOP2_SENT
        and wanted.get("open") == checks._STOP2_OPEN
    )
    return ok, "cells and five printed texts"


RELEASE_URL = "https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_TAG = "rag-v1.4"
RELEASE_PART = "rag/part2"
RELEASE_PROBLEM_LINE = (
    "Stopped by a problem. The message above says how to fix it and what to run again."
)
RELEASE_RENDERED = []
RELEASE_CLONE = "git clone --branch rag-v1.4 https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_DETACHED = (
    'Git reports that the copy is in "detached HEAD" state. '
    "That is expected: you have the fixed release rag-v1.4."
)
BASE_README_COMMIT = "6364822817846fccf592f472def6bab12da0d93f"
RECORDING_LABELS = ("question alone", "with the passage", "changed passage")
SCAN_PATTERNS = (
    ("AIza", re.compile(r"AIza[0-9A-Za-z_-]{20,}")),
    ("sk-", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("bearer", re.compile(r"bearer\s+[A-Za-z0-9._~+/=-]{8,}", re.I)),
    ("assignment", re.compile(r"(api[_-]?key|secret|token|password)\s*[:=]\s*\S{8,}", re.I)),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github-pat", re.compile(r"github_pat_")),
    ("slack", re.compile(r"xox[abprs]-")),
    ("windows-users", re.compile(r"[a-z]:\\users\\", re.I)),
    ("unix-users", re.compile(r"/users/")),
    ("unix-home", re.compile(r"/home/")),
    ("session-folder", re.compile(r"\.session")),
    ("pilot-requests", re.compile(r"_pilot_requests")),
    ("session-id", re.compile(r"session_id")),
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
    repo = str(ROOT.parents[1])
    head = release_git("git", "-C", repo, "rev-parse", "HEAD")
    os.makedirs(src)
    release_git("git", "init", "-q", src)
    release_git("git", "-C", src, "fetch", "-q", repo, head)
    release_git("git", "-C", src, "checkout", "-q", "FETCH_HEAD")
    for key, value in (("user.email", "t@t"), ("user.name", "t")):
        release_git("git", "-C", src, "config", key, value)
    release_git("git", "-C", src, "checkout", "-q", "-b", "release-src")
    release_git("git", "-C", src, "tag", "-a", RELEASE_TAG, "-m", "r")
    helpers = release_git("git", "-C", src, "rev-parse", "HEAD:" + RELEASE_PART + "/guided")
    readme = os.path.join(src, "rag", "part2", "README.md")
    with open(readme, "a", encoding="utf-8") as handle:
        handle.write("readme 2\n")
    release_git("git", "-C", src, "commit", "-qam", "readme only")
    other_same_tree = release_git("git", "-C", src, "rev-parse", "HEAD")
    init = os.path.join(src, "rag", "part2", "guided", "__init__.py")
    planted = (
        "import os\n"
        "open(os.environ['MARKER'], 'w').write('ran')\n"
        "from guided.checks import checkpoint, finish, needs_part\n"
        "from guided.live import show_recorded_run\n"
        "from guided.setup import get_project, show_details\n"
        "__all__ = ['get_project', 'checkpoint', 'finish', 'show_recorded_run', "
        "'show_details', 'needs_part']\n"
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
    bundle_fwd = str(bundle_or_missing).replace("\\", "/")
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
                    path.replace("\\", "/").endswith("try-it-yourself-rag-v1.4/rag/part2")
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
    root = tempfile.mkdtemp(prefix="part2-release-")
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
        record(name, name, ok, "" if ok else detail)
    except Exception as exc:
        record(name, name, False, " ".join(str(exc).split()) or type(exc).__name__)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def rr1(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = run_release_cell(content, bundle, marker)
    return out + (os.path.isdir(release_home(content)),)


def rr2(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    os.makedirs(os.path.join(home, "rag", "part2", ".source", "x", "part5"), exist_ok=True)
    with open(os.path.join(home, "rag", "part2", ".source", "x", "part5", "corpus.py"), "w") as handle:
        handle.write("x=1\n")
    os.makedirs(os.path.join(home, "rag", "part2", "guided", "__pycache__"), exist_ok=True)
    with open(
        os.path.join(home, "rag", "part2", "guided", "__pycache__", "setup.cpython-312.pyc"),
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
    path = os.path.join(release_home(content), "rag", "part2", "README.md")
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
    path = os.path.join(release_home(content), "rag", "part2", "json.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("open(__import__('os').environ['MARKER'],'w').write('ran')\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr13b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part2", "json.pyc")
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
    path = os.path.join(release_home(content), "rag", "part2", "my helper.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr16b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part2", "\u00fcber.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr17(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    with open(os.path.join(home, "rag", "part2", "notes file.txt"), "w", encoding="utf-8") as handle:
        handle.write("notes\n")
    os.makedirs(os.path.join(home, "rag", "part2", ".source", "a b"), exist_ok=True)
    with open(
        os.path.join(home, "rag", "part2", ".source", "a b", "c d.py"), "w", encoding="utf-8"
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
    path = os.path.join(release_home(content), "rag", "part2", "README.md")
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


def check_rs1():
    root = tempfile.mkdtemp(prefix="part2-rs1-")
    content = os.path.join(root, "content")
    os.makedirs(content)
    try:
        src, _bundle, _helpers, _same, _other = make_release_repo(root)
        marker = os.path.join(root, "marker")
        file_url = Path(src).resolve().as_uri()
        outcome, kind, ran = run_release_cell(content, file_url, marker)
        home = release_home(content)
        shallow = _git(home, ["git", "rev-parse", "--is-shallow-repository"]).stdout.strip()
        count = _git(home, ["git", "rev-list", "--count", "HEAD"]).stdout.strip()
        head = _git(home, ["git", "rev-parse", "HEAD"]).stdout.strip()
        tagged = _git(src, ["git", "rev-parse", RELEASE_TAG + "^{commit}"]).stdout.strip()
        ok = (
            outcome == "ok"
            and kind is None
            and not ran
            and shallow == "true"
            and count == "1"
            and head == tagged
            and os.path.isdir(home)
        )
        detail = "shallow %s count %s head_match %s outcome %s problem %s" % (
            shallow,
            count,
            head == tagged,
            outcome,
            kind,
        )
        return ok, detail
    except Exception as exc:
        return False, " ".join(str(exc).split()) or type(exc).__name__
    finally:
        shutil.rmtree(root, ignore_errors=True)


def check_helpers_value():
    source = cell_text(load_nb().cells[2])
    match = re.search(r'^HELPERS = "([0-9a-f]{40})"$', source, re.M)
    found = match.group(1) if match else ""
    expected = helpers_tree()
    return found == expected and bool(found), found + " " + expected


def check_readme_release():
    current = (ROOT / "README.md").read_text(encoding="utf-8")
    previous = subprocess.run(
        ["git", "show", BASE_README_COMMIT + ":rag/part2/README.md"],
        cwd=ROOT.parents[1],
        capture_output=True,
        text=True,
    ).stdout
    old_clone = "git clone https://github.com/aiinpracticehub/try-it-yourself.git"
    expected = previous.replace(old_clone, RELEASE_CLONE)
    marker = (
        "jupyter notebook part2_guided.ipynb\n```\n\n"
        "The notebook's first two steps"
    )
    expected = expected.replace(
        marker,
        "jupyter notebook part2_guided.ipynb\n```\n\n"
        + RELEASE_DETACHED
        + "\n\nThe notebook's first two steps",
        1,
    )
    clone_ok = current.count(RELEASE_CLONE) == 2
    paragraph_ok = RELEASE_DETACHED in current
    same_rest = current.replace("\r\n", "\n") == expected.replace("\r\n", "\n")
    return clone_ok and paragraph_ok and same_rest, "clone lines and paragraph"


def _recording_strings(value):
    found = []
    if isinstance(value, str):
        found.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_recording_strings(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_recording_strings(item))
    return found


def recording_control_ok(text):
    for char in text:
        code = ord(char)
        if char in ("\n", "\t"):
            continue
        if code < 32 or code == 127:
            return False
    return True


def scan_recording_text(text):
    """Decoded-text rules and patterns. Portable: no machine identity."""
    if not isinstance(text, str) or text == "" or text.strip() == "":
        return False, "empty-or-blank"
    if not recording_control_ok(text):
        return False, "control-character"
    for name, pattern in SCAN_PATTERNS:
        if pattern.search(text):
            return False, name
    return True, "pass"


def scan_recording_file(path):
    raw = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return False, "json"
    shape_ok, shape_detail = recording_shape(data, raw)
    if not shape_ok:
        return False, shape_detail
    for text in _recording_strings(data):
        ok, detail = scan_recording_text(text)
        if not ok:
            return False, detail
    for name, pattern in SCAN_PATTERNS:
        if pattern.search(raw):
            return False, name
    return True, "pass"


def recording_shape(data, raw):
    if not isinstance(data, dict):
        return False, "not an object"
    if list(data) != ["status", "provider", "model", "date", "answers"]:
        return False, "keys"
    answers = data.get("answers")
    if not isinstance(answers, dict) or list(answers) != list(RECORDING_LABELS):
        return False, "answers"
    expected = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if raw.replace("\r\n", "\n") != expected:
        return False, "layout"
    if data.get("status") != "RECORDED" or data.get("provider") != "gemini":
        return False, "status or provider"
    if data.get("date") != "December 20, 2026":
        return False, "date"
    for label in RECORDING_LABELS:
        text = answers.get(label)
        if not isinstance(text, str) or text == "":
            return False, "empty " + label
    return True, "shape"


def check_rc1():
    path = ROOT / "guided" / "recorded_live_run.json"
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    ok, detail = recording_shape(data, raw)
    if not ok:
        return False, detail
    if os.environ.get("GEMINI_MODEL"):
        return False, "GEMINI_MODEL is set"
    project_on_path()
    import generation

    model = generation.model_name("gemini")
    if data.get("model") != model or data.get("model") != "gemini-3.5-flash-lite":
        return False, "model"
    return True, "RECORDED gemini " + model


def _write_recording_fixture(folder, answers):
    payload = {
        "status": "RECORDED",
        "provider": "gemini",
        "model": "gemini-3.5-flash-lite",
        "date": "December 20, 2026",
        "answers": answers,
    }
    path = Path(folder) / "recorded_live_run.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def check_rc2():
    committed = ROOT / "guided" / "recorded_live_run.json"
    ok, detail = scan_recording_file(committed)
    record("RC2", "committed recording scan", ok, "" if ok else detail)
    fixtures = (
        (
            "escaped Windows path",
            {
                "question alone": "C:\\Users\\example\\notes.txt",
                "with the passage": "safe answer",
                "changed passage": "safe answer",
            },
            False,
        ),
        (
            "NUL",
            {
                "question alone": "bad\x00answer",
                "with the passage": "safe answer",
                "changed passage": "safe answer",
            },
            False,
        ),
        (
            "escape character",
            {
                "question alone": "bad\x1banswer",
                "with the passage": "safe answer",
                "changed passage": "safe answer",
            },
            False,
        ),
        (
            "blank answer",
            {
                "question alone": "   ",
                "with the passage": "safe answer",
                "changed passage": "safe answer",
            },
            False,
        ),
        (
            "synthetic AIza",
            {
                "question alone": "AIzaSyA-synthetic-fixture-value-01",
                "with the passage": "safe answer",
                "changed passage": "safe answer",
            },
            False,
        ),
        (
            "newline and tab",
            {
                "question alone": "line one\n\tline two",
                "with the passage": "safe answer",
                "changed passage": "safe answer",
            },
            True,
        ),
    )
    folder = tempfile.mkdtemp(prefix="part2-rc2-")
    for name, answers, expect_ok in fixtures:
        path = _write_recording_fixture(folder, answers)
        got, detail = scan_recording_file(path)
        record("RC2", "fixture " + name, got is expect_ok, "" if got is expect_ok else detail)


def check_rc3():
    import guided.checks as checks
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part2-rc3-")
    live, _setup = _arm(session, stand.url)
    live._PROVIDER = ""
    live._KEY = ""
    shown_md = []
    shown_plain = []
    shown_labeled = []
    real_labeled = live.show_labeled
    real_md = live.show_markdown
    real_plain = live.show_plain
    live.show_markdown = lambda text, box=shown_md: box.append(text)
    live.show_labeled = _label_box(shown_labeled)
    live.show_plain = lambda text, box=shown_plain: box.append(text)
    summary = []
    real_finish = checks.show_markdown
    checks.show_markdown = lambda text, box=summary: box.append(text)
    try:
        live.show_recorded_run()
        checks.finish()
        sent = len(stand.requests)
    finally:
        live.show_markdown = real_md
        live.show_plain = real_plain
        live.show_labeled = real_labeled
        checks.show_markdown = real_finish
        stand.close()
    data = json.loads((ROOT / "guided" / "recorded_live_run.json").read_text(encoding="utf-8"))
    expected = []
    for label in RECORDING_LABELS:
        expected.append(
            "Recorded gemini, gemini-3.5-flash-lite, December 20, 2026. "
            + label
            + ".\n\n"
            + data["answers"][label]
        )
    viewed = [event for event in read_log(session) if event.get("event") == "recorded_run_viewed"]
    text = "\n".join(summary)
    ok = (
        shown_labeled == expected
        and shown_md
        == [
            "These answers were saved earlier. Reading them sent no request and used no attempt. "
            "Your next steps are under **Recorded answers**, above."
        ]
        and not shown_plain
        and len(viewed) == 1
        and sent == 0
        and "You viewed recorded answers. No model call was made in this session." in text
    )
    return ok, "blocks " + str(len(shown_labeled)) + " requests " + str(sent)


def check_e400():
    from fake_provider import StandIn
    import nbformat

    stand = StandIn(["400"]).start()
    session = tempfile.mkdtemp(prefix="part2-e400-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live.route_for_tests(r'%s', 'fixture-key-' + '9f3c', ['yes'] * 8)\n"
            "live._open_connection('gemini', 'fixture-key-' + '9f3c')\n"
            "messages = [{'role': 'system', 'content': 'instruction'}, {'role': 'user', 'content': 'How long do I have to return my WH-1000?'}]\n"
            "live.ask('question alone', messages, 'because', _timeout=5)\n"
            % (source, stand.url)
        )
    ]
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    try:
        from nbclient import NotebookClient

        client = NotebookClient(
            notebook,
            timeout=120,
            kernel_name="python3",
            resources={"metadata": {"path": str(ROOT)}},
            allow_errors=True,
        )
        notebook.cells.append(
            new_code(
                "from guided.setup import show_details\n"
                "show_details()\n"
            )
        )
        with client.setup_kernel():
            client.execute_cell(notebook.cells[0], 0)
            client.execute_cell(notebook.cells[1], 1)
        details = [output_text(notebook.cells[1])]
    finally:
        stand.close()
    text = output_text(notebook.cells[0])
    blob = text + nbformat.writes(notebook) + details[0]
    for name in ("part2_pilot_log.json", "part2_pilot_requests.json"):
        path = Path(session) / name
        if path.exists():
            blob += path.read_text(encoding="utf-8")
    records = []
    request_path = Path(session) / "part2_pilot_requests.json"
    if request_path.exists():
        records = json.loads(request_path.read_text(encoding="utf-8"))
    hidden = (
        FAKE_KEY,
        "E400MARKER",
        "API key not valid",
        "API_KEY_INVALID",
        "Bearer " + FAKE_KEY,
    )
    ok = (
        "the provider reported an error (status 400)" in text
        and "rejected the key" not in text
        and STOP_LINE["problem"] in text
        and len(records) == 1
        and records[0].get("outcome") == "error"
        and records[0].get("status") == 400
        and "text" not in records[0]
        and "Failed: 1." in text
        and "Answers: 0." in text
        and len(stand.requests) == 1
        and all(item not in blob for item in hidden)
    )
    return ok, "records " + str(len(records)) + " requests " + str(len(stand.requests))


def check_placeholders():
    found = []
    for needle in ("[AUTHOR RUN", "__HELPERS__"):
        result = subprocess.run(
            [
                "git",
                "grep",
                "-n",
                "-F",
                needle,
                "HEAD",
                "--",
                "rag/part2/part2_guided.ipynb",
                "rag/part2/guided",
                "rag/part2/README.md",
            ],
            cwd=ROOT.parents[1],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            found.append(needle)
        elif result.returncode not in (0, 1):
            return False, "git grep failed"
    return not found, "found " + ", ".join(found) if found else "none"


def _checklist():
    by_name = {item[1]: item[2] for item in RESULTS}

    def has(*names):
        return all(by_name.get(name) for name in names)

    lines = [
        ("1", has("helpers load bare")),
        ("2", has("notebook equals reader copy")),
        ("3", has("reference run local", "reference run simulated colab", "rerun")),
        ("4", has("each part after part 0")),
        ("5", None),
        ("6", has("A find results")),
        ("7", has("stops shown once", "restart")),
        ("8", has("isolation")),
        ("9", has("request cap", "unknown is reported and keeps its attempt")),
        ("10", has("zero requests in parts 0 and 1", "credential protection")),
        ("11", has("truthful labels")),
        ("12", None),
        ("13", has("header logo line and one Logo image")),
        ("14", None),
        ("15", has("feedback message once, before the copyright line", "show_details is this session and ends with the contact line")),
        ("16", has("header logo line and one Logo image")),
        ("17", has(
            "rerun replaces one step and keeps times",
            "second session reports only its own Part 0",
            "restart within 5 minutes continues the session",
            "restart after 31 minutes is a new session",
            "a 20 minute gap is elapsed and not active time",
            "a 10 minute gap leaves nothing out",
        )),
        ("18", has(
            "unknown is reported and keeps its attempt",
            "typed yes sends one request",
            "run all without input stops once",
            "timeout is a failure and never unknown",
        )),
    ]
    print("CHECKLIST", flush=True)
    for number, ok in lines:
        if ok is None:
            print(number + " by review", flush=True)
            continue
        print(number + " " + ("pass" if ok else "fail"), flush=True)


def check_phase2():
    from fake_provider import StandIn
    from guided.setup import GuidedStop
    import guided.live as live
    import guided.setup as setup

    stand = StandIn(["ok"] * 8).start()
    session = tempfile.mkdtemp(prefix="part2-p2-")
    lookups = []
    real_local = live._local_secret
    live._local_secret = lambda: lookups.append("key") or FAKE_KEY
    try:
        live, setup = _arm(session, stand.url)
        live.end_connection()
        live.route_for_tests(stand.url, FAKE_KEY, [""])
        stopped = ""
        try:
            live.connect_model("gemini")
        except GuidedStop as exc:
            stopped = str(exc)
        canceled = (
            "Canceled. This step did not ask for your key or connect to a model. Nothing was sent."
            in stopped
            and not lookups
            and not live._PROVIDER
            and len(stand.requests) == 0
        )
        record("P2A1", "canceled connect asks no key and sends nothing", canceled, stopped[-300:])

        live.route_for_tests(stand.url, FAKE_KEY, ["Yes "])
        live.connect_model("gemini")
        connected = bool(live._PROVIDER) and len(stand.requests) == 0
        record("P2A2", "Yes with spaces connects and sends nothing", connected)

        live.route_for_tests(stand.url, FAKE_KEY, ["y"])
        before = len(stand.requests)
        text = _caught(live, "question alone", _messages("phase2 y"))
        rejected = len(stand.requests) == before and "Nothing was sent" in text
        record("P2A3", "y is not a yes and sends nothing", rejected, text[-200:])

        def boom(prompt=""):
            raise KeyboardInterrupt

        import getpass

        real_getpass = getpass.getpass
        getpass.getpass = boom
        live.route_for_tests(stand.url, FAKE_KEY, None)
        live._PROVIDER = "gemini"
        live._KEY = FAKE_KEY
        before = len(read_request_file(session) or [])
        try:
            interrupted = _caught(live, "question alone", _messages("phase2 interrupt"))
        finally:
            getpass.getpass = real_getpass
        after = read_request_file(session) or []
        interrupt_ok = (
            len(stand.requests) == 0
            and len(after) == before
            and "Nothing was sent" in interrupted
        )
        record("P2A4", "KeyboardInterrupt at the question sends nothing", interrupt_ok, interrupted[-200:])

        log = (Path(session) / LOG_NAME).read_text(encoding="utf-8") if (Path(session) / LOG_NAME).exists() else ""
        stored = (Path(session) / REQUEST_NAME).read_text(encoding="utf-8") if (Path(session) / REQUEST_NAME).exists() else ""
        consent_clean = all(item not in log + stored for item in ('"asked"', '"confirmed"', "Yes ", '"y"'))
        record("P2A5", "consent text and fields are not stored", consent_clean)

        records = []
        for number in range(1, 5):
            records.append(
                {
                    "number": number,
                    "time": "2026-12-17T10:00:0" + str(number),
                    "kind": "stand-in",
                    "provider": "gemini",
                    "model": "gemini-test",
                    "outcome": "error",
                    "prompt": "used-" + str(number),
                    "label": "question alone",
                    "session": "earlier",
                    "error_type": "Exception",
                }
            )
        _write_json(session, REQUEST_NAME, records)
        lookups.clear()
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        exhausted = ""
        try:
            live.connect_model("gemini")
        except GuidedStop as exc:
            exhausted = str(exc)
        exhaust_ok = (
            "did not ask for a key" in exhausted
            and not lookups
            and len(stand.requests) == 0
        )
        record("P2A6", "exhausted connect asks nothing and reads no key", exhaust_ok, exhausted[-200:])

        _write_json(session, REQUEST_NAME, [])
        current = _current_answer(_messages("stored phase2"), "question alone", session="earlier")
        live, setup = _arm(session, stand.url)
        live.end_connection()
        shown = []
        live.show_markdown = lambda text, box=shown: box.append(text)
        live.show_labeled = _label_box(shown)
        live.show_plain = lambda text, box=shown: box.append(text)
        _write_json(
            session,
            REQUEST_NAME,
            [
                {
                    "number": 1,
                    "time": "2026-12-20T10:00:00",
                    "kind": "stand-in",
                    "provider": "gemini",
                    "model": "gemini-test",
                    "outcome": "ok",
                    "prompt": live._prompt_key(_messages("stored phase2")),
                    "label": "question alone",
                    "session": "earlier",
                    "text": "OLDER_STORED_ANSWER",
                }
            ],
        )
        shown.append(_caught(live, "question alone", _messages("stored phase2")))
        older = "\n".join(shown)
        older_ok = (
            "OLDER_STORED_ANSWER" not in older
            and "saved a reply for this prompt in a form the notebook can't check" in older
            and [item.get("outcome") for item in setup.read_requests()] == ["error"]
        )
        shown.clear()
        _write_json(session, REQUEST_NAME, [current])
        live.ask("question alone", _messages("stored phase2"), "because")
        stored_ok = older_ok and current["text"] in "\n".join(shown) and len(stand.requests) == 0 and not live._PROVIDER
        record("P2B1", "stored answer shows with no connection", stored_ok)

        live.show_recorded_run()
        recorded_ok = len(stand.requests) == 0
        record("P2B2", "recorded run needs no connection", recorded_ok)

        setup.begin_part0()
        setup.mark_for_tests(fetched=False, ready=False)
        live._open_connection("gemini", FAKE_KEY)
        blocked = _caught(live, "question alone", _messages("after failed setup"))
        setup_ok = len(stand.requests) == 0 and "Part 0 is not finished" in blocked
        record("P2B3", "failed setup blocks a later send", setup_ok, blocked[-200:])

        live, setup = _arm(session, stand.url)
        os.environ["PART2_GUIDED_CONFIRM"] = "yes"
        os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
        os.environ["PART2_GUIDED_TEST_BASE_URL"] = stand.url
        os.environ["OPENAI_BASE_URL"] = "https://example.invalid/v1"
        live.clear_test_route()
        live.route_for_tests(stand.url, FAKE_KEY, [""])
        live.end_connection()
        env_stop = ""
        try:
            live.connect_model("gemini")
        except GuidedStop as exc:
            env_stop = str(exc)
        env_ok = "Canceled." in env_stop and len(stand.requests) == 0 and not live._PROVIDER
        record("P2H1", "environment shortcuts do not consent or connect", env_ok, env_stop[-200:])

        captured = {}

        class FakeClient:
            def __init__(self, **kwargs):
                captured.update(kwargs)
                self.chat = self

            @property
            def completions(self):
                return self

            def create(self, **kwargs):
                captured["model"] = kwargs.get("model")
                raise RuntimeError("mock send")

        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        live._open_connection("openai", FAKE_KEY)
        import openai

        real_openai = openai.OpenAI
        openai.OpenAI = FakeClient
        previous = os.environ.get("PYTHON_DOTENV_DISABLED")
        env_path = ROOT / ".source" / "rag-in-practice-samples" / "part5" / ".env"
        wrote_env = False
        try:
            if not env_path.exists():
                env_path.write_text("OPENAI_BASE_URL=https://example.invalid/v1\n", encoding="utf-8")
                wrote_env = True
            try:
                live._send(_messages("url check"), 1)
            except Exception:
                pass
        finally:
            openai.OpenAI = real_openai
            if wrote_env and env_path.exists():
                env_path.unlink()
            for name in (
                "PART2_GUIDED_CONFIRM",
                "PART2_GUIDED_GETPASS",
                "PART2_GUIDED_TEST_BASE_URL",
                "OPENAI_BASE_URL",
            ):
                os.environ.pop(name, None)
        restored = os.environ.get("PYTHON_DOTENV_DISABLED") == previous
        url_ok = (
            captured.get("base_url") == stand.url
            and captured.get("max_retries") == 0
            and restored
        )
        record("P2H2", "test route stays loopback and dotenv switch is restored", url_ok, str(captured.get("base_url")))

        live.clear_test_route()
        live._open_connection("openai", FAKE_KEY)
        captured.clear()
        openai.OpenAI = FakeClient
        try:
            try:
                live._send(_messages("live url check"), 1)
            except Exception:
                pass
        finally:
            openai.OpenAI = real_openai
        live_url_ok = captured.get("base_url") == "https://api.openai.com/v1" and captured.get("max_retries") == 0
        record("P2H3", "live OpenAI URL is explicit", live_url_ok, str(captured.get("base_url")))

        live, setup = _arm(session, stand.url)
        first_key = "fixture-key-old1"
        live._KEY = first_key
        live.end_connection()
        live._PROVIDER = "gemini"
        live._KEY = FAKE_KEY
        masked = setup.scrub("before " + first_key + " after")
        mask_ok = first_key not in masked and "[redacted]" in masked
        record("P2C1", "ended key stays masked without plaintext history", mask_ok, masked)

        from guided.show import show_prompt

        notebook = load_nb()
        source = cell_text(notebook.cells[13])
        prompt_ok = "show_prompt(prompt_alone)" in source and "show_prompt(prompt_with)" in source
        shown_prompt = []
        import guided.show as show

        real_md = show.show_markdown
        real_plain = show.show_plain
        show.show_markdown = lambda text, box=shown_prompt: box.append(text)
        show.show_plain = lambda text, box=shown_prompt: box.append(text)
        setup.mark_for_tests(fetched=True, ready=True)
        try:
            show._shown_prompts = 0
            show_prompt(
                [
                    {"role": "system", "content": INSTRUCTION},
                    {"role": "user", "content": QUESTION},
                ]
            )
        finally:
            show.show_markdown = real_md
            show.show_plain = real_plain
        prompt_ok = prompt_ok and any("Prompt 1: question only" in item for item in shown_prompt)
        record("P2F1", "prompt display uses the titled literal blocks", prompt_ok)

        pair = [
            _current_answer(_messages("mixed one"), "question alone", session="earlier", model="gemini-a"),
            _current_answer(
                _messages("mixed two"), "with the passage", session="earlier", number=2, provider="openai", model="openai-b"
            ),
        ]
        live, setup = _arm(session, stand.url)
        _write_json(session, REQUEST_NAME, pair)
        mixed_shown = []
        live.show_plain = lambda text, box=mixed_shown: box.append(text)
        live.show_markdown = lambda text, box=mixed_shown: box.append(text)
        live.show_labeled = _label_box(mixed_shown)
        live.ask("with the passage", _messages("mixed two"), "because")
        mixed_blob = "\n".join(mixed_shown)
        mixed_ok = "The model changed too" in mixed_blob and len(stand.requests) == 0
        record("P2G1", "mixed models print the comparison note", mixed_ok, mixed_blob[-240:])
    finally:
        live._local_secret = real_local
        live.clear_test_route()
        stand.close()


# RRC-001 corrections. In this process, with invented keys, mocks and loopback
# servers only. The connections are made with connect_model, as a reader does.
CR_READER = "reader-invented-key-51d2"
CR_ENV = "env-invented-key-77aa"
CR_FOREIGN = "https://example.invalid/v1"
CR_LIVE = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "ollama": "http://localhost:11434/v1",
}


class _Catcher:
    """A loopback server that keeps each request whole and can redirect."""

    def __init__(self, status=200, location=""):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        seen = self.requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8", "replace")
                headers = {key.lower(): value for key, value in self.headers.items()}
                seen.append({"path": self.path, "headers": headers, "body": body})
                data = b""
                if status == 200:
                    data = b'{"choices":[{"message":{"content":"caught"}}]}'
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
        self.url = "http://127.0.0.1:" + str(self.server.server_address[1]) + "/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@contextlib.contextmanager
def _cr_env(values):
    """Set or, for None, remove variables. The earlier environment comes back."""
    saved = dict(os.environ)
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


@contextlib.contextmanager
def _cr_swap(owner, name, value):
    real = getattr(owner, name)
    setattr(owner, name, value)
    try:
        yield
    finally:
        setattr(owner, name, real)


def _cr_typed(reply):
    """Real hidden input, replaced. reply(label) returns the text or raises."""
    return _cr_swap(getpass, "getpass", lambda prompt="", *args, **kwargs: reply(str(prompt)))


def _cr_reader(label):
    return CR_READER if "API key" in label else "yes"


@contextlib.contextmanager
def _cr_client(error=None):
    """A fake SDK client. Yields one dictionary of arguments for each client made."""
    import openai

    calls = []

    class Client:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            self.chat = self
            self.completions = self

        def create(self, **kwargs):
            calls[-1]["model"] = kwargs.get("model")
            if error is not None:
                raise error
            message = types.SimpleNamespace(content="faked")
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])

    with _cr_swap(openai, "OpenAI", Client):
        yield calls


@contextlib.contextmanager
def _cr_wire(status, location):
    """A mock transport under the real SDK client. No request leaves the process."""
    import httpx2

    seen = []

    def handle(transport, request):
        seen.append(str(request.url))
        return httpx2.Response(status, headers={"location": location})

    with _cr_swap(httpx2.HTTPTransport, "handle_request", handle):
        yield seen


def _cr_reset():
    import guided.live as live
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part2-cr-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live.clear_test_route()
    live.end_connection()
    return live, setup, session


def _cr_stop(action):
    from guided.setup import GuidedStop

    try:
        action()
    except GuidedStop as exc:
        return str(exc)
    return ""


def _cr_ask(live, text="one request"):
    return _cr_stop(lambda: live.ask("question alone", _messages(text), "because", _timeout=5))


def _cr_test_connection(live, url, provider="gemini"):
    live.route_for_tests(url, FAKE_KEY, ["yes"] * 8)
    live.connect_model(provider)


def _cr_live_connection(live, provider="gemini"):
    live.clear_test_route()
    with _cr_typed(_cr_reader):
        live.connect_model(provider)


def _cr_addresses():
    live, _setup, _session = _cr_reset()
    accepted = (
        "http://127.0.0.1:9/v1",
        "http://localhost",
        "HTTPS://LocalHost:65535/v1/",
        "  http://127.0.0.1:1/a-b_c.d~e/v1  ",
    )
    refused = (
        "http://user@127.0.0.1:9/v1",
        "http://user:word@localhost/v1",
        "http://127.0.0.1:9@example.invalid/v1",
        "http://example.invalid\\@127.0.0.1:9/v1",
        "http://127.0.0.1:9\\@example.invalid/v1",
        "http://127.0.0.1:0/v1",
        "http://127.0.0.1:65536/v1",
        "http://127.0.0.1:/v1",
        "http://localhost:port/v1",
        "http://127.0.0.1:9/v1?next=x",
        "http://127.0.0.1:9/v1#x",
        "http://127.0.0.1:9/v 1",
        "http://127.0.0.1:9/v\t1",
        "http://localhost.example.invalid/v1",
        "http://127.0.0.1.example.invalid/v1",
        "http://127.0.0.2/v1",
        "http://0.0.0.0:9/v1",
        "http://[::1]:9/v1",
        "https://example.invalid/v1",
        "ftp://127.0.0.1/v1",
        "127.0.0.1:9/v1",
        "",
        None,
    )
    wrong = []
    for url in accepted:
        try:
            live.route_for_tests(url, FAKE_KEY, [])
        except ValueError:
            wrong.append("refused " + repr(url))
    live.clear_test_route()
    others = [(url, FAKE_KEY, []) for url in refused]
    others += [(accepted[0], "abc", []), (accepted[0], "", [])]
    others += [(accepted[0], FAKE_KEY, "yes"), (accepted[0], FAKE_KEY, {"yes": 1})]
    for arguments in others:
        try:
            live.route_for_tests(*arguments)
        except ValueError:
            pass
        else:
            wrong.append("accepted " + repr(arguments[0]) + " " + repr(arguments[2]))
        live.clear_test_route()
    return not wrong, "; ".join(wrong)


def _cr_refused_keeps_state():
    live, _setup, session = _cr_reset()
    with _Catcher() as stand:
        _cr_test_connection(live, stand.url)
        before = json.dumps(live._TEST, sort_keys=True)
        for arguments in ((CR_FOREIGN, FAKE_KEY, []), (stand.url, "abc", []), (stand.url, FAKE_KEY, "no")):
            try:
                live.route_for_tests(*arguments)
            except ValueError:
                pass
        same = json.dumps(live._TEST, sort_keys=True) == before
        connected = live.current_secret() == FAKE_KEY
        _cr_ask(live)
        sent = len(stand.requests)
    ok = same and connected and sent == 1
    return ok, "route same %s, connected %s, sent %d" % (same, connected, sent)


def _cr_invalid_at_send():
    wrong = []
    for field, value in (("url", CR_FOREIGN), ("url", "http://127.0.0.1:9/other"), ("key", "another-invented-key")):
        live, _setup, session = _cr_reset()
        _cr_test_connection(live, "http://127.0.0.1:9/v1")
        live._TEST[field] = value
        with _cr_client() as calls:
            text = _cr_ask(live)
        used = len(read_request_file(session))
        if calls or used or live.current_secret() or "No model is connected" not in text:
            wrong.append("%s=%s clients %d attempts %d" % (field, value, len(calls), used))
    return not wrong, "; ".join(wrong)


def _cr_mode_switch():
    wrong = []

    def dropped(name, live, session):
        with _cr_typed(_cr_reader), _cr_client() as calls:
            text = _cr_ask(live)
        used = len(read_request_file(session))
        if calls or used or live.current_secret() or "No model is connected" not in text:
            wrong.append("%s: clients %d attempts %d" % (name, len(calls), used))

    live, _setup, session = _cr_reset()
    _cr_live_connection(live)
    live.route_for_tests("http://127.0.0.1:9/v1", FAKE_KEY, ["yes"] * 4)
    dropped("live then test", live, session)
    changes = (
        ("test then live", lambda: live.clear_test_route()),
        ("other address", lambda: live.route_for_tests("http://127.0.0.1:10/v1", FAKE_KEY, ["yes"])),
        ("other key", lambda: live.route_for_tests("http://127.0.0.1:9/v1", "another-invented-key", ["yes"])),
    )
    for name, change in changes:
        live, _setup, session = _cr_reset()
        _cr_test_connection(live, "http://127.0.0.1:9/v1")
        change()
        dropped(name, live, session)
    live, _setup, session = _cr_reset()
    with _Catcher() as stand:
        _cr_test_connection(live, stand.url)
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        _cr_ask(live)
        if len(stand.requests) != 1:
            wrong.append("same route did not keep the test connection")
    return not wrong, "; ".join(wrong)


def _cr_reader_secrets():
    """Simulated Colab, reader and environment secrets, and a proxy setting."""
    lookups = []
    prompts = []
    google = types.ModuleType("google")
    colab = types.ModuleType("google.colab")
    userdata = types.ModuleType("google.colab.userdata")
    userdata.get = lambda name: lookups.append(name) or CR_READER
    google.colab = colab
    colab.userdata = userdata
    fakes = {"google": google, "google.colab": colab, "google.colab.userdata": userdata}
    saved = {name: sys.modules.get(name) for name in fakes}

    def typed(label):
        prompts.append(label)
        return _cr_reader(label)

    try:
        sys.modules.update(fakes)
        with _Catcher() as stand, _Catcher() as proxy:
            environment = {
                "OPENAI_API_KEY": CR_ENV,
                "GEMINI_API_KEY": CR_ENV,
                "OPENAI_ORG_ID": "org-" + CR_ENV,
                "OPENAI_PROJECT_ID": "proj-" + CR_ENV,
                "HTTP_PROXY": proxy.url[:-3],
                "NO_PROXY": None,
            }
            # Set after the first request: it would replace the Authorization header.
            headers = "Authorization: Bearer " + CR_ENV + "\nX-Reader: " + CR_ENV
            with _cr_env(environment), _cr_typed(typed):
                live, _setup, session = _cr_reset()
                live.connect_model("gemini")
                live.route_for_tests(stand.url, FAKE_KEY, ["yes"] * 8)
                stale = _cr_ask(live)
                early = len(stand.requests) + len(proxy.requests)
                prompts.clear()
                lookups.clear()
                os.environ["OPENAI_CUSTOM_HEADERS"] = headers
                live.connect_model("gemini")
                _cr_ask(live, "second request")
                environment["OPENAI_CUSTOM_HEADERS"] = headers
                restored = all(os.environ.get(k) == v for k, v in environment.items())
            caught = list(stand.requests)
            proxied = list(proxy.requests)
            through_proxy = len(proxied)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    received = json.dumps(caught + proxied)
    ok = (
        "No model is connected" in stale
        and early == 0
        and len(caught) == 1
        and through_proxy == 0
        and "x-reader" not in received
        and not lookups
        and not prompts
        and restored
        and CR_READER not in received
        and CR_ENV not in received
        and caught[0]["headers"].get("authorization") == "Bearer " + FAKE_KEY
    )
    return ok, "sent before reconnect %d, stand %d, proxy %d, secrets read %d, reader key %s, env value %s" % (
        early,
        len(caught),
        through_proxy,
        len(lookups),
        CR_READER in received,
        CR_ENV in received,
    )


def _cr_one_consent():
    wrong = []
    with _Catcher() as stand, _Catcher() as other, _cr_env({"GEMINI_MODEL": None, "OPENAI_MODEL": None}):
        for change in ("none", "model", "new connection", "provider", "address"):
            live, _setup, session = _cr_reset()
            live.route_for_tests(stand.url, FAKE_KEY, None)
            with _cr_typed(lambda label: "yes"):
                live.connect_model("gemini")
            asked = []
            shown = []

            def during(label):
                if asked:
                    return "yes"
                asked.append(label)
                if change == "model":
                    os.environ["GEMINI_MODEL"] = "changed-model"
                elif change == "new connection":
                    live.connect_model("gemini")
                elif change == "provider":
                    live.connect_model("openai")
                elif change == "address":
                    live.route_for_tests(other.url, FAKE_KEY, None)
                return "yes"

            before = len(stand.requests) + len(other.requests)
            with _cr_typed(during), _cr_swap(live, "show_plain", shown.append):
                text = _cr_ask(live)
            os.environ.pop("GEMINI_MODEL", None)
            sent = len(stand.requests) + len(other.requests) - before
            used = len(read_request_file(session))
            if change == "none":
                body = json.loads(stand.requests[-1]["body"]) if sent == 1 else {}
                named = "model " + str(body.get("model")) + "?"
                if sent != 1 or not any(named in line for line in shown):
                    wrong.append("control: sent %d" % sent)
            elif sent or used or live.current_secret() or "No model is connected" not in text:
                wrong.append("%s: sent %d attempts %d" % (change, sent, used))
    return not wrong, "; ".join(wrong)


def _cr_redirect_loopback():
    wrong = []
    for status in (301, 302, 303, 307, 308):
        with _Catcher() as second, _Catcher(status, second.url + "/chat/completions") as first:
            live, _setup, session = _cr_reset()
            _cr_test_connection(live, first.url)
            text = _cr_ask(live)
            outcomes = [item.get("outcome") for item in read_request_file(session)]
            ok = (
                len(first.requests) == 1
                and not second.requests
                and outcomes == ["error"]
                and not live.current_secret()
                and "The request did not get an answer: the request failed" in text
            )
            if not ok:
                wrong.append("%d: first %d second %d %s" % (status, len(first.requests), len(second.requests), outcomes))
    return not wrong, "; ".join(wrong)


def _cr_redirect_live():
    wrong = []
    with _cr_env({"HTTP_PROXY": None, "HTTPS_PROXY": None, "ALL_PROXY": None}):
        for provider, base in CR_LIVE.items():
            live, _setup, session = _cr_reset()
            _cr_live_connection(live, provider)
            with _cr_typed(_cr_reader), _cr_wire(307, CR_FOREIGN + "/chat/completions") as seen:
                text = _cr_ask(live)
            expected = [base.rstrip("/") + "/chat/completions"]
            outcomes = [item.get("outcome") for item in read_request_file(session)]
            ok = (
                seen == expected
                and outcomes == ["error"]
                and not live.current_secret()
                and "The request did not get an answer" in text
            )
            if not ok:
                wrong.append(provider + " " + " then ".join(seen))
    return not wrong, "; ".join(wrong)


def _cr_live_addresses():
    """Every provider, with OPENAI_BASE_URL and a disposable .env that disagree."""
    fixture = Path(tempfile.mkdtemp(prefix="part2-cr-env-"))
    project = ROOT / ".source" / "rag-in-practice-samples" / "part5"
    shutil.copyfile(project / "generation.py", fixture / "generation.py")
    lines = ["OPENAI_BASE_URL=" + CR_FOREIGN]
    lines += [name + "_MODEL=from-dotenv" for name in ("OPENAI", "GEMINI", "OLLAMA")]
    (fixture / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
    saved_module = sys.modules.pop("generation", None)
    saved_path = list(sys.path)
    wrong = []
    try:
        clean = {"OPENAI_MODEL": None, "GEMINI_MODEL": None, "OLLAMA_MODEL": None}
        with _cr_env(dict(clean, OPENAI_BASE_URL=CR_FOREIGN)):
            for prior in (None, "0"):
                for provider, base in CR_LIVE.items():
                    with _cr_env({"PYTHON_DOTENV_DISABLED": prior}):
                        live, _setup, _session = _cr_reset()
                        sys.path.insert(0, str(fixture))
                        sys.modules.pop("generation", None)
                        _cr_live_connection(live, provider)
                        with _cr_typed(_cr_reader), _cr_client() as calls:
                            _cr_ask(live)
                        loaded = Path(sys.modules["generation"].__file__).parent
                        call = calls[0] if calls else {}
                        http = call.get("http_client")
                        ok = (
                            len(calls) == 1
                            and loaded.resolve() == fixture.resolve()
                            and call.get("base_url") == base
                            and call.get("api_key") == ("ollama" if provider == "ollama" else CR_READER)
                            and call.get("max_retries") == 0
                            and http is not None
                            and http.follow_redirects is False
                            # Ollama stays on this computer: no proxy setting applies.
                            and http.trust_env is (provider != "ollama")
                            and call.get("model") != "from-dotenv"
                            and os.environ.get("PYTHON_DOTENV_DISABLED") == prior
                            and not any(os.environ.get(name) for name in clean)
                        )
                        if not ok:
                            wrong.append(
                                "%s prior %s base %s redirects %s"
                                % (provider, prior, call.get("base_url"), getattr(http, "follow_redirects", "default"))
                            )
    finally:
        sys.path[:] = saved_path
        sys.modules.pop("generation", None)
        if saved_module is not None:
            sys.modules["generation"] = saved_module
    return not wrong, "; ".join(wrong)


def _cr_hidden_confirmation():
    live, _setup, _session = _cr_reset()
    echoed = []

    def visible(label):
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning)
        echoed.append(label)
        return "yes"

    def raising(kind):
        def reply(label):
            raise kind()

        return reply

    cases = [("echo warning", visible, False), ("mixed case", lambda label: "  YeS ", True)]
    cases += [(repr(text), lambda label, text=text: text, False) for text in ("", "y", "no", "yes please")]
    cases += [(kind.__name__, raising(kind), False) for kind in (EOFError, OSError, KeyboardInterrupt)]
    wrong = []
    before = list(warnings.filters)
    for name, reply, expected in cases:
        with _cr_typed(reply), _cr_swap(live, "show_plain", lambda text: None):
            try:
                got = live.confirm("question", "instruction")
            except (Exception, KeyboardInterrupt) as exc:
                got = "raised " + type(exc).__name__
        if got is not expected:
            wrong.append(name + " gave " + str(got))
    if echoed:
        wrong.append("visible input was read")
    if list(warnings.filters) != before:
        wrong.append("warning filters changed")
    return not wrong, "; ".join(wrong)


def _cr_hidden_key():
    echoed = []

    def visible(label):
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning)
        echoed.append(label)
        return CR_READER

    def raising(kind):
        def reply(label):
            raise kind()

        return reply

    cases = [("echo warning", visible), ("blank", lambda label: "   ")]
    cases += [(kind.__name__, raising(kind)) for kind in (EOFError, OSError, KeyboardInterrupt)]
    wrong = []
    for name, entry in cases:
        live, _setup, session = _cr_reset()
        _cr_live_connection(live)
        with _cr_typed(lambda label: entry(label) if "API key" in label else "yes"):
            try:
                text = _cr_stop(lambda: live.connect_model("gemini"))
            except (Exception, KeyboardInterrupt) as exc:
                text = "raised " + type(exc).__name__
        if "No key was entered" not in text or live.current_secret() or read_request_file(session):
            wrong.append(name + ": " + (text[:60] or "connected"))
    if echoed:
        wrong.append("visible input was read")
    return not wrong, "; ".join(wrong)


def _cr_connect_cleanup():
    def failing(kind, needle, real):
        def call(*args, **kwargs):
            if needle in str(args[0]):
                raise kind("planted")
            return real(*args, **kwargs)

        return call

    wrong = []
    for name, needle in (("log_event", "connect"), ("show_plain", "Key ready for")):
        for kind in (RuntimeError, KeyboardInterrupt):
            live, setup, _session = _cr_reset()
            planted = failing(kind, needle, getattr(live, name))
            raised = False
            with _cr_swap(live, name, planted):
                try:
                    _cr_live_connection(live)
                except kind:
                    raised = True
            left = bool(live.current_secret() or live._PROVIDER)
            masked = setup.scrub("x " + CR_READER + " x") == "x [redacted] x"
            _cr_live_connection(live)
            again = live.current_secret() == CR_READER
            if not raised or left or not masked or not again:
                wrong.append(
                    "%s %s: raised %s, left %s, masked %s, reconnect %s"
                    % (name, kind.__name__, raised, left, masked, again)
                )
    return not wrong, "; ".join(wrong)


def _cr_failed_record_cleanup():
    wrong = []
    for name, kind in (
        ("write_requests", OSError),
        ("write_requests", KeyboardInterrupt),
        ("log_event", OSError),
        ("log_event", KeyboardInterrupt),
        ("_attempts_line", KeyboardInterrupt),
    ):
        live, _setup, session = _cr_reset()
        _cr_test_connection(live, "http://127.0.0.1:9/v1")
        real = getattr(live, name)
        calls = []

        def planted(*args, **kwargs):
            # Fail only while the failed request is being recorded.
            calls.append(1)
            if name == "write_requests" and len(calls) == 1:
                return real(*args, **kwargs)
            if name == "log_event" and args[0] != "request":
                return real(*args, **kwargs)
            raise kind("planted")

        with _cr_swap(live, name, planted), _cr_client(error=RuntimeError("fake send")):
            try:
                text = _cr_ask(live)
            except (OSError, KeyboardInterrupt) as exc:
                # The failure to record surfaces, without the provider error behind it.
                text = "surfaced" if exc.__context__ is None else "chained"
        outcomes = [item.get("outcome") for item in read_request_file(session)]
        reported = text == "surfaced"
        if not reported or live.current_secret() or live._PROVIDER or len(outcomes) != 1 or "ok" in outcomes:
            wrong.append("%s %s: connected %s %s" % (name, kind.__name__, bool(live._PROVIDER), outcomes))
    return not wrong, "; ".join(wrong)


def _cr_setup_resets():
    live, setup, session = _cr_reset()
    with _Catcher() as stand:
        _cr_test_connection(live, stand.url)
        _cr_ask(live, "first")
        wrong = []
        for reset in (setup.begin_part0, setup.begin_install):
            live.connect_model("gemini")
            reset()
            if live.current_secret() or live._PROVIDER:
                wrong.append(reset.__name__ + " kept the connection")
            setup.mark_for_tests(fetched=True, ready=True)
        live.connect_model("gemini")
        _cr_ask(live, "second")
        used = len(read_request_file(session))
        if len(stand.requests) != 2 or used != 2:
            wrong.append("sent %d attempts %d" % (len(stand.requests), used))
    return not wrong, "; ".join(wrong)


def _cr_live_headers():
    import httpx2

    chosen = CR_READER
    seen = []
    failure = [None]

    def handle(transport, request):
        seen.append((str(request.url), dict(request.headers), json.loads(request.content)))
        if failure[0] is not None:
            raise failure[0]()
        body = {"choices": [{"message": {"content": "ok"}}]}
        return httpx2.Response(200, json=body, request=request)

    wrong = []
    custom = "Authorization: Bearer " + CR_ENV + "\nX-Reader: " + CR_ENV
    states = (
        {"OPENAI_CUSTOM_HEADERS": custom, "OPENAI_ORG_ID": "org-" + CR_ENV, "OPENAI_PROJECT_ID": "proj-" + CR_ENV},
        {"OPENAI_CUSTOM_HEADERS": custom, "OPENAI_ORG_ID": "", "OPENAI_PROJECT_ID": None},
    )
    names = ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID")
    for state in states:
        for kind in (None, RuntimeError, KeyboardInterrupt):
            values = dict(state)
            values.update({"OPENAI_API_KEY": CR_ENV, "OPENAI_ADMIN_KEY": CR_ENV, "OPENAI_BASE_URL": CR_FOREIGN})
            with _cr_env(values):
                before = {name: os.environ.get(name) for name in names}
                live, _setup, _session = _cr_reset()
                _cr_live_connection(live, "openai")
                seen.clear()
                failure[0] = kind
                raised = None
                with _cr_swap(httpx2.HTTPTransport, "handle_request", handle):
                    try:
                        live._send(_messages("header check"), 5, model="cr-model")
                    except BaseException as exc:
                        raised = type(exc).__name__
                after = {name: os.environ.get(name) for name in names}
            label = "%s/%s" % ("set" if state["OPENAI_ORG_ID"] else "empty", getattr(kind, "__name__", "success"))
            if (raised is None) != (kind is None):
                wrong.append(label + " raised " + str(raised))
            if after != before:
                wrong.append(label + " environment not restored")
            if len(seen) != 1:
                wrong.append(label + " attempts " + str(len(seen)))
                continue
            url, headers, body = seen[0]
            if url != CR_LIVE["openai"] + "/chat/completions" or body.get("model") != "cr-model":
                wrong.append(label + " destination or model")
            if headers.get("authorization") != "Bearer " + chosen:
                wrong.append(label + " not the chosen key")
            extra = sorted(set(headers) & {"openai-organization", "openai-project", "x-reader"})
            if extra or CR_ENV in json.dumps(headers):
                wrong.append(label + " environment headers sent " + ",".join(extra))
    return not wrong, "; ".join(wrong)[:400]


def _cr_masking():
    live, setup, _session = _cr_reset()
    first, second, inner = "abcd-1234-efgh", "efgh-5678-ijkl", "1234-efgh"
    mask = "[redacted]"
    cases = (
        ("x " + first + " y", "x " + mask + " y"),
        ("x abcd-1234-efgh-5678-ijkl y", "x " + mask + " y"),
        ("x " + inner + " y", "x " + mask + " y"),
        ("x " + first + first + " y", "x " + mask + mask + " y"),
        ("kept " + mask + " kept", "kept " + mask + " kept"),
    )
    wrong = []
    for label, order in (("current", (first, second, inner)), ("reversed", (inner, second, first))):
        with _cr_env({"OPENAI_API_KEY": None, "GEMINI_API_KEY": None, "XAI_API_KEY": None}):
            for old in order:
                live._remember_secret(old)
            for text, want in cases:
                if setup.scrub(text) != want:
                    wrong.append(label + " fingerprints: case " + str(cases.index((text, want))))
        live._OLD_SECRETS.clear()
    for held, ended in ((first, second), (second, first)):
        with _cr_env({"OPENAI_API_KEY": held, "GEMINI_API_KEY": None, "XAI_API_KEY": None}):
            live._remember_secret(ended)
            if setup.scrub("x abcd-1234-efgh-5678-ijkl y") != "x " + mask + " y":
                wrong.append("environment with fingerprint")
            live._OLD_SECRETS.clear()
    with _cr_env({"OPENAI_API_KEY": "zzzz", "GEMINI_API_KEY": None, "XAI_API_KEY": None}):
        if setup.scrub("azzzzzb") != "a" + mask + "b":
            wrong.append("self overlapping value")
    with _cr_env({"OPENAI_API_KEY": "redacted", "GEMINI_API_KEY": None, "XAI_API_KEY": None}):
        if setup.scrub("redacted") != mask:
            wrong.append("value equal to the mask text")
    return not wrong, "; ".join(wrong)[:400]


def check_corrections():
    import guided.live as live

    cases = (
        ("CR1", "only an exact local test address is accepted", _cr_addresses),
        ("CR2", "a refused test route changes nothing", _cr_refused_keeps_state),
        ("CR3", "a changed or invalid route at send time sends nothing", _cr_invalid_at_send),
        ("CR4", "a change of mode, address or key ends the connection", _cr_mode_switch),
        ("CR5", "no reader or environment secret reaches the stand-in", _cr_reader_secrets),
        ("CR6", "one yes covers one provider, model and connection", _cr_one_consent),
        ("CR7", "a redirect is not followed by the stand-in route", _cr_redirect_loopback),
        ("CR8", "a redirect is not followed by any live route", _cr_redirect_live),
        ("CR9", "live addresses are fixed and .env stays unread", _cr_live_addresses),
        ("CR10", "confirmation needs hidden input and a typed yes", _cr_hidden_confirmation),
        ("CR11", "key entry that cannot be hidden reads nothing", _cr_hidden_key),
        ("CR12", "a failure while connecting leaves no connection", _cr_connect_cleanup),
        ("CR13", "a failure while recording leaves no connection", _cr_failed_record_cleanup),
        ("CR14", "both setup steps end the connection", _cr_setup_resets),
        ("CR15", "a live request carries only the chosen key", _cr_live_headers),
        ("CR16", "masking covers overlapping keys", _cr_masking),
    )
    for number, name, case in cases:
        session = os.environ.get("PART2_GUIDED_SESSION_DIR")
        try:
            ok, detail = case()
        except (Exception, KeyboardInterrupt) as exc:
            ok, detail = False, type(exc).__name__ + ": " + str(exc)[:400]
        finally:
            live.clear_test_route()
            live.end_connection()
            if session is not None:
                os.environ["PART2_GUIDED_SESSION_DIR"] = session
        record(number, name, ok, "" if ok else detail)


if __name__ == "__main__":
    main()

