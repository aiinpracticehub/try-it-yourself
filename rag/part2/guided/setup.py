# AI in Practice Hub | https://aiinpracticehub.com
"""Find the project, install its packages, and stop a cell cleanly."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
import warnings
from datetime import datetime, timedelta
from pathlib import Path

SOURCE_REPO = "https://github.com/gursharanmakol/rag-in-practice-samples.git"
SOURCE_COMMIT = "9414fbb73268202b47728687d9c79fa15093ed79"
PROJECT_NAME = "rag-in-practice-samples"

# Colab already has NumPy. This one combination is kept as it is, with no restart.
# Any other version, and every local computer, uses the project's pinned NumPy.
_COLAB_TESTED = {"python": "3.13.18", "numpy": "2.4.6", "tokenizers": "0.23.3"}
_RESTART_COLAB = (
    "**Nothing went wrong.** Colab already loaded a different version of NumPy, the library "
    "this exercise uses for calculations. A restart lets Colab use the version the exercise "
    "needs.\n\n"
    "1. Save any work you want to keep.\n"
    "2. Choose **Runtime → Restart session**.\n"
    "3. When Colab reconnects, run **Step 0.1: Get the project** again.\n"
    "4. Run **Step 0.2: Install the four packages** again.\n"
    "5. Look for **Ready**.\n\n"
    "If Colab asks you to restart again, stop and keep the message."
)
_RESTART_HERE = (
    "**Nothing went wrong.** This kernel loaded a different version of NumPy than this "
    "exercise needs. Restart the kernel, then run Steps 0.1 and 0.2 again."
)
_INSTALL_STOP = (
    "The install did not finish. Check your internet connection. Then run Step 0.2 again."
)

_fetched = False
_ready = False
# The NumPy version Step 0.2 ended with. Later cells hold to it.
_numpy_in_use = None
_part5_on_path = False
_SESSION_ID = None
_SESSION_FOR = None

# Standard v1.9 defaults. A restart continues the session only inside this window.
_RESTART_WINDOW = timedelta(minutes=30)

# Printed only by show_details(), and always as its last line.
CONTACT_LINE = (
    "Still stuck? Write to hello@aiinpracticehub.com. "
    "Please leave out API keys, passwords and other private details."
)
_STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}


class GuidedStop(Exception):
    """End a cell with one message and no traceback."""

    def _render_traceback_(self):
        return [str(self)]


def in_colab():
    return "google.colab" in sys.modules


def exercise_dir():
    return Path(__file__).resolve().parent.parent


def project_dir():
    return exercise_dir() / ".source" / PROJECT_NAME


def session_dir():
    override = os.environ.get("PART2_GUIDED_SESSION_DIR", "").strip()
    if override:
        folder = Path(override)
    elif in_colab():
        folder = Path("/content/part2_session")
    else:
        folder = exercise_dir() / ".session"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _in_notebook():
    """True when a kernel can draw the colored block. A plain interpreter cannot."""
    try:
        from IPython import get_ipython
    except Exception:
        return False
    return get_ipython() is not None


def stop(kind, text, detail=None):
    # In a notebook the block carries the message and the stop line names
    # its kind. Outside IPython the stop line is the whole labeled message.
    text = scrub(text)
    if kind == "problem":
        shown = text.rstrip()
        if "show_details()" not in shown:
            shown += " For the technical detail, run show_details()."
        logged = scrub(detail if detail else shown)
        log_event("problem", message=shown, detail=logged)
        if _in_notebook():
            show_block("problem", shown)
            raise GuidedStop(_STOP_LINE["problem"])
        raise GuidedStop("Problem: " + shown)
    if kind in _BLOCK:
        if _in_notebook():
            show_block(kind, text)
            raise GuidedStop(_STOP_LINE[kind])
        raise GuidedStop(_BLOCK[kind][1] + ": " + text)
    show_plain(text)
    raise GuidedStop(text)


def show_plain(text):
    print(scrub(text))


def show_markdown(text):
    text = scrub(text)
    try:
        from IPython.display import Markdown, display
    except Exception:
        print(text)
        return
    display(Markdown(text))


# One meaning each: Note, Your turn, Problem. Success has no color.
_BLOCK = {
    "note": ("#B7791F", "Note"),
    "next": ("#7F77DD", "Your turn"),
    "problem": ("#E8593C", "Problem"),
}


def _secrets():
    found = []
    for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY"):
        secret = os.environ.get(name, "")
        if len(secret) >= 4:
            found.append(secret)
    try:
        from guided import live as live_mod

        held = live_mod.current_secret() if hasattr(live_mod, "current_secret") else ""
        if len(held) >= 4:
            found.append(held)
        test = getattr(live_mod, "_TEST", None)
        if isinstance(test, dict):
            invented = str(test.get("key") or "")
            if len(invented) >= 4:
                found.append(invented)
    except Exception:
        pass
    return found


def redact_spans(text, spans):
    """Mask every matched region of the text as it arrived. Overlaps become one mask."""
    pieces = []
    done = 0
    for start, end in sorted(spans):
        if start >= done:
            pieces.append(text[done:start])
            pieces.append("[redacted]")
        done = max(done, end)
    pieces.append(text[done:])
    return "".join(pieces)


def _spans(text, secret):
    """Every place this value appears, including places that overlap."""
    found = []
    start = text.find(secret)
    while start >= 0:
        found.append((start, start + len(secret)))
        start = text.find(secret, start + 1)
    return found


def scrub(text):
    """Drop key values before anything is shown or written."""
    cleaned = str(text or "")
    spans = []
    for secret in _secrets():
        spans.extend(_spans(cleaned, secret))
    try:
        from guided import live as live_mod

        finder = getattr(live_mod, "old_secret_spans", None)
        if callable(finder):
            spans.extend(finder(cleaned))
    except Exception:
        pass
    return redact_spans(cleaned, spans)


def begin_part0():
    """End readiness and any connection before Step 0.1 continues."""
    global _fetched, _ready
    _fetched = False
    _ready = False
    try:
        from guided import live as live_mod

        if hasattr(live_mod, "end_connection"):
            live_mod.end_connection()
    except Exception:
        pass


def begin_install():
    """End readiness and any connection before Step 0.2 continues."""
    global _ready
    _ready = False
    try:
        from guided import live as live_mod

        if hasattr(live_mod, "end_connection"):
            live_mod.end_connection()
    except Exception:
        pass


def scrub_value(value):
    """Scrub every string in a log or request record. Other types stay as they are."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [scrub_value(item) for item in value]
    if isinstance(value, dict):
        return {key: scrub_value(item) for key, item in value.items()}
    return value


