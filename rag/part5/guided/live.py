# AI in Practice Hub | https://aiinpracticehub.com
"""Connect to a model, show the message, and keep the six-request cap."""

import hashlib
import json
import os
import re
import warnings
from datetime import datetime
from pathlib import Path

from guided.setup import (
    EMPTY_SAVED,
    REFUSED_SAVED,
    WITHHELD_ADVICE,
    GuidedStop,
    _STOP_LINE,
    _in_notebook,
    _records_place,
    current_session_id,
    in_colab,
    log_event,
    note_key_used,
    project_dir,
    read_requests,
    require_ready,
    settle_unknown,
    show_block,
    show_labeled,
    show_plain,
    stop,
    usable_text,
    write_requests,
)

PILOT_PROVIDER = "gemini"
GUIDED_SETTINGS = (("recursive", 500, 0), ("fixed", 1000, 100))
_KEY = ""
_PROVIDER = ""
_TIMEOUT = 60
_CONFIRMED = False
_ENDED_KEYS = []
_TEST_ROUTE = None
# Set when a connection is made: live mode, or the test route it belongs to.
_CONNECTION = None
_MIXED_NOTE_SHOWN = False
# The only addresses a test stand-in may have. Matched against the whole address.
_LOCAL_URL = re.compile(
    "https?://(?:localhost|127[.]0[.]0[.]1)(?::([0-9]{1,5}))?(?:/[A-Za-z0-9._~/-]*)?",
    re.ASCII | re.IGNORECASE,
)
# SDK settings that add headers from the environment. Hidden while any client is built.
_SDK_HEADER_ENV = ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID")
RECORDING_PATH = Path(__file__).resolve().parent / "recorded_live_run.json"
_INTERRUPTED = (
    "An earlier request for this step was interrupted. Its outcome is unknown, "
    "and it used one of your six attempts. Nothing has been sent now."
)
_YES_LABEL = "Type yes to continue: "
_HIDDEN_LINE = "What you type is hidden."
_CANCELED = (
    "Canceled. This step did not ask for your key or connect to a model. Nothing was sent."
)
_ONE_LEFT = "This step has one attempt left. Run it again to send it."
_NO_ANSWER = {
    "recursive-500-0": (
        "This step has used its three attempts, and no answer was received. "
        "There is nothing to label for it. Skip Step 3.4 and continue with Step 3.5. "
        "To see a recorded run, go back to Recorded answers at the start of Part 3."
    ),
    "fixed-1000-100": (
        "This step has used its three attempts, and no answer was received. "
        "There is nothing to label for it. Skip the labels below and go to Part 4. "
        "To see a recorded run, go back to Recorded answers at the start of Part 3."
    ),
}


def _providers():
    generation = _import_generation()
    return generation.PROVIDERS


def _import_generation():
    """Import generation with dotenv loading disabled for this import only."""
    previous = os.environ.get("PYTHON_DOTENV_DISABLED")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    try:
        import generation
    finally:
        if previous is None:
            os.environ.pop("PYTHON_DOTENV_DISABLED", None)
        else:
            os.environ["PYTHON_DOTENV_DISABLED"] = previous
    return generation


def ended_key_fingerprints():
    return list(_ENDED_KEYS)


def end_connection():
    """Drop the active key and provider. Keep only a fingerprint for later masking."""
    global _KEY, _PROVIDER, _CONFIRMED, _CONNECTION
    if _KEY:
        _ENDED_KEYS.append((len(_KEY), hashlib.sha256(_KEY.encode("utf-8")).hexdigest()))
    _KEY = ""
    _PROVIDER = ""
    _CONFIRMED = False
    _CONNECTION = None


def _local_url(url):
    match = _LOCAL_URL.fullmatch(url)
    if match is None:
        return False
    port = match.group(1)
    return port is None or 1 <= int(port) <= 65535


def _connection_record():
    """What a connection made now belongs to: the test route, or live mode."""
    if _TEST_ROUTE is None:
        return {"mode": "live"}
    return {"mode": "test", "url": _TEST_ROUTE["url"], "key": _TEST_ROUTE["key"]}


def _connection_matches_route():
    if _CONNECTION is None or _CONNECTION != _connection_record():
        return False
    if _CONNECTION["mode"] == "live":
        return True
    return _local_url(_CONNECTION["url"]) and len(_CONNECTION["key"]) >= 4


