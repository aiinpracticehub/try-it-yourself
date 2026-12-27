# AI in Practice Hub | https://aiinpracticehub.com
"""Connect to a model, show the message, and keep the six-request cap."""

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

from guided.setup import (
    GuidedStop,
    _STOP_LINE,
    _in_notebook,
    current_session_id,
    in_colab,
    log_event,
    read_requests,
    require_ready,
    settle_unknown,
    show_block,
    show_markdown,
    show_plain,
    stop,
    write_requests,
)

PILOT_PROVIDER = "gemini"
GUIDED_SETTINGS = (("recursive", 500, 0), ("fixed", 1000, 100))
_KEY = ""
_PROVIDER = ""
_TIMEOUT = 60
_CONFIRMED = False
RECORDING_PATH = Path(__file__).resolve().parent / "recorded_live_run.json"
_INTERRUPTED = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your six attempts. Nothing has been sent now."
)
_CONFIRM_LINE = "Type yes and press Enter to send a new request. Press Enter alone to stop."
_ONE_LEFT = "This step has one attempt left. Run it again to send it."
_NO_ANSWER = {
    "recursive-500-0": (
        "This step has used its three attempts, and no answer was received. "
        "There is nothing to label for it. Skip Step 3.4 and continue with Step 3.5. "
        "To see a recorded run, run show_recorded_run()."
    ),
    "fixed-1000-100": (
        "This step has used its three attempts, and no answer was received. "
        "There is nothing to label for it. Skip the labels below and go to Part 4. "
        "To see a recorded run, run show_recorded_run()."
    ),
}


def _providers():
    import generation

    return generation.PROVIDERS


def _setting_name(setting):
    return setting[0] + "-" + str(setting[1]) + "-" + str(setting[2])


def answers_for(name):
    return [
        item
        for item in read_requests()
        if item.get("setting") == name and item.get("outcome") == "ok"
    ]


def requests_for(name):
    return [item for item in read_requests() if item.get("setting") == name]


def connect_model(provider=None):
    global _KEY, _PROVIDER
    require_ready()
    import generation

    chosen = PILOT_PROVIDER if provider is None else provider
    if chosen == "ollama":
        if in_colab():
            stop(
                "problem",
                "Ollama is available on your own computer, not in Colab. "
                "Use gemini or openai. Then run Step 3.1 again.",
            )
    elif chosen not in {"gemini", "openai"}:
        stop(
            "problem",
            "That provider is not available. Use gemini, openai, or ollama on your own computer. "
            "Then run Step 3.1 again.",
        )
    spec = generation.PROVIDERS[chosen]
    key = ""
    if spec["key_env"]:
        if in_colab():
            key = _colab_secret(spec["key_env"])
        else:
            key = _local_secret()
        if not key:
            stop(
                "next",
                "No key was entered. Run this cell again to try once more, or go to Part 4. It needs no key.",
            )
    _KEY = key
    _PROVIDER = chosen
    left = 6 - len(settle_unknown())
    model = generation.model_name(chosen)
    log_event("connect", provider=chosen, result="ok")
    if chosen == "ollama":
        show_plain(
            "Ollama is local, model "
            + model
            + ". Nothing has been sent yet. "
            + str(left)
            + " of 6 attempts left."
        )
        return
    show_plain(
        "Key found for "
        + chosen
        + ", model "
        + model
        + ". Nothing has been sent yet. "
        + str(left)
        + " of 6 attempts left."
    )


def _colab_secret(name):
    from google.colab import userdata

    try:
        value = userdata.get(name)
    except Exception as exc:
        kind = type(exc).__name__
        if kind == "NotebookAccessError":
            stop(
                "next",
                "The secret "
                + name
                + " exists, but this notebook cannot read it. Turn on Notebook access "
                "for it in Secrets, then run this cell again.",
            )
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            "To skip Part 3, go to Part 4.",
        )
    if not str(value or "").strip():
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            "To skip Part 3, go to Part 4.",
        )
    return str(value).strip()


