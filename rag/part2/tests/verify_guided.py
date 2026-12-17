# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 2 guided notebook.

From rag/part2, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to reader copy v3>"
"""

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
from datetime import datetime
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
PNG_SHA = "de8916f5ca133d774394e1f2d9a98cbfd19232f7159ea4ceb7a9d914a62973c5"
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
    for item in cell.get("outputs", []):
        if item.get("output_type") == "stream":
            text = item.get("text", "")
            chunks.append("".join(text) if isinstance(text, list) else text)
        elif item.get("output_type") == "error":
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
        preamble.append("os.environ['PART2_GUIDED_TEST_BASE_URL'] = r'%s'" % test_url)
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
        "PART2_GUIDED_SESSION_DIR": session,
        "PYTHONUTF8": "1",
        "PART2_GUIDED_GETPASS": FAKE_KEY,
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
    return {0: range(0, 6), 1: range(6, 16), 2: range(16, 31), 3: range(31, 33)}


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


def check_notebook(reader_cells):
    notebook = load_nb()
    same = len(notebook.cells) == len(reader_cells) == 33
    if same:
        for cell, (kind, source) in zip(notebook.cells, reader_cells):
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
    args = parser.parse_args()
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
    restart = execute(restart, restart_session, stop_on_error=True)
    restart_text = combined(restart)
    later = any(cell.get("outputs") for cell in restart.cells[6:])
    record(
        5,
        "restart",
        "Colab needs one restart to use the new numpy" in restart_text and not later,
        restart_text[-300:],
    )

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
        "across all sessions",
        "15-day",
        "Search complete",
    ]
    missing = [item for item in needed if item not in text]
    record(6, "printed text", local is not None and not missing, "missing " + ", ".join(missing))
    record(13, "truthful labels", "Stand-in" in text and "live answer(s)" not in text.lower())

    record(7, "stops shown once", check_stops())
    record(8, "each part after part 0", check_parts(stand.url))
    record(9, "rerun", check_rerun(stand.url))
    record(10, "isolation", check_isolation())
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
    stand.close()
    if any(not item[2] for item in RESULTS):
        sys.exit(1)


def check_stops():
    session = tempfile.mkdtemp(prefix="part2-stop-")
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    notebook = load_nb()
    notebook.cells = [
        new_code(
            'from guided.setup import stop\n'
            'stop("next", "Fill in the empty quotes in this cell, then run it again.")\n'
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
        text.count("Fill in the empty quotes in this cell, then run it again.") == 1
        and text.count("Stopped here. See the message above.") == 1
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
        and problem_text.count("Stopped here. See the message above.") == 1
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
    return part1 and part2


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
        before = (Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8")
        for index, cell in enumerate(notebook.cells):
            client.execute_cell(cell, index)
    after = (Path(session) / "part2_pilot_requests.json").read_text(encoding="utf-8")
    return before == after and before.count('"outcome": "ok"') == 3


def check_isolation():
    project = ROOT / ".source" / "rag-in-practice-samples"
    head = subprocess.run(["git", "-C", str(project), "rev-parse", "HEAD"], capture_output=True, text=True)
    status = subprocess.run(["git", "-C", str(project), "status", "--porcelain"], capture_output=True, text=True)
    repo = ROOT.parents[1]
    part5_clean = _part5_unchanged(repo)
    hub = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    outside = []
    for line in hub.stdout.splitlines():
        path = line.split(maxsplit=1)[-1].replace("\\", "/")
        if path.startswith("rag/part2/"):
            continue
        if ".source/" in path or ".session/" in path or ".venv/" in path:
            continue
        outside.append(line)
    return head.stdout.strip() == SOURCE and not status.stdout.strip() and part5_clean and not outside


def _part5_unchanged(repo):
    """Compare rag/part5 with the local Part 5 branch when that comparison is possible.

    A fresh clone of the Part 2 publication branch has no local part5-guided-pilot
    branch. Skip that comparison there. When the folder is absent on both sides,
    there is nothing to compare. Any other difference still fails, and files
    changed outside this exercise still fail in check_isolation.
    """
    branch = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "refs/heads/part5-guided-pilot"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    if branch.returncode != 0:
        print(
            "Skipped the rag/part5 comparison because the local branch part5-guided-pilot does not exist.",
            flush=True,
        )
        return True

    def folder_at(rev):
        listed = subprocess.run(
            ["git", "ls-tree", "-d", rev, "--", "rag/part5"],
            cwd=repo,
            capture_output=True,
            text=True,
        )
        return listed.returncode == 0 and bool(listed.stdout.strip())

    if not folder_at("part5-guided-pilot") and not folder_at("HEAD") and not (repo / "rag" / "part5").exists():
        return True
    diff = subprocess.run(
        ["git", "diff", "part5-guided-pilot", "--", "rag/part5"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    return diff.returncode == 0 and not diff.stdout.strip()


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
            "live._PROVIDER = 'gemini'\n"
            "live._KEY = os.environ['PART2_GUIDED_GETPASS']\n"
            "messages = [{'role': 'system', 'content': 'instruction'}, {'role': 'user', 'content': 'question'}]\n"
            "live.ask('question alone', messages, 'because', _timeout=5)\n" % source
        )
    ]
    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    os.environ["PART2_GUIDED_TEST_BASE_URL"] = stand.url
    os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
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
        and "Stopped here. See the message above." in text
    )


def _arm(session, url):
    import guided.live as live
    import guided.setup as setup

    os.environ["PART2_GUIDED_SESSION_DIR"] = session
    os.environ["PART2_GUIDED_TEST_BASE_URL"] = url
    os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live._PROVIDER = "gemini"
    live._KEY = FAKE_KEY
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
    return text.count(instruction) >= 2 and text.count(question) >= 2 and "Context:" in text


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
    os.environ["PART2_GUIDED_TEST_BASE_URL"] = url
    os.environ["PART2_GUIDED_GETPASS"] = FAKE_KEY
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live._PROVIDER = "gemini"
    live._KEY = FAKE_KEY
    return live, setup


def check_what(text):
    return (
        "a model can only decline or guess" in text
        and "The passage is evidence the model can use, not a guarantee" in text
        and "This was an experiment: the real policy is still 15 days." in text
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
                find_prepared(notebook, "connect_model()"),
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
                and re.fullmatch(r"\d+:\d\d", ready) is not None
                and all(summary_field(part0_summary, label) == "not reached" for label in later_points)
                and summary_field(part0_summary, "Live answers received in this session") == "0"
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
                and summary_field(again, "Live answers received in this session") == "0"
                and summary_field(again, "Stored answers shown again") == "3"
                and summary_field(again, "Time to first model answer") == "not reached"
                and summary_field(again, "Attempts used") == "3 of 4"
                and "You received " not in again
                and again.count("No model call was made in this session. 3 stored answer(s) were shown again.") == 1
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
            "You have used your four attempts. Run show_recorded_run() to see a recorded run." in text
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
    for event in events:
        if event.get("event") == "setup":
            event["time"] = "2020-01-15T10:00:00"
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
    minutes = int(ready.split(":")[0]) if ready not in ("", "not reached") and ":" in ready else -1
    ok = (
        len(sessions) == 1
        and events[-1]["session"] in sessions
        and started_clock(summary) == "2020-01-15 10:00:00"
        and minutes > 1000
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
        quiet == ["No problem has been recorded in this session.", CONTACT]
        and "EARLIER_PROBLEM_DETAIL" not in "\n".join(quiet)
        and noisy[-1] == CONTACT
        and "THIS_SESSION_DETAIL" in "\n".join(noisy)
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
        _caught(live, "question alone", messages)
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
            and summary_field(summary, "Live answers received in this session") == "0"
            and lines[0] == "No problem has been recorded in this session."
            and lines[-1] == CONTACT
            and "BASELINE_DETAIL" not in "\n".join(lines)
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
    ending = "No key? Run show_recorded_run() to see a recorded run."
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
                find_prepared(notebook, "connect_model()"),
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
                and summary_field(summary, "Stored answers shown again") == "1"
                and summary_field(summary, "Live answers received in this session") == "0"
                and summary_field(summary, "Attempts used") == "3 of 4"
                and summary.count("No model call was made in this session. 1 stored answer(s) were shown again.") == 1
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
            and summary_field(summary, "Live answers received in this session") == "0"
            and summary_field(summary, "Stored answers shown again") == "0"
            and re.fullmatch(r"\d+:\d\d", ready) is not None
            and summary_field(summary, "Time to stop point 1") == "not reached"
            and "EARLIER_SENTENCE" not in summary
        )
        record("R15", name, ok, "" if ok else summary[-500:])
    except Exception as exc:
        record("R15", name, False, str(exc))


if __name__ == "__main__":
    main()
