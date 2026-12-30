# AI in Practice Hub | https://aiinpracticehub.com
"""Connect to a model and send one request per distinct prompt."""

import contextlib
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
    HistoryStop,
    _STOP_LINE,
    _in_notebook,
    _records_place,
    _show_withheld,
    current_session_id,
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
_KEY = ""
_PROVIDER = ""
_CONNECTION = None
_MASKS = []
_YES_LABEL = "Type yes to continue: "
_HIDDEN_NOTE = "What you type is hidden."
_OPENAI_LIVE = "https://api.openai.com/v1"
_GEMINI_LIVE = "https://generativelanguage.googleapis.com/v1beta/openai/"
_OLLAMA_LIVE = "http://localhost:11434/v1"
_CANCELED_CONNECT = (
    "Canceled. This step did not ask for your key or connect to a model. Nothing was sent. "
    "No model is connected. To try again, run this cell again. With no key, go back to Recorded answers at the start of Part 2."
)
_CANCELED_REQUEST = (
    "Nothing was sent, and no attempt was used. To be asked again, run this cell again."
)
_NO_ATTEMPTS_CONNECT = (
    "You have used all your attempts, so this step did not ask for a key. "
    "%s"
    "The recorded answers need no key: go back to Recorded answers at the start of Part 2."
)
_NO_CONNECTION = (
    "No model is connected, and this step has no stored answer to show. "
    "Run Step 2.1 first, or go back to Recorded answers at the start of Part 2."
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
_MIXED_NOTE = (
    "This answer came from {provider}, {model}. Another answer in this exercise came from "
    "{other_provider}, {other_model}. The model changed too, so don't compare them as if only the prompt changed."
)
RECORDING_PATH = Path(__file__).resolve().parent / "recorded_live_run.json"
_TEST = {"active": False, "base_url": "", "key": "", "answers": None}
_MIXED_SHOWN = False
# Matched against the whole address. A stand-in is on this computer or it is refused.
_LOCAL_URL = re.compile(
    r"https?://(?:localhost|127[.]0[.]0[.]1)(?::([0-9]{1,5}))?(?:/[A-Za-z0-9._~/-]*)?",
    re.ASCII | re.IGNORECASE,
)
# The client reads these by itself. Only a live OpenAI connection may carry them.
_CLIENT_ENV = ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID")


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


def _remember_mask(secret):
    text = str(secret or "")
    if len(text) < 4:
        return
    item = (hashlib.sha256(text.encode("utf-8")).hexdigest(), len(text))
    if item not in _MASKS:
        _MASKS.append(item)


def masked_spans(text):
    """Where earlier keys appear, found by length and fingerprint. Never stores plaintext."""
    found = []
    for digest, length in _MASKS:
        for start in range(len(text) - length + 1):
            window = text[start : start + length]
            if hashlib.sha256(window.encode("utf-8")).hexdigest() == digest:
                found.append((start, start + length))
    return found


def mask_secrets(text):
    """Replace previously entered keys.

    Keys are looked for in the text as it arrived, so inserted masking text is
    never scanned again.
    """
    cleaned = str(text or "")
    return redact_spans(cleaned, masked_spans(cleaned))


def end_connection() -> None:
    """Drop the active key and provider. Masking fingerprints stay in this process only."""
    global _KEY, _PROVIDER, _CONNECTION
    if _KEY:
        _remember_mask(_KEY)
    _KEY = ""
    _PROVIDER = ""
    _CONNECTION = None


def _local_url(base_url):
    """The stand-in address without outer spaces, or None when it is not local."""
    address = str(base_url or "").strip()
    match = _LOCAL_URL.fullmatch(address)
    if match is None:
        return None
    port = match.group(1)
    if port is not None and not 1 <= int(port) <= 65535:
        return None
    return address


def _current_target():
    """Live, or the stand-in's address and key. None when the stand-in is not valid."""
    if not _TEST["active"]:
        return {"mode": "live", "url": "", "key": ""}
    url = _TEST["base_url"]
    key = _TEST["key"]
    if _local_url(url) != url or not isinstance(key, str) or len(key) < 4:
        return None
    return {"mode": "test", "url": url, "key": key}


def _connected():
    """True while the connection still matches the mode, address and key it was made with."""
    return bool(_PROVIDER) and _CONNECTION is not None and _CONNECTION == _current_target()


def route_for_tests(base_url, api_key, answers):
    """Verifier-only stand-in. Loopback URL, invented key, scripted answers.

    Never reads environment variables. Never combines with a reader credential.
    A refused registration changes nothing.
    """
    url = _local_url(base_url)
    if url is None:
        raise ValueError("test stand-in accepts only a local address")
    invented = str(api_key or "")
    if len(invented) < 4:
        raise ValueError("test stand-in needs an invented key of length at least 4")
    if answers is None:
        scripted = None
    elif isinstance(answers, (list, tuple)):
        scripted = [str(item) for item in answers]
    else:
        raise ValueError("test stand-in needs a list of scripted answers")
    # Only the same stand-in's own connection outlives a new registration.
    if _CONNECTION != {"mode": "test", "url": url, "key": invented} or not _connected():
        end_connection()
    _TEST["active"] = True
    _TEST["base_url"] = url
    _TEST["key"] = invented
    _TEST["answers"] = scripted


def clear_test_route():
    """Drop the stand-in, invented key, and unused answers between cases."""
    if _TEST["active"]:
        end_connection()
    _TEST["active"] = False
    _TEST["base_url"] = ""
    _TEST["key"] = ""
    _TEST["answers"] = None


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


def _provider_title(provider):
    return {"gemini": "Gemini", "openai": "OpenAI", "ollama": "Ollama"}.get(provider, provider)


def _read_hidden(prompt):
    """Return typed text, or None when safe hidden input is unavailable."""
    show_plain(_HIDDEN_NOTE)
    if _TEST["active"] and _TEST["answers"] is not None:
        if not _TEST["answers"]:
            return None
        return _TEST["answers"].pop(0)
    return _hidden_input(prompt)


def _hidden_input(label):
    """Typed text that was not echoed, or None when that cannot be done."""
    import getpass

    with warnings.catch_warnings():
        # The fallback warns and then reads with echo. Stop at the warning.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(label)
        except (KeyboardInterrupt, Exception):
            return None


def _accepted_yes(typed):
    if typed is None:
        return False
    return str(typed).strip().casefold() == "yes"


def confirm(text, instruction):
    """Ask for a hidden yes. The typed text is never shown, logged, or stored."""
    show_plain(text)
    show_plain(instruction)
    return _accepted_yes(_read_hidden(_YES_LABEL))


def _ask_yes(question, instruction):
    return confirm(question, instruction)


def connect_model(provider: str | None = None) -> None:
    global _KEY, _PROVIDER, _CONNECTION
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
        stop("next", _NO_ATTEMPTS_CONNECT % _still_shown(records))
    spec = generation.PROVIDERS[chosen]
    model = generation.model_name(chosen)
    title = _provider_title(chosen)
    if chosen == "ollama":
        question = (
            "Connect to Ollama on this computer, model " + model + "? No API key is needed. This step sends no request."
        )
    else:
        question = (
            "Connect to "
            + title
            + ", model "
            + model
            + "? If you type yes, this step gets your API key. It sends no request."
        )
    target = _current_target()
    if target is None:
        stop("next", _NO_CONNECTION)
    if not _ask_yes(
        question,
        "Type yes and press Enter to continue. Press Enter alone to cancel. Type only yes here, never an API key.",
    ):
        stop("next", _CANCELED_CONNECT)
    key = ""
    if spec["key_env"]:
        # A stand-in brings its own key. No reader secret is read for it.
        if target["mode"] == "test":
            key = target["key"]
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
        _remember_mask(key)
        if _current_target() != target:
            stop("next", _NO_CONNECTION)
        note_key_used(key)
        _KEY = key
        _PROVIDER = chosen
        _CONNECTION = target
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
            + title
            + ", model "
            + model
            + ". This step sent no request. "
            + str(left)
            + " of 4 attempts remain. The notebook will ask for your permission before each request."
        )
    except BaseException:
        end_connection()
        raise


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
                + "for it in Secrets, then run this cell again. No model is connected now.",
            )
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            + "No key? To see a recorded run, go back to Recorded answers at the start of Part 2. No model is connected now.",
        )
    if not str(value or "").strip():
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            + "No key? To see a recorded run, go back to Recorded answers at the start of Part 2. No model is connected now.",
        )
    return str(value).strip()


