# AI in Practice Hub | https://aiinpracticehub.com
"""Connect to a model and send one request per distinct prompt."""

import getpass
import hashlib
import json
import os
import re
import warnings
from datetime import datetime
from pathlib import Path

from guided.setup import (
    CHECKED,
    EMPTY_SAVED,
    REFUSED_SAVED,
    WITHHELD_ADVICE,
    GuidedStop,
    _STOP_LINE,
    _in_notebook,
    current_session_id,
    _records_place,
    _show_withheld,
    in_colab,
    log_event,
    note_key_used,
    read_events,
    read_requests,
    redact_spans,
    require_ready,
    show_block,
    show_labeled,
    show_markdown,
    show_plain,
    stop,
    usable_text,
    write_requests,
)
from guided.setup import _settle_quietly as settle_unknown

PILOT_PROVIDER = "gemini"
ATTEMPTS = 4
OPENAI_LIVE_BASE = "https://api.openai.com/v1"
# A live request goes to one of these and nowhere else. OPENAI_BASE_URL and
# .env files do not change them.
LIVE_BASES = {
    "openai": OPENAI_LIVE_BASE,
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "ollama": "http://localhost:11434/v1",
}
# The only test addresses: this machine, by name or 127.0.0.1. No user
# information, query, fragment or space. Used with fullmatch.
_TEST_ADDRESS = re.compile(
    r"https?://(?:localhost|127[.]0[.]0[.]1)(?::([0-9]{1,5}))?(?:/[A-Za-z0-9._~/-]*)?",
    re.ASCII | re.IGNORECASE,
)
# The SDK reads these from the environment and adds them to any request.
_SDK_HEADER_VARS = ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID")
_KEY = ""
_PROVIDER = ""
# The record of the current connection: its mode, and for a test its address and key.
_LINK = None
_OLD_SECRETS = []
_TEST = None
_YES_LABEL = "Type yes to continue: "
_HIDDEN_NOTE = "What you type is hidden."
_CANCELED = (
    "Canceled. This step did not ask for your key or connect to a model. Nothing was sent."
)
_INTERRUPTED = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your four attempts. Nothing has been sent now."
)
_INTERRUPTED_CAP = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your four attempts. You have used your four attempts, so "
    "nothing can be sent. To see a recorded run, go back to Recorded answers at the start of Part 2."
)
_NOT_CONNECTED = (
    "No model is connected, and this step has no stored answer to show. "
    "Run Step 2.1 first, or go back to Recorded answers at the start of Part 2."
)
# True only for the exercise's own three prompts. Reader copy v4, word for word.
_WHAT = {
    "question alone": (
        "**What happened.** This prompt carried no policy text. Even if the "
        "answer gives the correct return window, the prompt supplies no policy "
        "evidence for it. This exercise cannot show where that answer came from."
    ),
    "with the passage": (
        "**What happened.** Compare the answer with the passage you read in "
        "Step 1.2. If the answer gives the 15-day window, it matches the passage "
        "supplied in the prompt. The passage gives the model evidence it can use, "
        "but a matching answer alone does not prove that the model used it."
    ),
    "changed passage": (
        "**What happened.** This was an experiment: you changed a copy of the "
        "passage in the prompt, and the real policy is still 15 days. If this "
        "answer names the same provider and model as the one before, only the passage changed between them. If a RAG system "
        "searches an index built from the documents, that index must reflect "
        "the updated document for the search to return the new passage."
    ),
}
_QUESTION = "How long do I have to return my WH-1000?"
_QUESTION_LINE = "Question: How long do I have to return my WH-1000?"
_PROMPT_LENGTH = 1061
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


def _remember_secret(value):
    text = str(value or "")
    if len(text) < 4:
        return
    item = (len(text), hashlib.sha256(text.encode("utf-8")).hexdigest())
    if item not in _OLD_SECRETS:
        _OLD_SECRETS.append(item)


def old_secret_spans(text):
    """Where earlier keys appear, found by length and fingerprint. No plaintext history."""
    spans = []
    for length, digest in _OLD_SECRETS:
        for start in range(len(text) - length + 1):
            piece = text[start : start + length]
            if hashlib.sha256(piece.encode("utf-8")).hexdigest() == digest:
                spans.append((start, start + length))
    return spans


def redact_old_secrets(text):
    """Replace earlier keys. Every match is found before anything is replaced."""
    cleaned = str(text or "")
    return redact_spans(cleaned, old_secret_spans(cleaned))


