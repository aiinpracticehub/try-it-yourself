# AI in Practice Hub | https://aiinpracticehub.com
"""Stop points and the summary."""

from guided.setup import (
    current_session_id,
    log_event,
    read_events,
    read_requests,
    require_ready,
    show_markdown,
    show_plain,
    stop,
)


def checkpoint(n, sentence):
    require_ready()
    if not str(sentence).strip():
        stop("next", "Fill in the empty quotes in this cell, then run it again.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        show_plain(
            "Compare with your sentence: the two prompts have the same instruction "
            "and the same question. The second also carries the passage with "
            "TechNova's 15-day return window. That passage is the only difference."
        )
        show_markdown(
            '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
            "**Stop point 1.** You can stop here. You have run a real search and "
            "built the two prompts a RAG system chooses between. Part 2 sends them "
            "to a real model. It takes about [AUTHOR RUN: minutes] minutes and "
            "needs your own API key.\n\n</div>"
        )
        return
    show_plain(
        "Compare with your sentence: the model, the instruction and the question "
        "were the same in all three requests. Only the passage changed. A model "
        "usually uses the passage it is given, but that is not guaranteed, which "
        "is why answers are checked against their sources."
    )
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
        "**Stop point 2.** You have finished. You saw how the text given to a "
        "real model can change its answer, with nothing else changed.\n\n</div>"
    )


def _clock(value):
    if not value:
        return "not reached"
    return value.replace("T", " ")


def _span(start, end):
    if not start or not end:
        return "not reached"
    from datetime import datetime

    first = datetime.fromisoformat(start)
    second = datetime.fromisoformat(end)
    seconds = max(0, int((second - first).total_seconds()))
    return str(seconds // 60) + ":" + f"{seconds % 60:02d}"


def _first(events, kind, **match):
    for event in events:
        if event.get("event") != kind:
            continue
        if all(event.get(key) == value for key, value in match.items()):
            return event
    return None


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
    """Each stored answer once per session, however often its cell is run.

    One step has one label. Repeating that cell shows the same stored
    answer, so those events count as one.
    """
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


def _opening(live_n, shown_m, stand_n, viewed):
    # The first sentence that is true. A stored answer is not a live call.
    if live_n:
        return "You received " + str(live_n) + " live answer(s) in this session."
    if shown_m:
        return (
            "No model call was made in this session. "
            + str(shown_m)
            + " stored answer(s) were shown again."
        )
    if stand_n:
        return "You saw " + str(stand_n) + " stand-in answer(s). No live model call was made."
    if viewed:
        return "You viewed a recorded run. No model call was made from this notebook."
    return "You did not call a model. The search ran on this machine."


def finish():
    events = read_events()
    requests = read_requests()
    session = current_session_id()
    # Times, steps and "this session" counts ignore every other session.
    # Request records with no session id were written before this change.
    ours = [event for event in events if event.get("session") == session]
    live = [item for item in requests if item.get("kind") == "live" and item.get("outcome") == "ok"]
    this_live = [item for item in live if item.get("session") == session]
    labels = {item.get("label") for item in live}
    needed = {"question alone", "with the passage", "changed passage"}
    stop1 = _first(ours, "stop_point", number=1)
    stop2 = _first(ours, "stop_point", number=2)
    shown_n = _shown_once(ours)
    # Complete uses this session's stop point 2 and a live answer for each of
    # the three prompts from any session. Partial needs a live answer received
    # in this session, or a stored answer shown again in this session.
    # Otherwise the level comes from this session's stop points.
    if stop2 and needed <= labels:
        level = "Complete"
    elif this_live or shown_n:
        level = "Partial"
    elif stop1:
        level = "Search complete"
    else:
        level = "Not yet at Search complete"
    viewed = any(event.get("event") == "recorded_run_viewed" for event in ours)
    stand_in = [
        item
        for item in requests
        if item.get("kind") == "stand-in" and item.get("outcome") == "ok" and item.get("session") == session
    ]
    opening = _opening(len(this_live), shown_n, len(stand_in), viewed)
    setups = [event for event in ours if event.get("event") == "setup"]
    start = setups[0]["time"] if setups else ""
    ready = _first(ours, "ready")
    first_search = _first(ours, "first_search")
    connect = next(
        (event for event in ours if event.get("event") == "connect" and event.get("result") == "ok"),
        None,
    )
    first_live = this_live[0] if this_live else None
    answers = sum(1 for item in requests if item.get("outcome") == "ok")
    failed = sum(1 for item in requests if item.get("outcome") == "error")
    lines = [
        "This session",
        "  Execution level: " + level,
        "  Recorded run viewed: " + ("yes" if viewed else "no"),
        "  Started: " + _clock(start) + "   Finished: " + _clock(_now()),
        "  Time to Ready: " + _span(start, ready["time"] if ready else ""),
        "  Time to first search: " + _span(start, first_search["time"] if first_search else ""),
        "  Time to stop point 1: " + _span(start, stop1["time"] if stop1 else ""),
        "  Key setup time: " + _span(stop1["time"] if stop1 else "", connect["time"] if connect else ""),
        "  Time to first model answer: " + _span(start, first_live["time"] if first_live else ""),
        "  Time to stop point 2: " + _span(start, stop2["time"] if stop2 else ""),
        "  Live answers received in this session: " + str(len(this_live)),
        "  Stored answers shown again: " + str(shown_n),
        "All sessions (the cap does not reset)",
        "  Attempts used: " + str(len(requests)) + " of 4",
        "  Answers received: " + str(answers),
        "  Attempts failed: " + str(failed),
        "Your predictions and sentences",
        "  question alone: " + _last_text(ours, "prediction", "text", label="question alone"),
        "  with the passage: " + _last_text(ours, "prediction", "text", label="with the passage"),
        "  changed passage: " + _last_text(ours, "prediction", "text", label="changed passage"),
        "  stop point 1: " + _last_text(ours, "stop_point", "sentence", number=1),
        "  stop point 2: " + _last_text(ours, "stop_point", "sentence", number=2),
    ]
    show_markdown("**Your session summary**\n\n" + opening + "\n\n```\n" + "\n".join(lines) + "\n```")
    log_event("finish", level=level)


def _now():
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")
