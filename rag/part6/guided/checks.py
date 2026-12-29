# AI in Practice Hub | https://aiinpracticehub.com
"""Stop points, the part check, and the summary."""

from datetime import datetime

from guided.setup import (
    current_session_id,
    log_event,
    read_events,
    require_ready,
    settle_unknown,
    show_labeled,
    show_markdown,
    show_plain,
    stop,
)

# A gap longer than this, between two logged moments, is left out of the estimate.
_BREAK_SECONDS = 15 * 60
_LIVE_LABELS = ("one passage", "whole library")
_STOP2_SENT = (
    "**Stop point 2.** This is the end of the exercise. This notebook has an answer to each of the two prompts, and Step 2.4 shows how each prompt grows with the questions and with the library. Compare the two answers directly only if they name the same provider and model. Before you leave, run the last cell. It prints your session summary."
)
_STOP2_OPEN = (
    "**Stop point 2.** This is the end of the exercise. Step 2.4 shows how each prompt grows with the questions and with the library. This notebook has not received an answer of its own to both prompts. The recorded answers cover both: go back to Recorded answers at the start of Part 2 if you have not read them. They need no key. Before you leave, run the last cell. It prints your session summary."
)
_COMPARE = (
    "**Compare the two.** Which idea is in both answers? What did the example add? "
    "A different answer can be sound too."
)
_NOT_REACHED = (
    "**Not reached** beside a time means the notebook couldn't measure that interval. You may have "
    "skipped one of the steps it uses to start or stop the timer."
)


def checkpoint(n: int, sentence: str) -> None:
    require_ready()
    if not str(sentence).strip():
        stop("next", "Fill in the empty quotes in this cell, then run it again.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        show_labeled("Your answer", str(sentence))
        show_labeled(
            "Example answer",
            "The long-context prompt carries all five documents. "
            "This question needs one sentence of the return policy. The firmware changelog, "
            "the specification tables, the troubleshooting guide and the warranty terms are "
            "sent with it anyway.",
        )
        show_markdown(_COMPARE)
        show_markdown(
            '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n**Stop point 1.** This is a good place to pause. You have built a RAG prompt and a long-context prompt for the same question and measured both.\n\n**Going on now?** Continue with Part 2. The prompts are still in memory. You can read two recorded answers with no API key, or ask a real model with your own key. Step 2.4 needs no key.\n\n**Coming back later?** The prompts and their sizes are lost when this session ends or restarts. Run Part 0 again. That is enough to read the recorded answers. For Step 2.4 or your own live answers, run Part 1 again too. You don\'t need to answer the Stop point 1 question again.\n\n</div>'
        )
        return
    show_labeled("Your answer", str(sentence))
    show_labeled(
        "Example answer",
        "The article points to a small library that rarely "
        "changes, or a prototype, where sending everything is simpler than building a search. "
        "RAG fits better as the library grows, when it changes often, or when answers must "
        "show their sources.",
    )
    show_markdown(_COMPARE)
    # The first form is only true once both prompts have an answer.
    sentence = _STOP2_SENT if _prompts_answered() else _STOP2_OPEN
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
        + sentence
        + "\n\n</div>"
    )


def needs_part(n: int) -> None:
    """Stop when Part 2's names are missing. Outside IPython this does nothing.

    The notebook is the only place those names exist. This reads them and
    creates nothing.
    """
    if n != 1:
        return
    try:
        from IPython import get_ipython
    except Exception:
        return
    ipython = get_ipython()
    if ipython is None:
        return
    names = getattr(ipython, "user_ns", None)
    if not isinstance(names, dict):
        return
    required = (
        "question",
        "passage",
        "library",
        "prompt_rag",
        "prompt_long",
        "size_rag",
        "size_long",
    )
    if any(name not in names for name in required):
        stop(
            "next",
            "Part 2 continues from Part 1, and Part 1 has not run in this session. "
            "Run Steps 1.1 to 1.4, then run this cell again.",
        )


def _clock(value):
    if not value:
        return "not reached"
    return str(value).replace("T", " ")


