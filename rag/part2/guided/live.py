# AI in Practice Hub | https://aiinpracticehub.com
"""Connect to a model and send one request per distinct prompt."""

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

from guided.setup import (
    current_session_id,
    in_colab,
    log_event,
    read_events,
    read_requests,
    require_ready,
    show_markdown,
    show_plain,
    stop,
    write_requests,
)

PILOT_PROVIDER = "gemini"
ATTEMPTS = 4
_KEY = ""
_PROVIDER = ""
_WHAT = {
    "question alone": (
        "**What happened.** Whatever the answer says, it did not come from "
        "TechNova's policy, because the model has never seen it. With the "
        "question alone, a model can only decline or guess."
    ),
    "with the passage": (
        "**What happened.** Compare the answer with the passage you read in "
        "Step 1.2. If it gives the 15-day window, the model did not learn that. "
        "It read it in the prompt. The passage is evidence the model can use, "
        "not a guarantee: it still has what it learned in training."
    ),
    "changed passage": (
        "**What happened.** This was an experiment: the real policy is still "
        "15 days. If the answer said 20 days, the model, the instruction and "
        "the question were the same as before, and only the passage changed. "
        "This is how a RAG system stays current: when a document is updated, "
        "the next answer can use it."
    ),
}


def _prompt_key(messages):
    payload = json.dumps(messages, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _stored(prompt_key):
    for item in read_requests():
        if item.get("prompt") == prompt_key and item.get("outcome") == "ok":
            return item
    return None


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
    left = ATTEMPTS - len(read_requests())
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
                "for it in Secrets, then run this cell again.",
            )
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            "No key? Run show_recorded_run() to see a recorded run.",
        )
    if not str(value or "").strip():
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            "No key? Run show_recorded_run() to see a recorded run.",
        )
    return str(value).strip()


def _local_secret():
    scripted = os.environ.get("PART2_GUIDED_GETPASS", "").strip()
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


def _attempts_line():
    records = read_requests()
    answers = sum(1 for item in records if item.get("outcome") == "ok")
    failed = sum(1 for item in records if item.get("outcome") == "error")
    show_plain(
        "Attempts used: "
        + str(len(records))
        + " of 4, across all sessions. Answers: "
        + str(answers)
        + ". Failed: "
        + str(failed)
        + "."
    )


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
    heading = (
        "**"
        + label
        + "** "
        + record.get("provider", _PROVIDER)
        + ", "
        + record.get("model", generation.model_name(_PROVIDER))
        + "."
    )
    if again:
        when = str(record.get("time", "")).replace("T", " ")
        show_markdown(
            heading
            + "\n\nShown again from "
            + when
            + ". Nothing was sent this time.\n\n"
            + record.get("text", "")
        )
        return
    show_markdown(heading + "\n\n" + record.get("text", ""))


def _what(label):
    text = _WHAT.get(label)
    if text:
        show_markdown(text)


def ask(label, messages, prediction, _timeout=None):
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
    stored = _stored(prompt_key)
    log_event("prediction", label=str(label), text=str(prediction))
    if stored:
        # A stored answer is shown, not sent. It does not use an attempt.
        log_event("shown_again", label=str(label), answer_kind=stored.get("kind", ""))
        _show_answer(stored, again=True)
        _attempts_line()
        _what(label)
        return
    if len(read_requests()) >= ATTEMPTS:
        stop(
            "next",
            "You have used your four attempts. Run show_recorded_run() to see a recorded run.",
        )
    import generation

    test_url = os.environ.get("PART2_GUIDED_TEST_BASE_URL", "").strip()
    kind = "stand-in" if test_url else "live"
    number = len(read_requests()) + 1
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
    records = read_requests()
    records.append(record)
    write_requests(records)
    try:
        text = _send(messages, test_url, _timeout)
    except Exception as exc:
        try:
            phrase, type_name, status = _classify(exc)
        except Exception:
            phrase, type_name, status = "the request failed", "Exception", None
        record["outcome"] = "error"
        record["error_type"] = type_name
        if status is not None:
            record["status"] = status
        records = read_requests()
        if records:
            records[-1] = record
            write_requests(records)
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
        stop(
            "problem",
            "The request did not get an answer: "
            + phrase
            + ". It counts as one of your four attempts. Check the key and your connection. "
            "Then run this step again, or run show_recorded_run().",
            detail=_failure_detail(type_name, status),
        )
    record["outcome"] = "ok"
    record["text"] = text
    records = read_requests()
    records[-1] = record
    write_requests(records)
    log_event("request", number=number, mode=kind, outcome="ok", label=str(label))
    _show_answer(record, again=False)
    _confirm_once()
    _attempts_line()
    _what(label)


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
    return response.choices[0].message.content or ""


def show_recorded_run():
    require_ready()
    path = Path(__file__).resolve().parent / "recorded_live_run.json"
    data = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    log_event("recorded_run_viewed")
    if data.get("status") != "RECORDED":
        show_plain("No recorded run is available yet.")
        return
    answers = data.get("answers", {})
    for label in ("question alone", "with the passage", "changed passage"):
        show_markdown(
            "**Recorded** "
            + data.get("provider", "")
            + ", "
            + data.get("model", "")
            + ", "
            + data.get("date", "")
            + ". "
            + label
            + ".\n\n"
            + str(answers.get(label, ""))
        )
    show_plain("This is a recording. No request was sent from this notebook.")