def route_for_tests(base_url, api_key, answers):
    """Verifier-only stand-in. Loopback URL, invented key, scripted answers.

    Never reads environment variables. Never combines with a reader credential.
    A new or different route ends the current connection.
    """
    global _TEST_ROUTE
    url = str(base_url or "").strip()
    key = str(api_key or "")
    if not _local_url(url):
        raise ValueError("test route must be a loopback address")
    if len(key) < 4:
        raise ValueError("test key must be an invented fixture")
    # None keeps real hidden input so the stdin confirmation check can still run.
    if answers is not None and not isinstance(answers, (list, tuple)):
        raise ValueError("test answers must be a list")
    stored = None if answers is None else [str(answer) for answer in answers]
    _TEST_ROUTE = {"url": url, "key": key, "answers": stored}
    # Only a test connection for this same address and key is kept.
    if _CONNECTION != _connection_record():
        end_connection()


def clear_test_route():
    global _TEST_ROUTE
    if _TEST_ROUTE is None:
        return
    _TEST_ROUTE = None
    end_connection()


def _next_test_answer():
    if _TEST_ROUTE is None:
        return None
    answers = _TEST_ROUTE["answers"]
    if answers is None:
        return None
    if not answers:
        return ""
    return answers.pop(0)


def _hidden_input(label):
    """Hidden input only. None means it was canceled or could not be hidden."""
    import getpass

    with warnings.catch_warnings():
        # getpass warns before it falls back to visible input. Fail there instead.
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(label)
        except (KeyboardInterrupt, Exception):
            return None


def confirm(text, instruction):
    """Ask for a hidden yes. Unavailable safe input counts as cancellation."""
    show_plain(text)
    show_plain(instruction)
    show_plain(_HIDDEN_LINE)
    typed = _next_test_answer()
    if typed is None:
        typed = _hidden_input(_YES_LABEL)
    return typed is not None and str(typed).strip().casefold() == "yes"


def _provider_label(name):
    if name == "openai":
        return "OpenAI"
    if name == "gemini":
        return "Gemini"
    if name == "ollama":
        return "Ollama"
    return name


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
                "Use gemini or openai. Then run Step 3.1 again.",
            )
    elif chosen not in {"gemini", "openai"}:
        stop(
            "problem",
            "That provider is not available. Use gemini, openai, or ollama on your own computer. "
            "Then run Step 3.1 again.",
        )
    left = 6 - len(settle_unknown())
    if left <= 0:
        stop(
            "next",
            "You have used all your attempts, so this step did not ask for a key. Answers you already have can still be shown: run their steps. The recorded answers need no key: go back to Recorded answers at the start of Part 3.",
        )
    model = generation.model_name(chosen)
    label = _provider_label(chosen)
    if chosen == "ollama":
        question = (
            "Connect to Ollama on this computer, model "
            + model
            + "? No API key is needed. This step sends no request."
        )
    else:
        question = (
            "Connect to "
            + label
            + ", model "
            + model
            + "? If you type yes, this step gets your API key. It sends no request."
        )
    connection = _connection_record()
    agreed = confirm(
        question,
        "Type yes and press Enter to continue. Press Enter alone to cancel. Type only yes here, never an API key.",
    )
    # A yes does not carry over to a route that changed while it was typed.
    if not agreed or connection != _connection_record():
        stop(
            "next",
            _CANCELED
            + " No model is connected. To try again, run this cell again. With no key, go back to Recorded answers at the start of Part 3. Then go to Part 4.",
        )
    spec = generation.PROVIDERS[chosen]
    key = ""
    if spec["key_env"]:
        if connection["mode"] == "test":
            key = connection["key"]
        elif in_colab():
            key = _colab_secret(spec["key_env"])
        else:
            key = _local_secret()
        if not key:
            stop(
                "next",
                "No key was entered. Run this cell again to try once more, or go to Part 4. It needs no key. No model is connected now.",
            )
    try:
        note_key_used(key)
        _KEY = key
        _PROVIDER = chosen
        _CONNECTION = connection
        log_event("connect", provider=chosen, result="ok")
        if chosen == "ollama":
            show_plain(
                "Ollama is local, model "
                + model
                + ". Nothing has been sent yet. "
                + str(left)
                + " of 6 attempts left. The notebook asks for your yes before each request."
            )
            return
        show_plain(
            "Key ready for "
            + label
            + ", model "
            + model
            + ". This step sent no request. "
            + str(left)
            + " of 6 attempts remain. The notebook will ask for your permission before each request."
        )
    except BaseException:
        # A connection that did not finish is not left behind.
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
                "for it in Secrets, then run this cell again. No model is connected now.",
            )
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            "To skip Part 3, go to Part 4. No model is connected now.",
        )
    if not str(value or "").strip():
        stop(
            "next",
            "No secret named "
            + name
            + " was found. Add it in Secrets (the key icon), then run this cell again. "
            "To skip Part 3, go to Part 4. No model is connected now.",
        )
    return str(value).strip()