def show_block(kind, text):
    """Thin left border plus the word label. The words still carry the meaning."""
    color, label = _BLOCK[kind]
    show_markdown(
        '<div style="border-left: 4px solid '
        + color
        + '; padding-left: 12px;">\n\n**'
        + label
        + ":** "
        + text
        + "\n\n</div>"
    )


_LITERAL_STYLE = (
    "white-space: pre-wrap; overflow-wrap: anywhere; word-break: normal; font-family: inherit; margin: 0;"
)


def _visible(text):
    """Keep new lines and tabs. Show other control characters as symbols."""
    text = text.replace(chr(13) + "\n", "\n").replace(chr(13), "\n")
    table = {code: 0x2400 + code for code in range(32) if code not in (9, 10)}
    table.update({code: 0xFFFD for code in range(127, 160)})
    return text.translate(table)


def show_labeled(label, body, note=""):
    """Show one bold label, a short note beside it, and the body as literal text.

    Keys are masked first, in the text as it arrived. Only then is it escaped, so
    nothing in the body becomes a link, an image or formatting. The caller's
    strings are not changed. This makes one output and returns nothing.
    """
    import html

    label, body, note = (_visible(scrub(part)) for part in (label, body, note))
    heading = label + (" " + note if note else "")
    plain = heading + "\n\n" + body
    if not _in_notebook():
        print(plain)
        return
    from IPython.display import display

    # A browser drops one new line right after <pre>, so the body keeps its own.
    shown = (
        '<div class="tex2jax_ignore mathjax_ignore"><p><strong>'
        + html.escape(label)
        + "</strong>"
        + html.escape(" " + note if note else "")
        + '</p><pre style="'
        + _LITERAL_STYLE
        + '">\n'
        + html.escape(body)
        + "</pre></div>"
    )
    display({"text/html": shown, "text/plain": plain}, raw=True)