def _local_secret():
    scripted = os.environ.get("PART5_GUIDED_GETPASS", "").strip()
    if scripted:
        return scripted
    import getpass

    value = getpass.getpass("API key: ")
    return str(value or "").strip()


def _chunks_for(qid, setting):
    from guided.show import _make_search, _rows_for

    import corpus

    search = _make_search(tuple(setting))
    rows = _rows_for(search, qid, 3)
    chunks = []
    for row in rows:
        record = next(item for item in search.records if item["id"] == row["id"])
        chunks.append({"id": row["id"], "text": corpus.chunk_text(search.texts, record)})
    return chunks


def _messages(question, chunks):
    import generation

    blocks = ["[" + chunk["id"] + "]\n" + chunk["text"] for chunk in chunks]
    context = "\n\n---\n\n".join(blocks)
    return [
        {"role": "system", "content": generation.SYSTEM_PROMPT},
        {"role": "user", "content": "Context:\n" + context + "\n\nQuestion: " + question},
    ]


def show_message(qid, setting):
    require_ready()
    import evidence

    question = next(item["text"] for item in evidence.load_rules()["questions"] if item["id"] == qid)
    chunks = _chunks_for(qid, setting)
    messages = _messages(question, chunks)
    show_markdown("**Instruction**\n\n" + messages[0]["content"])
    show_markdown("**Message**\n\n" + messages[1]["content"])


def _classify(exc):
    """A fixed reason from the kind of failure. The provider's text is never read."""
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = None
    name = type(exc).__name__
    if status in (401, 403):
        phrase = "the provider rejected the key"
    elif status == 429:
        phrase = "the provider's rate or quota limit was reached"
    elif name in ("APITimeoutError", "TimeoutError"):
        phrase = "the request timed out"
        status = None
    elif name in ("APIConnectionError", "ConnectError"):
        phrase = "the provider could not be reached"
        status = None
    elif status is not None and status >= 400:
        phrase = "the provider reported an error"
    else:
        phrase = "the request failed"
        status = None
    if status is not None:
        phrase += " (status " + str(status) + ")"
    return phrase, name, status


def _failure_detail(type_name, status):
    if status is None:
        return type_name
    return type_name + " status " + str(status)


def _step_name(name):
    return "3.3" if name.startswith("recursive") else "3.6"


def _used_line(count):
    return (
        "This step has used its three attempts. Answers received: "
        + str(count)
        + ". Label the answers you have."
    )


def _begin_turn(text):
    if _in_notebook():
        show_block("next", text)
        return
    show_plain("Your turn: " + text)


def _end_turn(text):
    show_plain("Nothing was sent.")
    if _in_notebook():
        raise GuidedStop(_STOP_LINE["next"])
    raise GuidedStop("Your turn: " + text + "\nNothing was sent.\n" + _STOP_LINE["next"])


def _reader_confirms(name):
    """True only for the typed word yes. The typed text is never logged.

    The scripted value is read only while the stand-in address is set. One
    read authorizes one request and is not remembered for a later call.
    """
    test_url = os.environ.get("PART5_GUIDED_TEST_BASE_URL", "").strip()
    if test_url and "PART5_GUIDED_CONFIRM" in os.environ:
        show_plain(_CONFIRM_LINE)
        confirmed = os.environ.get("PART5_GUIDED_CONFIRM", "").strip() == "yes"
        log_event("interrupted", setting=name, asked=True, confirmed=confirmed)
        return confirmed
    try:
        from IPython import get_ipython

        ipython = get_ipython()
    except Exception:
        ipython = None
    if ipython is None:
        log_event("interrupted", setting=name, asked=False, confirmed=False)
        return False
    show_plain(_CONFIRM_LINE)
    try:
        typed = input("")
    except Exception:
        log_event("interrupted", setting=name, asked=False, confirmed=False)
        return False
    confirmed = str(typed).strip() == "yes"
    log_event("interrupted", setting=name, asked=True, confirmed=confirmed)
    return confirmed


def _cap_follow_up(name, answers):
    """What a step with no attempts left still tells the reader. Sends nothing."""
    count = len(answers)
    if count == 0:
        stop("next", _NO_ANSWER[name])
    if count < 3:
        show_plain(_used_line(count))