def _local_secret():
    value = _hidden_input("API key: ")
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


def _other_model(record):
    provider = str(record.get("provider") or "")
    model = str(record.get("model") or "")
    found = None
    for item in settle_unknown():
        if item.get("outcome") != "ok":
            continue
        other_provider = str(item.get("provider") or "")
        other_model = str(item.get("model") or "")
        if not other_provider or not other_model:
            continue
        if other_provider != provider or other_model != model:
            found = item
    return found


def _show_answer(record, again):
    global _MIXED_SHOWN

    label = "Stand-in" if record.get("kind") == "stand-in" else "Live"
    when = str(record.get("time", "")).replace("T", " ")
    note = (
        str(record.get("provider") or "")
        + ", "
        + str(record.get("model") or "")
        + ", "
        + when
        + "."
    )
    show_labeled(label, record.get("text", ""), note)
    if again:
        show_plain("Shown again from " + when + ". Nothing was sent this time.")
    other = _other_model(record)
    if other and not _MIXED_SHOWN:
        show_plain(
            _MIXED_NOTE.format(
                provider=record.get("provider", ""),
                model=record.get("model", ""),
                other_provider=other.get("provider", ""),
                other_model=other.get("model", ""),
            )
        )
        _MIXED_SHOWN = True


def reset_mixed_note():
    """Start a new cell run for the mixed-model note. The notebook never calls this."""
    global _MIXED_SHOWN
    _MIXED_SHOWN = False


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


