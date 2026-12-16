# AI in Practice Hub | https://aiinpracticehub.com
"""Find the project, install its packages, and stop a cell cleanly."""

import json
import os
import shutil
import subprocess
import sys
import warnings
from datetime import datetime
from pathlib import Path

SOURCE_REPO = "https://github.com/gursharanmakol/rag-in-practice-samples.git"
SOURCE_COMMIT = "9414fbb73268202b47728687d9c79fa15093ed79"
PROJECT_NAME = "rag-in-practice-samples"

_fetched = False
_ready = False
_part5_on_path = False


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
    override = os.environ.get("PART5_GUIDED_SESSION_DIR", "").strip()
    if override:
        folder = Path(override)
    elif in_colab():
        folder = Path("/content/part5_session")
    else:
        folder = exercise_dir() / ".session"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def stop(kind, text):
    if kind == "note":
        message = "Note: " + text
    elif kind == "next":
        message = "Next step: " + text
    elif kind == "problem":
        message = "Problem: " + text
    else:
        message = text
    raise GuidedStop(message)


def show_plain(text):
    print(text)


def show_markdown(text):
    try:
        from IPython.display import Markdown, display
    except Exception:
        print(text)
        return
    display(Markdown(text))


def log_event(kind, **fields):
    path = session_dir() / "part5_pilot_log.json"
    events = []
    if path.exists():
        events = json.loads(path.read_text(encoding="utf-8"))
    event = {"event": kind, "time": datetime.now().isoformat(timespec="seconds")}
    event.update(fields)
    events.append(event)
    path.write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")
    return events


def read_events():
    path = session_dir() / "part5_pilot_log.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def request_path():
    return session_dir() / "part5_pilot_requests.json"


def read_requests():
    path = request_path()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def write_requests(records):
    request_path().write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")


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
    if sys.version_info < (3, 12):
        version = ".".join(str(part) for part in sys.version_info[:3])
        stop(
            "next",
            "This exercise needs Python 3.12 or newer. This is Python " + version + ".",
        )
    if not _git_ok():
        stop(
            "problem",
            "Git is needed to fetch the project. Install Git, then run this cell again.",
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
            shutil.rmtree(folder, ignore_errors=True)
            stop(
                "problem",
                "The project could not be fetched from GitHub. "
                "Check your connection, then run this cell again.",
            )
    head = _run(["git", "-C", str(folder), "rev-parse", "HEAD"])
    status = _run(["git", "-C", str(folder), "status", "--porcelain"])
    if head.returncode != 0 or head.stdout.strip() != SOURCE_COMMIT or status.stdout.strip():
        stop(
            "problem",
            "The project folder "
            + str(folder)
            + " is not the expected copy. Rename or remove that folder, "
            "then run this cell again.",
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


def show_requirements():
    purposes = {
        "model2vec": "Runs the embedding model on this machine.",
        "numpy": "Holds the vectors and does the math.",
        "openai": "The client used only in Part 3.",
        "python-dotenv": "Reads settings on your own computer.",
    }
    lines = ["| Package | Version | Purpose |", "|---|---|---|"]
    for name, version in _requirements():
        lines.append("| `" + name + "` | " + version + " | " + purposes[name] + " |")
    show_markdown("\n".join(lines))


def _installed_line():
    from importlib.metadata import version

    parts = []
    for name, _pinned in _requirements():
        parts.append(name + " " + version(name))
    return "Installed: " + ", ".join(parts) + "."


def install_requirements():
    global _ready
    if not in_colab() and sys.prefix == sys.base_prefix:
        stop(
            "next",
            "Create and activate a virtual environment first. "
            "The steps are in rag/part5/README.md.",
        )
    requirements = project_dir() / "part5" / "requirements.txt"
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
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        tail = (result.stdout + "\n" + result.stderr).splitlines()[-20:]
        show_plain("\n".join(tail))
        log_event("install_failed")
        stop(
            "problem",
            "The install did not finish. Check your connection, then run this cell again.",
        )
    # model2vec 0.10.0 calls Tokenizer.get_vocab, which tokenizers 1.0 removed.
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "tokenizers>=0.21,<1"],
        capture_output=True,
        text=True,
    )
    show_plain(_installed_line())
    pinned = dict(_requirements())["numpy"]
    loaded = sys.modules.get("numpy")
    if loaded is not None and getattr(loaded, "__version__", "") != pinned:
        log_event("restart_needed", numpy=getattr(loaded, "__version__", ""))
        if in_colab():
            stop(
                "next",
                "Colab needs one restart to use the new numpy. Do Step 0.3. "
                "This is expected, and you only do it once.",
            )
        stop("next", "Restart the kernel, then run Steps 0.1 and 0.2 again.")
    _ready = True
    log_event("ready")
    show_plain("Ready. Continue with Step 0.4.")


def require_ready():
    if not _fetched or not _ready:
        stop(
            "next",
            "Part 0 is not finished in this session. Run Steps 0.1 and 0.2, "
            "then run this cell again.",
        )
    loaded = sys.modules.get("numpy")
    pinned = dict(_requirements())["numpy"]
    if loaded is not None and getattr(loaded, "__version__", "") != pinned:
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
