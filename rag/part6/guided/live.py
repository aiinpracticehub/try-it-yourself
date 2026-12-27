# AI in Practice Hub | https://aiinpracticehub.com
"""Connect to a model and send one request per distinct prompt."""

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
    read_events,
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
ATTEMPTS = 4
_KEY = ""
_PROVIDER = ""
_CONFIRM_LINE = "Type yes and press Enter to send a new request. Press Enter alone to stop."
_INTERRUPTED = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your four attempts. Nothing has been sent now."
)
_INTERRUPTED_CAP = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your four attempts. You have used your four attempts, so "
    "nothing can be sent. Run show_recorded_run() to see a recorded run."
)
# True only for the exercise's own two prompts. Reader copy v2, word for word.
_WHAT = {
    "one passage": (
        "**What happened.** The model received the instruction, the question and one "
        "passage of 1,000 characters, and the 15-day return window is in it. Whatever "
        "the answer says, that passage is all the TechNova text the model was given. "
        "Note the input token count above, if the provider reported one."
    ),
    "whole library": (
        "**What happened.** This time the model received all five documents for the same "
        "question, about 15 times as much text, with the return rule among everything "
        "this question does not need. Compare the two answers yourself. If both name the same provider and model, compare "
        "the two input token counts too, if the provider reported them: the difference is "
        "what sending everything added to this one request."
    ),
}
_QUESTION_LINE = "Question: How long do I have to return my WH-1000?"
_RETURN_WINDOW = "15-day return window"
_PROMPT_LENGTH = {"one passage": 1061, "whole library": 16124}
RECORDING_PATH = Path(__file__).resolve().parent / "recorded_live_run.json"


def _prompt_key(messages):
    payload = json.dumps(messages, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _stored(records, prompt_key):
    found = None
    for item in records:
        if item.get("prompt") == prompt_key and item.get("outcome") == "ok":
            found = item
    return found


def _unknown_for(records, prompt_key):
    for item in records:
        if item.get("prompt") == prompt_key and item.get("outcome") == "unknown":
            return item
    return None


def _attempts_text(records=None):
    if records is None:
        records = settle_unknown()
    answers = sum(1 for item in records if item.get("outcome") == "ok")
    failed = sum(1 for item in records if item.get("outcome") == "error")
    unknown = sum(1 for item in records if item.get("outcome") == "unknown")
    return (
        "Attempts used: "
        + str(len(records))
        + " of 4. A restart keeps this count. Answers: "
        + str(answers)
        + ". Failed: "
        + str(failed)
        + ". Unknown: "
        + str(unknown)
        + "."
    )


def _attempts_line():
    show_plain(_attempts_text())


def connect_model(provider: str | None = None) -> None:
    global _KEY, _PROVIDER
    require_ready()
    import generation

    chosen = PILOT_PROVIDER if provider is None else provider
    if chosen == "ollama":
        if in_colab():
            stop(
                "problem",
                "Ollama is available on your own computer, not in Colab. "
                "Use gemini or openai. Then run Step 2.1 again.",
            )
    elif chosen not in {"gemini", "openai"}:
        stop(
            "problem",
            "That provider is not available. Use gemini, openai, or ollama on your own computer. "
            "Then run Step 2.1 again.",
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
                "No key was entered. Run this cell again to try once more, "
                "or run show_recorded_run(). It needs no key.",
            )
    _KEY = key
    _PROVIDER = chosen
    left = ATTEMPTS - len(settle_unknown())
    model = generation.model_name(chosen)
    log_event("connect", provider=chosen, result="ok")
    if chosen == "ollama":
        show_plain(
            "Ollama is local, model "
            + model
            + ". Nothing has been sent yet. "
            + str(left)
            + " of 4 attempts left."
        )
        return
    show_plain(
        "Key found for "
        + chosen
        + ", model "
        + model
        + ". Nothing has been sent yet. "
        + str(left)
        + " of 4 attempts left."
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
                + "for it in Secrets, then run this cell again.",
            )
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            + "No key? Run show_recorded_run() to see a recorded run.",
        )
    if not str(value or "").strip():
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            + "No key? Run show_recorded_run() to see a recorded run.",
        )
    return str(value).strip()


