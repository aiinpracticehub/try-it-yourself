# AI in Practice Hub | https://aiinpracticehub.com
"""Author verification for the RAG Part 6 guided notebook.

From rag/part6, in the virtual environment:

    python tests/verify_guided.py --reader-copy "<path to reader copy v6>"
"""

import argparse
import base64
import contextlib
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
import types
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
NOTEBOOK = ROOT / "part6_guided.ipynb"
CELL = re.compile(r"^\*\*\[(MD|CODE)\] Cell (\d+)\*\*$")
ENDS = ("[OUTPUT", "[PRINTS", "[STOPS", "[NOTE]", "**Expected")
FAKE_KEY = "fixture-key-9f3c"
SOURCE = "9414fbb73268202b47728687d9c79fa15093ed79"
STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}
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
READER_V4_SHA = "b8701ebe346d904e0e0478d5f93205bd5f0094d244da8be2bda4ad0d9015102e"
PARENT_COMMIT = "7d9b29ccfc820b113ef381aba8f271089b4b116d"
PUBLISHED_COMMIT = "5757c744a0722c75a80ad53d0bafa24efaf212ef"
PARENT_TO_PUBLISHED = [3, 19, 20, 29]
PUBLISHED_TO_PHASE1 = [1, 2, 3, 4, 5, 7, 15, 17, 19, 20, 27, 28, 32]
PARENT_TO_CURRENT = [1, 2, 3, 4, 5, 7, 15, 17, 19, 20, 27, 28, 29, 32]
BASE_COMMIT = "7b42aaffb8e9aa8ec3d762c00a7718b27a8be42b"
BASE_TO_CURRENT = [1, 3, 5, 19, 20, 27, 28]
# The lists above end at rag-v1.3. These three compare the same old notebooks with this one directly.
# Labels are one-based positions in the old notebook.
PARENT_TO_PHASE3 = [1, 2, 3, 4, 5, 6, 7, 15, 17, 18, 19, 20, 21, 24, 25, 27, 28, 29, 30, 31, 32]
PUBLISHED_TO_PHASE3 = [1, 2, 3, 4, 5, 6, 7, 15, 17, 18, 19, 20, 21, 24, 25, 27, 28, 30, 31, 32]
BASE_TO_PHASE3 = [1, 2, 3, 4, 5, 6, 17, 18, 19, 20, 21, 24, 25, 27, 28, 30, 31]
RELEASE_URL = "https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_TAG = "rag-v1.4"
RELEASE_PART = "rag/part6"
RELEASE_PROBLEM_LINE = (
    "Stopped by a problem. The message above says how to fix it and what to run again."
)
RELEASE_RENDERED = []
RELEASE_CLONE = "git clone --branch rag-v1.4 https://github.com/aiinpracticehub/try-it-yourself.git"
RELEASE_DETACHED = (
    'Git reports that the copy is in "detached HEAD" state. '
    "That is expected: you have the fixed release rag-v1.4."
)
REPO = ROOT.parents[1]
PNG_SHA = "de8916f5ca133d774394e1f2d9a98cbfd19232f7159ea4ceb7a9d914a62973c5"
EXPORTER = ROOT.parents[1] / "tools" / "export_html.py"
LOG_NAME = "part6_pilot_log.json"
REQUEST_NAME = "part6_pilot_requests.json"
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
CANCELED_REQUEST = "Nothing was sent, and no attempt was used."
TIME_LABELS = (
    "Time to Ready",
    "Time to stop point 1",
    "Time to stop point 2",
    "Key setup time",
    "Time to first model answer",
)
RESULTS = []


def parse_reader_copy(text):
    """Return [(kind, source)] for every cell, in order. Same rules as the source exercise."""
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
        'prediction_rag = ""': 'prediction_rag = "The two answers may differ."',
        'prediction_long = ""': 'prediction_long = "About fifteen times more input."',
        'not_needed = ""': 'not_needed = "The other four documents."',
        'when_long_context = ""': 'when_long_context = "A small library that rarely changes."',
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


def _guard_source():
    return textwrap.dedent(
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
    ).strip()


def prepare(session, mode, numpy_version=None, fills=True, test_url=""):
    notebook = load_nb()
    if fills:
        for cell in notebook.cells:
            if cell.cell_type == "code":
                cell.source = fill_source(cell.source)
    preamble = [
        "import os, sys",
        "os.environ['PART6_GUIDED_SESSION_DIR'] = r'%s'" % session,
    ]
    preamble.append("os.environ['PART6_GUIDED_TEST_BASE_URL'] = 'http://example.invalid/v1'")
    preamble.append("os.environ['PART6_GUIDED_GETPASS'] = 'poison-key-xxxx'")
    preamble.append("os.environ['PART6_GUIDED_CONFIRM'] = 'yes'")
    if test_url:
        preamble.append(_guard_source())
        preamble.append("sys.path.insert(0, r'%s')" % str(ROOT))
        preamble.append(
            "from guided.live import route_for_tests\n"
            "route_for_tests(r'%s', '%s', ['yes'] * 40)"
            % (test_url, FAKE_KEY)
        )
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
            ).strip()
        )
    if mode == "colab" and not numpy_version:
        preamble.append("import numpy")
    if numpy_version:
        # An older numpy already loaded, which is what Colab's first run hits.
        # Replacing the module breaks the display formatter.
        preamble.append("import numpy\nnumpy.__version__ = '%s'\n" % numpy_version)
    notebook.cells.insert(0, new_code("\n".join(preamble) + "\n"))
    return notebook


def _kernel_env(session, extra_env=None):
    env = {
        "PART6_GUIDED_SESSION_DIR": session,
        "PYTHONUTF8": "1",
        "PART6_GUIDED_TEST_BASE_URL": "http://example.invalid/v1",
        "PART6_GUIDED_GETPASS": "poison-key-xxxx",
        "PART6_GUIDED_CONFIRM": "yes",
    }
    if extra_env:
        env.update(extra_env)
    return env

def _apply_env(env):
    keys = set(env) | {"PART6_GUIDED_CONFIRM"}
    saved = {key: os.environ.get(key) for key in keys}
    os.environ.update(env)
    if "PART6_GUIDED_CONFIRM" not in env:
        os.environ.pop("PART6_GUIDED_CONFIRM", None)
    return saved


def _restore_env(saved):
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def execute(notebook, session, extra_env=None, stop_on_error=False):
    from nbclient import NotebookClient

    env = _kernel_env(session, extra_env)
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    saved = _apply_env(env)
    try:
        with client.setup_kernel():
            for index, cell in enumerate(notebook.cells):
                client.execute_cell(cell, index)
                if stop_on_error and any(
                    item.get("output_type") == "error" for item in cell.get("outputs", [])
                ):
                    return notebook
    finally:
        _restore_env(saved)
    return notebook


def execute_indexes(notebook, indexes, session=None):
    from nbclient import NotebookClient

    saved = None
    if session:
        saved = _apply_env(_kernel_env(session))
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    try:
        with client.setup_kernel():
            for index in indexes:
                client.execute_cell(notebook.cells[index], index)
    finally:
        if saved is not None:
            _restore_env(saved)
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


def project_on_path():
    folder = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    if folder not in sys.path:
        sys.path.insert(0, folder)


def read_log(session):
    path = Path(session) / LOG_NAME
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def read_request_file(session):
    path = Path(session) / REQUEST_NAME
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(folder, name, payload):
    Path(folder, name).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def span_seconds(events, start_kind, end_kind):
    start = next((event["time"] for event in events if event.get("event") == start_kind), "")
    end = next((event["time"] for event in events if event.get("event") == end_kind), "")
    if not start or not end:
        return None
    first = datetime.fromisoformat(start)
    second = datetime.fromisoformat(end)
    return round((second - first).total_seconds(), 1)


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


def started_clock(text):
    return summary_field(text, "Started").split("   Finished:")[0].strip()


def minutes_of(value):
    clock = value.split()[0]
    if ":" not in clock:
        return -1
    hours, mins = clock.split(":", 1)
    return int(hours) * 60 + int(mins)


def _poison_shortcuts():
    os.environ["PART6_GUIDED_TEST_BASE_URL"] = "http://example.invalid/v1"
    os.environ["PART6_GUIDED_GETPASS"] = "poison-key-xxxx"
    os.environ["PART6_GUIDED_CONFIRM"] = "yes"


def _script(live, answers):
    if answers is None:
        live._TEST["answers"] = None
    else:
        live._TEST["answers"] = [str(item) for item in answers]


def _send_yes(live, count=1):
    _script(live, ["yes"] * count)


def _reconnect(live, url):
    live.clear_test_route()
    live.route_for_tests(url or "http://127.0.0.1:9/v1", FAKE_KEY, ["yes"])
    live.connect_model()
    _script(live, [])


def _arm(session, url):
    import guided.live as live
    import guided.setup as setup

    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    _poison_shortcuts()
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live.clear_test_route()
    live.end_connection()
    live.route_for_tests(url or "http://127.0.0.1:9/v1", FAKE_KEY, ["yes"])
    live.connect_model()
    _script(live, [])
    return live, setup

def _store_test_key(session):
    """Keep the invented key out of synthetic notebook source. Leak checks read that JSON."""
    path = Path(session) / "invented-key.txt"
    path.write_text(FAKE_KEY, encoding="utf-8")
    return path


def _caught(live, label, messages):
    from guided.setup import GuidedStop

    shown = []
    real_plain = live.show_plain

    def capture(text, box=shown, previous=real_plain):
        box.append(text)
        previous(text)

    live.show_plain = capture
    if live._TEST.get("active") and live._TEST.get("answers") == []:
        live._TEST["answers"] = ["yes"]
    try:
        try:
            live.ask(label, messages, "because", 1)
            text = ""
        except GuidedStop as exc:
            text = str(exc)
    finally:
        live.show_plain = real_plain
    if shown:
        return text + "\n" + "\n".join(shown)
    return text

def _messages(text):
    return [
        {"role": "system", "content": INSTRUCTION},
        {"role": "user", "content": text},
    ]