def current_secret():
    return _KEY


def end_connection():
    """Drop the active key and provider. Safe to call when nothing is connected."""
    global _KEY, _PROVIDER, _LINK
    if _KEY:
        _remember_secret(_KEY)
    _KEY = ""
    _PROVIDER = ""
    _LINK = None


def _open_connection(provider, key):
    """Record the provider, key and mode of one new connection."""
    global _KEY, _PROVIDER, _LINK
    note_key_used(key)
    _KEY = key
    _PROVIDER = provider
    if _TEST is None:
        _LINK = {"mode": "live"}
    else:
        _LINK = {"mode": "test", "url": _TEST["url"], "key": _TEST["key"]}


def _connection_current():
    """True only while the connection record still matches the test route."""
    if _LINK is None or _PROVIDER not in LIVE_BASES:
        return False
    if _TEST is None:
        return _LINK["mode"] == "live"
    return (
        _LINK["mode"] == "test"
        and _loopback_url(_TEST["url"])
        and len(_TEST["key"]) >= 4
        and _LINK["url"] == _TEST["url"]
        and _LINK["key"] == _TEST["key"]
    )


def _import_generation():
    previous = os.environ.get("PYTHON_DOTENV_DISABLED")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    try:
        import generation

        return generation
    finally:
        if previous is None:
            os.environ.pop("PYTHON_DOTENV_DISABLED", None)
        else:
            os.environ["PYTHON_DOTENV_DISABLED"] = previous


def _loopback_url(url):
    match = _TEST_ADDRESS.fullmatch(str(url or "").strip())
    if match is None:
        return False
    port = match.group(1)
    return port is None or 1 <= int(port) <= 65535


def route_for_tests(base_url, api_key, answers):
    """Verifier-only stand-in. Loopback URL, invented key, scripted answers.

    Never reads environment variables. Never combines with a reader credential.
    A new address or key ends the connection. A refusal changes nothing.
    """
    global _TEST
    if not _loopback_url(base_url):
        raise ValueError("test routing accepts only a local address")
    key = str(api_key or "")
    if len(key) < 4:
        raise ValueError("test routing needs an invented key")
    if answers is not None and not isinstance(answers, (list, tuple)):
        raise ValueError("test routing needs a list of scripted answers")
    scripted = None if answers is None else [str(item) for item in answers]
    url = str(base_url).strip()
    kept = (
        _TEST is not None
        and (_TEST["url"], _TEST["key"]) == (url, key)
        and _connection_current()
    )
    if not kept:
        end_connection()
    _TEST = {"url": url, "key": key, "answers": scripted}


def clear_test_route():
    """Drop verifier routing and scripted answers between cases."""
    global _TEST
    if _TEST is not None:
        end_connection()
    _TEST = None


def _test_active():
    return _TEST is not None


def _read_hidden(label):
    """Hidden input only. None when it is canceled, fails or cannot be hidden."""
    with warnings.catch_warnings():
        # Without this, getpass warns and then reads the text where it can be seen.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            typed = getpass.getpass(label)
        except (KeyboardInterrupt, Exception):
            typed = None
    return typed


def _hidden_input(prompt):
    if _TEST is not None and _TEST["answers"] is not None:
        if not _TEST["answers"]:
            return None
        return _TEST["answers"].pop(0)
    return _read_hidden(prompt)


def confirm(text, instruction):
    """Ask for a hidden yes. The typed text is never stored or shown again."""
    show_plain(str(text))
    show_plain(str(instruction))
    show_plain(_HIDDEN_NOTE)
    try:
        typed = _hidden_input(_YES_LABEL)
    except KeyboardInterrupt:
        return False
    if typed is None:
        return False
    return str(typed).strip().casefold() == "yes"


def _provider_label(provider):
    if provider == "gemini":
        return "Gemini"
    if provider == "openai":
        return "OpenAI"
    if provider == "ollama":
        return "Ollama"
    return str(provider)


