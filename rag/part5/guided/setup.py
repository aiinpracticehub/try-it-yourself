# AI in Practice Hub | https://aiinpracticehub.com
"""Find the project, install its packages, and stop a cell cleanly."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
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
# One id per kernel, remembered for the session folder it was chosen from.
# A different folder is a different run, which the tests use.
_SESSION_ID = ""
_SESSION_DIR = ""
# True only when this kernel continued a restart whose events have no session id.
_INCLUDE_UNSCOPED = False

# A Part 0 restart continues the session only inside this window.
_RESTART_WINDOW = timedelta(minutes=30)

_OTHER_HELPERS = (
    "Helpers from another folder or exercise are loaded here, so this step did not run "
    "and nothing was sent. Restart the kernel (in Colab, Runtime > Restart session), "
    "then run Step 0.1 again."
)

CONTACT_LINE = "Still stuck? Write to hello@aiinpracticehub.com. Please leave out API keys, passwords and other private details."
_STOP_LINE = {
    "next": "Stopped for your turn. The message above says what to do and what to run next.",
    "problem": "Stopped by a problem. The message above says how to fix it and what to run again.",
}

# Characters that draw nothing by themselves. The last five count as letters or symbols.
_INVISIBLE_KINDS = ("Cc", "Cf", "Me", "Mn", "Zl", "Zp", "Zs")
_INVISIBLE_SIGNS = "\u115f\u1160\u2800\u3164\uffa0"
# Half of a character pair. Such text cannot be saved as UTF-8, and it can stop key masking.
_HALF_CHARACTER = re.compile("[\ud800-\udfff]")
# Error types of a saved answer that failed the check: an empty one, and any other.
EMPTY_SAVED = "EmptySavedAnswer"
REFUSED_SAVED = "UnusableSavedAnswer"
# Length and fingerprint of each key used since this helper was loaded. Never the key.
_USED_KEYS = []
WITHHELD_ADVICE = (
    "- Don't share those session records, or an earlier copy of this notebook that shows the reply.\n"
    "- If you have already shared either one, revoke the key you used then at your provider."
)
# Shown or saved in place of text that could not be checked for keys.
_HIDDEN = "[Hidden: the notebook could not check this text for keys.]"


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


def _resolved(found):
    """A full path in one comparable form, or None when it is missing or relative."""
    if not isinstance(found, str) or not os.path.isabs(found):
        return None
    return os.path.normcase(os.path.realpath(found))


def _own_module(name, module):
    """True when a loaded `guided` module is this exercise's own file."""
    leaf = (name.partition(".")[2] or "__init__") + ".py"
    wanted = _resolved(str(Path(__file__).resolve().parent / leaf))
    if _resolved(getattr(module, "__file__", None)) != wanted:
        return False
    spec = getattr(module, "__spec__", None)
    return spec is None or _resolved(spec.origin) == wanted


def _own_helpers_only():
    """True when every loaded `guided` module, and the package itself, is this exercise's."""
    loaded = [
        (name, module)
        for name, module in list(sys.modules.items())
        if name == "guided" or name.startswith("guided.")
    ]
    if not all(_own_module(name, module) for name, module in loaded):
        return False
    parent = sys.modules.get("guided")
    if parent is None:
        return True
    folder = _resolved(str(Path(__file__).resolve().parent))
    if [_resolved(item) for item in getattr(parent, "__path__", [])] != [folder]:
        return False
    for child in ("checks", "live", "setup", "show"):
        held = vars(parent).get(child)
        if held is not None and not _own_module("guided." + child, held):
            return False
    return True


def _require_own_helpers():
    """Stop before a helper step can use a module that is not this exercise's."""
    if not _own_helpers_only():
        stop("next", _OTHER_HELPERS)


def _own_live():
    """This exercise's own loaded live helpers. Nothing is imported."""
    parent = sys.modules.get("guided")
    found = []
    for module in (sys.modules.get("guided.live"), getattr(parent, "__dict__", {}).get("live")):
        if module is not None and module not in found and _own_module("guided.live", module):
            found.append(module)
    return found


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


def note_key_used(key):
    """Keep a fingerprint of a key, so masking still works if the model helper goes missing."""
    if len(key) >= 4:
        item = (len(key), hashlib.sha256(key.encode("utf-8")).hexdigest())
        if item not in _USED_KEYS:
            _USED_KEYS.append(item)


def _secrets():
    found = []
    fingerprints = list(_USED_KEYS)
    for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY"):
        secret = os.environ.get(name, "")
        if len(secret) >= 4:
            found.append(secret)
    for live_mod in _own_live():
        held = getattr(live_mod, "_KEY", "") or ""
        if len(held) >= 4:
            found.append(held)
        fingerprints.extend(getattr(live_mod, "ended_key_fingerprints", lambda: [])())
    return found, fingerprints