def _parse(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _hm(seconds):
    """Whole hours and minutes. Seconds are not shown; 20 minutes is 0:20."""
    minutes = max(0, int(seconds) // 60)
    hours, mins = divmod(minutes, 60)
    return str(hours) + ":" + f"{mins:02d}"


def _breaks(events, start, end):
    """How many gaps longer than 15 minutes fall between start and end, and their total."""
    if start is None or end is None or end < start:
        return 0, 0
    moments = []
    for event in events:
        when = _parse(event.get("time"))
        if when is not None and start <= when <= end:
            moments.append(when)
    moments = sorted(set(moments))
    if not moments or end > moments[-1]:
        moments.append(end)
    if not moments or start < moments[0]:
        moments.insert(0, start)
    count = 0
    total = 0
    for earlier, later in zip(moments, moments[1:]):
        gap = (later - earlier).total_seconds()
        if gap > _BREAK_SECONDS:
            count += 1
            total += gap
    return count, total


def _time_value(start, end, events):
    if start is None or end is None:
        return "not reached"
    seconds = max(0, (end - start).total_seconds())
    count, left_out = _breaks(events, start, end)
    text = _hm(seconds) + " elapsed"
    if count:
        active = max(0, seconds - left_out)
        text += ", estimated active " + _hm(active)
    return text


def _field(label, value):
    return "    " + label + ": " + value


def _first(events, kind, **match):
    found = None
    for event in events:
        if event.get("event") != kind:
            continue
        if not all(event.get(key) == value for key, value in match.items()):
            continue
        if found is None or str(event.get("time") or "") < str(found.get("time") or ""):
            found = event
    return found


def _last_text(events, kind, field, **match):
    """Last text written in this session for one step. Missing reads not reached."""
    found = None
    for event in events:
        if event.get("event") != kind:
            continue
        if all(event.get(key) == value for key, value in match.items()):
            found = event
    if not found:
        return "not reached"
    text = str(found.get(field) or "").strip()
    return text or "not reached"


def _shown_once(events):
    """Each stored answer once per session, however often its cell is run."""
    seen = set()
    unlabeled = 0
    for event in events:
        if event.get("event") != "shown_again":
            continue
        label = str(event.get("label") or "")
        if not label:
            unlabeled += 1
            continue
        seen.add(label)
    return len(seen) + unlabeled


def _stored_sentence(count):
    if count == 1:
        return "1 stored answer was shown again."
    return str(count) + " stored answers were shown again."


def _opening(live_n, sent_n, shown_n, stand_n, viewed):
    """One sentence for what this session did with a model.

    L is live answers received, A is live requests sent, S is stored
    answers shown again. A request that was sent is never described as
    no call.
    """
    if live_n >= 1:
        noun = "live answer" if live_n == 1 else "live answers"
        line = "You received " + str(live_n) + " " + noun + " in this session."
        other = sent_n - live_n
        if other >= 1:
            noun = "other request" if other == 1 else "other requests"
            line += " For " + str(other) + " " + noun + ", no answer was received."
        return line
    if sent_n >= 1:
        noun = "request" if sent_n == 1 else "requests"
        line = (
            "You sent "
            + str(sent_n)
            + " "
            + noun
            + " to a model in this session, and no answer was received."
        )
        if shown_n >= 1:
            line += " " + _stored_sentence(shown_n)
        return line
    if shown_n >= 1:
        return "No model call was made in this session. " + _stored_sentence(shown_n)
    if stand_n >= 1:
        noun = "stand-in answer" if stand_n == 1 else "stand-in answers"
        return "You saw " + str(stand_n) + " " + noun + ". No live model call was made."
    if viewed:
        return "You viewed recorded answers. No model call was made in this session."
    return "You did not call a model. The search ran on this machine."


def _prompts_answered():
    """True when both prompts have an answer, received or shown again, in any session."""
    labels = set()
    for item in settle_unknown():
        if item.get("outcome") == "ok" and item.get("label") in _LIVE_LABELS:
            labels.add(item.get("label"))
    for event in read_events():
        if event.get("event") == "shown_again" and event.get("label") in _LIVE_LABELS:
            labels.add(event.get("label"))
    return set(_LIVE_LABELS) <= labels


def _active_line(start, end, events):
    if start is None or end is None:
        return _field("Estimated active learning time", "not reached")
    seconds = max(0, (end - start).total_seconds())
    count, left_out = _breaks(events, start, end)
    active = max(0, seconds - left_out)
    if count == 0:
        value = _hm(active) + " (no break left out)"
    else:
        noun = "break" if count == 1 else "breaks"
        value = _hm(active) + " (" + str(count) + " " + noun + " of " + _hm(left_out) + " in total left out)"
    return _field("Estimated active learning time", value)


def _key_found(events):
    """yes once a key was found in this session. A provider that needs no key does not count."""
    used = [event for event in events if event.get("event") == "connect" and event.get("result") == "ok"]
    if any(event.get("provider") != "ollama" for event in used):
        return "yes"
    return "Not applicable" if used else "no"


def finish() -> None:
    events = read_events()
    requests = settle_unknown()
    session = current_session_id()
    ours = [event for event in events if event.get("session") == session]
    received = [item for item in requests if item.get("outcome") == "ok"]
    live = [item for item in received if item.get("kind") == "live"]
    this_live = [item for item in live if item.get("session") == session]
    this_received = [item for item in received if item.get("session") == session]
    this_stand = [item for item in this_received if item.get("kind") == "stand-in"]
    live_labels = {item.get("label") for item in live}
    stop1 = _first(ours, "stop_point", number=1)
    stop2 = _first(ours, "stop_point", number=2)
    shown_n = _shown_once(ours)
    if stop2 and set(_LIVE_LABELS) <= live_labels:
        level = "Complete"
    elif this_received or shown_n:
        level = "Partial"
    elif stop1:
        level = "Prompts built"
    else:
        level = "Not yet at Prompts built"
    viewed = any(event.get("event") == "recorded_run_viewed" for event in ours)
    this_sent = [
        item for item in requests if item.get("kind") == "live" and item.get("session") == session
    ]
    opening = _opening(len(this_live), len(this_sent), shown_n, len(this_stand), viewed)
    setups = [event for event in ours if event.get("event") == "setup"]
    start = _parse(setups[0]["time"]) if setups else None
    now = datetime.now()
    ready = _first(ours, "ready")
    connect = _first(ours, "connect", result="ok")
    first_answer = this_received[0] if this_received else None
    answers = len(received)
    failed = sum(1 for item in requests if item.get("outcome") == "error")
    unknown = sum(1 for item in requests if item.get("outcome") == "unknown")
    ready_at = _parse(ready["time"]) if ready else None
    stop1_at = _parse(stop1["time"]) if stop1 else None
    stop2_at = _parse(stop2["time"]) if stop2 else None
    connect_at = _parse(connect["time"]) if connect else None
    answer_at = _parse(first_answer.get("time")) if first_answer else None
    lines = [
        "  This session",
        _field("Execution level", level),
        _field("Recorded answers viewed", "yes" if viewed else "no"),
        _field("API key found during this session", _key_found(ours)),
        _field("Started", _clock(setups[0]["time"]) if setups else "not reached")
        + "   Finished: "
        + _clock(now.isoformat(timespec="seconds")),
        _field("Time to Ready", _time_value(start, ready_at, ours)),
        _field("Time to stop point 1", _time_value(start, stop1_at, ours)),
        _field("Time to stop point 2", _time_value(start, stop2_at, ours)),
        _field("Key setup time", _time_value(stop1_at, connect_at, ours)),
        _field("Time to first model answer", _time_value(start, answer_at, ours)),
        _field("New live answers received", str(len(this_live))),
        _field("Earlier answers shown again", str(shown_n)),
        _active_line(start, now, ours),
        "  Attempt record (a restart keeps it)",
        _field("Attempts used", str(len(requests)) + " of 4"),
        _field("Answers received", str(answers)),
        _field("Attempts failed", str(failed)),
        _field("Outcome unknown", str(unknown)),
        "  Your predictions and sentences",
        _field("one passage", _last_text(ours, "prediction", "text", label="one passage")),
        _field("whole library", _last_text(ours, "prediction", "text", label="whole library")),
        _field("stop point 1", _last_text(ours, "stop_point", "sentence", number=1)),
        _field("stop point 2", _last_text(ours, "stop_point", "sentence", number=2)),
    ]
    show_markdown("**Your session summary**\n\n" + opening + "\n\n```\n" + "\n".join(lines) + "\n```\n\n" + _NOT_REACHED)
    log_event("finish", level=level)