def _request_question(left, provider, model):
    title = _provider_title(provider)
    if provider == "ollama":
        question = (
            "Send one request to Ollama on this computer, model "
            + model
            + "? It uses one of the "
            + str(left)
            + " attempts you have left."
        )
        if left == 1:
            question = (
                "Send one request to Ollama on this computer, model "
                + model
                + "? It uses your last attempt."
            )
        return question
    question = (
        "Send one request to "
        + title
        + ", model "
        + model
        + "? It uses one of the "
        + str(left)
        + " attempts you have left. Your provider may charge you for it."
    )
    if left == 1:
        question = (
            "Send one request to "
            + title
            + ", model "
            + model
            + "? It uses your last attempt. Your provider may charge you for it."
        )
    return question


def _confirm_request(provider, model):
    left = ATTEMPTS - len(settle_unknown())
    return _ask_yes(
        _request_question(left, provider, model),
        "Type yes and press Enter to send it. Press Enter alone to cancel.",
    )


def ask(label: str, messages: list, prediction: str, _timeout: float | None = None) -> None:
    reset_mixed_note()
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
        log_event("shown_again", label=str(label), answer_kind=stored.get("kind", ""))
        _show_answer(stored, again=True)
        _token_line(stored)
        _attempts_line()
        _what(label, messages)
        return
    retry = "To ask again, run Step 2.1 and then this cell. Or use the recorded answers at the start of Part 2."
    if len(records) >= ATTEMPTS:
        retry = "You have no attempts left, so no new request can be sent. Use the recorded answers at the start of Part 2."
    elif _connected():
        retry = "You can ask again now. This cell asks for your yes first. Or use the recorded answers at the start of Part 2."
    _refused_note(mine, retry)
    if len(records) >= ATTEMPTS:
        if _unknown_for(records, prompt_key):
            stop("next", _INTERRUPTED_CAP)
        stop(
            "next",
            "You have used your four attempts. To see a recorded run, go back to Recorded answers at the start of Part 2.",
        )
    if not _connected():
        end_connection()
        stop("next", _NO_CONNECTION)
    # One yes covers this provider, model and connection, and nothing else.
    generation = _import_generation()
    provider, connection = _PROVIDER, _CONNECTION
    model = generation.model_name(provider)
    if _unknown_for(records, prompt_key):
        _begin_turn(_INTERRUPTED)
        if not _confirm_request(provider, model):
            stop("next", _CANCELED_REQUEST)
        records = read_requests()
    elif not _confirm_request(provider, model):
        stop("next", _CANCELED_REQUEST)
    if (
        _PROVIDER != provider
        or generation.model_name(provider) != model
        or _CONNECTION is not connection
        or not _connected()
    ):
        end_connection()
        stop("next", _NO_CONNECTION)

    kind = "stand-in" if connection["mode"] == "test" else "live"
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
        text, tokens = _send(messages, _timeout, provider, model)
    except Exception as exc:
        try:
            failed = _classify(exc)
        except Exception:
            failed = ("the request failed", "Exception", None)
    if failed is not None:
        phrase, type_name, status = failed
        # Recorded after the handler has ended, so an error here carries no
        # provider text either. It propagates, and the connection still ends.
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
        left = ATTEMPTS - len(read_requests())
        unusable = type_name == "UnusableAnswer"
        lead = "The request did not get an answer: " + phrase + "."
        if unusable:
            lead = "The notebook received no usable answer text from this request."
        if left <= 0:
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
                + ". It used one of your attempts. The connection has ended, and the notebook no longer uses this key. "
                "Check the key and your internet connection. Then run Step 2.1 again and come back to this step. "
                "To go on without a key, go back to Recorded answers at the start of Part 2."
            )
        stop("problem", message, detail=_failure_detail(type_name, status))
    record["outcome"] = "ok"
    record["text"] = text
    record["checked"] = CHECKED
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


