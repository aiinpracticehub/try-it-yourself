# AI in Practice Hub | https://aiinpracticehub.com
"""Stop points, the Part 1 guard, and the summary."""

from datetime import datetime

from guided.setup import (
    log_event,
    require_ready,
    session_events,
    show_markdown,
    show_plain,
    stop,
)

_PART1_NAMES = (
    "texts",
    "index",
    "chunk_by_id",
    "semantic_search",
    "keyword_search",
    "results_a",
    "results_b",
    "fact_a",
    "fact_b",
)

# A gap longer than this, between two logged events, is left out of the estimate.
_BREAK_SECONDS = 15 * 60


def needs_part(n: int) -> None:
    """Stop when Part 2 starts before Part 1 has run in this session.

    Only n = 1 is defined. The check reads the notebook's names and never
    assigns one, and it keeps nothing of its own. Outside IPython there is
    no notebook namespace to read, so the call does nothing.
    """
    try:
        from IPython import get_ipython
    except Exception:
        return
    ipython = get_ipython()
    if ipython is None:
        return
    require_ready()
    if n != 1:
        return
    namespace = ipython.user_ns
    if all(name in namespace for name in _PART1_NAMES):
        return
    stop(
        "next",
        "Part 2 continues from Part 1, and Part 1 has not run in this session. "
        "Run Steps 1.1 to 1.5, then run this cell again.",
    )


def checkpoint(n: int, sentence: str) -> None:
    """Record one stop-point sentence and show the comparison."""
    require_ready()
    if not str(sentence).strip():
        stop("next", "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        show_markdown("**Your answer**")
        show_plain(str(sentence))
        show_markdown("**Example answer**")
        show_markdown(
            "The keyword search matches words, and \"money back\" shares no word with the chunk about refunds. The semantic search matches meaning, and every warranty chunk is about the warranty, so the one that names the SB-300 did not stand out."
        )
        show_markdown(
            "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
        )
        _stop_block(
            "**Stop point 1.** This is a good place to pause. You have run a semantic search and a keyword search on the same documents and seen each one miss a chunk the other finds.\n\n"
            "**Going on now?** Continue with Part 2. It combines the two lists, which are still in memory, and checks what that does. It needs no API key.\n\n"
            "**Coming back later?** The index and both result lists are lost when this session ends or restarts. Run Part 0, then Part 1, to build them again. If a prediction box in Part 1 is empty, fill it in before you run the cell under it. Then continue with Part 2. You don't need to answer the Stop point 1 question again. Saving your own copy of the notebook keeps the text you typed. It does not keep the index or the lists, even if you still see old results on the page."
        )
        return
    if n == 2:
        show_markdown("**Your answer**")
        show_plain(str(sentence))
        show_markdown("**Example answer**")
        show_markdown(
            "Combining can help when both searches return the chunk, even if one ranks it low, because the chunk collects an amount from each list. That does not guarantee a better place, or a place in the top 3: a chunk that both searches rank in the middle can still finish above it. A chunk that only one search returns can be passed by chunks that both return, whatever the reason they matched. Here the keyword list for the money-back question was noise: its chunks matched \"can\", \"get\" or \"back\". Leave the one word \"can\" out of the keyword search and the refund rule stays third. So the failure is real for this search as built, and a better keyword list would have avoided it. Before adopting a combined search, run a set of questions through the old setup and the new one, and count how often the chunk each question needs is in the top 3."
        )
        show_markdown(
            "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
        )
        _stop_block(
            "**Stop point 2.** This is the end of the exercise. You ran two searches on the same documents, saw each miss a chunk the other found, and combined them: that fixed one question and broke the other. Two questions are an illustration, not a measurement. Before you leave, run the last cell. It prints your session summary, which covers only this session."
        )
        return
    return


def _stop_block(text: str) -> None:
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
        + text
        + "\n\n</div>"
    )


def _clock(value) -> str:
    if not value:
        return "not reached"
    return value.replace("T", " ")


def _seconds(start: str, end: str) -> int:
    first = datetime.fromisoformat(start)
    second = datetime.fromisoformat(end)
    return max(0, int((second - first).total_seconds()))


