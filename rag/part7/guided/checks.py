# AI in Practice Hub | https://aiinpracticehub.com
"""Stop points, the Part 1 guard, and the session summary."""

from datetime import datetime

from guided.setup import (
    log_event,
    require_ready,
    session_events,
    show_markdown,
    show_plain,
    stop,
)

# A gap longer than this is left out of estimated active learning time.
_BREAK_SECONDS = 15 * 60

# Part 2's first cell names these. The helper only reads them.
_PART1_NAMES = (
    "texts",
    "questions",
    "index",
    "answer_rank",
    "evaluate",
    "result_start",
    "chunk_records",
    "build_index",
    "chunk_text",
)

_COMPARE_1 = (
    "The number hides Q1, the return question. Its chunk is not "
    "missing: one chunk holds the full answer, and the search ranks it 25th, outside the top 10 "
    "as well. Recall at 10 is no higher than recall at 3, which says the same thing. That decides "
    "the fix. A reranker is a second step that reorders the candidates the search hands it, so it "
    "can only help with a chunk that is on that list. Given the top 10, it never sees a chunk at "
    "rank 25. Given 25 candidates or more, it could move the chunk up, and it would then read that "
    "many candidates for every question. The other fixes are in how the documents are cut or in "
    "the search method."
)
_STOP_1 = (
    "**Stop point 1.** This is a good place to pause. You have measured one search setting with three "
    "numbers and read it question by question.\n\n"
    "**Going on now?** Continue with Part 2. It changes how the documents are cut and measures again with the same questions. Your first measurements are still in memory, and it needs no API key.\n\n"
    "**Coming back later?** The index and your first measurements are lost when this session ends or restarts. Run Part 0, then Part 1, to make them again. If a prediction box in Part 1 is empty, fill it in before you run the cell under it. Then continue with Part 2. You don't need to answer the Stop point 1 question again. Saving your own copy of the notebook keeps the text you typed. It does not keep the index or the measurements, even if you still see old results on the page."
)
_COMPARE_2 = (
    "An average says that something changed, not what. In Step 1.4, "
    "75% looked acceptable, and only the row for Q1 showed a chunk ranked 25th, far outside the "
    "cutoff. In Step 2.1, the rows showed which two questions missed and that the question being "
    "fixed was still outside the top 10. The two misses were not alike. Q3 lost a fact that no "
    "chunk holds whole any more. Q2's steps were split over two chunks that both stayed in the "
    "top 3, so a model would still receive them. This measure counts both as misses, because it "
    "asks for one complete chunk, and whether a split answer is good enough is a question for "
    "answer evaluation. The rows tell you what kind of miss you have and what to fix next. The "
    "average only tells you whether to look."
)
_STOP_2 = (
    "**Stop point 2.** This is the end of the exercise. You measured three chunking settings with the same "
    "four questions, read each result question by question, and saw one change that looked like "
    "progress on one question and was a step back overall. Before you leave, run the last cell. It prints your session summary, which covers only this session."
)


def needs_part(n: int) -> None:
    """Stop when Part 2 starts before Part 1 has run in this session.

    Only n = 1 is defined. The check reads the notebook's names and never
    assigns one, and it keeps nothing of its own, so a later Part 1 is
    visible as soon as those names exist. Outside IPython there is no
    notebook namespace to read.
    """
    require_ready()
    if n != 1:
        return
    try:
        from IPython import get_ipython
    except Exception:
        return
    ipython = get_ipython()
    if ipython is None:
        return
    namespace = ipython.user_ns
    if all(name in namespace for name in _PART1_NAMES):
        return
    stop(
        "next",
        "Part 2 continues from Part 1, and Part 1 has not run in this session. "
        "Run Steps 1.1 to 1.4, then run this cell again.",
    )


def checkpoint(n: int, sentence) -> None:
    """Record one stop-point sentence and show that stop's explanation."""
    require_ready()
    if not str(sentence).strip():
        stop("next", "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        show_markdown("**Your answer**")
        show_plain(str(sentence))
        show_markdown("**Example answer**")
        show_markdown(_COMPARE_1)
        show_markdown(
            "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
        )
        _stop_block(_STOP_1)
        return
    if n == 2:
        show_markdown("**Your answer**")
        show_plain(str(sentence))
        show_markdown("**Example answer**")
        show_markdown(_COMPARE_2)
        show_markdown(
            "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
        )
        _stop_block(_STOP_2)
        return
    return


def _stop_block(text):
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
        + text
        + "\n\n</div>"
    )


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _clock(value):
    if not value:
        return "not reached"
    return value.replace("T", " ")