def _pending(live, text, number=1, outcome="pending"):
    return {
        "number": number,
        "time": "2026-12-17T10:00:00",
        "kind": "stand-in",
        "provider": "gemini",
        "model": "gemini-test",
        "outcome": outcome,
        "prompt": live._prompt_key(_messages(text)),
        "label": "one passage",
        "session": "earlier",
    }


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
            path = (getattr(mod, "__file__", "") or "").replace(chr(92), "/")
            if "site-packages" in path or "/.source/" in path:
                bad.append(name)
        print("BAD " + str(len(bad)))
        """
    )
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True)
    record(1, "helpers load bare", result.returncode == 0 and "BAD 0" in result.stdout, result.stdout + result.stderr)


def helpers_tree():
    result = subprocess.run(
        ["git", "rev-parse", "HEAD:rag/part6/guided"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def filled_reader_cells(reader_cells):
    helpers = helpers_tree()
    filled = []
    for kind, source in reader_cells:
        filled.append((kind, source.replace("__HELPERS__", helpers)))
    return filled


def check_notebook(reader_cells):
    notebook = load_nb()
    reader_cells = filled_reader_cells(reader_cells)
    same = len(notebook.cells) == len(reader_cells) == 35
    if same:
        for cell, (kind, source) in zip(notebook.cells, reader_cells):
            expected = "markdown" if kind == "MD" else "code"
            if cell.cell_type != expected or cell_text(cell) != source:
                same = False
            if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
                same = False
    record(2, "notebook equals reader copy", same)


def check_stops():
    session = tempfile.mkdtemp(prefix="part6-stop-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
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
    except Exception:
        return False
    text = output_text(notebook.cells[0])
    later = bool(notebook.cells[1].get("outputs"))
    yours = (
        text.count("Fill in the empty quotes in this cell, then run it again.") == 1
        and text.count(STOP_LINE['next']) == 1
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
        and problem_text.count(STOP_LINE['problem']) == 1
        and "Traceback" not in problem_text
        and "show_details()" in problem_text
    )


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
        if path.startswith("rag/part6/") or path.startswith("tools/"):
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
        return release_scope_report(repo, _no_history(repo))
    listed = _git(repo, ["git", "ls-files"])
    if listed.returncode != 0:
        return False, "git ls-files failed"
    allowed = {".gitignore", "LICENSE", "README.md"}
    bad_tracked = []
    for line in listed.stdout.splitlines():
        path = line.strip().replace("\\", "/")
        if not path or path in allowed or path.startswith("rag/part6/") or path.startswith("tools/"):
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
        if path.startswith("rag/part6/") or path.startswith("tools/"):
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
    bad_hist = [path for path in paths if not (path.startswith("rag/part6/") or path.startswith("tools/"))]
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


def _open_client(notebook):
    from nbclient import NotebookClient

    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    return client

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader-copy", required=True)
    parser.add_argument("--release-scope", help="file with the approved base and exact paths of a release")
    args = parser.parse_args()
    use_release_scope(parser, args.release_scope, ROOT.parents[1])
    for name in (
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "XAI_API_KEY",
        "GENERATION_PROVIDER",
        "HF_TOKEN",
        "HUGGING_FACE_HUB_TOKEN",
        "PART6_GUIDED_CONFIRM",
    ):
        os.environ.pop(name, None)
    os.environ["PYTHONUTF8"] = "1"
    reader_cells = parse_reader_copy(Path(args.reader_copy).read_text(encoding="utf-8"))
    before = notebook_hash()
    check_bare()
    check_notebook(reader_cells)

    from fake_provider import LONG_TOKENS, SHORT_TOKENS, StandIn

    stand = StandIn(["ok"] * 8).start()
    session = tempfile.mkdtemp(prefix="part6-ref-")
    local = prepare(session, "local", test_url=stand.url)
    local_text = ""
    local_requests = []
    try:
        saved = _apply_env(_kernel_env(session))
        client = _open_client(local)
        with client.setup_kernel():
            for index, cell in enumerate(local.cells):
                client.execute_cell(cell, index)
            errors = failed_cells(local)
            record(3, "reference run local", not errors, "\n".join(item[1] for item in errors[:2]))
            local_text = combined(local)
            local_requests = list(stand.requests)
            finish_at = find_prepared(local, "finish()")
            first_summary = output_text(local.cells[finish_at])
            first_times = tuple(summary_field(first_summary, label) for label in TIME_LABELS)
            before_requests = (Path(session) / REQUEST_NAME).read_text(encoding="utf-8")
            for index, cell in enumerate(local.cells):
                client.execute_cell(cell, index)
            after_requests = (Path(session) / REQUEST_NAME).read_text(encoding="utf-8")
            rerun_errors = failed_cells(local)
            record(
                9,
                "rerun",
                not rerun_errors and before_requests == after_requests and before_requests.count('"outcome": "ok"') == 2,
                "oks " + str(before_requests.count('"outcome": "ok"')),
            )
            predict_at = find_prepared(local, "prediction_rag =")
            ask_at = find_prepared(local, 'ask("one passage"')
            stop_at = find_prepared(local, "checkpoint(1, not_needed)")
            local.cells[predict_at].source = 'prediction_rag = "A second prediction written on the rerun."\n'
            local.cells[stop_at].source = (
                'not_needed = "Only the return policy answers this question."\n'
                "checkpoint(1, not_needed)\n"
            )
            for index in (predict_at, ask_at, stop_at, finish_at):
                client.execute_cell(local.cells[index], index)
            after = output_text(local.cells[finish_at])
            same_times = tuple(summary_field(after, label) for label in TIME_LABELS) == first_times
            record(
                "S1",
                "one cell rerun keeps its step and the elapsed times",
                same_times
                and after.count("A second prediction written on the rerun.") == 1
                and "The two answers may differ." not in after
                and after.count("About fifteen times more input.") == 1
                and after.count("Only the return policy answers this question.") == 1
                and "The other four documents." not in after
                and after.count("A small library that rarely changes.") == 1
                and len(stand.requests) == 2,
                after[-500:],
            )
        events = read_log(session)
        sessions = {event.get("session") for event in events}
        record("S1b", "rerunning setup stays one session", len(sessions) == 1, str(sessions))
        print("PART0_SECONDS", span_seconds(events, "setup", "ready"), flush=True)
        print("PART1_SECONDS", span_seconds(events, "ready", "stop_point"), flush=True)
    except Exception as exc:
        record(3, "reference run local", False, str(exc))
        local = None
    finally:
        if "saved" in dir():
            _restore_env(saved)

    colab_stand = StandIn(["ok"] * 4).start()
    colab_session = tempfile.mkdtemp(prefix="part6-colab-")
    try:
        colab = prepare(colab_session, "colab", test_url=colab_stand.url)
        colab = execute(colab, colab_session)
        errors = failed_cells(colab)
        record(4, "reference run simulated colab", not errors, "\n".join(item[1] for item in errors[:2]))
    except Exception as exc:
        record(4, "reference run simulated colab", False, str(exc))
    finally:
        colab_stand.close()

    restart_session = tempfile.mkdtemp(prefix="part6-restart-")
    restart = prepare(restart_session, "colab", numpy_version="2.4.6", fills=False)
    restart = execute(restart, restart_session, stop_on_error=True)
    restart_text = combined(restart)
    produced = [index for index, cell in enumerate(restart.cells) if cell.get("outputs")]
    record(
        5,
        "restart",
        "Colab already loaded a different version of NumPy" in restart_text
        and "If Colab asks you to restart again, stop and keep the message." in restart_text
        and "Traceback" not in restart_text
        and produced
        and produced[-1] == find_prepared(restart, "install_requirements()"),
        restart_text[-300:],
    )

    text = local_text
    needed = [
        "Project ready:",
        "Ready. Continue with Part 1.",
        "return-policy#1",
        "0.403",
        "0.378",
        "0.337",
        "15-day return window",
        "1,061",
        "16,124",
        "15.2",
        "2,067",
        "3,542",
        "1,416",
        "6,673",
        "2,357",
        "16,063",
        "Connection confirmed.",
        "Stand-in",
        "**Stop point 1.**",
        "**Stop point 2.**",
        "**Your session summary**",
        "Attempts used:",
        "A restart keeps this count",
        "Unknown:",
        "Input tokens reported by the provider:",
        "You saw 2 stand-in answers. No live model call was made.",
        "Execution level: Partial",
        "one passage:",
        "whole library:",
        "Estimated active learning time:",
    ]
    # The conditional above keeps the list a list of strings. Partial is the stand-in level.
    needed = [item for item in needed if item != ""]
    missing = [item for item in needed if item not in text]
    record(6, "printed text", local is not None and not missing, "missing " + ", ".join(missing))
    record(
        13,
        "truthful labels",
        "Stand-in" in text and "You received " not in text and "live answer(s)" not in text.lower(),
    )
    record(7, "stops shown once", check_stops())
    record(8, "part 2 after part 0 stops; after part 1 it finishes", check_s9(stand.url, text))
    record(10, "isolation", check_isolation())
    scope_ok, scope_detail = check_scope()
    record("S13scope", "scope is rag/part6 and tools", scope_ok, scope_detail)
    record(11, "request cap", check_cap())
    record(12, "zero requests in parts 0 and 1", check_outside(stand))
    record(14, "credential protection", check_credentials())
    record(15, "empty error text", check_empty_error())
    record(16, "six failure reasons", check_six_reasons())
    record(17, "no numpy or private names", check_one_implementation())
    record(18, "canonical notebook unchanged", notebook_hash() == before)
    record(19, "no real provider", check_hosts(stand) and len(local_requests) == 2)
    record("E1", "passage, sizes and prompts", check_e1(text))
    record("E2", "two requests, one model, one instruction", check_e2(local_requests))
    record("E3", "input_tokens", check_e3(session, local_requests))
    record("E4", "step 2.4 estimate and stand-in counts", check_e4(text))
    record("E5", "cap is the request cap check", any(item[0] == 11 and item[2] for item in RESULTS))
    record("E6", "stored answer is shown and not sent", check_e6())
    check_questions()
    check_sessions(local)
    record("S11", "header logo", check_logo(local))
    record("S12", "feedback once, before the copyright", check_feedback(text))
    record("S13", "portable files", check_portable())
    check_pf1()
    _record_pair("O1", "summary names a sent request that got no answer", check_o1())
    _record_pair("O2", "a session with no request says no call was made", check_o2())
    _record_pair("O3", "a missing recording is not a viewed run", check_o3())
    _record_pair("S13fresh", "scope passes here and in a fresh clone", check_s13_fresh())
    _record_pair("S14", "shallow clone and an outside path fail scope", check_s14())
    if RELEASE_SCOPE is not None:
        _record_pair("RSCOPE", "release scope controls", release_scope_controls(ROOT.parents[1], _no_history(ROOT.parents[1])))
    _record_pair("C1", "a failed request stop carries no provider exception", check_c1())
    _record_pair("C2", "typed confirmation uses the kernel input", check_c2())
    _record_pair("W1", "what happened prints only for the exercise prompts", check_w1(local_requests))
    _record_pair("W2", "stop point 2 has two forms", check_w2())
    _record_pair("N1", "notebook and printed texts match reader copy v6", check_n1(args.reader_copy, reader_cells))
    _record_pair("P3MAP", "the comparison notices each planted change", check_phase3_controls(reader_cells))
    _record_pair("P3REPLAY", "recorded answers add one event and change nothing", check_phase3_replay())
    _record_pair("P3WORDS", "redirects, key line and key answer", check_phase3_words())
    _record_pair("P3ROUTE", "recorded answers after setup alone and the full no-key route", check_phase3_routes())
    _record_pair("P3LITERAL", "answers and sentences are shown as typed characters", check_phase3_literal())
    check_release()
    _record_pair("RS1", "genuine shallow release clone", check_rs1())
    check_helpers_value()
    check_readme_release()
    _record_pair("RC1", "recording shape", check_rc1())
    check_rc2()
    _record_pair("RC3", "recorded run display", check_rc3())
    _record_pair("E400", "gemini HTTP 400 is a generic error", check_e400())
    _record_pair("GREP", "no author-run or helpers placeholder", check_placeholders())
    check_phase2()
    check_corrections()
    stand.close()
    _checklist()
    if any(not item[2] for item in RESULTS):
        sys.exit(1)


def check_s9(url, full_text):
    session = tempfile.mkdtemp(prefix="part6-s9-")
    notebook = prepare(session, "local", test_url=url)
    part0 = list(range(0, 6))
    model_steps = list(range(18, 33))
    indexes = [0] + [index + 1 for index in part0 + model_steps]
    from nbclient import NotebookClient

    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    client = NotebookClient(
        notebook,
        timeout=600,
        kernel_name="python3",
        resources={"metadata": {"path": str(ROOT)}},
        allow_errors=True,
    )
    stopped = None
    with client.setup_kernel():
        for index in indexes:
            client.execute_cell(notebook.cells[index], index)
            if any(item.get("output_type") == "error" for item in notebook.cells[index].get("outputs", [])):
                stopped = index
                break
    blob = combined(notebook)
    message = (
        "Part 2 continues from Part 1, and Part 1 has not run in this session. "
        "Run Steps 1.1 to 1.4, then run this cell again."
    )
    later = stopped is not None and any(
        notebook.cells[index].get("outputs") for index in indexes if index > stopped
    )
    stopped_ok = (
        stopped is not None
        and blob.count(message) == 1
        and STOP_LINE['next'] in output_text(notebook.cells[stopped])
        and "Traceback" not in blob
        and "NameError" not in blob
        and not later
    )
    finished = "NameError" not in full_text and "**Stop point 2.**" in full_text and "Your session summary" in full_text
    return stopped_ok and finished


def check_cap():
    from fake_provider import StandIn

    stand = StandIn(["500", "429", "timeout", "401", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-cap-")
    live, _setup = _arm(session, stand.url)
    try:
        for number in range(5):
            if not live._PROVIDER and len(read_request_file(session)) < 4:
                _reconnect(live, stand.url)
            _caught(live, "one passage", _messages("question " + str(number)))
        records = read_request_file(session)
        line = live._attempts_text(records)
    finally:
        stand.close()
    answers = sum(1 for item in records if item.get("outcome") == "ok")
    failed = sum(1 for item in records if item.get("outcome") == "error")
    unknown = sum(1 for item in records if item.get("outcome") == "unknown")
    return (
        len(stand.requests) == 4
        and len(records) == 4
        and answers + failed + unknown == 4
        and "Unknown: " + str(unknown) + "." in line
    )

def check_outside(stand):
    before = len(stand.requests)
    session = tempfile.mkdtemp(prefix="part6-out-")
    notebook = prepare(session, "local", test_url=stand.url)
    indexes = [0] + [index + 1 for index in range(0, 18)]
    execute_indexes(notebook, indexes, session)
    return len(stand.requests) == before and "NameError" not in combined(notebook)


def check_credentials():
    from fake_provider import StandIn
    import nbformat

    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part6-leak-")
    key_path = _store_test_key(session)
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "sys.path.insert(0, r'%s')\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "key = open(r'%s', encoding='utf-8').read().strip()\n"
            "live.route_for_tests(r'%s', key, ['yes', 'yes'])\n"
            "live.connect_model()\n"
            "messages = [{'role': 'system', 'content': 'instruction'}, {'role': 'user', 'content': 'question'}]\n"
            "live.ask('one passage', messages, 'because', _timeout=5)\n"
            % (str(ROOT), source, str(key_path), stand.url)
        )
    ]
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    try:
        execute_indexes(notebook, [0], session)
    finally:
        stand.close()
    blob = output_text(notebook.cells[0]) + nbformat.writes(notebook)
    for name in (LOG_NAME, REQUEST_NAME):
        path = Path(session) / name
        if path.exists():
            blob += path.read_text(encoding="utf-8")
    hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER")
    text = output_text(notebook.cells[0])
    return (
        all(item not in blob for item in hidden)
        and "the provider rejected the key (status 401)" in text
        and STOP_LINE['problem'] in text
    )

def check_empty_error():
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part6-empty-")
    live, _setup = _arm(session, "http://127.0.0.1:9/v1")
    real = live._send

    def empty(*args, **kwargs):
        raise Exception()

    live._send = empty
    try:
        message = _caught(live, "one passage", _messages("question"))
    finally:
        live._send = real
    records = setup.read_requests()
    failed = [item for item in records if item.get("outcome") == "error"]
    pending = [item for item in records if item.get("outcome") == "pending"]
    unknown = [item for item in records if item.get("outcome") == "unknown"]
    return "the request failed" in message and "Traceback" not in message and len(failed) == 1 and not pending and not unknown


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
            session = tempfile.mkdtemp(prefix="part6-six-")
            live, _setup = _arm(session, stand.url)
            text = _caught(live, "one passage", _messages("question " + str(index)))
            seen.append(text)
            shown = []
            setup.show_plain = lambda line, box=shown: box.append(line)
            setup.show_details()
            details.append("\n".join(shown))
            if phrase not in text or FAKE_KEY in text:
                break
    finally:
        stand.close()
    import guided.live as live

    class InternalServerError(Exception):
        status_code = 500

    provider, _name, _status = live._classify(InternalServerError())
    other, _name, _status = live._classify(Exception())
    return (
        len(seen) == 4
        and all(phrases[index] in seen[index] for index in range(4))
        and details
        and details[0].splitlines()[0] == "AuthenticationError status 401"
        and details[1].splitlines()[0] == "RateLimitError status 429"
        and details[2].splitlines()[0] == "APITimeoutError"
        and "status" not in details[3].splitlines()[0]
        and all(item.splitlines()[-1] == CONTACT for item in details)
        and provider == "the provider reported an error (status 500)"
        and other == "the request failed"
        and all(FAKE_KEY not in item for item in details)
    )


def check_e1(text):
    if not text:
        return False
    project_on_path()
    import corpus
    import retrieval

    texts = corpus.load_source_texts()
    records = corpus.chunk_records(texts, "raw", "fixed", 1000, 100)
    index = retrieval.build_index(records, texts, corpus.chunk_text)
    hits = retrieval.search(index, QUESTION, top_k=3)
    expected = [("return-policy#1", "0.403"), ("troubleshooting-guide#4", "0.378"), ("return-policy#2", "0.337")]
    for hit, (chunk_id, score) in zip(hits, expected):
        shown = f"{corpus.round_score(hit['score']):.3f}"
        if hit["id"] != chunk_id or shown != score or shown not in text:
            return False
    record_item = next(item for item in records if item["id"] == "return-policy#1")
    passage = corpus.chunk_text(texts, record_item)
    library = "\n\n".join(texts[name] for name in corpus.FILES)
    sizes = {
        "firmware-changelog.md": 2067,
        "product-specs.html": 3542,
        "return-policy.md": 1416,
        "troubleshooting-guide.md": 6673,
        "warranty-terms.md": 2357,
    }
    if len(passage) != 1000 or passage not in text or "15-day return window" not in passage:
        return False
    if any(len(texts[name]) != size for name, size in sizes.items()):
        return False
    if len(library) != 16063:
        return False
    size_rag = len("Context:\n" + passage + "\n\nQuestion: " + QUESTION)
    size_long = len("Context:\n" + library + "\n\nQuestion: " + QUESTION)
    if size_rag != 1061 or size_long != 16124:
        return False
    ratio = f"{size_long / size_rag:.1f}"
    numbers = ["1,061", "16,124", ratio, "2,067", "3,542", "1,416", "6,673", "2,357", "16,063", "265", "4,031"]
    return ratio == "15.2" and all(item in text for item in numbers) and "15-day return window" in library


def check_e2(requests):
    if len(requests) != 2:
        return False
    bodies = [item["body"] for item in requests]
    models = [body.get("model") for body in bodies]
    systems = [body["messages"][0]["content"] for body in bodies]
    users = [body["messages"][1]["content"] for body in bodies]
    return (
        len(set(models)) == 1
        and systems[0] == systems[1] == INSTRUCTION
        and all(QUESTION in item for item in users)
        and all("15-day return window" in item for item in users)
        and len(users[0]) < len(users[1])
    )


def _pair_prompts(requests):
    found = {}
    for item in requests or []:
        messages = item.get("body", {}).get("messages")
        if not isinstance(messages, list) or len(messages) < 2:
            continue
        content = str(messages[1].get("content") or "")
        if len(content) == 1061:
            found["rag"] = messages
        elif len(content) == 16124:
            found["long"] = messages
    return found


def check_e3(session, local_requests=None):
    from fake_provider import LONG_TOKENS, SHORT_TOKENS, StandIn
    import guided.live as live
    import guided.setup as setup

    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    prompts = _pair_prompts(local_requests)
    if set(prompts) != {"rag", "long"}:
        return False
    rag_count, long_count, note = live.input_tokens(prompts["rag"], prompts["long"])
    if rag_count != SHORT_TOKENS or long_count != LONG_TOKENS:
        return False
    if "Both counts were reported by" not in note:
        return False
    blob = (Path(session) / REQUEST_NAME).read_text(encoding="utf-8")
    if "completion_tokens" in blob or "total_tokens" in blob:
        return False
    stand = StandIn(["nousage"]).start()
    empty = tempfile.mkdtemp(prefix="part6-nousage-")
    try:
        armed, _setup = _arm(empty, stand.url)
        _caught(armed, "one passage", _messages("no usage block here"))
        missing = armed.input_tokens(_messages("no usage block here"), prompts["long"])
    finally:
        stand.close()
    viewed = tempfile.mkdtemp(prefix="part6-view-")
    armed, _setup = _arm(viewed, "")
    shown = []
    armed.show_plain = lambda text, box=shown: box.append(text)
    stand = StandIn(["ok"]).start()
    saved_recording = armed.RECORDING_PATH
    absent = Path(tempfile.mkdtemp(prefix="part6-absent-")) / "recorded_live_run.json"
    absent.write_text('{"status": "NOT RECORDED"}\n', encoding="utf-8")
    armed.RECORDING_PATH = absent
    try:
        _send_yes(armed)
        armed.connect_model()
        armed.show_recorded_run()
        rag_est, long_est, est_note = armed.input_tokens(prompts["rag"], prompts["long"])
        after_view = (
            rag_est is None
            and long_est is None
            and "estimates" in est_note
            and "No recorded run is available yet." in shown
            and len(stand.requests) == 0
        )
    finally:
        armed.RECORDING_PATH = saved_recording
        stand.close()
    stand = StandIn(["zero", "negative"]).start()
    zeros = tempfile.mkdtemp(prefix="part6-zero-")
    try:
        counted, _setup = _arm(zeros, stand.url)
        _caught(counted, "one passage", _messages("zero tokens"))
        _reconnect(counted, stand.url)
        _caught(counted, "whole library", _messages("negative tokens"))
        stored = (Path(zeros) / REQUEST_NAME).read_text(encoding="utf-8")
        z_rag, z_long, _note = counted.input_tokens(_messages("zero tokens"), _messages("negative tokens"))
        kept = z_rag is None and z_long is None and '"input_tokens"' not in stored
    finally:
        stand.close()
    return missing[0] is None and missing[1] is None and after_view and kept

def check_e4(full_text):
    from fake_provider import LONG_TOKENS, SHORT_TOKENS, StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-e4-")
    try:
        notebook = prepare(session, "local", test_url=stand.url)
        indexes = [0] + [index + 1 for index in list(range(0, 18)) + [29, 30]]
        execute_indexes(notebook, indexes, session)
        text = combined(notebook)
        quiet = (
            len(stand.requests) == 0
            and "265" in text
            and "4,031" in text
            and "2,650,000" in text
            and "40,310,000" in text
            and "403,100" in text
            and "This notebook has no matching pair of reported counts" in text
            and "Key ready for" not in text
        )
    finally:
        stand.close()
    day_rag = f"{SHORT_TOKENS * 10000:,}"
    day_long = f"{LONG_TOKENS * 10000:,}"
    grown = f"{LONG_TOKENS * 100:,}"
    reported = "Both counts were reported by" in full_text
    return quiet and reported and all(item in full_text for item in (str(SHORT_TOKENS), f"{LONG_TOKENS:,}", day_rag, day_long, grown))


def check_e6():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 3).start()
    session = tempfile.mkdtemp(prefix="part6-e6-")
    live, _setup = _arm(session, stand.url)
    messages = _messages("stored prompt")
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    live.show_markdown = lambda text, box=shown: box.append(text)
    live.show_labeled = _label_box(shown)
    try:
        _caught(live, "one passage", messages)
        first = len(stand.requests)
        used = len(read_request_file(session))
        shown.clear()
        _caught(live, "one passage", messages)
        blob = "\n".join(shown)
        import guided.checks as checks

        summary = []
        real = checks.show_markdown
        checks.show_markdown = lambda text, box=summary: box.append(text)
        try:
            checks.finish()
        finally:
            checks.show_markdown = real
        summary_text = "\n".join(summary)
    finally:
        stand.close()
    return (
        first == 1
        and len(stand.requests) == 1
        and len(read_request_file(session)) == used
        and "Shown again from" in blob
        and "Nothing was sent this time." in blob
        and "Input tokens reported by the provider:" in blob
        and "New live answers received: 0" in summary_text
        and "Earlier answers shown again: 1" in summary_text
        and "You received " not in summary_text
    )


def check_questions():
    record("Q1", "unknown is reported and keeps its attempt", check_q1())
    record("Q2", "first interrupted run sends nothing", check_q_runs(1))
    record("Q3", "three more runs send nothing", check_q_runs(4))
    record("Q4", "typed yes sends one request", check_q4())
    record("Q5", "other input and no input send nothing", check_q5())
    record("Q6", "yes does not carry to the other step", check_q6())
    record("Q7", "no ask and no send when the cap is used", check_q7())
    record("Q8", "run all without input stops once", check_q8())
    record("Q9", "timeout is a failure and the next run sends", check_q9())
    record("Q10", "no key or provider text, scripted yes ignored", check_q10())


def check_q1():
    session = tempfile.mkdtemp(prefix="part6-q1-")
    live, setup = _arm(session, "http://127.0.0.1:9/v1")
    _write_json(session, REQUEST_NAME, [_pending(live, "one passage prompt")])
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    _send_yes(live)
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
    session = tempfile.mkdtemp(prefix="part6-qrun-")
    live, _setup = _arm(session, stand.url)
    messages = _messages("one passage prompt")
    _write_json(session, REQUEST_NAME, [_pending(live, "one passage prompt")])
    try:
        texts = []
        for _ in range(times):
            _script(live, [""])
            texts.append(_caught(live, "one passage", messages))
    finally:
        stand.close()
    return len(stand.requests) == 0 and all(INTERRUPTED in text and CANCELED_REQUEST in text for text in texts)

def check_q4():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-q4-")
    live, _setup = _arm(session, stand.url)
    _write_json(session, REQUEST_NAME, [_pending(live, "one passage prompt")])
    _send_yes(live)
    try:
        _caught(live, "one passage", _messages("one passage prompt"))
        records = read_request_file(session)
        line = live._attempts_text(records)
    finally:
        stand.close()
    outcomes = [item.get("outcome") for item in records]
    return (
        len(stand.requests) == 1
        and outcomes.count("unknown") == 1
        and outcomes.count("ok") == 1
        and "Answers: 1. Failed: 0. Unknown: 1." in line
    )

def check_q5():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 2).start()
    ok = True
    try:
        for typed in ("no", "y", ""):
            session = tempfile.mkdtemp(prefix="part6-q5-")
            live, _setup = _arm(session, stand.url)
            _write_json(session, REQUEST_NAME, [_pending(live, "one passage prompt")])
            _script(live, [typed])
            text = _caught(live, "one passage", _messages("one passage prompt"))
            if stand.requests or CANCELED_REQUEST not in text:
                ok = False
        session = tempfile.mkdtemp(prefix="part6-q5old-")
        live, _setup = _arm(session, stand.url)
        older = {**_pending(live, "one passage prompt", outcome="ok"), "text": "OLDER_STORED_ANSWER"}
        _write_json(session, REQUEST_NAME, [older])
        _script(live, ["no"])
        shown = []
        real_labeled, live.show_labeled = live.show_labeled, _label_box(shown)
        try:
            shown.append(_caught(live, "one passage", _messages("one passage prompt")))
        finally:
            live.show_labeled = real_labeled
        text = "\n".join(shown)
        if (
            stand.requests
            or CANCELED_REQUEST not in text
            or "saved a reply for this prompt in a form the notebook can't check" not in text
            or "OLDER_STORED_ANSWER" in text
            or read_request_file(session) != [older]
        ):
            ok = False
        session = tempfile.mkdtemp(prefix="part6-q5yes-")
        live, _setup = _arm(session, stand.url)
        _write_json(session, REQUEST_NAME, [_pending(live, "one passage prompt")])
        _script(live, [" Yes "])
        _caught(live, "one passage", _messages("one passage prompt"))
        if len(stand.requests) != 1:
            ok = False
    finally:
        stand.close()
    return ok

def check_q6():
    from fake_provider import StandIn

    stand = StandIn(["ok"] * 2).start()
    session = tempfile.mkdtemp(prefix="part6-q6-")
    live, _setup = _arm(session, stand.url)
    first = _messages("passage prompt")
    second = _messages("library prompt")
    _write_json(
        session,
        REQUEST_NAME,
        [
            _pending(live, "passage prompt", 1),
            {
                **_pending(live, "library prompt", 2),
                "prompt": live._prompt_key(second),
                "label": "whole library",
            },
        ],
    )
    try:
        _send_yes(live)
        _caught(live, "one passage", first)
        _script(live, ["no"])
        shown = []
        live.show_plain = lambda text, box=shown: box.append(text)
        text = _caught(live, "whole library", second)
        blob = text + "\n" + "\n".join(shown)
    finally:
        stand.close()
    records = read_request_file(session)
    outcomes = [item.get("outcome") for item in records]
    return (
        len(stand.requests) == 1
        and outcomes.count("unknown") == 2
        and outcomes.count("ok") == 1
        and INTERRUPTED in blob
        and "Type yes and press Enter" in blob
        and CANCELED_REQUEST in blob
    )

def check_q7():
    from fake_provider import StandIn

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-q7-")
    live, _setup = _arm(session, stand.url)
    records = [_pending(live, "one passage prompt", 1)]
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
                "label": "one passage",
                "session": "earlier",
                "error_type": "Exception",
            }
        )
    _write_json(session, REQUEST_NAME, records)
    os.environ["PART6_GUIDED_CONFIRM"] = "yes"
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    try:
        text = _caught(live, "one passage", _messages("one passage prompt"))
    finally:
        stand.close()
        os.environ.pop("PART6_GUIDED_CONFIRM", None)
    blob = text + "\n" + "\n".join(shown)
    return len(stand.requests) == 0 and INTERRUPTED_CAP in blob and "Type yes and press Enter" not in blob


def check_q8():
    from fake_provider import StandIn
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-q8-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    messages = _messages("one passage prompt")
    import guided.live as live

    _write_json(session, REQUEST_NAME, [_pending(live, "one passage prompt")])
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "os.environ['PART6_GUIDED_SESSION_DIR'] = r'%s'\n"
            "os.environ['PART6_GUIDED_TEST_BASE_URL'] = 'http://example.invalid/v1'\n"
            "os.environ['PART6_GUIDED_CONFIRM'] = 'yes'\n"
            "sys.path.insert(0, r'%s')\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "live.route_for_tests(r'%s', 'fixture-key-9f3c', ['yes'])\n"
            "live.connect_model()\n" % (session, str(ROOT), source, stand.url)
        ),
        new_code(
            "messages = [\n"
            "    {'role': 'system', 'content': %r},\n"
            "    {'role': 'user', 'content': 'one passage prompt'},\n"
            "]\n"
            "live.ask('one passage', messages, 'a prediction')\n" % INSTRUCTION
        ),
        new_code('print("SHOULD NOT RUN")\n'),
    ]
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
        and ask_text.count(CANCELED_REQUEST) == 1
        and ask_text.count(STOP_LINE['next']) == 1
        and "Traceback" not in ask_text
        and not notebook.cells[2].get("outputs")
    )

def check_q9():
    from fake_provider import StandIn

    stand = StandIn(["timeout", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-q9-")
    live, _setup = _arm(session, stand.url)
    messages = _messages("timeout prompt")
    try:
        first = _caught(live, "one passage", messages)
        records = read_request_file(session)
        blocked = _caught(live, "one passage", messages)
        shown = []
        live.show_plain = lambda text, box=shown: box.append(text)
        live.show_markdown = lambda text, box=shown: box.append(text)
        live.show_labeled = _label_box(shown)
        _reconnect(live, stand.url)
        second = _caught(live, "one passage", messages)
        blob = second + "\n" + "\n".join(shown)
        after = read_request_file(session)
    finally:
        stand.close()
    return (
        "the request timed out" in first
        and records
        and records[0]["outcome"] == "error"
        and "unknown" not in [item.get("outcome") for item in records]
        and "No model is connected" in blocked
        and len(stand.requests) == 2
        and after[-1]["outcome"] == "ok"
        and "interrupted" not in blob.lower()
    )

def check_q10():
    from fake_provider import StandIn
    import guided.checks as checks
    import guided.setup as setup

    hidden = (FAKE_KEY, "fixt****9f3c", "LEAKMARKER", "Bearer ")
    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part6-q10-")
    try:
        live, _setup = _arm(session, stand.url)
        blob = _collect(live, checks, setup, _messages("question"))
        for name in (LOG_NAME, REQUEST_NAME):
            blob += (Path(session) / name).read_text(encoding="utf-8")
        rejected_ok = all(item not in blob for item in hidden) and "the provider rejected the key" in blob
    finally:
        stand.close()
    session2 = tempfile.mkdtemp(prefix="part6-q10b-")
    live, _setup = _arm(session2, "http://127.0.0.1:9/v1")
    real = live._send

    def empty(*args, **kwargs):
        raise Exception()

    live._send = empty
    try:
        blob2 = _collect(live, checks, setup, _messages("question"))
        for name in (LOG_NAME, REQUEST_NAME):
            blob2 += (Path(session2) / name).read_text(encoding="utf-8")
        empty_ok = all(item not in blob2 for item in hidden) and "the request failed" in blob2
    finally:
        live._send = real
    stand = StandIn(["usageleak"]).start()
    session3 = tempfile.mkdtemp(prefix="part6-q10c-")
    try:
        live, _setup = _arm(session3, stand.url)
        _caught(live, "one passage", _messages("usage leak"))
        stored = (Path(session3) / REQUEST_NAME).read_text(encoding="utf-8")
        logged = (Path(session3) / LOG_NAME).read_text(encoding="utf-8")
        usage_ok = (
            '"input_tokens": 301' in stored
            and "LEAKMARKER" not in stored
            and "completion_tokens" not in stored
            and FAKE_KEY not in stored
            and "LEAKMARKER" not in logged
        )
    finally:
        stand.close()
    session4 = tempfile.mkdtemp(prefix="part6-q10d-")
    live, _setup = _arm(session4, "http://127.0.0.1:9/v1")
    _write_json(session4, REQUEST_NAME, [_pending(live, "confirm leak")])
    sent = []
    real_send = live._send
    live._send = lambda *args, **kwargs: sent.append("sent")
    _script(live, ["LEAKMARKER"])
    try:
        text = _caught(live, "one passage", _messages("confirm leak"))
        logged = (Path(session4) / LOG_NAME).read_text(encoding="utf-8")
        leak_ok = not sent and CANCELED_REQUEST in text and "LEAKMARKER" not in logged
    finally:
        live._send = real_send
    session5 = tempfile.mkdtemp(prefix="part6-q10e-")
    live, _setup = _arm(session5, "")
    _write_json(session5, REQUEST_NAME, [_pending(live, "ignored yes")])
    sent = []
    live._send = lambda *args, **kwargs: sent.append("sent")
    _script(live, [""])
    try:
        text = _caught(live, "one passage", _messages("ignored yes"))
        ignored_ok = not sent and CANCELED_REQUEST in text
    finally:
        live._send = real_send
    return rejected_ok and empty_ok and usage_ok and leak_ok and ignored_ok

def _collect(live, checks, setup, messages):
    shown = []
    real = (live.show_plain, live.show_markdown, setup.show_plain, setup.show_markdown, checks.show_markdown)
    live.show_plain = lambda text: shown.append(text)
    live.show_markdown = lambda text: shown.append(text)
    setup.show_plain = lambda text: shown.append(text)
    setup.show_markdown = lambda text: shown.append(text)
    checks.show_markdown = lambda text: shown.append(text)
    try:
        shown.append(_caught(live, "one passage", messages))
        checks.finish()
        setup.show_details()
    finally:
        live.show_plain, live.show_markdown, setup.show_plain, setup.show_markdown, checks.show_markdown = real
    return "\n".join(shown)


def check_sessions(local):
    record("S2", "second session reports only its own start", check_s2())
    record("S3", "restart within 30 minutes continues the session", check_s3())
    record("S4", "restart after 30 minutes is a new session", check_s4())
    record("S5", "a 20 minute gap is elapsed and not active time", check_s5())
    record("S6", "a 10 minute gap leaves nothing out", check_s6())
    record("S7", "every time is elapsed or estimated", check_s7(local))
    record("S8", "a prediction is found by its step name", check_s8())
    record("S10", "show_details is this session and ends with the contact line", check_s10(local))


def _stamp(moment):
    return moment.replace(microsecond=0).isoformat(timespec="seconds")


def check_s2():
    session = tempfile.mkdtemp(prefix="part6-s2-")
    requests = []
    for number, label in enumerate(("one passage", "whole library"), start=1):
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
                "input_tokens": 10,
            }
        )
    events = [
        {
            "event": "stop_point",
            "time": "2020-01-15T10:05:00",
            "session": "earlier-session",
            "number": 2,
            "sentence": "EARLIER_SENTENCE",
        },
        {
            "event": "prediction",
            "time": "2020-01-15T10:04:00",
            "session": "earlier-session",
            "label": "one passage",
            "text": "EARLIER_PREDICTION",
        },
        {"event": "finish", "time": "2020-01-15T10:06:00", "session": "earlier-session", "level": "Complete"},
    ]
    _write_json(session, REQUEST_NAME, requests)
    _write_json(session, LOG_NAME, events)
    notebook = prepare(session, "local")
    finish_at = find_prepared(notebook, "finish()")
    project_at = find_prepared(notebook, "get_project()")
    execute_indexes(notebook, [0, project_at, finish_at], session)
    summary = output_text(notebook.cells[finish_at])
    today = datetime.now().strftime("%Y-%m-%d")
    points = TIME_LABELS
    return (
        not failed_cells(notebook)
        and started_clock(summary).startswith(today)
        and "2020" not in summary
        and "EARLIER_PREDICTION" not in summary
        and "EARLIER_SENTENCE" not in summary
        and all(summary_field(summary, label) == "not reached" for label in points)
        and summary_field(summary, "Execution level") == "Not yet at Prompts built"
        and "one passage: not reached" in summary
        and "whole library: not reached" in summary
    )


def _restart_then(age_for_restart=None, backdate_setup=None):
    session = tempfile.mkdtemp(prefix="part6-restart-case-")
    first = prepare(session, "colab", numpy_version="2.4.6", fills=False)
    execute_indexes(
        first,
        [0, find_prepared(first, "get_project()"), find_prepared(first, "install_requirements()")],
        session,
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
    execute_indexes(second, [0, project_at, install_at, finish_at], session)
    return session, events[-1]["session"], output_text(second.cells[finish_at])


def check_s3():
    import guided.setup as setup

    kept = setup.current_session_id() if False else None
    folder = tempfile.mkdtemp(prefix="part6-window-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = folder
    when = _stamp(datetime.now() - timedelta(minutes=29))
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
        and started_clock(summary).startswith("20")
        and minutes_of(ready) >= 5
        and "not reached" not in ready
    )


def check_s4():
    import guided.setup as setup

    folder = tempfile.mkdtemp(prefix="part6-window-closed-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = folder
    when = _stamp(datetime.now() - timedelta(minutes=30, seconds=1))
    _write_json(folder, LOG_NAME, [{"event": "restart_needed", "time": when, "session": "kept-id"}])
    setup.reset_kernel_for_tests()
    closed = setup.current_session_id() != "kept-id"
    session, old_id, summary = _restart_then(age_for_restart=timedelta(minutes=31))
    done = read_log(session)
    finish = [event for event in done if event.get("event") == "finish"]
    new_id = finish[-1].get("session") if finish else ""
    today = datetime.now().strftime("%Y-%m-%d")
    return closed and old_id and new_id and new_id != old_id and started_clock(summary).startswith(today)


def _prepared_summary(events, requests, current=False):
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part6-prepared-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    sid = setup.current_session_id()
    for event in events:
        event["session"] = sid
    for item in requests:
        item["session"] = sid
    if current:  # The notebook's own writer saves each event, at the present time.
        for event in events:
            setup.log_event(event["event"], **{name: event[name] for name in event if name not in ("event", "time", "session")})
    else:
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


def check_s5():
    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=24))},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=23))},
        {"event": "stop_point", "number": 1, "sentence": "four documents", "time": _stamp(base - timedelta(minutes=22))},
        {"event": "connect", "result": "ok", "time": _stamp(base - timedelta(minutes=21))},
        {"event": "request", "outcome": "ok", "time": _stamp(base - timedelta(minutes=20))},
        {"event": "stop_point", "number": 2, "sentence": "a small library", "time": _stamp(base)},
    ]
    requests = [
        _current_answer(_messages("prompt"), "one passage", time=_stamp(base - timedelta(minutes=20)), model="gemini-test")
    ]
    summary = _prepared_summary(events, requests)
    stop2 = summary_field(summary, "Time to stop point 2")
    closing = summary_field(summary, "Estimated active learning time")
    return (
        stop2.startswith("0:24 elapsed")
        and "estimated active 0:04" in stop2
        and "1 break of 0:20" in closing
        and "estimated active" not in summary_field(summary, "Time to Ready")
    )


def check_s6():
    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=10))},
        {"event": "ready", "time": _stamp(base - timedelta(minutes=10))},
        {"event": "stop_point", "number": 2, "sentence": "short gap", "time": _stamp(base)},
    ]
    summary = _prepared_summary(events, [])
    stop2 = summary_field(summary, "Time to stop point 2")
    closing = summary_field(summary, "Estimated active learning time")
    exact = _prepared_summary(
        [
            {"event": "setup", "time": _stamp(base - timedelta(minutes=16))},
            {"event": "stop_point", "number": 2, "sentence": "boundary", "time": _stamp(base - timedelta(minutes=1))},
        ],
        [],
    )
    boundary = summary_field(exact, "Time to stop point 2")
    return (
        stop2 == "0:10 elapsed"
        and "estimated active" not in stop2
        and closing.endswith("(no break left out)")
        and "estimated active" not in boundary
        and "(no break left out)" in summary_field(exact, "Estimated active learning time")
    )


def check_s7(local):
    if local is None:
        return False
    summary = output_text(local.cells[find_prepared(local, "finish()")])
    values = [summary_field(summary, label) for label in TIME_LABELS]
    active = summary_field(summary, "Estimated active learning time")
    labeled = all(value == "not reached" or "elapsed" in value for value in values)
    return labeled and active.startswith("0:") and ("no break left out" in active or "break" in active)


def check_s8():
    import guided.setup as setup

    base = datetime.now().replace(microsecond=0)
    events = [
        {"event": "setup", "time": _stamp(base - timedelta(minutes=2))},
        {"event": "search", "top": "warranty-terms#9", "time": _stamp(base - timedelta(minutes=1))},
        {"event": "prediction", "label": "whole library", "text": "LIBRARY_SENTENCE", "time": _stamp(base)},
        {"event": "prediction", "label": "one passage", "text": "PASSAGE_SENTENCE", "time": _stamp(base)},
    ]
    summary = _prepared_summary([dict(item) for item in events], [], current=True)
    said = []
    real = setup.show_plain
    setup.show_plain = said.append
    try:
        older = _prepared_summary(events, [])
    finally:
        setup.show_plain = real
    return (
        "_SENTENCE" not in "\n".join([older, *said])
        and said.count(WITHHELD) == 1
        and summary_field(summary, "one passage") == "PASSAGE_SENTENCE"
        and summary_field(summary, "whole library") == "LIBRARY_SENTENCE"
        and "warranty-terms#9" not in summary
    )


def check_s10(local):
    session = tempfile.mkdtemp(prefix="part6-s10-")
    _write_json(
        session,
        LOG_NAME,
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
    import guided.setup as setup

    ordinary = _details_after(
        lambda setup: setup.log_event("problem", message="old problem", detail="EARLIER_PROBLEM_DETAIL")
    )
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    shown = []
    setup.show_plain = lambda text, box=shown: box.append(text)
    setup.show_details()
    quiet = list(shown)
    setup.log_event("problem", message="now", detail="THIS_SESSION_DETAIL")
    shown.clear()
    setup.show_details()
    noisy = list(shown)
    helper_text = {path.name: path.read_text(encoding="utf-8") for path in (ROOT / "guided").glob("*.py")}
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
    return (
        ordinary == ["No problem has been recorded in this session.", CONTACT]
        and quiet == ["No problem has been recorded in this session.", WITHHELD, CONTACT]
        and "EARLIER_PROBLEM_DETAIL" not in "\n".join(quiet + noisy)
        and noisy == [WITHHELD, "THIS_SESSION_DETAIL", CONTACT]
        and noisy.count(CONTACT) == 1
        and not elsewhere
    )


def check_logo(local):
    notebook = load_nb()
    source = cell_text(notebook.cells[0])
    img_lines = [line for line in source.splitlines() if "<img " in line]
    if len(img_lines) != 1:
        return False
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
    if local is None or not EXPORTER.exists() or not logo_ok:
        return False
    import nbformat

    spec = importlib.util.spec_from_file_location("hub_export_html", EXPORTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    folder = Path(tempfile.mkdtemp(prefix="part6-html-"))
    executed = folder / "executed.ipynb"
    nbformat.write(local, executed)
    for theme in ("light", "dark"):
        target = folder / ("part6-" + theme + ".html")
        module.export_html(executed, target, theme)
        html = target.read_text(encoding="utf-8")
        images = re.findall(r"<img\b[^>]*>", html)
        logos = [tag for tag in images if 'alt="Logo"' in tag]
        separate = "This session\n    Execution level:" in html or "This session\r\n    Execution level:" in html
        if not (len(logos) == 1 and separate and html.count('id="hub-reading-width"') == 1):
            return False
    return True


def check_feedback(run_text):
    notebook = load_nb()
    markdown_cells = [cell for cell in notebook.cells if cell.cell_type == "markdown"]
    last = cell_text(markdown_cells[-1])
    whole = "\n".join(cell_text(cell) for cell in notebook.cells)
    helper_text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "guided").glob("*.py"))
    return (
        whole.count(FEEDBACK) == 1
        and FEEDBACK in last
        and last.index(FEEDBACK) < last.index("© 2026 AI in Practice Hub")
        and "feedback form" not in whole.lower()
        and "feedback form" not in helper_text.lower()
        and "feedback form" not in run_text.lower()
    )


def _git_blob(path):
    """Bytes stored in Git for this file. The working copy is not the source of truth."""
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
    """True when text contains a backslash path or a drive path, ignoring newline escapes."""
    slash = chr(92)
    escaped = re.escape(slash)
    cleaned = re.sub(escaped + "[n\"']", "", text).replace(slash + slash, "")
    drive = re.search("(?<![A-Za-z])[A-Za-z]:" + escaped + "[A-Za-z]", text)
    return slash in cleaned or drive is not None


def _drive_path_in(text):
    slash = chr(92)
    escaped = re.escape(slash)
    return re.search("(?<![A-Za-z])[A-Za-z]:" + escaped + "[A-Za-z]", text) is not None


# The approved release Cell 3 splits Git's NUL-separated listing with this exact string.
CELL3_NUL_SPLIT = 'others.split("' + chr(92) + '0")'
CELL3_NUL_SPLIT_LINE = "p for p in " + CELL3_NUL_SPLIT + " if p.endswith(runnable)"


def _allow_cell3_nul_split(path, is_cell3, text):
    """Remove one approved Cell 3 NUL-split string. Every other text is unchanged."""
    try:
        same_notebook = Path(path).resolve() == NOTEBOOK.resolve()
    except OSError:
        same_notebook = False
    if not same_notebook or not is_cell3:
        return text
    if text.count(CELL3_NUL_SPLIT) != 1:
        return text
    return text.replace(CELL3_NUL_SPLIT, "", 1)


def _notebook_path_sample(path, data):
    """Notebook cell text for path marks. Only Cell 3 may drop the approved NUL-split."""
    import nbformat

    notebook = nbformat.reads(data.decode("utf-8"), as_version=4)
    judged = []
    for index, cell in enumerate(notebook.cells):
        judged.append(_allow_cell3_nul_split(path, index == 2, cell_text(cell)))
    return "\n".join(judged)


def _portable_fixture_rejected(path, text, is_cell3):
    """True when the portable-file rules would reject this synthetic text."""
    judged = _allow_cell3_nul_split(path, is_cell3, text)
    visible = text.replace("gursharanmakol", "")
    named = any(name in visible for name in _portable_names())
    return _path_marks(judged) or _drive_path_in(text) or named


def _portable_names():
    """Names a path on this computer would carry. USERNAME is empty on macOS and Linux."""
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
        # Line endings are judged in Git. A Windows checkout may rewrite LF as CRLF.
        data = _git_blob(path)
        if b"\r" in data:
            bad.append(str(path.name) + " cr")
        # Notebook JSON escapes newlines. Judge the cell text, where a path would be visible.
        text = _text_for_paths(path, data)
        sample = text
        if path.name == "README.md":
            for block in windows:
                sample = sample.replace(block, "")
        # The pinned project URL contains its GitHub login. That is not a path on this computer.
        visible = sample.replace("gursharanmakol", "")
        named = any(name in visible for name in names)
        # The verifier's own regular expressions use backslash escapes. They are not paths.
        if path.name == "verify_guided.py":
            if named:
                bad.append(path.name)
            continue
        marks_text = _allow_setup_escapes(path, sample)
        if path.resolve() == NOTEBOOK.resolve():
            marks_text = _notebook_path_sample(path, data)
        # Name and drive-path checks stay on the unmodified text. The Cell 3
        # allowance applies only before leftover-backslash marks.
        if _path_marks(marks_text) or _drive_path_in(sample) or named:
            bad.append(path.name)
    names = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "guided").glob("*.py"))
    names += "\n" + (ROOT / "README.md").read_text(encoding="utf-8")
    names += "\n" + NOTEBOOK.read_text(encoding="utf-8")
    names += "\n" + (ROOT / "tests" / "fake_provider.py").read_text(encoding="utf-8")
    needles = ["Part " + str(number) for number in (3, 4, 5)]
    needles += ["question" + " alone", "with the " + "passage", "changed " + "passage", "part" + "2", "PART" + "2"]
    leaked = [needle for needle in needles if needle in names]
    return not bad and not leaked


def check_pf1():
    """Portable-path allowance fixtures. Each case reports its own result."""
    notebook = NOTEBOOK
    markdown = ROOT / "README.md"
    cell3 = cell_text(load_nb().cells[2])
    approved = CELL3_NUL_SPLIT_LINE
    other_split = 'items.split("' + chr(92) + '0")'
    names = _portable_names()
    cases = [
        ("PF1a", "portable-path allowance fixture a", notebook, True, cell3, False),
        ("PF1b", "portable-path allowance fixture b", notebook, True, approved, False),
        (
            "PF1c",
            "portable-path allowance fixture c",
            notebook,
            True,
            approved + "\nC:" + chr(92) + "Users" + chr(92) + "example" + chr(92) + "notes.txt",
            True,
        ),
        (
            "PF1d",
            "portable-path allowance fixture d",
            notebook,
            True,
            approved + "\ndata" + chr(92) + "chunks.txt",
            True,
        ),
        (
            "PF1e",
            "portable-path allowance fixture e",
            notebook,
            True,
            "p for p in " + other_split + " if p.endswith(runnable)",
            True,
        ),
        ("PF1f", "portable-path allowance fixture f", notebook, True, approved + "\n" + approved, True),
        ("PF1g", "portable-path allowance fixture g", notebook, False, approved, True),
        ("PF1h", "portable-path allowance fixture h", markdown, False, approved, True),
    ]
    results = []
    for number, name, path, is_cell3, text, expect_rejected in cases:
        rejected = _portable_fixture_rejected(path, text, is_cell3)
        ok = rejected == expect_rejected
        detail = "rejected" if rejected else "accepted"
        record(number, name, ok, "" if ok else detail)
        if ok:
            print(number + " evidence " + detail, flush=True)
        results.append(ok)
    if not names:
        record(
            "PF1i",
            "portable-path allowance fixture i",
            True,
            "skipped: _portable_names() is empty on this machine",
        )
        print("PF1i skipped: _portable_names() is empty on this machine", flush=True)
    else:
        text = approved + "\n" + names[0]
        rejected = _portable_fixture_rejected(notebook, text, True)
        ok = rejected
        detail = "rejected" if rejected else "accepted"
        record("PF1i", "portable-path allowance fixture i", ok, "" if ok else detail)
        if ok:
            print("PF1i evidence " + detail, flush=True)
        results.append(ok)
    record("PF1", "portable-path allowance fixtures", all(results))


def _record_pair(number, name, result):
    ok, detail = result
    record(number, name, ok, "" if ok else detail)
    if ok and detail:
        print(str(number) + " evidence " + detail, flush=True)


# Answer correction 04. What a step says when an older notebook saved text that can't be checked.
WITHHELD = (
    "Some saved text in this exercise's session records, in the folder set with PART6_GUIDED_SESSION_DIR, is in a form "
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

    held = os.environ.get("PART6_GUIDED_SESSION_DIR")
    session = tempfile.mkdtemp(prefix="part6-current-answer-")
    stand = StandIn(["ok"]).start()
    try:
        live, _setup = _arm(session, stand.url)
        _caught(live, label, messages)
        live.clear_test_route()
    finally:
        stand.close()
        if held is None:
            os.environ.pop("PART6_GUIDED_SESSION_DIR", None)
        else:
            os.environ["PART6_GUIDED_SESSION_DIR"] = held
        setup.reset_kernel_for_tests()
    (answer,) = read_request_file(session)
    if answer.get("outcome") != "ok" or set(facts) - {"number", "time", "session", "kind", "provider", "model"}:
        raise RuntimeError("no current answer")
    return {**answer, **facts}


def _details_after(write):
    """What show_details() shows in a new session, after write(setup) made an earlier one in the same folder."""
    import guided.setup as setup

    os.environ["PART6_GUIDED_SESSION_DIR"] = tempfile.mkdtemp(prefix="part6-details-")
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


def _live_record(number, outcome, session="THIS", label="one passage", current=True):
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


def _finish_prepared(events, requests):
    import guided.checks as checks
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part6-opening-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    os.environ.pop("PART6_GUIDED_CONFIRM", None)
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


def check_o1():
    cases = [
        (
            [
                "You sent 2 requests to a model in this session, and no answer was received.",
                "Attempts failed: 2",
            ],
            [],
            [_live_record(1, "error"), _live_record(2, "error", label="whole library")],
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
                    "label": "one passage",
                    "session": "THIS",
                    "time": "2026-12-17T12:05:00",
                }
            ],
            [
                _live_record(1, "ok", session="earlier", label="one passage"),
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
                _live_record(1, "ok", label="one passage"),
                _live_record(2, "error", label="whole library"),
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

    session = tempfile.mkdtemp(prefix="part6-o3-")
    live, _setup = _arm(session, "")
    shown = []
    live.show_plain = lambda text, box=shown: box.append(text)
    stand = StandIn(["ok"]).start()
    saved_recording = live.RECORDING_PATH
    absent = Path(tempfile.mkdtemp(prefix="part6-o3-absent-")) / "recorded_live_run.json"
    absent.write_text('{"status": "NOT RECORDED"}\n', encoding="utf-8")
    live.RECORDING_PATH = absent
    try:
        _send_yes(live)
        live.connect_model()
        live.show_recorded_run()
        summary = []
        real = checks.show_markdown
        checks.show_markdown = lambda text, box=summary: box.append(text)
        try:
            checks.finish()
        finally:
            checks.show_markdown = real
        text = "\n".join(summary)
        viewed = [event for event in read_log(session) if event.get("event") == "recorded_run_viewed"]
        ok = (
            "No recorded run is available yet." in shown
            and not viewed
            and "You viewed a recorded run." not in text
            and len(stand.requests) == 0
        )
    finally:
        live.RECORDING_PATH = saved_recording
        stand.close()
    return ok, "recorded events " + str(len(viewed))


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


@_with_scope_folder("part6-s13-")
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


@_with_scope_folder("part6-s14-")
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


def check_c1():
    import traceback

    from fake_provider import StandIn
    from guided.setup import GuidedStop

    stand = StandIn(["401leak"]).start()
    session = tempfile.mkdtemp(prefix="part6-c1-")
    try:
        live, _setup = _arm(session, stand.url)
        _send_yes(live)
        try:
            live.ask("one passage", _messages("plain python"), "because", 5)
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


def _kernel_confirm(typed):
    import time
    from queue import Empty

    from fake_provider import StandIn
    from jupyter_client import KernelManager

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-c2-")
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    import guided.live as live

    _write_json(session, REQUEST_NAME, [_pending(live, "one passage prompt")])
    code = "\n".join(
        [
            "import os, sys",
            "os.environ['PART6_GUIDED_SESSION_DIR'] = %r" % session,
            "os.environ['PART6_GUIDED_TEST_BASE_URL'] = 'http://example.invalid/v1'",
            "os.environ['PART6_GUIDED_GETPASS'] = 'poison-key-xxxx'",
            "os.environ['PART6_GUIDED_CONFIRM'] = 'yes'",
            "print('CONFIRM_SET' if os.environ.get('PART6_GUIDED_CONFIRM') == 'yes' else 'CONFIRM_ABSENT')",
            "sys.path.insert(0, %r)" % str(ROOT),
            "sys.path.insert(0, %r)" % source,
            "import guided.live as live",
            "import guided.setup as setup",
            "setup.reset_kernel_for_tests()",
            "setup.mark_for_tests(fetched=True, ready=True)",
            "live.route_for_tests(%r, %r, ['yes'])" % (stand.url, FAKE_KEY),
            "live.connect_model()",
            "live.route_for_tests(%r, %r, None)" % (stand.url, FAKE_KEY),
            "messages = [",
            "    {'role': 'system', 'content': %r}," % INSTRUCTION,
            "    {'role': 'user', 'content': 'one passage prompt'},",
            "]",
            "live.ask('one passage', messages, 'because')",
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
        real = "CONFIRM_SET" in blob and "ASK_DONE" in blob or ("CONFIRM_SET" in blob and typed != "yes")
        return len(stand.requests), inputs, "CONFIRM_SET" in blob, blob
    finally:
        stand.close()
        kc.stop_channels()
        km.shutdown_kernel(now=True)

def check_c2():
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


def check_w1(local_requests):
    from fake_provider import StandIn
    import guided.live as live

    found = {}
    for item in local_requests:
        messages = item.get("body", {}).get("messages")
        if not isinstance(messages, list) or len(messages) < 2:
            continue
        content = str(messages[1].get("content") or "")
        if len(content) == 1061:
            found["one passage"] = messages
        elif len(content) == 16124:
            found["whole library"] = messages
    if set(found) != {"one passage", "whole library"}:
        return False, "prompts " + ",".join(sorted(found))
    stand = StandIn(["ok"] * 4).start()
    session = tempfile.mkdtemp(prefix="part6-w1-")
    try:
        armed, _setup = _arm(session, stand.url)
        shown = []
        armed.show_plain = lambda text, box=shown: box.append(text)
        armed.show_markdown = lambda text, box=shown: box.append(text)
        armed.show_labeled = _label_box(shown)
        blobs = {}
        _send_yes(armed, 3)
        for label in ("one passage", "whole library"):
            shown.clear()
            armed.ask(label, found[label], "because")
            blobs[label] = "\n".join(shown)
        changed = [dict(item) for item in found["one passage"]]
        changed[1] = dict(changed[1])
        changed[1]["content"] = changed[1]["content"].replace(
            "Question: How long do I have to return my WH-1000?",
            "Question: Where is the power button?",
        )
        shown.clear()
        armed.ask("one passage", changed, "because")
        other = "\n".join(shown)
    finally:
        stand.close()
    ok = (
        live._WHAT["one passage"] in blobs["one passage"]
        and live._WHAT["whole library"] in blobs["whole library"]
        and "What happened" not in other
        and "Stand-in reply for testing. No model wrote this." in other
        and "Input tokens reported by the provider:" in other
        and "Attempts used:" in other
    )
    return ok, "changed kept the answer and omitted What happened"


def check_w2():
    import guided.checks as checks

    session = tempfile.mkdtemp(prefix="part6-w2-")
    older, answers = (
        [_live_record(number, "ok", label=label, current=current) for number, label in enumerate(("one passage", "whole library"), start=1)]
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
        checks.checkpoint(2, "A small library.")
        none = "\n".join(shown)
        shown.clear()
        _write_json(session, REQUEST_NAME, older)
        checks.checkpoint(2, "A small library.")
        hidden = "\n".join(shown)
        shown.clear()
        _write_json(session, REQUEST_NAME, answers[:1])
        checks.checkpoint(2, "A small library.")
        one = "\n".join(shown)
        shown.clear()
        _write_json(session, REQUEST_NAME, answers)
        checks.checkpoint(2, "A small library.")
        both = "\n".join(shown)
    finally:
        checks.show_markdown = real_md
        checks.show_plain = real_plain
        checks.show_labeled = real_labeled
    ok = (
        checks._STOP2_OPEN in none
        and checks._STOP2_SENT not in none
        and checks._STOP2_OPEN in hidden
        and checks._STOP2_SENT not in hidden
        and checks._STOP2_OPEN in one
        and checks._STOP2_SENT not in one
        and checks._STOP2_SENT in both
        and "comparing the answers is still open" not in both
    )
    return ok, "second form with no answer; first form with both"


def _reader_sentence(line):
    start = line.find("**")
    return line[start:].strip() if start >= 0 else ""


# Phase 3, rag-v1.4. The comparison goes through a hand-written cell map, because two cells are new.
RELEASE_COMMIT = "bde97388431e6d668a229e83c3080291ea2dec6a"  # rag-v1.3
PHASE3_ROUTE = 18  # zero-based position of the route cell, the same in both notebooks
PHASE3_IDS = ("a94e07d1", "c3f86b52")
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
        ("Updated December 27, 2026 · Release [rag-v1.3](https://github.com/aiinpracticehub/try-it-yourself/tree/rag-v1.3/rag/part6)", "", "Updated December 29, 2026 · Release [rag-v1.4](https://github.com/aiinpracticehub/try-it-yourself/tree/rag-v1.4/rag/part6)"),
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
    16: (
        ("### Stop point 1", "", "### 🎯 Stop point 1"),
        ("Type your sentence between", "\n\n</div>", "Type one sentence between the quotes in the next cell, then run that cell. This is a self-check, and it is not graded. You'll see your answer above an example answer. Compare the idea, not the wording.\n\nPausing here? Run the cell first. The message under it says what to repeat when you come back.\n\n</div>"),
    ),
    17: (
        ("not_needed = \"\"", "", "not_needed = \"\"   # one sentence, in your own words"),
    ),
    18: (
        ("**Choose how to see the answers.**", TO_END, "**Three words you'll see**\n- **Recorded:** An answer saved from an earlier run. Reading it uses no API key and sends no request.\n- **Key ready:** The notebook found your key. The provider has not yet confirmed that it works.\n- **Live:** An answer received from a request you approved. **Shown again** means the notebook is displaying an earlier answer without sending another request.\n\nAnswers appear as plain text, so you may see symbols such as `**` in them.\n\nRun one cell at a time here. **Run all** can show saved answers before you predict.\n\n**Choose one route**\n- **No API key:** follow **Recorded answers** below.\n- **Your own API key:** skip the next code cell, because it shows the saved answers. Go to Step 2.1. Each cell that calls `ask` asks for your yes before it sends one request to the provider you choose, unless the notebook already has an answer to that prompt.\n\n### Recorded answers\n\nThe author sent these two prompts to a real model on December 20, 2026, and the notebook keeps the answers.\n\n**Predict first.** Will the two answers differ? How many times as much input do you expect the longer prompt to use?\n\n**No API key?** Decide on your predictions, then run the recorded answers cell. Your next steps appear under the answers."),
    ),
    20: (
        ("**Predict.**", "", "✍️ **Predict.**"),
    ),
    23: (
        ("**Predict.**", "", "✍️ **Predict.**"),
    ),
    24: (
        ("prediction_long = \"\"", "", "prediction_long = \"\"   # your guess: how many times as much input?"),
    ),
    26: (
        ("It never mixes the two kinds.\n", "", "It never mixes the two kinds.\n\nIn the author's run on December 20, 2026, the provider counted 250 input tokens for the one-passage prompt and 3,556 for the whole library. Those counts belong to that run. Recorded answers do not add live counts to your session, so without your own pair of live answers this step uses the estimates.\n"),
    ),
    29: (
        ("### Stop point 2", "", "### 🎯 Stop point 2"),
        ("\n\n</div>", "", "\n\nType one sentence between the quotes in the next cell, then run that cell. This is a self-check, and it is not graded. You'll see your answer above an example answer. Compare the idea, not the wording.\n\n</div>"),
    ),
    30: (
        ("when_long_context = \"\"", "", "when_long_context = \"\"   # one sentence: one situation"),
    ),
}
PHASE3_KEY_EDITS = (
    ("If you use Run all, the notebook waits at each question.", "", "If you use Run all, the notebook waits at each question. Your yes to the key does not approve a request. Each request needs its own yes.\n\nThe first cell that can send a request is the **second code cell** in Step 2.2."),
    ("4. Turn on **Notebook access** for it.", "", "4. Turn on **Notebook access** for it.\n\nPaste your API key into the **Value** field in Colab Secrets. Turn on **Notebook access** for this notebook. When the next cell asks for permission, type `yes`. You won't be asked to type your API key into the notebook."),
    ("In the author's run the two prompts were", " With OpenAI, GPT-6", "As an example, take the longer prompt from the author's run on December 20, 2026. At these Gemini rates, four requests of that size cost under half a cent for input tokens on the paid tier. Billed output tokens are extra and were not measured. Your cost can be different. With OpenAI, GPT-6"),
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
        ["git", "show", commit + ":rag/part6/part6_guided.ipynb"], cwd=ROOT.parents[1], capture_output=True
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
        session = tempfile.mkdtemp(prefix="part6-replay-")
        os.environ["PART6_GUIDED_SESSION_DIR"] = session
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
                live.ask("one passage", _messages("an earlier prompt"), "because", _timeout=5)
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
                or len(shown) != 2 + 1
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
    session = tempfile.mkdtemp(prefix="part6-words-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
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
    session = tempfile.mkdtemp(prefix="part6-route-")
    try:
        notebook = prepare(session, "local", test_url=stand.url)
        execute_indexes(notebook, [0] + [at + 1 for at in list(range(0, 6)) + list(cells)], session)
        return {at: output_text(notebook.cells[at + 1]) for at in cells}, len(stand.requests), read_log(session)
    finally:
        stand.close()


def check_phase3_routes():
    """After setup alone the recorded answers show and Step 2.4 stops kindly. After Part 1 the no-key route ends."""
    replay, step, stop2, last = PHASE3_ROUTE + 1, 29, 32, 34
    out, sent, events = _phase3_run([replay, step])
    names = [event.get("event") for event in events]
    first = (
        out[replay].count("Recorded gemini") == 2
        and "These answers were saved earlier." in out[replay]
        and names.count("recorded_run_viewed") == 1
        and "Part 1 has not run in this session" in out[step]
        and STOP_LINE["next"] in out[step]
        and "NameError" not in out[step]
        and "Traceback" not in out[step]
    )
    route = list(range(6, PHASE3_ROUTE)) + [replay] + [29, 30] + [stop2, last]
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
    session = tempfile.mkdtemp(prefix="part6-literal-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "os.environ['PART6_GUIDED_SESSION_DIR'] = %r\n"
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
    execute_indexes(notebook, [0, 1, 2], session)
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
    if digest != READER_V4_SHA:
        return False, "reader hash " + digest
    notebook = load_nb()
    raw_cells = reader_cells
    reader_cells = filled_reader_cells(reader_cells)
    if len(notebook.cells) != len(reader_cells):
        return False, "cells " + str(len(notebook.cells))
    for index, (cell, (kind, source)) in enumerate(zip(notebook.cells, reader_cells), start=1):
        expected = "markdown" if kind == "MD" else "code"
        if cell.cell_type != expected or cell_text(cell) != source:
            return False, "cell " + str(index)
        if cell.cell_type == "code" and (cell.outputs or cell.execution_count is not None):
            return False, "outputs in cell " + str(index)
    previous = subprocess.run(
        ["git", "show", PARENT_COMMIT + ":rag/part6/part6_guided.ipynb"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    if previous.returncode != 0:
        return False, "parent notebook missing"
    import nbformat

    release = _committed_notebook(RELEASE_COMMIT)
    release_nb = nbformat.reads(json.dumps(release), as_version=4)
    old = nbformat.reads(previous.stdout, as_version=4)
    published = subprocess.run(
        ["git", "show", PUBLISHED_COMMIT + ":rag/part6/part6_guided.ipynb"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    if published.returncode != 0:
        return False, "published notebook missing"
    published_nb = nbformat.reads(published.stdout, as_version=4)
    if len(old.cells) != len(release_nb.cells) or len(published_nb.cells) != len(release_nb.cells):
        return False, "parent cell count"
    published_changed = []
    for index, (before, after) in enumerate(zip(old.cells, published_nb.cells), start=1):
        if before.cell_type != after.cell_type or cell_text(before) != cell_text(after):
            published_changed.append(index)
    if published_changed != PARENT_TO_PUBLISHED:
        return False, "published changed cells " + str(published_changed)
    changed = []
    published_to_current = []
    for index, (before, after) in enumerate(zip(old.cells, release_nb.cells), start=1):
        if before.cell_type != after.cell_type or cell_text(before) != cell_text(after):
            changed.append(index)
        if before.get("id") != after.get("id"):
            return False, "cell id " + str(index)
        published_cell = published_nb.cells[index - 1]
        if published_cell.cell_type != after.cell_type or cell_text(published_cell) != cell_text(after):
            published_to_current.append(index)
    if changed != PARENT_TO_CURRENT:
        return False, "changed cells " + str(changed)
    if published_to_current != PUBLISHED_TO_PHASE1:
        return False, "published to current " + str(published_to_current)
    base = subprocess.run(
        ["git", "show", BASE_COMMIT + ":rag/part6/part6_guided.ipynb"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    if base.returncode != 0:
        return False, "base notebook missing"
    base_nb = nbformat.reads(base.stdout, as_version=4)
    base_changed = []
    for index, (before, after) in enumerate(zip(base_nb.cells, release_nb.cells), start=1):
        if before.cell_type != after.cell_type or cell_text(before) != cell_text(after):
            base_changed.append(index)
    if base_changed != BASE_TO_CURRENT:
        return False, "base to current " + str(base_changed)
    if old.metadata != notebook.metadata:
        return False, "metadata changed"
    current = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    problem = phase3_problem(release, current) or placeholder_problem(raw_cells)
    if problem:
        return False, problem
    for name, commit, wanted_labels in (
        ("parent", PARENT_COMMIT, PARENT_TO_PHASE3),
        ("published", PUBLISHED_COMMIT, PUBLISHED_TO_PHASE3),
        ("base", BASE_COMMIT, BASE_TO_PHASE3),
    ):
        before = _committed_notebook(commit)
        found = changed_labels(before, current, PHASE3_PAIRS)
        if len(before["cells"]) != 33 or found != wanted_labels:
            return False, "direct from " + name + " " + str(found)
    reader = Path(reader_path).read_text(encoding="utf-8")
    wanted = {}
    for line in reader.splitlines():
        if line.startswith("[PRINTS] **What happened.** The model received the instruction"):
            wanted["one"] = _reader_sentence(line)
        elif line.startswith("[PRINTS] **What happened.** This time"):
            wanted["whole"] = _reader_sentence(line)
        elif line.startswith("[PRINTS, when both prompts"):
            wanted["sent"] = _reader_sentence(line)
        elif line.startswith("[PRINTS, otherwise] **Stop point 2.**"):
            wanted["open"] = _reader_sentence(line)
    ok = (
        wanted.get("one") == live._WHAT["one passage"]
        and wanted.get("whole") == live._WHAT["whole library"]
        and wanted.get("sent") == checks._STOP2_SENT
        and wanted.get("open") == checks._STOP2_OPEN
    )
    return ok, "cells and four printed texts"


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
    readme = os.path.join(src, "rag", "part6", "README.md")
    with open(readme, "a", encoding="utf-8") as handle:
        handle.write("readme 2\n")
    release_git("git", "-C", src, "commit", "-qam", "readme only")
    other_same_tree = release_git("git", "-C", src, "rev-parse", "HEAD")
    init = os.path.join(src, "rag", "part6", "guided", "__init__.py")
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
                    path.replace("\\", "/").endswith("try-it-yourself-rag-v1.4/rag/part6")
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
    root = tempfile.mkdtemp(prefix="part6-release-")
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
        short = name.split()[0]
        record(short, name, ok, "" if ok else detail)
    except Exception as exc:
        record(name.split()[0], name, False, " ".join(str(exc).split()) or type(exc).__name__)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def rr1(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    out = run_release_cell(content, bundle, marker)
    return out + (os.path.isdir(release_home(content)),)


def rr2(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    os.makedirs(os.path.join(home, "rag", "part6", ".source", "x", "part5"), exist_ok=True)
    with open(os.path.join(home, "rag", "part6", ".source", "x", "part5", "corpus.py"), "w") as handle:
        handle.write("x=1\n")
    os.makedirs(os.path.join(home, "rag", "part6", "guided", "__pycache__"), exist_ok=True)
    with open(
        os.path.join(home, "rag", "part6", "guided", "__pycache__", "setup.cpython-312.pyc"),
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
    path = os.path.join(release_home(content), "rag", "part6", "README.md")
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
    path = os.path.join(release_home(content), "rag", "part6", "json.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("open(__import__('os').environ['MARKER'],'w').write('ran')\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr13b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part6", "json.pyc")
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
    path = os.path.join(release_home(content), "rag", "part6", "my helper.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr16b(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    path = os.path.join(release_home(content), "rag", "part6", "\u00fcber.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("x = 1\n")
    out = run_release_cell(content, bundle, marker)
    return out + (True,)


def rr17(root, content, src, bundle, helpers, same_tree, other_tree, marker):
    run_release_cell(content, bundle, marker)
    home = release_home(content)
    with open(os.path.join(home, "rag", "part6", "notes file.txt"), "w", encoding="utf-8") as handle:
        handle.write("notes\n")
    os.makedirs(os.path.join(home, "rag", "part6", ".source", "a b"), exist_ok=True)
    with open(
        os.path.join(home, "rag", "part6", ".source", "a b", "c d.py"), "w", encoding="utf-8"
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
    path = os.path.join(release_home(content), "rag", "part6", "README.md")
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
    expected = helpers_tree()
    record("HELPERS", "Cell 3 HELPERS equals the guided tree", found == expected and bool(found), found + " " + expected)


def check_readme_release():
    current = (ROOT / "README.md").read_text(encoding="utf-8")
    previous = subprocess.run(
        ["git", "show", PARENT_COMMIT + ":rag/part6/README.md"],
        cwd=REPO,
        capture_output=True,
        text=True,
    ).stdout
    old_clone = "git clone --branch part6-guided-pilot https://github.com/aiinpracticehub/try-it-yourself.git"
    expected = previous.replace(old_clone, RELEASE_CLONE)
    marker = (
        "jupyter notebook part6_guided.ipynb\n```\n\n"
        "The notebook's first two steps"
    )
    expected = expected.replace(
        marker,
        "jupyter notebook part6_guided.ipynb\n```\n\n"
        + RELEASE_DETACHED
        + "\n\nThe notebook's first two steps",
        1,
    )
    clone_ok = current.count(RELEASE_CLONE) == 2
    paragraph_ok = RELEASE_DETACHED in current
    same_rest = current.replace("\r\n", "\n") == expected.replace("\r\n", "\n")
    record(
        "README",
        "README clone lines and detached HEAD paragraph",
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


def check_rs1():
    root = tempfile.mkdtemp(prefix="part6-rs1-")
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
        imported = outcome == "ok" and kind is None and not ran
        ok = imported and shallow == "true" and count == "1" and head == tagged and os.path.isdir(home)
        detail = "shallow=%s count=%s head=%s tagged=%s outcome=%s problem=%s" % (
            shallow,
            count,
            head,
            tagged,
            outcome,
            kind,
        )
        return ok, detail
    except Exception as exc:
        return False, " ".join(str(exc).split()) or type(exc).__name__
    finally:
        shutil.rmtree(root, ignore_errors=True)


RC_PATTERNS = (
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
    ("unix-users", re.compile(r"/users/", re.I)),
    ("unix-home", re.compile(r"/home/", re.I)),
    ("dot-session", re.compile(r"\.session")),
    ("pilot-requests", re.compile(r"_pilot_requests")),
    ("session-id", re.compile(r"session_id")),
)


def _walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _walk_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _walk_strings(item)


def scan_recording(data, serialized):
    """RC2 scan: decoded strings first, then the serialized file. Portable."""
    if not isinstance(data, dict):
        return False, "not an object"
    for text in _walk_strings(data):
        if text == "" or text.strip() == "":
            return False, "blank"
        for char in text:
            code = ord(char)
            if char not in "\n\t" and (code < 32 or code == 127):
                return False, "control-character"
        for name, pattern in RC_PATTERNS:
            if pattern.search(text):
                return False, name
    for name, pattern in RC_PATTERNS:
        if pattern.search(serialized):
            return False, name
    return True, "pass"


def _recording_schema_ok(data):
    if not isinstance(data, dict):
        return False
    if list(data) != ["status", "provider", "model", "date", "answers"]:
        return False
    answers = data.get("answers")
    if not isinstance(answers, list) or len(answers) != 2:
        return False
    labels = []
    for item in answers:
        if not isinstance(item, dict) or list(item) != ["label", "text"]:
            return False
        if not isinstance(item.get("text"), str) or item.get("text") == "":
            return False
        labels.append(item.get("label"))
    return labels == ["one passage", "whole library"]


def check_rc1():
    path = ROOT / "guided" / "recorded_live_run.json"
    raw = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return False, "invalid JSON"
    expected = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    layout_ok = raw.replace("\r\n", "\n") == expected
    project_on_path()
    import generation

    saved = os.environ.pop("GEMINI_MODEL", None)
    try:
        model = generation.model_name("gemini")
    finally:
        if saved is not None:
            os.environ["GEMINI_MODEL"] = saved
    ok = (
        layout_ok
        and _recording_schema_ok(data)
        and data.get("status") == "RECORDED"
        and data.get("provider") == "gemini"
        and data.get("model") == model == "gemini-3.5-flash-lite"
        and data.get("date") == "December 20, 2026"
        and all(isinstance(item.get("text"), str) and item.get("text") for item in data.get("answers", []))
    )
    return ok, "status %s model %s" % (data.get("status"), data.get("model"))


def _fixture_payload(text):
    return {
        "status": "RECORDED",
        "provider": "gemini",
        "model": "gemini-3.5-flash-lite",
        "date": "December 20, 2026",
        "answers": [
            {"label": "one passage", "text": text},
            {"label": "whole library", "text": "A plain answer."},
        ],
    }


def check_rc2():
    path = ROOT / "guided" / "recorded_live_run.json"
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    schema_ok = _recording_schema_ok(data)
    committed_ok, committed_detail = scan_recording(data, raw.replace("\r\n", "\n"))
    record(
        "RC2",
        "recording scan of the committed file",
        schema_ok and committed_ok,
        committed_detail,
    )
    fixtures = (
        ("RC2path", "C:\\Users\\example\\notes.txt", False),
        ("RC2nul", "hello\x00world", False),
        ("RC2esc", "hello\x1bworld", False),
        ("RC2blank", "   ", False),
        ("RC2aiza", "AIza" + ("a" * 20), False),
        ("RC2keep", "line one\nline two\tindented", True),
    )
    for name, text, expect_ok in fixtures:
        payload = _fixture_payload(text)
        serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        got_ok, detail = scan_recording(payload, serialized)
        record(name, "recording scan fixture " + name, got_ok == expect_ok, detail)


def check_rc3():
    from fake_provider import StandIn
    import guided.checks as checks
    import guided.live as live
    import guided.setup as setup

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-rc3-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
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
    try:
        live.show_recorded_run()
        data = json.loads((ROOT / "guided" / "recorded_live_run.json").read_text(encoding="utf-8"))
        expected = []
        for item in data["answers"]:
            expected.append(
                "Recorded gemini, gemini-3.5-flash-lite, December 20, 2026. "
                + item["label"]
                + ".\n\n"
                + item["text"]
            )
        summary = []
        real_finish = checks.show_markdown
        checks.show_markdown = lambda text, box=summary: box.append(text)
        try:
            checks.finish()
        finally:
            checks.show_markdown = real_finish
        events = [event for event in read_log(session) if event.get("event") == "recorded_run_viewed"]
        summary_text = "\n".join(summary)
        ok = (
            shown_labeled == expected
            and not shown_md
            and shown_plain
            == [
                "These answers were saved earlier. Reading them sent no request and used no attempt. "
                "If you haven't completed Part 1 in this session, run it first. Then run both code cells "
                "in Step 2.4. Complete Stop point 2 and run the final cell."
            ]
            and len(events) == 1
            and len(stand.requests) == 0
            and "You viewed recorded answers. No model call was made in this session." in summary_text
        )
        return ok, "blocks %s events %s requests %s" % (len(shown_labeled), len(events), len(stand.requests))
    finally:
        live.show_markdown = real_md
        live.show_plain = real_plain
        live.show_labeled = real_labeled
        stand.close()


def check_e400():
    from fake_provider import StandIn
    import nbformat

    stand = StandIn(["400"]).start()
    session = tempfile.mkdtemp(prefix="part6-e400-")
    key_path = _store_test_key(session)
    source = str(ROOT / ".source" / "rag-in-practice-samples" / "part5")
    notebook = load_nb()
    notebook.cells = [
        new_code(
            "import os, sys\n"
            "sys.path.insert(0, r'%s')\n"
            "sys.path.insert(0, r'%s')\n"
            "import guided.live as live\n"
            "import guided.setup as setup\n"
            "setup.mark_for_tests(fetched=True, ready=True)\n"
            "key = open(r'%s', encoding='utf-8').read().strip()\n"
            "live.route_for_tests(r'%s', key, ['yes', 'yes'])\n"
            "live.connect_model()\n"
            "messages = [{'role': 'system', 'content': 'instruction'}, {'role': 'user', 'content': 'question'}]\n"
            "live.ask('one passage', messages, 'because', _timeout=5)\n"
            % (str(ROOT), source, str(key_path), stand.url)
        ),
        new_code(
            "messages = [{'role': 'system', 'content': 'instruction'}, {'role': 'user', 'content': 'question'}]\n"
            "try:\n"
            "    live.ask('one passage', messages, 'because', _timeout=5)\n"
            "except Exception:\n"
            "    pass\n"
            "print('PROVIDER', live._PROVIDER)\n"
            "print('KEY_EMPTY', live._KEY == '')\n"
        ),
    ]
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    try:
        execute_indexes(notebook, [0, 1], session)
        details = []
        import guided.setup as setup

        setup.show_plain = lambda line, box=details: box.append(line)
        setup.show_details()
    finally:
        stand.close()
    blob = output_text(notebook.cells[0]) + output_text(notebook.cells[1]) + nbformat.writes(notebook)
    for name in (LOG_NAME, REQUEST_NAME):
        path = Path(session) / name
        if path.exists():
            blob += path.read_text(encoding="utf-8")
    blob += "\n".join(details)
    records = read_request_file(session)
    text = output_text(notebook.cells[0])
    later = output_text(notebook.cells[1])
    hidden = (FAKE_KEY, "E400MARKER", "API key not valid", "API_KEY_INVALID", "Bearer " + FAKE_KEY)
    ok = (
        "the provider reported an error (status 400)" in text
        and "rejected the key" not in text
        and text.count(STOP_LINE["problem"]) == 1
        and len(records) == 1
        and records[0].get("outcome") == "error"
        and records[0].get("status") == 400
        and "text" not in records[0]
        and "Failed: 1" in text
        and "Answers: 0" in text
        and len(stand.requests) == 1
        and all(item not in blob for item in hidden)
        and live_disconnected(later)
    )
    return ok, "records %s requests %s" % (len(records), len(stand.requests))


def live_disconnected(later):
    return "No model is connected" in later and "PROVIDER " in later and "KEY_EMPTY True" in later

def check_placeholders():
    found = []
    for needle in ("[AUTHOR RUN", "__HELPERS__"):
        result = subprocess.run(
            [
                "git",
                "grep",
                "-F",
                needle,
                "HEAD",
                "--",
                "rag/part6/part6_guided.ipynb",
                "rag/part6/guided",
                "rag/part6/README.md",
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            found.append(needle)
        elif result.returncode not in (0, 1):
            return False, result.stderr[-200:]
    return not found, "found " + ", ".join(found) if found else "none"


def _checklist():
    by_name = {item[1]: item[2] for item in RESULTS}
    def has(*names):
        return all(by_name.get(name) for name in names)

    lines = [
        ("1", has("helpers load bare")),
        ("2", has("notebook equals reader copy")),
        ("3", has("reference run local", "reference run simulated colab", "rerun")),
        ("4", has("part 2 after part 0 stops; after part 1 it finishes")),
        ("5", None),
        ("6", has("passage, sizes and prompts")),
        ("7", has("stops shown once", "restart")),
        ("8", has("isolation")),
        ("9", has("request cap", "unknown is reported and keeps its attempt")),
        ("10", has("zero requests in parts 0 and 1", "credential protection")),
        ("11", has("truthful labels")),
        ("12", None),
        ("13", has("header logo")),
        ("14", None),
        ("15", has("feedback once, before the copyright", "show_details is this session and ends with the contact line")),
        ("16", has("header logo")),
        ("17", has(
            "one cell rerun keeps its step and the elapsed times",
            "second session reports only its own start",
            "restart within 30 minutes continues the session",
            "restart after 30 minutes is a new session",
            "a 20 minute gap is elapsed and not active time",
            "a 10 minute gap leaves nothing out",
        )),
        ("18", has(
            "unknown is reported and keeps its attempt",
            "typed yes sends one request",
            "run all without input stops once",
            "timeout is a failure and the next run sends",
        )),
    ]
    print("CHECKLIST", flush=True)
    for number, ok in lines:
        # Lines 5, 12 and 14 are read by a person. They are not a code pass.
        if ok is None:
            print(number + " by review", flush=True)
            continue
        print(number + " " + ("pass" if ok else "fail"), flush=True)


def check_phase2():
    from fake_provider import LONG_TOKENS, SHORT_TOKENS, StandIn
    import guided.live as live
    import guided.setup as setup

    rag = _messages("Context:\n" + ("a" * 1000) + "\n\nQuestion: How long do I have to return my WH-1000?")
    # Use the recorded prompt lengths only when available from a live pair.
    session = tempfile.mkdtemp(prefix="part6-p2-tokens-")
    live, _setup = _arm(session, "")
    empty = live.input_tokens(_messages("rag prompt"), _messages("long prompt"))
    record("P2E0", "no answers uses both estimates", empty[0] is None and empty[1] is None and "estimates" in empty[2])

    stand = StandIn(["ok", "ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-p2-pair-")
    try:
        live, _setup = _arm(session, stand.url)
        first = _messages("one passage prompt")
        second = _messages("whole library prompt " + ("x" * 40))
        _caught(live, "one passage", first)
        _caught(live, "whole library", second)
        matched = live.input_tokens(first, second)
        one = live.input_tokens(first, _messages("missing library prompt"))
        changed = [dict(item) for item in first]
        changed[1] = dict(changed[1])
        changed[1]["content"] = changed[1]["content"] + " changed"
        changed_pair = live.input_tokens(changed, second)
        record(
            "P2E1",
            "matched pair is reported; one answer or a changed prompt is estimates",
            matched[0] == SHORT_TOKENS
            and matched[1] == SHORT_TOKENS
            and "Both counts were reported by" in matched[2]
            and one[0] is None
            and one[1] is None
            and changed_pair[0] is None
            and changed_pair[1] is None,
        )
        records = read_request_file(session)
        records[1]["model"] = "other-model"
        _write_json(session, REQUEST_NAME, records)
        mixed = live.input_tokens(first, second)
        record("P2E2", "two models use both estimates", mixed[0] is None and mixed[1] is None)
    finally:
        stand.close()

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-p2-consent-")
    lookups = {"n": 0}
    try:
        live, setup = _arm(session, stand.url)
        live.end_connection()
        real_local = live._local_secret
        live._local_secret = lambda: lookups.__setitem__("n", lookups["n"] + 1) or FAKE_KEY
        _script(live, [""])
        try:
            live.connect_model()
        except setup.GuidedStop:
            pass
        canceled = lookups["n"] == 0 and live._PROVIDER == "" and len(stand.requests) == 0
        _script(live, ["yes"])
        live.connect_model()
        connected = live._PROVIDER == "gemini" and lookups["n"] == 0
        _script(live, [""])
        text = _caught(live, "one passage", _messages("cancel request"))
        no_send = len(stand.requests) == 0 and CANCELED_REQUEST in text
        blob = (Path(session) / LOG_NAME).read_text(encoding="utf-8") + (Path(session) / REQUEST_NAME).read_text(encoding="utf-8") if (Path(session) / REQUEST_NAME).exists() else (Path(session) / LOG_NAME).read_text(encoding="utf-8")
        no_consent = "asked" not in blob and "confirmed" not in blob and "Yes" not in blob
        live._local_secret = real_local
        record("P2A1", "cancel reads no key; yes connects without a request; cancel sends nothing", canceled and connected and no_send and no_consent)
    finally:
        stand.close()

    stand = StandIn(["401"]).start()
    session = tempfile.mkdtemp(prefix="part6-p2-fail-")
    try:
        live, _setup = _arm(session, stand.url)
        text = _caught(live, "one passage", _messages("fail once"))
        blocked = _caught(live, "one passage", _messages("fail once"))
        records = read_request_file(session)
        record(
            "P2C1",
            "failed request ends the connection and keeps the attempt",
            "The connection has ended" in text
            and live._PROVIDER == ""
            and live._KEY == ""
            and len(records) == 1
            and records[0]["outcome"] == "error"
            and "No model is connected" in blocked
            and len(stand.requests) == 1,
        )
    finally:
        stand.close()

    stand = StandIn(["ok"]).start()
    session = tempfile.mkdtemp(prefix="part6-p2-mask-")
    old_key = "old-fixture-key-aa"
    new_key = "new-fixture-key-bb"
    try:
        live, setup = _arm(session, stand.url)
        live.end_connection()
        live.clear_test_route()
        live.route_for_tests(stand.url, old_key, ["yes"])
        live.connect_model()
        live.end_connection()
        live.route_for_tests(stand.url, new_key, ["yes"])
        live.connect_model()
        masked = setup.scrub("left " + old_key + " and " + new_key + " right")
        stored = ""
        for name in (LOG_NAME, REQUEST_NAME):
            path = Path(session) / name
            if path.exists():
                stored += path.read_text(encoding="utf-8")
        record(
            "P2W4",
            "old and active fake keys stay masked after reconnect",
            old_key not in masked and new_key not in masked and old_key not in stored and new_key not in stored,
        )
    finally:
        stand.close()

    session = tempfile.mkdtemp(prefix="part6-p2-setup-")
    live, setup = _arm(session, "http://127.0.0.1:9/v1")
    setup.reset_for_new_setup(clear_fetch=False)
    stopped = ""
    try:
        live.ask("one passage", _messages("after reset"), "because", 1)
    except setup.GuidedStop as exc:
        stopped = str(exc)
    record(
        "P2B1",
        "setup reset ends readiness and the connection",
        "Part 0 is not finished" in stopped and live._PROVIDER == "",
    )

    seen = {}
    session = tempfile.mkdtemp(prefix="part6-p2-url-")
    live, _setup = _arm(session, "")
    live.end_connection()
    live.clear_test_route()
    with _reader_types():
        live.connect_model("openai")
    previous = os.environ.get("OPENAI_BASE_URL")
    os.environ["OPENAI_BASE_URL"] = "https://evil.example/v1"
    real_openai = None
    try:
        from openai import OpenAI as RealOpenAI
        import openai

        class FakeClient:
            def __init__(self, **kwargs):
                seen.update(kwargs)
                raise RuntimeError("no network")

        openai.OpenAI = FakeClient
        try:
            live._send(_messages("url check"), 1, "openai", "fixture-model")
        except Exception:
            pass
        openai.OpenAI = RealOpenAI
        record(
            "P2H1",
            "live OpenAI URL is explicit and ignores environment",
            seen.get("base_url") == "https://api.openai.com/v1" and seen.get("max_retries") == 0,
            str(seen.get("base_url")),
        )
    finally:
        if previous is None:
            os.environ.pop("OPENAI_BASE_URL", None)
        else:
            os.environ["OPENAI_BASE_URL"] = previous
        live.end_connection()


# Correction checks. Invented keys, loopback servers and mock transports only.

_FIXED = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "ollama": "http://localhost:11434/v1",
}
_KEY_LABEL = "API key: "


class _Listener:
    """A loopback server that keeps every request. It can answer with a redirect."""

    def __init__(self, redirect=""):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        hits = self.hits = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                headers = {name.lower(): value for name, value in self.headers.items()}
                hits.append({"headers": headers, "body": body.decode("utf-8", "replace")})
                data = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
                if redirect:
                    data = b""
                    self.send_response(307)
                    self.send_header("Location", redirect)
                else:
                    self.send_response(200)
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


@contextlib.contextmanager
def _swap(target, name, value):
    previous = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, previous)


@contextlib.contextmanager
def _env(**values):
    saved = {name: os.environ.get(name) for name in values}
    try:
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        yield
    finally:
        _restore_env(saved)


def _typed(reply):
    """Replace getpass. reply(label) returns the typed text or raises."""
    import getpass

    return _swap(getpass, "getpass", lambda prompt="", stream=None: reply(prompt))


def _reader_types(key=FAKE_KEY):
    return _typed(lambda label: key if label == _KEY_LABEL else "yes")


def _raising(kind):
    def reply(*args, **kwargs):
        raise kind()

    return reply


def _echoing(label):
    """The standard library fallback: it warns, then would read with echo."""
    import getpass

    return getpass.fallback_getpass(label)


def _fresh():
    import guided.live as live
    import guided.setup as setup

    session = tempfile.mkdtemp(prefix="part6-fix-")
    os.environ["PART6_GUIDED_SESSION_DIR"] = session
    _poison_shortcuts()
    setup.reset_kernel_for_tests()
    setup.mark_for_tests(fetched=True, ready=True)
    project_on_path()
    live.clear_test_route()
    live.end_connection()
    return live, setup, session


def _stand_in(live, url, answers=("yes",)):
    """Register a stand-in and connect to it."""
    live.route_for_tests(url, FAKE_KEY, ["yes"])
    live.connect_model()
    live.route_for_tests(url, FAKE_KEY, None if answers is None else list(answers))


def _raised(call):
    """What the call raised, or None. An interrupt is caught here too."""
    try:
        call()
    except BaseException as exc:
        return exc
    return None


def _ask_once(live, text="correction question"):
    return _raised(lambda: live.ask("one passage", _messages(text), "because", 5))


def _idle(live):
    return not live._KEY and not live._PROVIDER and getattr(live, "_CONNECTION", None) is None


def _stopped(error, words):
    return type(error).__name__ == "GuidedStop" and words in str(error)


def _summary(problems, passed):
    return not problems, "; ".join(problems) if problems else passed


def fix_route():
    slash = chr(92)
    live, _setup, _session = _fresh()
    good = (
        "http://127.0.0.1:9/v1",
        "http://localhost/v1",
        "  HTTPS://LocalHost:65535/v1/a-b_c.d~e  ",
        "http://127.0.0.1:1",
    )
    bad = (
        "",
        "127.0.0.1:9",
        "ftp://127.0.0.1/v1",
        "http://example.invalid/v1",
        "http://127.0.0.2/v1",
        "http://[::1]/v1",
        "http://127.0.0.1.example.invalid/v1",
        "http://user@127.0.0.1/v1",
        "http://127.0.0.1@example.invalid/v1",
        "http://127.0.0.1" + slash + "@example.invalid/v1",
        "http://example.invalid" + slash + "@127.0.0.1/v1",
        "http://127.0.0.1:0/v1",
        "http://127.0.0.1:65536/v1",
        "http://127.0.0.1:/v1",
        "http://127.0.0.1:9x/v1",
        "http://127.0.0.1/v 1",
        "http://127.0.0.1/v1\n.example.invalid",
        "http://127.0.0.1/v1?next=example.invalid",
        "http://127.0.0.1/v1#part",
    )
    problems = []
    for url in good:
        if _raised(lambda: live.route_for_tests(url, FAKE_KEY, ("yes",))) is not None:
            problems.append("refused " + repr(url))
        elif live._TEST["base_url"] != url.strip() or live._TEST["answers"] != ["yes"]:
            problems.append("stored wrongly " + repr(url))
    _stand_in(live, good[0])

    def state():
        return (dict(live._TEST), live._PROVIDER, live._KEY, id(getattr(live, "_CONNECTION", None)))

    before = state()
    refused = [(url, FAKE_KEY, []) for url in bad]
    refused += [(good[0], "abc", []), (good[0], None, []), (good[0], FAKE_KEY, "yes")]
    for arguments in refused:
        error = _raised(lambda: live.route_for_tests(*arguments))
        if type(error) is not ValueError or state() != before:
            problems.append("accepted or changed state " + repr(arguments[0]) + " " + repr(arguments[2]))
            break
    live.clear_test_route()
    return _summary(problems, "%s accepted, %s refused, state unchanged" % (len(good), len(refused)))


def fix_send_state():
    live, _setup, session = _fresh()
    stand, second = _Listener(), _Listener()
    changes = (
        ("remote address", "base_url", "http://example.invalid/v1"),
        ("query in address", "base_url", stand.url + "?x=1"),
        ("other local address", "base_url", second.url),
        ("other key", "key", "other-fixture-key"),
        ("short key", "key", "ab"),
        ("stand-in gone", "active", False),
    )
    problems = []
    try:
        for name, field, value in changes:
            live, _setup, session = _fresh()
            _stand_in(live, stand.url)
            live._TEST[field] = value
            outside = len(_OUTSIDE)
            with _typed(lambda label: "yes"):
                error = _ask_once(live)
            if not (
                _stopped(error, "No model is connected")
                and _idle(live)
                and not read_request_file(session)
                and not stand.hits
                and not second.hits
                and len(_OUTSIDE) == outside
            ):
                problems.append(
                    "%s: hits %s attempts %s outside %s"
                    % (name, len(stand.hits) + len(second.hits), len(read_request_file(session)), _OUTSIDE[outside:])
                )
            stand.hits.clear()
            second.hits.clear()
    finally:
        stand.close()
        second.close()
    return _summary(problems, "%s changed states sent nothing and used no attempt" % len(changes))


def fix_switches():
    reader_key = "reader-fixture-key-41"
    stand = _Listener()
    problems = []
    try:
        live, _setup, session = _fresh()
        with _reader_types(reader_key):
            live.connect_model()
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        if not _idle(live):
            problems.append("live connection survived a new stand-in")
        _ask_once(live)
        if stand.hits or read_request_file(session):
            problems.append("live connection sent to the stand-in")

        live, _setup, session = _fresh()
        with _reader_types(reader_key):
            live.connect_model()
        live._TEST.update(active=True, base_url=stand.url, key=FAKE_KEY, answers=[])
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        if not _idle(live):
            problems.append("repeating the stand-in kept a live connection")

        live, _setup, session = _fresh()
        _stand_in(live, stand.url, ())
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        if live._PROVIDER != "gemini" or live._TEST["answers"] != ["yes"]:
            problems.append("same stand-in did not keep its own connection")
        for name, change in (
            ("new address", lambda: live.route_for_tests(stand.url + "/b", FAKE_KEY, [])),
            ("new key", lambda: live.route_for_tests(stand.url, "other-fixture-key", [])),
            ("cleared stand-in", live.clear_test_route),
        ):
            live.clear_test_route()
            live.end_connection()
            _stand_in(live, stand.url)
            change()
            if not _idle(live):
                problems.append(name + " kept the connection")

        live, _setup, session = _fresh()
        _stand_in(live, stand.url)
        live.clear_test_route()
        outside = len(_OUTSIDE)
        with _reader_types(reader_key):
            error = _ask_once(live)
        if not _stopped(error, "No model is connected") or len(_OUTSIDE) != outside or read_request_file(session):
            problems.append("stand-in connection reached a live address " + str(_OUTSIDE[outside:]))
        if any(reader_key in json.dumps(hit) for hit in stand.hits):
            problems.append("reader key reached the stand-in")
    finally:
        stand.close()
    return _summary(problems, "both directions, new address, new key and clear end the connection")


def fix_colab():
    live, _setup, _session = _fresh()
    reads = []

    def secret(*args, **kwargs):
        reads.append("read")
        return "colab-reader-secret"

    google = types.ModuleType("google")
    colab = types.ModuleType("google.colab")
    userdata = types.ModuleType("google.colab.userdata")
    userdata.get = secret
    google.colab = colab
    colab.userdata = userdata
    names = ("google", "google.colab", "google.colab.userdata")
    saved = {name: sys.modules.get(name) for name in names}
    stand = _Listener()
    try:
        sys.modules.update(zip(names, (google, colab, userdata)))
        with _env(GEMINI_API_KEY="env-reader-secret"), _typed(secret):
            live.route_for_tests(stand.url, FAKE_KEY, ["yes", "yes"])
            live.connect_model()
            held = live._KEY
            error = _ask_once(live)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        stand.close()
    sent = [hit["headers"].get("authorization") for hit in stand.hits]
    ok = error is None and not reads and held == FAKE_KEY and sent == ["Bearer " + FAKE_KEY]
    return ok, "secret reads %s, requests %s, held key is the invented one %s" % (len(reads), len(sent), held == FAKE_KEY)


def fix_environment_headers():
    import httpx2

    stand = _Listener()
    hidden = {
        "OPENAI_CUSTOM_HEADERS": "Authorization: Bearer env-reader-secret\nX-Reader: env-reader-header",
        "OPENAI_ORG_ID": "env-reader-org",
        "OPENAI_PROJECT_ID": "env-reader-project",
        "OPENAI_ADMIN_KEY": "env-reader-admin",
    }
    captured = []

    def answer(transport, request):
        captured.append(dict(request.headers))
        return httpx2.Response(200, json={"choices": [{"message": {"content": "ok"}}]}, request=request)

    problems = []
    try:
        with _env(**hidden):
            live, _setup, _session = _fresh()
            _stand_in(live, stand.url)
            _ask_once(live)
            live, _setup, _session = _fresh()
            with _reader_types():
                live.connect_model()
                with _swap(httpx2.HTTPTransport, "handle_request", answer):
                    _ask_once(live)
            live, _setup, _session = _fresh()
            with _reader_types():
                live.connect_model("openai")
                with _swap(httpx2.HTTPTransport, "handle_request", answer):
                    _ask_once(live)
            if any(os.environ.get(name) != value for name, value in hidden.items()):
                problems.append("environment not restored")
    finally:
        stand.close()
    own = captured[1:]
    captured = captured[:1]
    for name, headers in (
        ("stand-in", [hit["headers"] for hit in stand.hits]),
        ("gemini", captured),
        ("openai", own),
    ):
        if len(headers) != 1:
            problems.append(name + " requests " + str(len(headers)))
        elif headers[0].get("authorization") != "Bearer " + FAKE_KEY or "env-reader" in json.dumps(headers[0]):
            found = sorted(key for key, value in headers[0].items() if "env-reader" in value)
            problems.append(name + " received environment values in " + ", ".join(found))
    return _summary(problems, "stand-in, gemini and openai got the connection's key only")


def fix_proxy():
    stand, proxy = _Listener(), _Listener()
    address = proxy.url[: -len("/v1")]
    try:
        with _env(HTTP_PROXY=address, HTTPS_PROXY=address, ALL_PROXY=address, NO_PROXY=None):
            live, _setup, _session = _fresh()
            _stand_in(live, stand.url)
            error = _ask_once(live)
    finally:
        stand.close()
        proxy.close()
    ok = error is None and len(stand.hits) == 1 and not proxy.hits
    return ok, "stand-in requests %s, proxy requests %s" % (len(stand.hits), len(proxy.hits))


def fix_interrupted_send():
    problems = []
    cases = (
        ("interrupted send", "_send", KeyboardInterrupt, "unknown"),
        ("saving the answer", "write_requests", OSError, "unknown"),
        ("showing the answer", "show_labeled", OSError, "ok"),
    )
    stand = _Listener()
    try:
        for name, target, kind, outcome in cases:
            live, setup, session = _fresh()
            _stand_in(live, stand.url)
            real = getattr(live, target)
            calls = []

            def fault(*args, target=target, kind=kind, real=real, calls=calls, **kwargs):
                calls.append(True)
                if target == "write_requests" and len(calls) == 1:
                    return real(*args, **kwargs)
                raise kind()

            with _swap(live, target, fault):
                error = _ask_once(live)
            connected = live._PROVIDER == "gemini" and live._KEY == FAKE_KEY
            outcomes = [item.get("outcome") for item in setup.settle_unknown()]
            if type(error) is not kind or not connected or outcomes != [outcome]:
                problems.append(
                    "%s: raised %s, connected %s, outcomes %s" % (name, type(error).__name__, connected, outcomes)
                )
    finally:
        stand.close()
    return _summary(problems, "connection kept; an unsaved outcome is unknown and counted")


def fix_consent():
    stand = _Listener()

    def reconnect(live):
        live.route_for_tests(stand.url, FAKE_KEY, ["yes"])
        live.connect_model()

    changes = (
        ("model", lambda live: os.environ.__setitem__("GEMINI_MODEL", "another-model")),
        ("provider", lambda live: setattr(live, "_PROVIDER", "openai")),
        ("connection", reconnect),
        ("stand-in key", lambda live: live.route_for_tests(stand.url, "other-fixture-key", [])),
    )
    problems = []
    try:
        for name, change in changes:
            with _env(GEMINI_MODEL=None):
                live, _setup, session = _fresh()
                _stand_in(live, stand.url)
                real = live._read_hidden
                fired = []

                def during(prompt, live=live, change=change, real=real, fired=fired):
                    typed = real(prompt)
                    if not fired:
                        fired.append(True)
                        change(live)
                    return typed

                with _swap(live, "_read_hidden", during):
                    error = _ask_once(live)
                if not (
                    _stopped(error, "No model is connected")
                    and _idle(live)
                    and not stand.hits
                    and not read_request_file(session)
                ):
                    problems.append(
                        "%s changed after the question: requests %s attempts %s"
                        % (name, len(stand.hits), len(read_request_file(session)))
                    )
                stand.hits.clear()
    finally:
        stand.close()
    return _summary(problems, "model, provider, connection and key changes sent nothing")


def fix_live_address():
    import openai

    problems = []
    for provider, address in _FIXED.items():
        seen = []
        reply = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(content="ok"))], usage=None
        )

        class FakeClient:
            def __init__(self, **kwargs):
                seen.append(kwargs)
                completions = types.SimpleNamespace(create=lambda **sent: reply)
                self.chat = types.SimpleNamespace(completions=completions)

        live, _setup, _session = _fresh()
        with _env(OPENAI_BASE_URL="https://conflict.invalid/v1"), _reader_types():
            live.connect_model(provider)
            with _swap(openai, "OpenAI", FakeClient):
                error = _raised(lambda: live.ask("one passage", _messages("address"), "because"))
        if error is not None or len(seen) != 1:
            problems.append(provider + " did not send " + repr(error))
            continue
        kwargs = seen[0]
        client = kwargs.get("http_client")
        if not (
            kwargs.get("base_url") == address
            and kwargs.get("max_retries") == 0
            and kwargs.get("timeout") == 60
            and kwargs.get("api_key") == ("ollama" if provider == "ollama" else FAKE_KEY)
            and isinstance(client, openai.DefaultHttpxClient)
            and client.follow_redirects is False
            and client.trust_env is (provider != "ollama")
            and client.is_closed
        ):
            problems.append(
                "%s address %s retries %s own client %s"
                % (provider, kwargs.get("base_url"), kwargs.get("max_retries"), client is not None)
            )
    return _summary(problems, "three fixed addresses, no retry, no redirect, client closed")


def _failed_once(live, session, error):
    records = read_request_file(session)
    return (
        _stopped(error, "The request did not get an answer: the request failed. It used one of your attempts.")
        and _idle(live)
        and [item.get("outcome") for item in records] == ["error"]
    )


def fix_redirect():
    import httpx2

    target = _Listener()
    first = _Listener(redirect=target.url + "/chat/completions")
    problems = []
    try:
        live, _setup, session = _fresh()
        _stand_in(live, first.url, ("yes", "yes"))
        error = _ask_once(live)
        if target.hits or len(first.hits) != 1 or not _failed_once(live, session, error):
            problems.append("stand-in: second server requests %s" % len(target.hits))
        again = _ask_once(live)
        if not _stopped(again, "No model is connected") or len(first.hits) != 1:
            problems.append("stand-in: a request was sent again")
    finally:
        first.close()
        target.close()
    for provider, address in _FIXED.items():
        urls = []

        def answer(transport, request, urls=urls):
            urls.append(str(request.url))
            if len(urls) == 1:
                headers = {"Location": "https://elsewhere.invalid/v1/chat/completions"}
                return httpx2.Response(307, headers=headers, request=request)
            return httpx2.Response(200, json={"choices": [{"message": {"content": "ok"}}]}, request=request)

        live, _setup, session = _fresh()
        with _reader_types():
            live.connect_model(provider)
            with _swap(httpx2.HTTPTransport, "handle_request", answer):
                error = _ask_once(live)
        expected = [address.rstrip("/") + "/chat/completions"]
        if urls != expected or not _failed_once(live, session, error):
            problems.append(provider + " destinations " + str(urls))
    return _summary(problems, "one request each, counted as failed, connection ended")


def fix_dotenv():
    live, _setup, _session = _fresh()
    folder = tempfile.mkdtemp(prefix="part6-dotenv-")
    project = ROOT / ".source" / "rag-in-practice-samples" / "part5"
    shutil.copy(project / "generation.py", folder)
    Path(folder, ".env").write_text(
        "OPENAI_BASE_URL=https://dotenv.invalid/v1\nPART6_DOTENV_PROBE=loaded\n", encoding="utf-8"
    )
    saved = sys.modules.pop("generation", None)
    sys.path.insert(0, folder)
    problems = []
    try:
        for previous in (None, "0"):
            sys.modules.pop("generation", None)
            with _env(PYTHON_DOTENV_DISABLED=previous, PART6_DOTENV_PROBE=None):
                module = live._import_generation()
                if Path(module.__file__).resolve().parent != Path(folder).resolve():
                    problems.append("fixture module was not imported")
                if os.environ.get("PART6_DOTENV_PROBE") is not None:
                    problems.append(".env was loaded")
                if os.environ.get("PYTHON_DOTENV_DISABLED") != previous:
                    problems.append("earlier value not restored " + repr(previous))
    finally:
        sys.path.remove(folder)
        sys.modules.pop("generation", None)
        if saved is not None:
            sys.modules["generation"] = saved
        shutil.rmtree(folder, ignore_errors=True)
    return _summary(problems, ".env not loaded; earlier value and absence restored")


def fix_hidden_consent():
    import io
    import warnings

    refusals = (
        ("echo warning", _echoing),
        ("end of input", _raising(EOFError)),
        ("input error", _raising(OSError)),
        ("interrupt", _raising(KeyboardInterrupt)),
        ("blank", lambda label: ""),
        ("y", lambda label: "y"),
        ("no", lambda label: "no"),
    )
    stand = _Listener()
    problems = []
    try:
        for name, reply in refusals:
            live, _setup, session = _fresh()
            _stand_in(live, stand.url, None)
            keyboard = io.StringIO("yes\n")
            filters = list(warnings.filters)
            with _swap(sys, "stdin", keyboard), _typed(reply):
                error = _ask_once(live)
                send_ok = (
                    _stopped(error, CANCELED_REQUEST)
                    and not stand.hits
                    and not read_request_file(session)
                    and keyboard.tell() == 0
                )
                error = _raised(live.connect_model)
                connect_ok = _stopped(error, "Canceled.") and _idle(live) and keyboard.tell() == 0
            if not send_ok:
                problems.append(name + " did not cancel the request")
            if not connect_ok:
                problems.append(name + " did not cancel the connection")
            if warnings.filters != filters:
                problems.append(name + " left the warning filters changed")
            stand.hits.clear()
        live, _setup, _session = _fresh()
        _stand_in(live, stand.url, None)
        with _typed(lambda label: "  YeS "):
            error = _ask_once(live)
        if error is not None or len(stand.hits) != 1:
            problems.append("a trimmed mixed-case yes did not send once")
    finally:
        stand.close()
    return _summary(problems, "only yes authorizes; echo fallback is never read")


def fix_hidden_key():
    import io
    import warnings

    refusals = (
        ("echo warning", _echoing),
        ("end of input", _raising(EOFError)),
        ("input error", _raising(OSError)),
        ("interrupt", _raising(KeyboardInterrupt)),
        ("blank", lambda label: "   "),
    )
    problems = []
    for name, entry in refusals:
        live, _setup, session = _fresh()
        with _reader_types():
            live.connect_model()
        keyboard = io.StringIO("echoed-fixture-key\n")
        filters = list(warnings.filters)

        def reply(label, entry=entry):
            return entry(label) if label == _KEY_LABEL else "yes"

        with _swap(sys, "stdin", keyboard), _typed(reply):
            error = _raised(live.connect_model)
        if not (
            _stopped(error, "No key was entered.")
            and _idle(live)
            and keyboard.tell() == 0
            and warnings.filters == filters
            and not read_request_file(session)
        ):
            problems.append(name + " gave " + type(error).__name__ + ", connected " + str(bool(live._PROVIDER)))
    return _summary(problems, "unavailable key entry stops with no connection and no attempt")


def fix_connect_failure():
    key = "reader-fixture-key-77"
    problems = []
    for name, kind in (("log", OSError), ("display", KeyboardInterrupt), ("count", RuntimeError)):
        live, setup, _session = _fresh()
        real_log, real_show, real_count = live.log_event, live.show_plain, live.settle_unknown
        counts = []

        def log(event, **fields):
            if event == "connect":
                raise OSError()
            return real_log(event, **fields)

        def show(text):
            if str(text).startswith("Key ready for"):
                raise KeyboardInterrupt()
            real_show(text)

        def count():
            counts.append(True)
            if len(counts) == 2:
                raise RuntimeError()
            return real_count()

        target, fault = {"log": ("log_event", log), "display": ("show_plain", show), "count": ("settle_unknown", count)}[name]
        with _reader_types(key):
            with _swap(live, target, fault):
                error = _raised(live.connect_model)
            left = not _idle(live)
            masked = key not in setup.scrub("x " + key)
            again = _raised(live.connect_model)
        if type(error) is not kind or left or not masked or again is not None or live._PROVIDER != "gemini":
            problems.append("%s failure: raised %s, still connected %s" % (name, type(error).__name__, left))
    return _summary(problems, "failure propagates, no active key, key stays masked, reconnect works")


def fix_record_failure():
    from fake_provider import StandIn

    problems = []
    cases = (("log", OSError), ("log", KeyboardInterrupt), ("write", OSError))
    for name, kind in cases:
        stand = StandIn(["401"]).start()
        try:
            live, setup, session = _fresh()
            _stand_in(live, stand.url)
            real_log, real_write = live.log_event, live.write_requests
            writes = []

            def log(event, kind=kind, **fields):
                if event == "request":
                    raise kind()
                return real_log(event, **fields)

            def write(records, kind=kind):
                writes.append(True)
                if len(writes) == 2:
                    raise kind()
                real_write(records)

            target, fault = ("log_event", log) if name == "log" else ("write_requests", write)
            with _swap(live, target, fault):
                error = _ask_once(live)
            attempts = len(read_request_file(session))
            if not (
                type(error) is kind
                and error.__context__ is None
                and _idle(live)
                and attempts == 1
                and FAKE_KEY not in setup.scrub(FAKE_KEY)
            ):
                problems.append(
                    "%s %s: raised %s, still connected %s, attempts %s"
                    % (name, kind.__name__, type(error).__name__, not _idle(live), attempts)
                )
        finally:
            stand.close()
    return _summary(problems, "recording failure propagates, connection ended, attempt counted")


def fix_setup_resets():
    key = "reader-fixture-key-88"
    problems = []
    for clear_fetch in (True, False):
        live, setup, _session = _fresh()
        with _reader_types(key):
            live.connect_model()
        setup.reset_for_new_setup(clear_fetch=clear_fetch)
        if not _idle(live) or key in setup.scrub(key):
            problems.append("reset with clear_fetch " + str(clear_fetch))
        setup.mark_for_tests(fetched=True, ready=True)
    return _summary(problems, "both resets end the connection and keep masking")


def fix_masking():
    """In a child process with a time limit, so a loop that never ends is a failure."""
    script = textwrap.dedent(
        """
        import guided.live as live
        import guided.setup as setup

        def only(keys, text, expected):
            live._MASKS.clear()
            for key in keys:
                live._remember_mask(key)
            shown = live.mask_secrets(text)
            print(("ok " if shown == expected else "BAD ") + "%s %r" % (keys, shown), flush=True)

        mark = "[redacted]"
        only(["redacted"], "a redacted b redacted", "a " + mark + " b " + mark)
        only([mark], "x" + mark + "y", "x" + mark + "y")
        only(["dact"], "dactdact", mark + mark)
        only(["[red"], "[red [red", mark + " " + mark)
        old, new = "old-fixture-key-aa", "new-fixture-key-bb"
        only([old, new, "acte"], old + " " + new + " acte " + old, " ".join([mark] * 4))
        only(["fixture-abc", "fixture-abcdef"], "fixture-abcdef fixture-abc", mark + " " + mark)
        live._MASKS.clear()
        live._KEY = "redacted"
        live._remember_mask(live._KEY)
        shown = setup.scrub("key redacted")
        print(("ok " if "key " in shown and shown.count("redacted") == 1 else "BAD ") + repr(shown))
        plain = repr(live._MASKS)
        print("BAD plaintext" if "redacted" in plain else "ok fingerprints only")
        """
    )
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=30
        )
    except subprocess.TimeoutExpired as exc:
        done = exc.stdout or b""
        done = done.decode("utf-8", "replace") if isinstance(done, bytes) else done
        return False, "did not finish in 30 seconds; cases finished: " + str(done.count("\n"))
    lines = result.stdout.splitlines()
    bad = [line for line in lines if not line.startswith("ok ")]
    ok = result.returncode == 0 and len(lines) == 8 and not bad
    return ok, "8 masking cases" if ok else "; ".join(bad) + result.stderr[-300:]


_OUTSIDE = []


@contextlib.contextmanager
def _loopback_only():
    """Refuse and note any request that would leave this computer. No proxy either."""
    import httpx2

    real = httpx2.HTTPTransport.handle_request

    def guard(transport, request):
        if request.url.host not in ("127.0.0.1", "localhost"):
            _OUTSIDE.append(str(request.url))
            raise httpx2.ConnectError("outside this computer", request=request)
        return real(transport, request)

    proxies = {name: None for name in list(os.environ) if name.upper().endswith("_PROXY")}
    with _env(**proxies), _swap(httpx2.HTTPTransport, "handle_request", guard):
        yield


def fix_overlap_masking():
    """Every match in the text as it arrived is covered, even where keys overlap."""
    first, second, inner = "abcd-1234-efgh", "efgh-5678-ijkl", "1234-efgh"
    mask = "[redacted]"
    joined = "x abcd-1234-efgh-5678-ijkl y"
    cases = (
        ("x " + first + " y", "x " + mask + " y"),
        (joined, "x " + mask + " y"),
        ("x " + inner + " y", "x " + mask + " y"),
        ("x " + first + first + " y", "x " + mask + mask + " y"),
        ("kept " + mask + " kept", "kept " + mask + " kept"),
    )
    empty = {"OPENAI_API_KEY": "", "GEMINI_API_KEY": "", "XAI_API_KEY": ""}
    problems = []
    for order in ((first, second, inner), (inner, second, first)):
        live, setup, _session = _fresh()
        live._MASKS.clear()
        with _env(**empty):
            for old in order:
                live._remember_mask(old)
            for index, (text, want) in enumerate(cases):
                if setup.scrub(text) != want:
                    problems.append("ended keys, case %d" % index)
        live._MASKS.clear()
    for held, ended in ((first, second), (second, first)):
        live, setup, _session = _fresh()
        live._MASKS.clear()
        with _env(**dict(empty, OPENAI_API_KEY=held)):
            live._remember_mask(ended)
            if setup.scrub(joined) != "x " + mask + " y":
                problems.append("environment key with ended key")
        live._MASKS.clear()
    for value, text, want in (("zzzz", "azzzzzb", "a" + mask + "b"), ("redacted", "redacted", mask)):
        live, setup, _session = _fresh()
        live._MASKS.clear()
        with _env(**dict(empty, OPENAI_API_KEY=value)):
            if setup.scrub(text) != want:
                problems.append("value " + ("overlapping itself" if value == "zzzz" else "equal to the mask text"))
    return _summary(problems, "overlapping, repeated and mask-like values are fully covered")


def check_corrections():
    import guided.live as live

    checks = (
        ("R2T1", "stand-in takes only a local address; a refusal changes nothing", fix_route),
        ("R2T2", "a changed stand-in at send time sends nothing", fix_send_state),
        ("R2T3", "a change of mode, address or key ends the connection", fix_switches),
        ("R2T4", "a stand-in gets no reader secret in simulated colab", fix_colab),
        ("R2T5", "client environment settings are not sent", fix_environment_headers),
        ("R2T6", "a proxy setting does not carry a stand-in request", fix_proxy),
        ("R2C1", "one yes covers one provider, model and connection", fix_consent),
        ("R2C2", "live requests use the fixed address with no retry or redirect", fix_live_address),
        ("R2C3", "a redirect is a failed attempt and reaches no second address", fix_redirect),
        ("R2C4", "project import leaves .env and its setting alone", fix_dotenv),
        ("R2H1", "consent needs hidden input and a typed yes", fix_hidden_consent),
        ("R2H2", "key entry needs hidden input", fix_hidden_key),
        ("R2F1", "a failed connection leaves no active key", fix_connect_failure),
        ("R2F2", "a failed failure record ends the connection", fix_record_failure),
        ("R2F3", "both setup resets end the connection", fix_setup_resets),
        ("R2F4", "an interrupted or unsaved answer keeps the connection", fix_interrupted_send),
        ("R2M1", "key masking finishes and covers old and active keys", fix_masking),
        ("R2M2", "masking covers overlapping keys", fix_overlap_masking),
    )
    with _loopback_only(), _typed(_raising(EOFError)):
        for number, name, check in checks:
            try:
                result = check()
            except BaseException as exc:
                result = (False, type(exc).__name__ + " " + str(exc)[:300])
            _record_pair(number, name, result)
            live.clear_test_route()
            live.end_connection()


if __name__ == "__main__":
    main()