def connect_model(provider=None):
    end_connection()
    require_ready()
    generation = _import_generation()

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
    records = settle_unknown()
    _show_withheld(replies_only=True)
    if len(records) >= ATTEMPTS:
        stop(
            "next",
            "You have used all your attempts, so this step did not ask for a key. "
            + _still_shown(records)
            + "The recorded answers need no key: go back to Recorded answers at the start of Part 2.",
        )
    spec = generation.PROVIDERS[chosen]
    model = generation.model_name(chosen)
    if chosen == "ollama":
        question = (
            "Connect to Ollama on this computer, model "
            + model
            + "? No API key is needed. This step sends no request."
        )
    else:
        question = (
            "Connect to "
            + _provider_label(chosen)
            + ", model "
            + model
            + "? If you type yes, this step gets your API key. It sends no request."
        )
    if not confirm(
        question,
        "Type yes and press Enter to continue. Press Enter alone to cancel. Type only yes here, never an API key.",
    ):
        stop(
            "next",
            _CANCELED
            + " No model is connected. To try again, run this cell again. "
            "With no key, go back to Recorded answers at the start of Part 2.",
        )
    key = ""
    if spec["key_env"]:
        if _TEST is not None:
            key = _TEST["key"]
        elif in_colab():
            key = _colab_secret(spec["key_env"])
        else:
            key = _local_secret()
        if not key:
            stop(
                "next",
                "No key was entered. Run this cell again to try once more, "
                "or go back to Recorded answers at the start of Part 2. They need no key. No model is connected now.",
            )
    try:
        _open_connection(chosen, key)
        _show_connected(chosen, model)
    except BaseException:
        # A connection the reader was not told about is not left active.
        end_connection()
        raise


def _show_connected(chosen, model):
    left = ATTEMPTS - len(settle_unknown())
    log_event("connect", provider=chosen, result="ok")
    extra = " The notebook asks for your yes before each request."
    if chosen == "ollama":
        show_plain(
            "Ollama is local, model "
            + model
            + ". Nothing has been sent yet. "
            + str(left)
            + " of 4 attempts left."
            + extra
        )
        return
    show_plain(
        "Key ready for "
        + _provider_label(chosen)
        + ", model "
        + model
        + ". This step sent no request. "
        + str(left)
        + " of 4 attempts remain. The notebook will ask for your permission before each request."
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
            "No key? To see a recorded run, go back to Recorded answers at the start of Part 2.",
        )
    if not str(value or "").strip():
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            "No key? To see a recorded run, go back to Recorded answers at the start of Part 2.",
        )
    return str(value).strip()


def _local_secret():
    value = _read_hidden("API key: ")
    return str(value or "").strip()


# A reply arrived, so advice about the key or the internet could mislead here.
_UNUSABLE = (
    "The notebook received a reply, but it had no usable answer text. This used one attempt. "
    "The connection has ended, and the notebook no longer uses this key. To try again, "
    "run Step 2.1 again and come back to this step. If it happens again, use the recorded "
    "answers instead. They need no key: go back to Recorded answers at the start of Part 2."
)


def _still_shown(records):
    """The sentence about earlier answers. Left out when all of them were withheld."""
    withheld = any(item.get("error_type") in (EMPTY_SAVED, REFUSED_SAVED) for item in records)
    if withheld and not any(item["outcome"] == "ok" for item in records):
        return ""
    return "Answers you already have can still be shown: run their steps. "


def _refused_note(records, retry):
    """Explain an old saved reply that was refused. Nothing of the reply is shown."""
    kinds = [item.get("error_type") for item in records]
    if REFUSED_SAVED in kinds:
        show_plain(
            "An earlier session saved a reply for this prompt in a form the notebook can't check. "
            "The notebook doesn't show it and doesn't count it as an answer. "
            "The attempt it used stays used.\n\n"
            "The saved reply is still in this exercise's session records, "
            + _records_place()
            + ". This notebook does not delete it. "
            "A reply like this could contain an API key or part of one. To be safe:\n"
            + WITHHELD_ADVICE
            + "\n\n"
            + retry
        )
    elif EMPTY_SAVED in kinds:
        show_plain(
            "An earlier session saved a reply for this prompt that had no answer text. "
            "The notebook doesn't count it as an answer. The attempt it used stays used. " + retry
        )


class UnusableAnswer(Exception):
    """The provider replied without text to show. It never carries any of the reply."""


def _answer_text(response):
    """The answer text, exactly as sent. Any other reply is refused, never turned into text."""
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, KeyError, TypeError):
        content = None
    if usable_text(content):
        return content
    raise UnusableAnswer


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