def _local_secret():
    scripted = os.environ.get("PART6_GUIDED_GETPASS", "").strip()
    if scripted:
        return scripted
    import getpass

    value = getpass.getpass("API key: ")
    return str(value or "").strip()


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


def _reported_tokens(response):
    """The one integer for input tokens. Nothing else from the reply is kept."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    value = getattr(usage, "prompt_tokens", None)
    if value is None:
        getter = getattr(usage, "get", None)
        if callable(getter):
            value = getter("prompt_tokens")
    if type(value) is int and value > 0:
        return value
    return None


def _token_line(record):
    value = record.get("input_tokens")
    if type(value) is int and value > 0:
        show_plain("Input tokens reported by the provider: " + str(value) + ".")
        return
    show_plain("The provider did not report input tokens.")


def _confirm_once():
    session = current_session_id()
    confirmed = any(
        event.get("event") == "connection_confirmed" and event.get("session") == session
        for event in read_events()
    )
    if confirmed:
        return
    log_event("connection_confirmed")
    show_plain("Connection confirmed.")


def _show_answer(record, again):
    import generation

    label = "Stand-in" if record.get("kind") == "stand-in" else "Live"
    when = str(record.get("time", "")).replace("T", " ")
    heading = (
        "**"
        + label
        + "** "
        + record.get("provider", _PROVIDER)
        + ", "
        + record.get("model", generation.model_name(_PROVIDER))
        + ", "
        + when
        + "."
    )
    show_markdown(heading + "\n\n" + record.get("text", ""))
    if again:
        show_plain("Shown again from " + when + ". Nothing was sent this time.")


def _user_content(messages):
    content = ""
    if not isinstance(messages, list):
        return content
    for item in messages:
        if isinstance(item, dict) and item.get("role") == "user":
            content = str(item.get("content") or "")
    return content


def _recorded_prompt(label, messages):
    """The What happened lines describe only the exercise's own prompts."""
    expected = _PROMPT_LENGTH.get(str(label))
    if expected is None:
        return False
    content = _user_content(messages)
    lines = content.splitlines()
    last = lines[-1] if lines else ""
    return last == _QUESTION_LINE and _RETURN_WINDOW in content and len(content) == expected


def _what(label, messages):
    if not _recorded_prompt(label, messages):
        return
    text = _WHAT.get(str(label))
    if text:
        show_markdown(text)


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


def _reader_confirms(label):
    """True only when the reader types yes. The typed text is never logged."""
    test_url = os.environ.get("PART6_GUIDED_TEST_BASE_URL", "").strip()
    if test_url and "PART6_GUIDED_CONFIRM" in os.environ:
        show_plain(_CONFIRM_LINE)
        confirmed = os.environ.get("PART6_GUIDED_CONFIRM", "").strip() == "yes"
        log_event("interrupted", label=str(label), asked=True, confirmed=confirmed)
        return confirmed
    try:
        from IPython import get_ipython

        ipython = get_ipython()
    except Exception:
        ipython = None
    if ipython is None:
        log_event("interrupted", label=str(label), asked=False, confirmed=False)
        return False
    show_plain(_CONFIRM_LINE)
    try:
        typed = input("")
    except Exception:
        log_event("interrupted", label=str(label), asked=False, confirmed=False)
        return False
    confirmed = str(typed).strip() == "yes"
    log_event("interrupted", label=str(label), asked=True, confirmed=confirmed)
    return confirmed