def show_details():
    """Technical detail of the last Problem in this session. Never a key."""
    session = current_session_id()
    for event in reversed(read_events()):
        if event.get("event") == "problem" and event.get("session") == session:
            show_plain(scrub(event.get("detail") or ""))
            show_plain(CONTACT_LINE)
            return
    show_plain("No problem has been recorded in this session.")
    show_plain(CONTACT_LINE)


def current_session_id():
    """Id for this kernel.

    A new process starts a new id. The one Part 0 restart is the exception,
    and only when that restart request is less than 30 minutes old. After
    30 minutes the new kernel is a new session. Running Step 0.1 again in
    the same process does not pick a new id. Events and request records
    written before ids existed have none, and they stay in an earlier session.
    """
    global _SESSION_ID, _SESSION_FOR
    folder = str(session_dir())
    if _SESSION_ID is None or _SESSION_FOR != folder:
        _SESSION_FOR = folder
        _SESSION_ID = _resolve_session()
    return _SESSION_ID


def _restart_still_open(event):
    """The Part 0 restart continues this session only for 30 minutes."""
    if event.get("event") != "restart_needed" or not event.get("session"):
        return False
    stamp = event.get("time")
    if not stamp:
        return False
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return datetime.now() - when < _RESTART_WINDOW


def _resolve_session():
    events = read_events()
    if events and _restart_still_open(events[-1]):
        return events[-1]["session"]
    return uuid.uuid4().hex


def reset_kernel_for_tests():
    """Simulate a new kernel. The notebook never calls this."""
    global _SESSION_ID, _SESSION_FOR
    _SESSION_ID = None
    _SESSION_FOR = None


def log_event(kind, **fields):
    path = session_dir() / "part2_pilot_log.json"
    events = []
    if path.exists():
        events = json.loads(path.read_text(encoding="utf-8"))
    event = {
        "event": kind,
        "time": datetime.now().isoformat(timespec="seconds"),
        "session": current_session_id(),
    }
    event.update(scrub_value(fields))
    events.append(event)
    path.write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")
    return events


def read_events():
    path = session_dir() / "part2_pilot_log.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def request_path():
    return session_dir() / "part2_pilot_requests.json"


def read_requests():
    path = request_path()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def write_requests(records):
    request_path().write_text(json.dumps(scrub_value(records), indent=2) + "\n", encoding="utf-8")


def settle_unknown():
    """Mark a request that is still pending when a later call reads the file.

    The call that writes a pending record updates that same record before it
    returns. A later call is what finds the record still pending: the kernel
    ended, or the reader interrupted the cell. That outcome is unknown. It
    keeps its number and its place against the cap.
    """
    records = read_requests()
    changed = False
    for item in records:
        if item.get("outcome") == "pending":
            item["outcome"] = "unknown"
            changed = True
    if changed:
        write_requests(records)
    return records


def _run(args, cwd=None):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True)


def _git_ok():
    return shutil.which("git") is not None


def _quiet_hub():
    if "HF_HUB_VERBOSITY" not in os.environ:
        os.environ["HF_HUB_VERBOSITY"] = "error"
    warnings.filterwarnings(
        "ignore",
        message=r"^unauthenticated requests to the HF Hub",
    )
    warnings.filterwarnings(
        "ignore",
        message=r"unauthenticated requests to the HF Hub",
    )
    warnings.filterwarnings("ignore", module=r"tqdm")


def _short_commit(folder):
    result = _run(["git", "-C", str(folder), "rev-parse", "--short", "HEAD"])
    if result.returncode != 0:
        return "unknown"
    return result.stdout.strip() or "unknown"