def _local_secret():
    value = _hidden_input("API key: ")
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


def _system_prompt():
    """Read SYSTEM_PROMPT from generation.py without importing or executing it."""
    import ast

    path = project_dir() / "part5" / "generation.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "SYSTEM_PROMPT":
                value = ast.literal_eval(node.value)
                if isinstance(value, str) and value:
                    return value
    stop(
        "problem",
        "The project instruction could not be read. Run Step 0.1 again.",
    )


def _messages(question, chunks):
    blocks = ["[" + chunk["id"] + "]\n" + chunk["text"] for chunk in chunks]
    context = "\n\n---\n\n".join(blocks)
    return [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": "Context:\n" + context + "\n\nQuestion: " + question},
    ]


def show_message(qid, setting):
    require_ready()
    import evidence

    question = next(item["text"] for item in evidence.load_rules()["questions"] if item["id"] == qid)
    chunks = _chunks_for(qid, setting)
    messages = _messages(question, chunks)
    show_labeled("Instruction", messages[0]["content"])
    show_labeled("Message", messages[1]["content"])


# A reply arrived, so advice about the key or the internet could mislead here.
_UNUSABLE = (
    "The notebook received a reply, but it had no usable answer text. This used one attempt for this step. Answers you already have are kept. "
    "The connection has ended, and the notebook no longer uses this key. To try again, "
    "run Step 3.1 again and come back to this step. If it happens again, use the recorded "
    "answers instead. They need no key: go back to Recorded answers at the start of Part 3."
)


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


def _attempts_left(name):
    records = settle_unknown()
    step_records = [item for item in records if item.get("setting") == name]
    remaining = max(0, 3 - len(step_records))
    room = max(0, 6 - len(records))
    return min(remaining, room)


def _request_question(left):
    generation = _import_generation()
    model = generation.model_name(_PROVIDER)
    label = _provider_label(_PROVIDER)
    if _PROVIDER == "ollama":
        question = (
            "Send one request to Ollama on this computer, model "
            + model
            + "? It uses one of the "
            + str(left)
            + " attempts this step has left."
        )
    else:
        question = (
            "Send one request to "
            + label
            + ", model "
            + model
            + "? It uses one of the "
            + str(left)
            + " attempts this step has left. Your provider may charge you for it."
        )
    if left == 1:
        question = question.replace(
            "It uses one of the 1 attempts this step has left.",
            "It uses this step's last attempt.",
        )
        if _PROVIDER != "ollama" and "this step's last attempt" not in question:
            question = (
                "Send one request to "
                + label
                + ", model "
                + model
                + "? It uses this step's last attempt. Your provider may charge you for it."
            )
        elif _PROVIDER == "ollama":
            question = (
                "Send one request to Ollama on this computer, model "
                + model
                + "? It uses this step's last attempt."
            )
    return question


def _reader_confirms(name):
    """True only for a hidden typed yes. The typed text is never logged."""
    left = _attempts_left(name)
    return confirm(
        _request_question(left),
        "Type yes and press Enter to send it. Press Enter alone to cancel.",
    )


def _require_connection(answered):
    """Stop, sending nothing, unless the connection still fits the test route or live mode."""
    if _PROVIDER and _connection_matches_route():
        return
    end_connection()
    if answered:
        stop(
            "next",
            "No model is connected, so no new request was sent. To ask for another answer, run Step 3.1, then run this cell again. You decide before each request.",
        )
    stop("next", "No model is connected. Run Step 3.1 first, or go back to Recorded answers at the start of Part 3, and then go to Part 4.")


def _cap_follow_up(name, answers):
    """What a step with no attempts left still tells the reader. Sends nothing."""
    count = len(answers)
    if count == 0:
        stop("next", _NO_ANSWER[name])
    if count < 3:
        show_plain(_used_line(count))