def _parse(value):
    return datetime.fromisoformat(value)


def _seconds(start, end):
    if not start or not end:
        return None
    return max(0, int((_parse(end) - _parse(start)).total_seconds()))


def _format_hmm(seconds):
    """Hours and whole minutes. Seconds are left off, so 20 minutes is 0:20."""
    minutes = max(0, int(seconds)) // 60
    hours, mins = divmod(minutes, 60)
    return str(hours) + ":" + f"{mins:02d}"


def _in_window(events, start, end):
    chosen = []
    for event in events:
        stamp = event.get("time") or ""
        if stamp and start <= stamp <= end:
            chosen.append(event)
    return chosen


def _breaks(events, start, end):
    """Whole gaps longer than 15 minutes between consecutive logged events.

    The span from the last of those events to end counts too, so a long wait
    before finish() is not reported as learning time.
    """
    window = _in_window(events, start, end)
    gaps = []
    for earlier, later in zip(window, window[1:]):
        gap = _seconds(earlier["time"], later["time"])
        if gap is not None and gap > _BREAK_SECONDS:
            gaps.append(gap)
    if window:
        tail = _seconds(window[-1]["time"], end)
        if tail is not None and tail > _BREAK_SECONDS:
            gaps.append(tail)
    return gaps


def _time_line(label, start, end, events):
    if not start or not end:
        return label + ": not reached"
    elapsed = _seconds(start, end)
    line = label + ": " + _format_hmm(elapsed) + " elapsed"
    breaks = _breaks(events, start, end)
    if not breaks:
        return line
    active = max(0, elapsed - sum(breaks))
    # Show the estimate beside the elapsed time only where the two differ.
    if _format_hmm(active) != _format_hmm(elapsed):
        line += ", estimated active " + _format_hmm(active)
    return line


def _active_line(start, end, events):
    if not start or not end:
        return "Estimated active learning time: not reached"
    elapsed = _seconds(start, end)
    breaks = _breaks(events, start, end)
    active = max(0, elapsed - sum(breaks))
    if not breaks:
        detail = "no break left out"
    else:
        noun = "break" if len(breaks) == 1 else "breaks"
        detail = (
            str(len(breaks))
            + " "
            + noun
            + " of "
            + _format_hmm(sum(breaks))
            + " in total left out"
        )
    return "Estimated active learning time: " + _format_hmm(active) + " (" + detail + ")"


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


def _prediction_text(events, step):
    """Last prediction written for that step in this session."""
    found = None
    for event in events:
        if event.get("step") != step:
            continue
        if event.get("prediction") is None:
            continue
        found = event
    if not found:
        return "not reached"
    text = str(found.get("prediction") or "").strip()
    return text or "not reached"


def _sentence(event):
    if not event:
        return "not reached"
    text = str(event.get("sentence") or "").strip()
    return text or "not reached"


def finish() -> None:
    """Report this session. This call never stops the run."""
    events = session_events()
    stop1 = _first(events, "stop_point", number=1)
    stop2 = _first(events, "stop_point", number=2)
    if stop2:
        level = "Complete"
    elif stop1:
        level = "Measured"
    else:
        level = "Not yet at Measured"
    setups = [event for event in events if event["event"] == "setup"]
    start = setups[0]["time"] if setups else ""
    ready = _first(events, "ready")
    finished = _now()
    sentence1 = _last(events, "stop_point", number=1)
    sentence2 = _last(events, "stop_point", number=2)
    lines = [
        "This session",
        "  Execution level: " + level,
        "  Started: " + _clock(start) + "   Finished: " + _clock(finished),
        "  " + _time_line("Time to Ready", start, ready["time"] if ready else "", events),
        "  " + _time_line("Time to stop point 1", start, stop1["time"] if stop1 else "", events),
        "  " + _time_line("Time to stop point 2", start, stop2["time"] if stop2 else "", events),
        "  " + _active_line(start, finished, events),
        "Your predictions and sentences",
        "  Step 1.3 prediction: " + _prediction_text(events, "1.3"),
        "  Step 2.1 prediction: " + _prediction_text(events, "2.1"),
        "  Stop point 1: " + _sentence(sentence1),
        "  Stop point 2: " + _sentence(sentence2),
    ]
    show_markdown("**Your session summary**\n\n```\n" + "\n".join(lines) + "\n```")
    log_event("finish", level=level)
