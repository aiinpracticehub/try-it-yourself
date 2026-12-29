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
_LIVE_LABELS = ("question alone", "with the passage", "changed passage")
_STOP2_SENT = (
    "**Stop point 2.** This is the end of the exercise. This notebook has an answer to each of the three prompts. Compare them directly only if they name the same provider and model. Then the policy text is the only thing you changed between them. Before you leave, run the last cell. It prints your session summary."
)
_STOP2_OPEN = (
    "**Stop point 2.** This is the end of the exercise. This notebook has not received an answer of its own to all three prompts. The recorded answers cover all three: go back to Recorded answers at the start of Part 2 if you have not read them. They need no key. Before you leave, run the last cell. It prints your session summary."
)
_NOT_REACHED = (
    "**Not reached** beside a time means the notebook couldn't measure that interval. You may have "
    "skipped one of the steps it uses to start or stop the timer."
)


def checkpoint(n, sentence):
    require_ready()
    if not str(sentence).strip():
        stop("next", "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        show_labeled("Your answer", str(sentence))
        show_labeled(
            "Example answer",
            "The two prompts have the same instruction "
            "and the same question. The second also carries the passage with "
            "TechNova's 15-day return window. That passage is the only difference."
        )
        show_markdown(
            "**Compare the two.** Which idea is in both answers? What did the example add? "
            "A different answer can be sound too."
        )
        show_markdown(
            '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n**Stop point 1.** This is a good place to pause. You have run a real search and built the two prompts a RAG system chooses between.\n\n**Going on now?** Continue with Part 2. The prompts are still in memory. You can read three recorded answers with no API key, or ask a real model with your own key.\n\n**Coming back later?** The prompts are lost when this session ends or restarts. Run Part 0 again. That is enough to read the recorded answers. For Step 2.4 or your own live answers, run Part 1 again too. You don\'t need to answer the Stop point 1 question again.\n\n</div>'
        )
        return
    show_labeled("Your answer", str(sentence))
    show_labeled(
        "Example answer",
        "The instruction and the question were the same in all three requests. The policy text changed: none, then the real passage, then the changed copy. The model was the same too, if all three answers name the same provider and model. A model usually uses the passage it is given, but that is not guaranteed, which is why answers are checked against their sources."
    )
    show_markdown(
        "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
    )
    # The first form is only true once all three prompts have an answer.
    sentence = _STOP2_SENT if _prompts_answered() else _STOP2_OPEN
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
        + sentence
        + "\n\n</div>"
    )


def needs_part(n):
    """Stop when Part 1's names are missing. Outside IPython this does nothing.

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
        "context",
        "make_prompt",
        "prompt_alone",
        "prompt_with",
    )
    if any(name not in names for name in required):
        stop(
            "next",
            "Part 2 continues from Part 1, and Part 1 has not run in this session. "
            "Run Steps 1.1 to 1.3, then run this cell again.",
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
    """True when all three prompts have an answer, received or shown again, in any session."""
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
        return "  Estimated active learning time: not reached"
    seconds = max(0, (end - start).total_seconds())
    count, left_out = _breaks(events, start, end)
    active = max(0, seconds - left_out)
    if count == 0:
        value = _hm(active) + " (no break left out)"
    else:
        noun = "break" if count == 1 else "breaks"
        value = _hm(active) + " (" + str(count) + " " + noun + " of " + _hm(left_out) + " in total left out)"
    return "  Estimated active learning time: " + value


def _key_found(events):
    """yes once a key was found in this session. A provider that needs no key does not count."""
    used = [event for event in events if event.get("event") == "connect" and event.get("result") == "ok"]
    if any(event.get("provider") != "ollama" for event in used):
        return "yes"
    return "Not applicable" if used else "no"


def finish():
    events = read_events()
    requests = settle_unknown()
    session = current_session_id()
    # Times, steps and "this session" counts ignore every other session.
    # Request records with no session id were written before this change.
    ours = [event for event in events if event.get("session") == session]
    received = [item for item in requests if item.get("outcome") == "ok"]
    live = [item for item in received if item.get("kind") == "live"]
    this_live = [item for item in live if item.get("session") == session]
    this_received = [item for item in received if item.get("session") == session]
    this_stand = [item for item in this_received if item.get("kind") == "stand-in"]
    labels = {item.get("label") for item in live}
    needed = set(_LIVE_LABELS)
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
    this_sent = [
        item for item in requests if item.get("kind") == "live" and item.get("session") == session
    ]
    opening = _opening(len(this_live), len(this_sent), shown_n, len(this_stand), viewed)
    setups = [event for event in ours if event.get("event") == "setup"]
    start = _parse(setups[0]["time"]) if setups else None
    now = datetime.now()
    ready = _first(ours, "ready")
    first_search = _first(ours, "first_search")
    connect = next(
        (event for event in ours if event.get("event") == "connect" and event.get("result") == "ok"),
        None,
    )
    first_live = this_live[0] if this_live else None
    answers = len(received)
    failed = sum(1 for item in requests if item.get("outcome") == "error")
    unknown = sum(1 for item in requests if item.get("outcome") == "unknown")
    ready_at = _parse(ready["time"]) if ready else None
    search_at = _parse(first_search["time"]) if first_search else None
    stop1_at = _parse(stop1["time"]) if stop1 else None
    stop2_at = _parse(stop2["time"]) if stop2 else None
    connect_at = _parse(connect["time"]) if connect else None
    live_at = _parse(first_live.get("time")) if first_live else None
    lines = [
        "This session",
        "  Execution level: " + level,
        "  Recorded answers viewed: " + ("yes" if viewed else "no"),
        "  API key found during this session: " + _key_found(ours),
        "  Started: " + (_clock(setups[0]["time"]) if setups else "not reached")
        + "   Finished: "
        + _clock(now.isoformat(timespec="seconds")),
        "  Time to Ready: " + _time_value(start, ready_at, ours),
        "  Time to first search: " + _time_value(start, search_at, ours),
        "  Time to stop point 1: " + _time_value(start, stop1_at, ours),
        "  Key setup time: " + _time_value(stop1_at, connect_at, ours),
        "  Time to first model answer: " + _time_value(start, live_at, ours),
        "  Time to stop point 2: " + _time_value(start, stop2_at, ours),
        "  New live answers received: " + str(len(this_live)),
        "  Earlier answers shown again: " + str(shown_n),
        _active_line(start, now, ours),
        "Attempt record (a restart keeps it)",
        "  Attempts used: " + str(len(requests)) + " of 4",
        "  Answers received: " + str(answers),
        "  Attempts failed: " + str(failed),
        "  Outcome unknown: " + str(unknown),
        "Your predictions and sentences",
        "  question alone: " + _last_text(ours, "prediction", "text", label="question alone"),
        "  with the passage: " + _last_text(ours, "prediction", "text", label="with the passage"),
        "  changed passage: " + _last_text(ours, "prediction", "text", label="changed passage"),
        "  stop point 1: " + _last_text(ours, "stop_point", "sentence", number=1),
        "  stop point 2: " + _last_text(ours, "stop_point", "sentence", number=2),
    ]
    show_markdown("**Your session summary**\n\n" + opening + "\n\n```\n" + "\n".join(lines) + "\n```\n\n" + _NOT_REACHED)
    log_event("finish", level=level)