def ask(label: str, messages: list, prediction: str, _timeout: float | None = None) -> None:
    require_ready()
    if not str(prediction).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. Then run this cell again.",
        )
    if not _PROVIDER:
        stop(
            "next",
            "No model is connected. Run Step 2.1 first, or run show_recorded_run() to see a recorded run.",
        )
    prompt_key = _prompt_key(messages)
    log_event("prediction", label=str(label), text=str(prediction))
    records = settle_unknown()
    stored = _stored(records, prompt_key)
    if stored:
        log_event("shown_again", label=str(label), answer_kind=stored.get("kind", ""))
        _show_answer(stored, again=True)
        _token_line(stored)
        _attempts_line()
        _what(label, messages)
        return
    if _unknown_for(records, prompt_key):
        if len(records) >= ATTEMPTS:
            log_event("interrupted", label=str(label), asked=False, confirmed=False)
            stop("next", _INTERRUPTED_CAP)
        _begin_turn(_INTERRUPTED)
        if not _reader_confirms(label):
            _end_turn(_INTERRUPTED)
        records = read_requests()
    if len(records) >= ATTEMPTS:
        stop(
            "next",
            "You have used your four attempts. Run show_recorded_run() to see a recorded run.",
        )
    import generation

    test_url = os.environ.get("PART6_GUIDED_TEST_BASE_URL", "").strip()
    kind = "stand-in" if test_url else "live"
    number = len(records) + 1
    record = {
        "number": number,
        "time": datetime.now().isoformat(timespec="seconds"),
        "kind": kind,
        "provider": _PROVIDER,
        "model": generation.model_name(_PROVIDER),
        "outcome": "pending",
        "prompt": prompt_key,
        "label": str(label),
        "session": current_session_id(),
    }
    records = list(records)
    records.append(record)
    write_requests(records)
    # The stop is raised after this handler ends. Raised inside it, the stop
    # would keep the provider exception, and the words in its body, as context.
    failed = None
    try:
        text, tokens = _send(messages, test_url, _timeout)
    except Exception as exc:
        try:
            phrase, type_name, status = _classify(exc)
        except Exception:
            phrase, type_name, status = "the request failed", "Exception", None
        record["outcome"] = "error"
        record["error_type"] = type_name
        if status is not None:
            record["status"] = status
        stored_records = read_requests()
        if stored_records:
            stored_records[-1] = record
            write_requests(stored_records)
        log_event(
            "request",
            number=number,
            mode=kind,
            outcome="error",
            error_type=type_name,
            status=status,
            label=str(label),
        )
        _attempts_line()
        failed = (phrase, type_name, status)
    if failed is not None:
        phrase, type_name, status = failed
        stop(
            "problem",
            "The request did not get an answer: "
            + phrase
            + ". It counts as one of your four attempts. The notebook may still hold this key. If you have attempts left and want to try again, check the key and your internet connection. Restart the session or kernel, run Parts 0 and 1, then run Step 2.1 and continue in order. If you have no attempts left or prefer to continue without a key, run show_recorded_run().",
            detail=_failure_detail(type_name, status),
        )
    record["outcome"] = "ok"
    record["text"] = text
    if type(tokens) is int and tokens > 0:
        record["input_tokens"] = tokens
    stored_records = read_requests()
    if stored_records:
        stored_records[-1] = record
        write_requests(stored_records)
    log_event("request", number=number, mode=kind, outcome="ok", label=str(label))
    _show_answer(record, again=False)
    _token_line(record)
    _confirm_once()
    _attempts_line()
    _what(label, messages)


def _send(messages, test_url, timeout):
    import generation
    from openai import OpenAI

    spec = generation.PROVIDERS[_PROVIDER]
    base = test_url or spec["base_url"]
    kwargs = {
        "api_key": _KEY or "ollama",
        "timeout": 60 if timeout is None else timeout,
        "max_retries": 0,
    }
    if base:
        kwargs["base_url"] = base
    client = OpenAI(**kwargs)
    response = client.chat.completions.create(
        model=generation.model_name(_PROVIDER),
        messages=messages,
    )
    text = response.choices[0].message.content or ""
    return text, _reported_tokens(response)


def input_tokens(label: str):
    """Stored input-token count for the latest answer with this label, from any session.

    Sends nothing. Needs no key and no connected model.
    """
    latest = None
    for item in settle_unknown():
        if item.get("label") == label and item.get("outcome") == "ok":
            latest = item
    if latest is None:
        return None
    value = latest.get("input_tokens")
    if type(value) is int and value > 0:
        return value
    return None


def show_recorded_run() -> None:
    require_ready()
    path = RECORDING_PATH
    data = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("status") != "RECORDED":
        show_plain("No recorded run is available yet.")
        return
    for item in data.get("answers", []):
        show_markdown(
            "**Recorded** "
            + data.get("provider", "")
            + ", "
            + data.get("model", "")
            + ", "
            + data.get("date", "")
            + ". "
            + str(item.get("label", ""))
            + ".\n\n"
            + str(item.get("text", ""))
        )
    show_plain("These answers were recorded earlier. Showing them sent no request to a model.")
    log_event("recorded_run_viewed")
