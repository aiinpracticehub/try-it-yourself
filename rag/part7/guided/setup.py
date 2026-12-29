# AI in Practice Hub | https://aiinpracticehub.com
"""Find the project, install its packages, and stop a cell cleanly.

This exercise measures a search. It never calls a language model, so these
helpers do not read a key or contact a model provider.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
import warnings
from datetime import datetime
from pathlib import Path

SOURCE_REPO = "https://github.com/gursharanmakol/rag-in-practice-samples.git"
SOURCE_COMMIT = "9414fbb73268202b47728687d9c79fa15093ed79"
PROJECT_NAME = "rag-in-practice-samples"
CONTACT_LINE = (
    "Still stuck? Write to hello@aiinpracticehub.com. "
    "Please leave out API keys, passwords and other private details."
)
_STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}
# The Part 0 restart continues the session only inside this window.
_RESTART_WINDOW_SECONDS = 30 * 60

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
_project_on_path = False
_session_id = None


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
    override = os.environ.get("PART7_GUIDED_SESSION_DIR", "").strip()
    if override:
        folder = Path(override)
    elif in_colab():
        folder = Path("/content/part7_session")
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
    # In a notebook the block carries the message and the stop line is one
    # fixed sentence. Outside IPython the stop line is the whole labeled message.
    if kind == "problem":
        shown = text.rstrip()
        if "show_details()" not in shown:
            shown += " For the technical detail, run show_details()."
        logged = detail if detail else shown
    else:
        shown = text
        logged = detail if detail else shown
    if kind == "problem":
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
    print(text)


def show_markdown(text):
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


def show_details():
    """Technical detail of the last Problem in this session."""
    shown = "No problem has been recorded in this session."
    for event in reversed(session_events()):
        if event.get("event") == "problem":
            shown = str(event.get("detail") or "")
            break
    show_plain(shown.rstrip("\n"))
    show_plain(CONTACT_LINE)


def log_event(kind, **fields):
    path = session_dir() / "part7_pilot_log.json"
    session_id = current_session_id()
    events = []
    if path.exists():
        events = json.loads(path.read_text(encoding="utf-8"))
    event = {
        "event": kind,
        "time": datetime.now().isoformat(timespec="seconds"),
        "session_id": session_id,
    }
    event.update(fields)
    event["session_id"] = session_id
    events.append(event)
    path.write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")
    return events


def read_events():
    path = session_dir() / "part7_pilot_log.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def _restart_is_current(event):
    """True when a new kernel should keep the session that asked for a restart.

    The window is 30 minutes. A later kernel is a new session, so a reader who
    comes back after a long break is not shown the earlier run as this session.
    """
    if not event or event.get("event") != "restart_needed":
        return False
    session_id = event.get("session_id") or ""
    stamp = event.get("time") or ""
    if not session_id or not stamp:
        return False
    try:
        age = (datetime.now() - datetime.fromisoformat(stamp)).total_seconds()
    except ValueError:
        return False
    return age < _RESTART_WINDOW_SECONDS


def current_session_id():
    """The session for this kernel.

    A new kernel starts a new session. The one exception is the expected
    Part 0 restart: when the log's last event is restart_needed and it is
    less than 30 minutes old, this kernel keeps that session so the setup
    time is not lost. Calling Step 0.1 again in the same kernel does not
    start another session. The log file is left intact; nothing a reader
    wrote is removed.
    """
    global _session_id
    if _session_id:
        return _session_id
    events = read_events()
    last = events[-1] if events else None
    continued = last.get("session_id") if _restart_is_current(last) else ""
    _session_id = continued or uuid.uuid4().hex
    return _session_id


def session_events():
    """Events for this kernel only. Other sessions remain in the log."""
    session_id = current_session_id()
    return [event for event in read_events() if event.get("session_id") == session_id]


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
    global _fetched, _project_on_path
    # A failed check must not leave an earlier success behind.
    _fetched = False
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
            detail = (cloned.stderr or "") + "\n" + (
                "" if checked is None else (checked.stderr or "")
            )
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
    # The fetched project's search code lives in its part5 folder.
    part5 = str(folder / "part5")
    if not _project_on_path:
        sys.path.insert(0, part5)
        _project_on_path = True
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
    # openai and python-dotenv are pinned by the project. This exercise does not use them.
    purposes = {
        "model2vec": "Runs the embedding model on this machine.",
        "numpy": "Holds the vectors and does the math.",
        "openai": "Installed with the project. This exercise does not use it.",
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
    _ready = False
    if not in_colab() and sys.prefix == sys.base_prefix:
        stop(
            "next",
            "Create and activate a virtual environment first. "
            "The steps are in rag/part7/README.md. Then run Steps 0.1 and 0.2 again.",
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
            "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, "
            "then run this cell again.",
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
            "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, "
            "then run this cell again.",
        )
    chosen = _numpy_in_use or dict(_requirements())["numpy"]
    if _loaded_numpy() not in ("", chosen) or _installed_version("numpy") != chosen:
        stop(
            "next",
            "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, "
            "then run this cell again.",
        )


def mark_for_tests(fetched=None, ready=None):
    """Test hook. The notebook never calls this."""
    global _fetched, _ready
    if fetched is not None:
        _fetched = fetched
    if ready is not None:
        _ready = ready