def _live_base(provider):
    return {"openai": _OPENAI_LIVE, "gemini": _GEMINI_LIVE, "ollama": _OLLAMA_LIVE}[provider]


@contextlib.contextmanager
def _without_client_environment():
    """Hide environment headers while the client is built, then put them back as they were."""
    saved = {}
    try:
        for name in _CLIENT_ENV:
            if name in os.environ:
                saved[name] = os.environ[name]
                del os.environ[name]
        yield
    finally:
        try:
            os.environ.update(saved)
        except BaseException:
            # An interrupt during the restore still restores every value.
            os.environ.update(saved)
            raise


def _send(messages, timeout, provider, model):
    """One request on the current connection. No retry and no redirect."""
    if provider != _PROVIDER or not _connected():
        raise RuntimeError("no connection for this request")
    from openai import DefaultHttpxClient, OpenAI

    test = _CONNECTION["mode"] == "test"
    if test:
        base = _CONNECTION["url"]
        api_key = _CONNECTION["key"]
    else:
        base = _live_base(provider)
        api_key = _KEY or "ollama"
    options = {"follow_redirects": False}
    if test or provider == "ollama":
        # A proxy setting must not carry a loopback request somewhere else.
        options["trust_env"] = False
    with DefaultHttpxClient(**options) as http_client:
        with _without_client_environment():
            client = OpenAI(
                api_key=api_key,
                base_url=base,
                timeout=60 if timeout is None else timeout,
                max_retries=0,
                http_client=http_client,
            )
        response = client.chat.completions.create(model=model, messages=messages)
    return _answer_text(response), _reported_tokens(response)


def _positive_count(record):
    if not record:
        return None
    value = record.get("input_tokens")
    if type(value) is int and value > 0:
        return value
    return None


def input_tokens(prompt_rag, prompt_long):
    """Reported counts only when both current prompts have a matching pair.

    Each prompt uses the latest ok record with that prompt key, the answer
    the step would show again. Both estimates are used unless both answers
    exist, name the same nonempty provider and model, and both counts are
    positive integers. Sends nothing. Needs no key and no connection.
    """
    try:
        records = settle_unknown()
        _show_withheld(replies_only=True)
    except HistoryStop:
        records = []  # The estimates need no saved answer.
    rag = _stored(records, _prompt_key(prompt_rag))
    long = _stored(records, _prompt_key(prompt_long))
    rag_count = _positive_count(rag)
    long_count = _positive_count(long)
    rag_provider = str((rag or {}).get("provider") or "")
    long_provider = str((long or {}).get("provider") or "")
    rag_model = str((rag or {}).get("model") or "")
    long_model = str((long or {}).get("model") or "")
    matched = (
        rag is not None
        and long is not None
        and rag_count is not None
        and long_count is not None
        and rag_provider
        and rag_model
        and rag_provider == long_provider
        and rag_model == long_model
    )
    if matched:
        note = (
            "Both counts were reported by "
            + rag_provider
            + ", "
            + rag_model
            + ", for the prompts as they are now."
        )
        return rag_count, long_count, note
    note = (
        "Both numbers are estimates: the characters divided by four. "
        "This notebook has no matching pair of reported counts for these prompts."
    )
    return None, None, note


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
        show_labeled(
            "Recorded",
            str(item.get("text", "")),
            data.get("provider", "")
            + ", "
            + data.get("model", "")
            + ", "
            + data.get("date", "")
            + ". "
            + str(item.get("label", ""))
            + ".",
        )
    show_plain(
        "These answers were saved earlier. Reading them sent no request and used no attempt. "
        "If you haven't completed Part 1 in this session, run it first. Then run both code cells "
        "in Step 2.4. Complete Stop point 2 and run the final cell."
    )
    log_event("recorded_run_viewed")