def ask_model(qid, setting, expectation, _timeout=None):
    global _MIXED_NOTE_SHOWN
    _MIXED_NOTE_SHOWN = False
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
    log_event("prediction", step=_step_name(name), text=str(expectation))
    records = settle_unknown()
    had = [item for item in records if item.get("setting") == name and item.get("outcome") == "ok"]
    step_records = [item for item in records if item.get("setting") == name]
    remaining = max(0, 3 - len(step_records))
    room = max(0, 6 - len(records))
    to_send = min(remaining, room)
    unknown = any(item.get("outcome") == "unknown" for item in step_records)
    if had:
        _show_stored(had)
    retry = "To ask again, run Step 3.1 and then this cell. Or use the recorded answers at the start of Part 3."
    if room == 0:
        retry = "You have no attempts left, so no new request can be sent. Use the recorded answers at the start of Part 3."
    elif remaining == 0:
        retry = "You have no attempts left for this step. Use the recorded answers at the start of Part 3."
    elif _PROVIDER and _connection_matches_route():
        retry = "You can ask again now. This cell asks for your yes first. Or use the recorded answers at the start of Part 3."
    _refused_note(step_records, retry)
    if to_send == 0:
        _attempts_line()
        if len(step_records) >= 3:
            _cap_follow_up(name, had)
        return
    _require_connection(bool(had))
    if unknown:
        _begin_turn(_INTERRUPTED)
        to_send = 1
    import evidence

    generation = _import_generation()
    question = next(item["text"] for item in evidence.load_rules()["questions"] if item["id"] == qid)
    chunks = _chunks_for(qid, setting)
    messages = _messages(question, chunks)
    prompt_hash = hashlib.sha256(
        json.dumps(messages, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    received = []
    got_new = False
    for _offset in range(to_send):
        _require_connection(bool(had or received))
        # One yes covers one request: this provider, model and connection.
        provider = _PROVIDER
        model = generation.model_name(provider)
        connection = _CONNECTION
        if not _reader_confirms(name):
            if received:
                stop(
                    "next",
                    "No further request was sent, and no attempt was used for it. To ask for another answer, run this cell again. You decide before each request.",
                )
            stop(
                "next",
                "Nothing was sent, and no attempt was used. To be asked again, run this cell again.",
            )
        if (
            _PROVIDER != provider
            or _CONNECTION is not connection
            or generation.model_name(provider) != model
        ):
            end_connection()
        _require_connection(bool(had or received))
        kind = "stand-in" if connection["mode"] == "test" else "live"
        number = len(read_requests()) + 1
        record = {
            "setting": name,
            "number": number,
            "time": datetime.now().isoformat(timespec="seconds"),
            "kind": kind,
            "provider": provider,
            "model": model,
            "outcome": "pending",
            "session_id": current_session_id(),
            "prompt": prompt_hash,
        }
        stored = read_requests()
        stored.append(record)
        write_requests(stored)
        failed = None
        try:
            text = _send(messages, connection, provider, model, _timeout)
        except Exception as exc:
            # Only classify here. Anything raised inside this handler, the stop or a
            # failure to record, would keep the provider exception as context.
            try:
                failed = _classify(exc)
            except Exception:
                failed = ("the request failed", "Exception", None)
        if failed is not None:
            phrase, type_name, status = failed
            try:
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
            finally:
                # Drop the key even if recording the failure itself fails.
                end_connection()
            _attempts_line()
            left_after = _attempts_left(name)
            unusable = type_name == "UnusableAnswer"
            lead = "The request did not get an answer: " + phrase + "."
            if unusable:
                lead = "The notebook received no usable answer text from this request."
            if 6 - len(read_requests()) <= 0:
                stop(
                    "problem",
                    lead
                    + " It used your last attempt, so no new request can be sent. The connection has ended. Answers you already have can still be shown: run their steps. The recorded answers need no key: go back to Recorded answers at the start of Part 3.",
                    detail=_failure_detail(type_name, status),
                )
            if left_after <= 0:
                stop(
                    "problem",
                    lead
                    + " It used this step’s last attempt. The connection has ended. Run this cell again to see any answers you have and what to do next. That sends nothing. The recorded answers need no key: go back to Recorded answers at the start of Part 3.",
                    detail=_failure_detail(type_name, status),
                )
            if unusable:
                stop("problem", _UNUSABLE, detail=_failure_detail(type_name, status))
            stop(
                "problem",
                "The request did not get an answer: "
                + phrase
                + ". It used one of your attempts. The connection has ended, and the notebook no longer uses this key. Check the key and your internet connection. Then run Step 3.1 again and come back to this step. To go on without a key, go back to Recorded answers at the start of Part 3. Then go to Part 4.",
                detail=_failure_detail(type_name, status),
            )
        record["outcome"] = "ok"
        record["text"] = text
        stored = read_requests()
        stored[-1] = record
        write_requests(stored)
        log_event("request", setting=name, number=number, mode=kind, outcome="ok")
        received.append(record)
        got_new = True
        _show_answers([record])
        if got_new:
            _confirm_once()
    _attempts_line()
    step_now = requests_for(name)
    answers_now = [item for item in step_now if item.get("outcome") == "ok"]
    left = max(0, 3 - len(step_now))
    if got_new and left == 1:
        show_plain(_ONE_LEFT)
    if len(step_now) >= 3 and 1 <= len(answers_now) <= 2:
        show_plain(_used_line(len(answers_now)))


def _new_client(direct, **kwargs):
    """A client that never follows a redirect. Returns it with its HTTP client."""
    from openai import DefaultHttpxClient, OpenAI

    options = {"follow_redirects": False}
    if direct:
        # A proxy setting must not carry a request meant for this computer elsewhere.
        options["trust_env"] = False
    held = {}
    try:
        # The SDK reads these only while a client is built. Hidden here, they
        # cannot add headers to a request made with the key the reader chose.
        for name in _SDK_HEADER_ENV:
            if name in os.environ:
                held[name] = os.environ[name]
                del os.environ[name]
        http_client = DefaultHttpxClient(**options)
        return OpenAI(http_client=http_client, **kwargs), http_client
    finally:
        try:
            os.environ.update(held)
        except BaseException:
            # An interrupt during the restore still restores every value.
            os.environ.update(held)
            raise


def _send(messages, connection, provider, model, timeout):
    """One request to the destination the yes was given for."""
    if connection["mode"] == "test":
        base = connection["url"]
        api_key = connection["key"]
    elif provider == "openai":
        base = "https://api.openai.com/v1"
        api_key = _KEY
    elif provider == "gemini":
        base = "https://generativelanguage.googleapis.com/v1beta/openai/"
        api_key = _KEY
    elif provider == "ollama":
        base = "http://localhost:11434/v1"
        api_key = "ollama"
    else:
        raise RuntimeError("live request has no named destination")
    client, http_client = _new_client(
        connection["mode"] == "test" or provider == "ollama",
        api_key=api_key,
        base_url=base,
        timeout=_TIMEOUT if timeout is None else timeout,
        max_retries=0,
    )
    try:
        response = client.chat.completions.create(model=model, messages=messages)
        return _answer_text(response)
    finally:
        http_client.close()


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
        show_labeled(
            label,
            record.get("text", ""),
            record.get("provider", "")
            + ", "
            + record.get("model", "")
            + ". "
            + str(record.get("number", ""))
            + ". Shown again from "
            + when
            + ". Nothing was sent this time.",
        )
        _maybe_mixed_note(record)
        # kind is log_event's own argument, so the answer's kind uses another name.
        log_event(
            "shown_again",
            setting=record.get("setting", ""),
            number=record.get("number"),
            answer_kind=record.get("kind", ""),
            answer_time=record.get("time", ""),
        )


def _maybe_mixed_note(record):
    global _MIXED_NOTE_SHOWN
    if _MIXED_NOTE_SHOWN:
        return
    current = (record.get("provider", ""), record.get("model", ""))
    for item in read_requests():
        if item.get("outcome") != "ok":
            continue
        other = (item.get("provider", ""), item.get("model", ""))
        if other != current and other[0] and other[1]:
            show_plain(
                "The answers in this exercise come from more than one model. The line above each answer names it. Don't compare the two settings as if only the chunks changed."
            )
            _MIXED_NOTE_SHOWN = True
            return


def _show_answers(records):
    for record in records:
        label = "Stand-in" if record.get("kind") == "stand-in" else "Live"
        show_labeled(
            label,
            record.get("text", ""),
            record.get("provider", _PROVIDER)
            + ", "
            + record.get("model", "")
            + ". "
            + str(record.get("number", ""))
            + ".",
        )
        _maybe_mixed_note(record)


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
            show_labeled(
                "Recorded",
                text,
                data.get("provider", "")
                + ", "
                + data.get("model", "")
                + ", "
                + data.get("date", "")
                + ". "
                + setting
                + " "
                + str(index)
                + ".",
            )
    show_plain("These answers were saved earlier. Reading them sent no request and used no attempt. Continue with Part 4. It needs no key.")
    log_event("recorded_run_viewed")