def _masked(text):
    """The text with every key value replaced.

    Every match is found in the original text first, so keys that overlap or
    sit inside one another leave no part behind.
    """
    # Half of a character pair would stop the search for earlier keys.
    original = _HALF_CHARACTER.sub("\ufffd", str(text or ""))
    secrets, fingerprints = _secrets()
    spans = []
    for secret in secrets:
        start = original.find(secret)
        while start >= 0:
            spans.append((start, start + len(secret)))
            start = original.find(secret, start + 1)
    for length, digest in set(fingerprints):
        if length < 4 or length > len(original):
            continue
        for start in range(len(original) - length + 1):
            piece = original[start : start + length]
            if hashlib.sha256(piece.encode("utf-8")).hexdigest() == digest:
                spans.append((start, start + length))
    shown = []
    masked_to = 0
    for first, last in sorted(spans):
        if first >= masked_to:
            shown.append(original[masked_to:first])
            shown.append("[redacted]")
        masked_to = max(masked_to, last)
    shown.append(original[masked_to:])
    return "".join(shown)


def scrub(text):
    """Drop key values before anything is shown or written. If that fails, hide the text."""
    try:
        return _masked(text)
    except Exception:
        return _HIDDEN


def scrub_value(value, clean=scrub):
    """Scrub every string in a log or request record. Other types stay as they are."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, list):
        return [scrub_value(item, clean) for item in value]
    if isinstance(value, dict):
        return {key: scrub_value(item, clean) for key, item in value.items()}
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
    found = None
    try:
        events = session_events()
    except HistoryStop as problem:
        show_plain(problem)
        show_plain(CONTACT_LINE)
        return
    for event in reversed(events):
        if event.get("event") == "problem":
            found = event
            break
    if found is None:
        show_plain("No problem has been recorded in this session.")
    else:
        show_plain(scrub(found.get("detail") or ""))
    _show_withheld()
    show_plain(CONTACT_LINE)


def current_session_id():
    """The id for this kernel.

    A new kernel starts a new session. The one expected Part 0 restart is the
    exception, and only when that restart request is less than 30 minutes old.
    After 30 minutes the new kernel is a new session. Running Step 0.1 again
    in the same kernel does not start another session. Events and request
    records written before session ids existed have none, and they belong to
    an earlier session, except the events of a restart this kernel continued.
    """
    global _SESSION_ID, _SESSION_DIR, _INCLUDE_UNSCOPED
    folder = str(session_dir())
    if _SESSION_ID and _SESSION_DIR == folder:
        return _SESSION_ID
    events = read_events()
    _INCLUDE_UNSCOPED = False
    if events and _restart_still_open(events[-1]):
        continued = str(events[-1].get("session_id") or "")
        if continued:
            _SESSION_ID = continued
        else:
            # A restart written before session ids existed still continues, and
            # its unscoped events belong to this session.
            _SESSION_ID = uuid.uuid4().hex
            _INCLUDE_UNSCOPED = True
    else:
        _SESSION_ID = uuid.uuid4().hex
    _SESSION_DIR = folder
    return _SESSION_ID


def _restart_still_open(event):
    """The Part 0 restart continues this session only for 30 minutes."""
    if event.get("event") != "restart_needed":
        return False
    stamp = event.get("time")
    if not stamp:
        return False
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return datetime.now() - when < _RESTART_WINDOW


def reset_kernel_for_tests():
    """Simulate a new kernel. The notebook never calls this."""
    global _SESSION_ID, _SESSION_DIR, _INCLUDE_UNSCOPED
    _SESSION_ID = ""
    _SESSION_DIR = ""
    _INCLUDE_UNSCOPED = False


def in_this_session(record):
    """True when a request record belongs to this kernel's session."""
    sid = current_session_id()
    marker = record.get("session_id")
    if marker == sid:
        return True
    return bool(_INCLUDE_UNSCOPED and not marker)


def session_events():
    """Logged events that belong to this kernel's session."""
    sid = current_session_id()
    chosen = []
    for event in read_events():
        event_id = event.get("session_id")
        if event_id == sid or (_INCLUDE_UNSCOPED and not event_id):
            chosen.append(event)
    return chosen


def log_event(kind, **fields):
    # Choose the id before appending, so a restart_needed still at the end
    # of the log can continue this session.
    try:
        events, refused, _ = _history()[1]
        sid = current_session_id()
    except HistoryStop:
        return []  # The files stay as they are. Steps that need them stop by themselves.
    event = {"event": kind, "time": datetime.now().isoformat(timespec="seconds")}
    event.update(scrub_value(fields))
    event["session_id"] = sid
    if refused and not _goes_on(events, events):
        return []  # An entry without a time can't be matched later, so no second file is started.
    events.append(event)
    path = _second(_log_path()) if refused else _log_path()
    path.write_text(json.dumps(events, indent=2) + "\n", encoding="utf-8")
    return events