def _mixed_note(record):
    provider = record.get("provider", "")
    model = record.get("model", "")
    others = []
    for item in read_requests():
        if item.get("outcome") != "ok":
            continue
        other_provider = item.get("provider", "")
        other_model = item.get("model", "")
        if (other_provider, other_model) != (provider, model):
            others.append(item)
    if not others:
        return
    other = others[-1]
    show_plain(
        "This answer came from "
        + str(provider)
        + ", "
        + str(model)
        + ". Another answer in this exercise came from "
        + str(other.get("provider", ""))
        + ", "
        + str(other.get("model", ""))
        + ". The model changed too, so don't compare them as if only the prompt changed."
    )


def _show_answer(record, again):
    label = "Stand-in" if record.get("kind") == "stand-in" else "Live"
    note = record.get("provider", _PROVIDER) + ", " + record.get("model", "") + "."
    if again:
        when = str(record.get("time", "")).replace("T", " ")
        note += " Shown again from " + when + ". Nothing was sent this time."
    show_labeled(label, record.get("text", ""), note)
    _mixed_note(record)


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
    content = _user_content(messages)
    if str(label) == "question alone":
        return content == _QUESTION
    lines = content.splitlines()
    last = lines[-1] if lines else ""
    if last != _QUESTION_LINE or len(content) != _PROMPT_LENGTH:
        return False
    if str(label) == "with the passage":
        return "15-day return window" in content
    if str(label) == "changed passage":
        return "20-day return window" in content and "15-day" not in content
    return False


def _what(label, messages):
    if not _recorded_prompt(label, messages):
        return
    text = _WHAT.get(str(label))
    if text:
        show_markdown(text)


def _request_question(provider, model, left):
    if provider == "ollama":
        lead = "Send one request to Ollama on this computer, model " + model + "?"
    else:
        lead = (
            "Send one request to "
            + _provider_label(provider)
            + ", model "
            + model
            + "?"
        )
    if left == 1:
        uses = " It uses your last attempt."
    else:
        uses = " It uses one of the " + str(left) + " attempts you have left."
    charge = ""
    if provider != "ollama":
        charge = " Your provider may charge you for it."
    return lead + uses + charge


