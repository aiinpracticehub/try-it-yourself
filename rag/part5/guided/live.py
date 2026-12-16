# AI in Practice Hub | https://aiinpracticehub.com
"""Connect to a model, show the message, and keep the six-request cap."""

import os
from datetime import datetime

from guided.setup import (
    in_colab,
    log_event,
    read_requests,
    require_ready,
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
            stop("problem", "Ollama is available on your own computer, not in Colab.")
    elif chosen not in generation.PROVIDERS:
        stop(
            "problem",
            "That provider is not available. Use the default, or ollama on your own computer.",
        )
    spec = generation.PROVIDERS[chosen]
    key = ""
    if spec["key_env"]:
        if in_colab():
            key = _colab_secret(spec["key_env"])
        else:
            key = _local_secret()
        if not key:
            stop("next", "No key was entered. Run this cell again to try once more, or go to Part 4. It needs no key.")
    _KEY = key
    _PROVIDER = chosen
    left = 6 - len(read_requests())
    log_event("connect", provider=chosen, result="ok")
    show_plain(
        "Connected to " + chosen + " " + generation.model_name(chosen) + ". " + str(left) + " requests left."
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


def _redact(text, key):
    cleaned = text
    if key and key in cleaned:
        cleaned = cleaned.replace(key, "[redacted]")
    return cleaned.splitlines()[0][:300]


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
    if not _PROVIDER:
        stop("next", "No model is connected. Run Step 3.1 first, or go to Part 4.")
    name = _setting_name(setting)
    had = answers_for(name)
    if had:
        _show_answers(had, again=True)
    already = len(requests_for(name))
    remaining = max(0, 3 - already)
    room = max(0, 6 - len(read_requests()))
    to_send = min(remaining, room)
    if to_send == 0:
        show_plain(str(len(read_requests())) + " of 6 requests used.")
        log_event("prediction", step="3.3" if name.startswith("recursive") else "3.6", text=str(expectation))
        return
    import evidence
    import generation

    question = next(item["text"] for item in evidence.load_rules()["questions"] if item["id"] == qid)
    chunks = _chunks_for(qid, setting)
    messages = _messages(question, chunks)
    test_url = os.environ.get("PART5_GUIDED_TEST_BASE_URL", "").strip()
    kind = "stand-in" if test_url else "live"
    received = list(had)
    for offset in range(to_send):
        number = len(read_requests()) + 1
        record = {
            "setting": name,
            "number": number,
            "time": datetime.now().isoformat(timespec="seconds"),
            "kind": kind,
            "provider": _PROVIDER,
            "model": generation.model_name(_PROVIDER),
            "outcome": "pending",
        }
        records = read_requests()
        records.append(record)
        write_requests(records)
        try:
            text = _send(messages, test_url, _timeout)
        except Exception as exc:
            reason = type(exc).__name__ + ": " + _redact(str(exc), _KEY)
            record["outcome"] = "error"
            record["reason"] = reason
            records = read_requests()
            records[-1] = record
            write_requests(records)
            log_event("request", setting=name, number=number, mode=kind, outcome="error")
            if received:
                _show_answers(received, again=False)
            stop(
                "problem",
                "Request "
                + str(number)
                + " did not succeed: "
                + reason
                + ". It counts toward your six. Run this cell again to send the "
                "requests this setting has left, or run show_recorded_run() and go to Part 4.",
            )
        record["outcome"] = "ok"
        record["text"] = text
        records = read_requests()
        records[-1] = record
        write_requests(records)
        log_event("request", setting=name, number=number, mode=kind, outcome="ok")
        received.append(record)
    _show_answers(received, again=False)
    show_plain(str(len(read_requests())) + " of 6 requests used.")
    log_event("prediction", step="3.3" if name.startswith("recursive") else "3.6", text=str(expectation))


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


def _show_answers(records, again):
    import generation

    for record in records:
        label = "Stand-in" if record.get("kind") == "stand-in" else "Live"
        when = ""
        if again:
            when = " Received " + record.get("time", "") + "."
        show_markdown(
            "**"
            + label
            + "** "
            + record.get("provider", _PROVIDER)
            + ", "
            + record.get("model", generation.model_name(_PROVIDER))
            + ". "
            + str(record.get("number", ""))
            + "."
            + when
            + "\n\n"
            + record.get("text", "")
        )


def show_recorded_run():
    require_ready()
    from pathlib import Path

    path = Path(__file__).resolve().parent / "recorded_live_run.json"
    data = {}
    if path.exists():
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
    log_event("recorded_run_viewed")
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
    show_plain("This is a recording. No request was sent from this notebook. Continue with Part 4.")