def _h_mm(seconds: int) -> str:
    minutes = max(0, int(seconds)) // 60
    return str(minutes // 60) + ":" + f"{minutes % 60:02d}"


def _breaks(events, start: str, end: str):
    """Count and total seconds of gaps longer than 15 minutes inside the span.

    end may be the moment finish() runs, which is not logged until after the
    summary is shown. That trailing span is a gap like any other, so the first
    call and a second call a moment later leave out the same break.
    """
    window = [event for event in events if start <= event.get("time", "") <= end]
    stamps = [event["time"] for event in window]
    if stamps and end > stamps[-1]:
        stamps.append(end)
    total = 0
    count = 0
    for left, right in zip(stamps, stamps[1:]):
        gap = _seconds(left, right)
        if gap > _BREAK_SECONDS:
            total += gap
            count += 1
    return count, total


def _time_line(label: str, start: str, end: str, events) -> str:
    if not start or not end:
        return label + ": not reached"
    elapsed = _seconds(start, end)
    count, dropped = _breaks(events, start, end)
    line = label + ": " + _h_mm(elapsed) + " elapsed"
    if count:
        line += ", estimated active " + _h_mm(elapsed - dropped)
    return line


def _active_line(start: str, end: str, events) -> str:
    if not start or not end:
        return "Estimated active learning time: not reached"
    elapsed = _seconds(start, end)
    count, dropped = _breaks(events, start, end)
    shown = _h_mm(elapsed - dropped)
    if count == 0:
        note = "(no break left out)"
    else:
        word = "break" if count == 1 else "breaks"
        note = "(" + str(count) + " " + word + " of " + _h_mm(dropped) + " in total left out)"
    return "Estimated active learning time: " + shown + " " + note


def _first(events, kind, **match):
    for event in events:
        if event["event"] != kind:
            continue
        if all(event.get(key) == value for key, value in match.items()):
            return event
    return None


def _last(events, kind, **match):
    found = None
    for event in events:
        if event["event"] != kind:
            continue
        if all(event.get(key) == value for key, value in match.items()):
            found = event
    return found


def _prediction_text(events, step: str) -> str:
    """Last prediction written for that step in this session."""
    found = None
    for event in events:
        if event.get("event") != "search" or event.get("step") != step:
            continue
        if event.get("prediction") is None:
            continue
        found = event
    if not found:
        return "not reached"
    text = str(found.get("prediction") or "").strip()
    return text or "not reached"


def _sentence(events, number: int) -> str:
    found = _last(events, "stop_point", number=number)
    if not found:
        return "not reached"
    text = str(found.get("sentence") or "").strip()
    return text or "not reached"


def finish() -> None:
    """Report how far this session got. This call never stops the run."""
    events = session_events()
    stop1 = _first(events, "stop_point", number=1)
    stop2 = _first(events, "stop_point", number=2)
    if stop2:
        level = "Complete"
    elif stop1:
        level = "Compared"
    else:
        level = "Not yet at Compared"
    setups = [event for event in events if event["event"] == "setup"]
    start = setups[0]["time"] if setups else ""
    ready = _first(events, "ready")
    now = datetime.now().isoformat(timespec="seconds")
    lines = [
        "This session",
        "  Execution level: " + level,
        "  Started: " + _clock(start) + "   Finished: " + _clock(now),
        "  " + _time_line("Time to Ready", start, ready["time"] if ready else "", events),
        "  " + _time_line("Time to stop point 1", start, stop1["time"] if stop1 else "", events),
        "  " + _time_line("Time to stop point 2", start, stop2["time"] if stop2 else "", events),
        "  " + _active_line(start, now, events),
        "Your predictions and sentences",
        "  Step 1.4: " + _prediction_text(events, "1.4"),
        "  Step 1.5: " + _prediction_text(events, "1.5"),
        "  Step 2.2: " + _prediction_text(events, "2.2"),
        "  Stop point 1: " + _sentence(events, 1),
        "  Stop point 2: " + _sentence(events, 2),
    ]
    show_markdown("**Your session summary**\n\n```\n" + "\n".join(lines) + "\n```")
    log_event("finish", level=level)