def read_events():
    """The event log. An old showing or label counts only while its saved answer still does."""
    (records, _, _), (events, _, _) = _history()
    refused = [item.get("setting") for item in records if item.get("error_type") in (EMPTY_SAVED, REFUSED_SAVED)]
    answers = [item for item in records if item["outcome"] == "ok"]
    if answers and not refused:
        return events
    for event in events:
        setting, number = event.get("setting"), event.get("number")
        if event["event"] == "shown_again":
            if setting and number is not None:
                counts = any(
                    item.get("setting") == setting and item.get("number") == number for item in answers
                )
            else:
                counts = not refused
            if not counts:
                event["event"] = "shown_again_refused"
        elif event["event"] == "labels" and setting in refused:
            # The old list also labeled a refused reply. Each answer carries its own label.
            event["labels"] = [
                item["label"] for item in answers if item.get("setting") == setting and item.get("label")
            ]
    return events


def _records_place():
    """Where the session files are, in words. A full path could name the reader."""
    if os.environ.get("PART5_GUIDED_SESSION_DIR", "").strip():
        return "in the folder set with PART5_GUIDED_SESSION_DIR"
    if in_colab():
        return "in the /content/part5_session folder of this Colab runtime"
    return "in the .session folder inside this exercise's " + exercise_dir().name + " folder"


def _log_path():
    return session_dir() / "part5_pilot_log.json"


def request_path():
    return session_dir() / "part5_pilot_requests.json"


class HistoryStop(GuidedStop):
    """The saved files cannot show how many attempts were used. Both stay as they are."""

    def __init__(self):
        super().__init__(
            "Problem: This exercise's saved session records, "
            + _records_place()
            + ", can't be read or don't agree with each other. So the notebook can't tell how many "
            "attempts you have used. It stopped here and did not change those records. It will not "
            "send a new request. You can still read the recorded answers at the start of Part 3. They "
            "need no key. Don't share those session records. They could contain an API key or part of one."
        )


def usable_text(value):
    """True for text with something to see. New replies and saved answers both have to pass."""
    if not isinstance(value, str) or _HALF_CHARACTER.search(value):
        return False
    return any(
        unicodedata.category(mark) not in _INVISIBLE_KINDS and mark not in _INVISIBLE_SIGNS
        for mark in value
    )


def _check_records(records):
    """Turn each saved answer that fails the check into a failed attempt without its text.

    It keeps its number and its place against the cap. Returns whether any text
    was refused, and whether any of it could be more than an empty reply.
    """
    refused = withheld = False
    for item in records:
        if item["outcome"] != "ok" and "text" not in item:
            continue
        if usable_text(item.get("text")):
            continue
        refused = True
        text = item.pop("text", item)
        empty = text is None or (isinstance(text, str) and not text.strip())
        withheld = withheld or not empty
        if item["outcome"] == "ok":
            item["outcome"] = "error"
            item["error_type"] = EMPTY_SAVED if empty else REFUSED_SAVED
    return refused, withheld


def _check_events(events):
    """Hide each logged field that an older helper could have saved without masking it."""
    refused = False
    for event in events:
        for name, value in event.items():
            if _HALF_CHARACTER.search(json.dumps(value, ensure_ascii=False)) or (
                name == "detail" and value and not isinstance(value, str)
            ):
                event[name] = _HIDDEN
                refused = True
    return refused, refused


def _entries(path, field):
    """The entries of one saved file, or None without a file. Nothing is assumed about a damaged one."""
    try:
        if not path.exists():
            return None
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise HistoryStop from None
    if not isinstance(entries, list) or not all(
        isinstance(item, dict) and isinstance(item.get(field), str) for item in entries
    ):
        raise HistoryStop
    return entries


def _second(path):
    """The file that takes over when the original holds refused text and has to stay as it is."""
    return path.with_name(path.stem + "_continued.json")


# Facts that no later step changes. An answer's text can be masked and its label can be edited.
_FACTS = ("event", "number", "time", "kind", "provider", "model", "prompt", "setting", "session", "session_id")


def _goes_on(old, new, settling=False):
    """True when new starts with every entry of old, in order. More entries may follow."""
    if len(new) < len(old):
        return False
    for before, after in zip(old, new):
        if not before.get("time") or any(before.get(name) != after.get(name) for name in _FACTS):
            return False
        was, now = before.get("outcome"), after.get("outcome")
        # An interrupted request is pending until a later step marks it unknown.
        if was != now and {was, now} != {"pending", "unknown"} and not (settling and was == "pending"):
            return False
    return True