def ask(label, messages, prediction, _timeout=None):
    require_ready()
    if not str(prediction).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. Then run this cell again.",
        )
    prompt_key = _prompt_key(messages)
    log_event("prediction", label=str(label), text=str(prediction))
    records = settle_unknown()
    stored = _stored(records, prompt_key)
    mine = [item for item in records if item.get("prompt") == prompt_key]
    if stored or not any(item.get("error_type") == REFUSED_SAVED for item in mine):
        _show_withheld(replies_only=True)  # Otherwise the note for this prompt says it.
    if stored:
        # A stored answer is shown, not sent. It does not use an attempt.
        log_event("shown_again", label=str(label), answer_kind=stored.get("kind", ""))
        _show_answer(stored, again=True)
        _attempts_line()
        _what(label, messages)
        return
    retry = "To ask again, run Step 2.1 and then this cell. Or use the recorded answers at the start of Part 2."
    if len(records) >= ATTEMPTS:
        retry = "You have no attempts left, so no new request can be sent. Use the recorded answers at the start of Part 2."
    elif _PROVIDER and _connection_current():
        retry = "You can ask again now. This cell asks for your yes first. Or use the recorded answers at the start of Part 2."
    _refused_note(mine, retry)
    if _unknown_for(records, prompt_key) and len(records) >= ATTEMPTS:
        stop("next", _INTERRUPTED_CAP)
    if len(records) >= ATTEMPTS:
        stop(
            "next",
            "You have used your four attempts. To see a recorded run, go back to Recorded answers at the start of Part 2.",
        )
    if _PROVIDER and not _connection_current():
        end_connection()
    if not _PROVIDER:
        stop("next", _NOT_CONNECTED)
    if _unknown_for(records, prompt_key):
        show_plain(_INTERRUPTED)
    left = ATTEMPTS - len(records)
    # One yes covers one request: this provider, this model, this connection.
    provider = _PROVIDER
    model = _import_generation().model_name(provider)
    link = _LINK
    if not confirm(
        _request_question(provider, model, left),
        "Type yes and press Enter to send it. Press Enter alone to cancel.",
    ):
        stop(
            "next",
            "Nothing was sent, and no attempt was used. To be asked again, run this cell again.",
        )
    unchanged = (
        _LINK is link
        and _PROVIDER == provider
        and _import_generation().model_name(provider) == model
        and _connection_current()
    )
    if not unchanged:
        end_connection()
        stop("next", _NOT_CONNECTED)
    kind = "stand-in" if link["mode"] == "test" else "live"
    number = len(records) + 1
    record = {
        "number": number,
        "time": datetime.now().isoformat(timespec="seconds"),
        "kind": kind,
        "provider": provider,
        "model": model,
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
        text = _send(messages, _timeout, provider, model, link)
    except Exception as exc:
        try:
            failed = _classify(exc)
        except Exception:
            failed = ("the request failed", "Exception", None)
    if failed is not None:
        phrase, type_name, status = failed
        # Recorded after the handler has ended, so an error here carries no
        # provider text. It is not swallowed, and the connection still ends.
        try:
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
        finally:
            end_connection()
        left_after = ATTEMPTS - len(read_requests())
        unusable = type_name == "UnusableAnswer"
        lead = "The request did not get an answer: " + phrase + "."
        if unusable:
            lead = "The notebook received no usable answer text from this request."
        if left_after <= 0:
            message = (
                lead
                + " It used your last attempt, so no new request can be sent. "
                "The connection has ended. "
                + _still_shown(read_requests())
                + "The recorded answers need no key: go back to Recorded answers at the start of Part 2."
            )
        elif unusable:
            message = _UNUSABLE
        else:
            message = (
                "The request did not get an answer: "
                + phrase
                + ". It used one of your attempts. The connection has ended, and the "
                "notebook no longer uses this key. Check the key and your internet connection. "
                "Then run Step 2.1 again and come back to this step. To go on without a key, "
                "go back to Recorded answers at the start of Part 2."
            )
        stop("problem", message, detail=_failure_detail(type_name, status))
    record["outcome"] = "ok"
    record["text"] = text
    record["checked"] = CHECKED
    stored_records = read_requests()
    if stored_records:
        stored_records[-1] = record
        write_requests(stored_records)
    log_event("request", number=number, mode=kind, outcome="ok", label=str(label))
    _show_answer(record, again=False)
    _confirm_once()
    _attempts_line()
    _what(label, messages)


def _new_client(client_class, **options):
    """Build the client with environment headers hidden, then put them back as they were."""
    held = {}
    try:
        for name in _SDK_HEADER_VARS:
            if name in os.environ:
                held[name] = os.environ[name]
                del os.environ[name]
        return client_class(**options)
    finally:
        try:
            os.environ.update(held)
        except BaseException:
            # An interrupt during the restore still restores every value.
            os.environ.update(held)
            raise


def _send(messages, timeout, provider=None, model=None, link=None):
    generation = _import_generation()
    from openai import DefaultHttpxClient, OpenAI

    provider = _PROVIDER if provider is None else provider
    link = _LINK if link is None else link
    if link is not _LINK or provider != _PROVIDER or not _connection_current():
        end_connection()
        stop("next", _NOT_CONNECTED)
    if model is None:
        model = generation.model_name(provider)
    test = link["mode"] == "test"
    # No redirect is followed. A request for this computer ignores proxy settings.
    transport = {"follow_redirects": False}
    if test:
        base, key = link["url"], link["key"]
    else:
        base = LIVE_BASES[provider]
        key = "ollama" if provider == "ollama" else _KEY
    if test or provider == "ollama":
        transport["trust_env"] = False
    http_client = DefaultHttpxClient(**transport)
    try:
        client = _new_client(
            OpenAI,
            api_key=key,
            base_url=base,
            timeout=60 if timeout is None else timeout,
            max_retries=0,
            http_client=http_client,
        )
        response = client.chat.completions.create(model=model, messages=messages)
        return _answer_text(response)
    finally:
        http_client.close()


def show_recorded_run():
    require_ready()
    path = RECORDING_PATH
    data = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("status") != "RECORDED":
        show_plain("No recorded run is available yet.")
        return
    answers = data.get("answers", {})
    for label in ("question alone", "with the passage", "changed passage"):
        show_labeled(
            "Recorded",
            str(answers.get(label, "")),
            data.get("provider", "")
            + ", "
            + data.get("model", "")
            + ", "
            + data.get("date", "")
            + ". "
            + label
            + ".",
        )
    show_markdown(
        "These answers were saved earlier. Reading them sent no request and used no attempt. "
        "Your next steps are under **Recorded answers**, above."
    )
    log_event("recorded_run_viewed")