def ask_model(qid, setting, expectation, _timeout=None):
    require_ready()
    if not str(expectation).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. Then run this cell again.",
        )
    if tuple(setting) not in GUIDED_SETTINGS:
        stop(
            "next",
            'This step sends only the default setting and ("fixed", 1000, 100), '
            "so your six requests stay comparable.",
        )
    name = _setting_name(setting)
    # Stored as soon as the step is past the empty-prediction stop, including
    # a failure and a run that sends nothing.
    log_event("prediction", step=_step_name(name), text=str(expectation))
    if not _PROVIDER:
        stop("next", "No model is connected. Run Step 3.1 first, or go to Part 4.")
    records = settle_unknown()
    had = [item for item in records if item.get("setting") == name and item.get("outcome") == "ok"]
    step_records = [item for item in records if item.get("setting") == name]
    remaining = max(0, 3 - len(step_records))
    room = max(0, 6 - len(records))
    to_send = min(remaining, room)
    unknown = any(item.get("outcome") == "unknown" for item in step_records)
    # A stored answer is shown again and is not sent. The cap is the whole file,
    # so a new session does not get new attempts. Each setting stops at three.
    if had:
        _show_stored(had)
    if to_send == 0:
        _attempts_line()
        if len(step_records) >= 3:
            _cap_follow_up(name, had)
        return
    confirmed_one = False
    if unknown:
        # An unknown outcome is never sent again by itself. A later request
        # for this step needs its own typed yes, and that yes sends one.
        _begin_turn(_INTERRUPTED)
        if not _reader_confirms(name):
            _end_turn(_INTERRUPTED)
        to_send = 1
        confirmed_one = True
    import evidence
    import generation

    question = next(item["text"] for item in evidence.load_rules()["questions"] if item["id"] == qid)
    chunks = _chunks_for(qid, setting)
    messages = _messages(question, chunks)
    prompt_hash = hashlib.sha256(
        json.dumps(messages, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    test_url = os.environ.get("PART5_GUIDED_TEST_BASE_URL", "").strip()
    kind = "stand-in" if test_url else "live"
    received = []
    got_new = False
    failed = None
    for _offset in range(to_send):
        number = len(read_requests()) + 1
        record = {
            "setting": name,
            "number": number,
            "time": datetime.now().isoformat(timespec="seconds"),
            "kind": kind,
            "provider": _PROVIDER,
            "model": generation.model_name(_PROVIDER),
            "outcome": "pending",
            "session_id": current_session_id(),
            "prompt": prompt_hash,
        }
        stored = read_requests()
        stored.append(record)
        write_requests(stored)
        try:
            text = _send(messages, test_url, _timeout)
        except Exception as exc:
            # Classify here, but raise the stop only after this handler ends.
            # Raised inside it, the stop would keep the provider exception,
            # and the words in its body, as context.
            try:
                phrase, type_name, status = _classify(exc)
            except Exception:
                phrase, type_name, status = "the request failed", "Exception", None
            record["outcome"] = "error"
            record["error_type"] = type_name
            if status is not None:
                record["status"] = status
            stored = read_requests()
            if stored:
                stored[-1] = record
                write_requests(stored)
            log_event(
                "request",
                setting=name,
                number=number,
                mode=kind,
                outcome="error",
                error_type=type_name,
                status=status,
            )
            failed = (phrase, type_name, status, number)
            break
        record["outcome"] = "ok"
        record["text"] = text
        stored = read_requests()
        stored[-1] = record
        write_requests(stored)
        log_event("request", setting=name, number=number, mode=kind, outcome="ok")
        received.append(record)
        got_new = True
    if failed is not None:
        phrase, type_name, status, number = failed
        if received:
            _show_answers(received)
        if got_new:
            _confirm_once()
        _attempts_line()
        stop(
            "problem",
            "Attempt "
            + str(number)
            + " did not get an answer: "
            + phrase
            + ". It counts as one of your six attempts. The notebook may still hold this key. If you have attempts left for this setting and want to try again, check the key and your internet connection. Restart the session or kernel, run Part 0, then run Step 3.1 and continue from Step 3.2. Steps 3.3 and 3.6 can send more requests if attempts remain for that setting. If you have no attempts left or prefer to continue without a key, run show_recorded_run(), then go to Part 4.",
            detail=_failure_detail(type_name, status),
        )
    _show_answers(received)
    if got_new:
        _confirm_once()
    _attempts_line()
    step_now = requests_for(name)
    answers_now = [item for item in step_now if item.get("outcome") == "ok"]
    left = max(0, 3 - len(step_now))
    if confirmed_one and got_new and left == 1:
        show_plain(_ONE_LEFT)
    if len(step_now) >= 3 and 1 <= len(answers_now) <= 2:
        show_plain(_used_line(len(answers_now)))


def _send(messages, test_url, timeout):
    import generation
    from openai import OpenAI

    spec = generation.PROVIDERS[_PROVIDER]
    base = test_url or spec["base_url"]
    kwargs = {
        "api_key": _KEY or "ollama",
        "timeout": _TIMEOUT if timeout is None else timeout,
        "max_retries": 0,
    }
    if base:
        kwargs["base_url"] = base
    client = OpenAI(**kwargs)
    response = client.chat.completions.create(
        model=generation.model_name(_PROVIDER),
        messages=messages,
    )
    return response.choices[0].message.content or ""


def _attempts_line():
    records = settle_unknown()
    answers = sum(1 for item in records if item.get("outcome") == "ok")
    failed = sum(1 for item in records if item.get("outcome") == "error")
    unknown = sum(1 for item in records if item.get("outcome") == "unknown")
    show_plain(
        "Attempts used: "
        + str(len(records))
        + " of 6. A restart keeps this count. Answers: "
        + str(answers)
        + ". Failed: "
        + str(failed)
        + ". Unknown: "
        + str(unknown)
        + "."
    )


def _confirm_once():
    global _CONFIRMED
    if _CONFIRMED:
        return
    _CONFIRMED = True
    show_plain("Connection confirmed.")


def _show_stored(records):
    """Show answers already on file. Nothing is sent and no attempt is used."""
    for record in records:
        label = "Stand-in" if record.get("kind") == "stand-in" else "Live"
        when = str(record.get("time", "")).replace("T", " ")
        show_markdown(
            "**"
            + label
            + "** "
            + record.get("provider", "")
            + ", "
            + record.get("model", "")
            + ". "
            + str(record.get("number", ""))
            + ".\n\n"
            + "Shown again from "
            + when
            + ". Nothing was sent this time.\n\n"
            + record.get("text", "")
        )
        # kind is log_event's own argument, so the answer's kind uses another name.
        log_event(
            "shown_again",
            setting=record.get("setting", ""),
            number=record.get("number"),
            answer_kind=record.get("kind", ""),
            answer_time=record.get("time", ""),
        )


def _show_answers(records):
    for record in records:
        label = "Stand-in" if record.get("kind") == "stand-in" else "Live"
        show_markdown(
            "**"
            + label
            + "** "
            + record.get("provider", _PROVIDER)
            + ", "
            + record.get("model", "")
            + ". "
            + str(record.get("number", ""))
            + ".\n\n"
            + record.get("text", "")
        )


def show_recorded_run():
    require_ready()
    path = RECORDING_PATH
    data = {}
    if path.exists():
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("status") != "RECORDED":
        show_plain("No recorded run is available yet. Continue with Part 4. It needs no key.")
        return
    for setting, answers in data.get("answers", {}).items():
        for index, text in enumerate(answers, start=1):
            show_markdown(
                "**Recorded** "
                + data.get("provider", "")
                + ", "
                + data.get("model", "")
                + ", "
                + data.get("date", "")
                + ". "
                + setting
                + " "
                + str(index)
                + ".\n\n"
                + text
            )
    show_plain("These answers were recorded earlier. Showing them sent no request to a model. Continue with Part 4.")
    log_event("recorded_run_viewed")