def _saved(path, field, check):
    """The entries to use, whether they belong in the second file, and whether text is withheld."""
    entries = _entries(path, field) or []
    refused, withheld = check(entries)
    later = _entries(_second(path), field)
    if later is not None:
        # Without a matching original, the second file proves nothing about the attempts.
        if not refused or check(later)[0] or not _goes_on(entries, later):
            raise HistoryStop
        entries = later
    return entries, refused, withheld


def _history():
    """Both saved files, checked. Every step that reads or writes them starts here."""
    records = _saved(request_path(), "outcome", _check_records)
    events = _saved(_log_path(), "event", _check_events)
    if records[1] or events[1]:
        # The log also numbers each request, so it shows a later attempt that went missing.
        for event in events[0]:
            number = event.get("number")
            if event["event"] in ("request", "attempt_saved") and isinstance(number, int) and number > len(records[0]):
                raise HistoryStop
    return records, events


def read_requests():
    return _history()[0][0]


def write_requests(records):
    (held, refused, _), (_, log_refused, _) = _history()
    try:
        cleaned = scrub_value(records, _masked)
    except Exception:
        raise GuidedStop(
            "Problem: The notebook could not check its attempt record for API keys, so it did not "
            "save the record. Restart the session or the kernel, then run Step 0.1 again."
        ) from None
    guarded = refused or log_refused
    if guarded and not _goes_on(held, cleaned, settling=True):
        raise HistoryStop
    path = _second(request_path()) if refused else request_path()
    path.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
    if guarded and len(cleaned) > len(held):
        # The log keeps the number too, in case the second file goes missing.
        log_event("attempt_saved", number=len(cleaned))


def _show_withheld():
    """Say that the session files hold text that was not shown. Never what it is."""
    records, events = _history()
    if records[2] or events[2]:
        show_plain(
            "Some saved text in this exercise's session records, "
            + _records_place()
            + ", is in a form the notebook can't check. The notebook doesn't show it and does not "
            "delete it. Text like this could contain an API key or part of one. To be safe:\n"
            + WITHHELD_ADVICE
        )


def settle_unknown():
    """Mark a request that is still pending when a later call reads the file.

    The call that writes a pending record updates that same record before it
    returns. A later call is what finds the record still pending: the kernel
    ended, or the reader interrupted the cell. That outcome is unknown. It
    keeps its number and its place against the cap, and it is not sent again.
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
    reset_setup_state()
    _require_own_helpers()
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
    _require_own_helpers()
    purposes = {
        "model2vec": "Runs the embedding model on this machine.",
        "numpy": "Holds the vectors and does the math.",
        "openai": "The client used only in Part 3.",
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
    _end_own_connection()
    _require_own_helpers()
    if not _fetched:
        stop(
            "next",
            "Part 0 is not finished. Run Steps 0.1 and 0.2 until you see Ready, then run this cell again. For a live request, run Step 3.1 first.",
        )
    if not in_colab() and sys.prefix == sys.base_prefix:
        stop(
            "next",
            "Create and activate a virtual environment first. "
            "The steps are in rag/part5/README.md. Then run Steps 0.1 and 0.2 again.",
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
    show_plain("Ready. Continue with Step 0.4.")


def _end_own_connection():
    """End the connection held by this exercise's own live helpers, if they are loaded."""
    for live_mod in _own_live():
        live_mod.end_connection()


def reset_setup_state():
    """Mark setup unfinished. A later live request needs a new connect step."""
    global _fetched, _ready
    _fetched = False
    _ready = False
    _end_own_connection()


def reset_ready_state():
    """End readiness and keep a successful fetch. Cell 5 uses this first."""
    global _ready
    _ready = False
    _end_own_connection()


def require_ready():
    _require_own_helpers()
    if not _fetched or not _ready:
        stop(
            "next",
            "Part 0 is not finished. Run Steps 0.1 and 0.2 until you see Ready, then run this cell again. For a live request, run Step 3.1 first.",
        )
    chosen = _numpy_in_use or dict(_requirements())["numpy"]
    if _loaded_numpy() not in ("", chosen) or _installed_version("numpy") != chosen:
        stop(
            "next",
            "Part 0 is not finished. Run Steps 0.1 and 0.2 until you see Ready, then run this cell again. For a live request, run Step 3.1 first.",
        )


def mark_for_tests(fetched=None, ready=None):
    """Test hook. The notebook never calls this."""
    global _fetched, _ready
    if fetched is not None:
        _fetched = fetched
    if ready is not None:
        _ready = ready