def get_project():
    global _fetched, _part5_on_path
    begin_part0()
    if sys.version_info < (3, 12):
        version = ".".join(str(part) for part in sys.version_info[:3])
        stop(
            "problem",
            "This exercise needs Python 3.12 or newer, and this is Python "
            + version
            + ". Install a newer Python and create the virtual environment again. "
            "Then run Step 0.1 again.",
        )
    if not _git_ok():
        stop(
            "problem",
            "Git is not installed, and it is needed to fetch the project. "
            "Install Git from git-scm.com. Then run Step 0.1 again.",
        )
    folder = project_dir()
    if not folder.exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        cloned = _run(["git", "clone", "--quiet", SOURCE_REPO, str(folder)])
        checked = None
        if cloned.returncode == 0:
            checked = _run(
                ["git", "-C", str(folder), "checkout", "--quiet", "--detach", SOURCE_COMMIT]
            )
        if cloned.returncode != 0 or checked is None or checked.returncode != 0:
            detail = (cloned.stderr or "") + "\n" + ("" if checked is None else (checked.stderr or ""))
            shutil.rmtree(folder, ignore_errors=True)
            stop(
                "problem",
                "The project could not be fetched from GitHub. "
                "Check your internet connection. Then run Step 0.1 again.",
                detail=detail.strip(),
            )
    head = _run(["git", "-C", str(folder), "rev-parse", "HEAD"])
    status = _run(["git", "-C", str(folder), "status", "--porcelain"])
    # A copy that was checked and is wrong is one result. A check that failed is another.
    changed = status.returncode == 0 and bool(status.stdout.strip())
    if head.returncode == 0 and (head.stdout.strip() != SOURCE_COMMIT or changed):
        stop(
            "problem",
            "The project folder "
            + str(folder)
            + " is not the expected copy. Rename or remove that folder. "
            "Then run Step 0.1 again.",
            detail=(head.stderr or "") + "\n" + (status.stdout or "") + (status.stderr or ""),
        )
    if head.returncode != 0 or status.returncode != 0:
        stop(
            "problem",
            "We couldn't check the project files in "
            + str(folder)
            + ". Leave the folder as it is and run Step 0.1 again. "
            "If the problem continues, keep this message and contact us.",
            detail="git rev-parse ended with code "
            + str(head.returncode)
            + ", git status with code "
            + str(status.returncode)
            + ".\n"
            + (head.stderr or "")
            + (status.stdout or "")
            + (status.stderr or ""),
        )
    part5 = str(folder / "part5")
    if not _part5_on_path:
        sys.path.insert(0, part5)
        _part5_on_path = True
    _quiet_hub()
    _fetched = True
    exercise_commit = _short_commit(exercise_dir())
    log_event(
        "setup",
        project_commit=SOURCE_COMMIT,
        exercise_commit=exercise_commit,
    )
    show_plain(
        "Project ready: rag-in-practice-samples at commit "
        + _short_commit(folder)
        + ", in "
        + str(folder)
        + "."
    )
    show_plain("This exercise: try-it-yourself at commit " + exercise_commit + ".")


def _requirements():
    path = project_dir() / "part5" / "requirements.txt"
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, version = line.split("==", 1)
        rows.append((name, version))
    return rows


def _installed_version(name):
    """The installed version, read without importing the package. None when unclear."""
    from importlib import invalidate_caches
    from importlib.metadata import distributions

    invalidate_caches()
    found = {item.version for item in distributions(name=name)}
    return found.pop() if len(found) == 1 else None


def _loaded_numpy():
    """The loaded NumPy version, or "" when none is loaded. NumPy is never imported here."""
    loaded = sys.modules.get("numpy")
    return "" if loaded is None else str(getattr(loaded, "__version__", "") or "unknown")


def _numpy_version():
    """The one NumPy version for this session: the tested Colab one, or the project's pin."""
    if in_colab() and _loaded_numpy() in ("", _COLAB_TESTED["numpy"]):
        now = {
            "python": ".".join(str(part) for part in sys.version_info[:3]),
            "numpy": _installed_version("numpy"),
            "tokenizers": _installed_version("tokenizers"),
        }
        if now == _COLAB_TESTED:
            return _COLAB_TESTED["numpy"]
    return dict(_requirements())["numpy"]


def _packages(numpy_version):
    """The project's packages, with the NumPy version this session uses."""
    return [
        (name, numpy_version if name == "numpy" else version)
        for name, version in _requirements()
    ]


def show_requirements():
    purposes = {
        "model2vec": "Runs the embedding model on this machine.",
        "numpy": "Holds the vectors and does the math.",
        "openai": "The client used only in Part 2, to call the model.",
        "python-dotenv": "Installed with the project. This exercise does not use it.",
    }
    lines = ["| Package | Version | Purpose |", "|---|---|---|"]
    for name, version in _packages(_numpy_version()):
        lines.append("| `" + name + "` | " + version + " | " + purposes[name] + " |")
    show_markdown("\n".join(lines))


def _installed_line():
    from importlib.metadata import version

    parts = []
    for name, _pinned in _requirements():
        parts.append(name + " " + version(name))
    return "Installed: " + ", ".join(parts) + "."


def install_requirements():
    global _ready, _numpy_in_use
    begin_install()
    if not _fetched:
        stop(
            "next",
            "Part 0 is not finished. Run Steps 0.1 and 0.2 until you see Ready, then run this cell again. For a live request, run Step 2.1 first.",
        )
    if not in_colab() and sys.prefix == sys.base_prefix:
        stop(
            "next",
            "Create and activate a virtual environment first. "
            "The steps are in rag/part2/README.md. Then run Steps 0.1 and 0.2 again.",
        )
    chosen = _numpy_version()
    kept = chosen != dict(_requirements())["numpy"]
    requirements = project_dir() / "part5" / "requirements.txt"
    limits = []
    with tempfile.TemporaryDirectory(prefix="guided-install-") as folder:
        if kept:
            # The project's own file stays as it is. Both installs are held to these versions.
            requirements = Path(folder) / "requirements.txt"
            requirements.write_text(
                "".join(name + "==" + version + "\n" for name, version in _packages(chosen)),
                encoding="utf-8",
            )
            held = Path(folder) / "constraints.txt"
            held.write_text(
                "numpy==" + chosen + "\ntokenizers==" + _COLAB_TESTED["tokenizers"] + "\n",
                encoding="utf-8",
            )
            limits = ["-c", str(held)]
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "-q",
                "--no-warn-conflicts",
                "--root-user-action=ignore",
                "-r",
                str(requirements),
                *limits,
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            tail = (result.stdout + "\n" + result.stderr).splitlines()[-20:]
            show_plain("\n".join(tail))
            log_event("install_failed")
            stop("problem", _INSTALL_STOP, detail="\n".join(tail))
        # model2vec 0.10.0 calls Tokenizer.get_vocab, which tokenizers 1.0 removed.
        second = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "tokenizers>=0.21,<1", *limits],
            capture_output=True,
            text=True,
        )
        if second.returncode != 0:
            tail = (second.stdout + "\n" + second.stderr).splitlines()[-20:]
            show_plain("\n".join(tail))
            stop("problem", _INSTALL_STOP, detail="\n".join(tail))
    installed = {name: _installed_version(name) for name in ("numpy", "tokenizers")}
    if installed["numpy"] != chosen or (kept and installed["tokenizers"] != _COLAB_TESTED["tokenizers"]):
        log_event("install_failed")
        stop(
            "problem",
            "The install finished, but a package version is not the one this exercise needs. "
            "Run Step 0.2 again. If the problem continues, keep this message and contact us.",
            detail="Expected NumPy "
            + chosen
            + (" and tokenizers " + _COLAB_TESTED["tokenizers"] if kept else "")
            + ". Installed now: "
            + str(installed)
            + ".",
        )
    show_plain(_installed_line())
    loaded = _loaded_numpy()
    if loaded and loaded != chosen:
        log_event("restart_needed", numpy=loaded)
        stop("next", _RESTART_COLAB if in_colab() else _RESTART_HERE)
    if not _fetched:
        stop(
            "next",
            "Part 0 is not finished. Run Steps 0.1 and 0.2 until you see Ready, then run this cell again. For a live request, run Step 2.1 first.",
        )
    _numpy_in_use = chosen
    _ready = True
    log_event("ready")
    if kept:
        show_markdown(
            "**NumPy "
            + chosen
            + " is already available in Colab. We tested this version with the exercise. "
            "You can continue without restarting.**"
        )
    show_plain("Ready. Continue with Part 1.")


def require_ready():
    if not _fetched or not _ready:
        stop(
            "next",
            "Part 0 is not finished. Run Steps 0.1 and 0.2 until you see Ready, then run this cell again. For a live request, run Step 2.1 first.",
        )
    chosen = _numpy_in_use or dict(_requirements())["numpy"]
    if _loaded_numpy() not in ("", chosen) or _installed_version("numpy") != chosen:
        stop(
            "next",
            "Part 0 is not finished. Run Steps 0.1 and 0.2 until you see Ready, then run this cell again. For a live request, run Step 2.1 first.",
        )


def mark_for_tests(fetched=None, ready=None):
    """Test hook. The notebook never calls this."""
    global _fetched, _ready
    if fetched is not None:
        _fetched = fetched
    if ready is not None:
        _ready = ready
