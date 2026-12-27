# AI in Practice Hub | https://aiinpracticehub.com
"""Stop points, the part guard, and the closing summary."""

from datetime import datetime

from guided.setup import (
    log_event,
    read_events,
    require_ready,
    show_markdown,
    show_plain,
    stop,
)

# A gap longer than this, between two logged events, is left out of the estimate.
_BREAK_SECONDS = 15 * 60

_PART1_NAMES = (
    "texts",
    "index",
    "chunk_records",
    "build_index",
    "chunk_text",
    "search",
    "show_hits",
)

_COMPARE = {
    1: (
        "The index holds one embedding for each chunk, "
        "made from the documents as they were when you ran Step 1.1. It does not "
        "watch the files. It is a snapshot."
    ),
    2: (
        "The first search used an index built before the "
        "rule was added, so the rule had no embedding to find. Rebuilding the index "
        "from the current documents fixed it. The search itself never changed."
    ),
}

_STOP_POINT = {
    1: (
        "**Stop point 1.** This is a good place to pause. You have built a real search index and searched it.\n\n**Going on now?** Continue with Part 2. It changes a document and shows what the snapshot does then. The index is still in memory, and Part 2 needs no API key.\n\n**Coming back later?** The index is lost when this session ends or restarts. Run Part 0, then Part 1, to build it again. Then continue with Part 2. You don't need to answer the Stop point 1 question again. Saving your own copy of the notebook keeps the text you typed. It does not keep the index, even if you still see old results on the page."
    ),
    2: (
        "**Stop point 2.** This is the end of the exercise. You saw a search return results from an "
        "old snapshot, found the changed document by its fingerprint and rebuilt the "
        "index. The holiday rule was an experiment: TechNova's documents are unchanged. Before you leave, run the last cell. It prints your session summary, which covers only this session."
    ),
}


def needs_part(n):
    """Stop when an earlier part has not run. Read only. Keep no state."""
    try:
        from IPython import get_ipython
    except Exception:
        return
    shell = get_ipython()
    if shell is None:
        return
    require_ready()
    if n != 1:
        return
    namespace = shell.user_ns
    if any(name not in namespace for name in _PART1_NAMES):
        stop(
            "next",
            "Part 2 continues from Part 1, and Part 1 has not run in this session. "
            "Run Steps 1.1 and 1.2, then run this cell again.",
        )


def checkpoint(n, sentence):
    require_ready()
    if not str(sentence).strip():
        stop("next", "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it.")
    log_event("stop_point", number=n, sentence=str(sentence))
    show_markdown("**Your answer**")
    show_plain(str(sentence))
    show_markdown("**Example answer**")
    show_markdown(_COMPARE[n])
    show_markdown(
        "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
    )
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
        + _STOP_POINT[n]
        + "\n\n</div>"
    )


def _clock(value):
    if not value:
        return "not reached"
    return value.replace("T", " ")


def _seconds(start, end):
    first = datetime.fromisoformat(start)
    second = datetime.fromisoformat(end)
    return max(0, int((second - first).total_seconds()))


def _h_mm(seconds):
    """Whole hours and minutes. 18 minutes reads 0:18, and 2 hours 2 minutes reads 2:02."""
    minutes = max(0, int(seconds)) // 60
    return str(minutes // 60) + ":" + f"{minutes % 60:02d}"


def _breaks(events, start, end):
    """Count and total seconds of gaps longer than 15 minutes inside the span.

    end may be the moment finish() runs, which is not logged until after the
    summary is shown. That trailing span is a gap like any other, so a second
    call leaves out the same break.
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


def _time_line(label, start, end, events):
    if not start or not end:
        return label + ": not reached"
    elapsed = _seconds(start, end)
    count, dropped = _breaks(events, start, end)
    line = label + ": " + _h_mm(elapsed) + " elapsed"
    if count:
        line += ", estimated active " + _h_mm(elapsed - dropped)
    return line


def _active_line(start, end, events):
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


def _prediction(events, step):
    # The last one written in this session. A rerun replaces the earlier text.
    found = _last(events, "prediction", step=step)
    if not found or not str(found.get("text") or "").strip():
        return "not reached"
    return str(found.get("text")).strip()


def _sentence(event):
    if not event or not str(event.get("sentence") or "").strip():
        return "not reached"
    return str(event.get("sentence")).strip()


def finish():
    """Summarize this session. This call never stops the run.

    Elapsed time runs from the first setup to the first time that point
    was reached, breaks included. The estimate leaves out every gap longer
    than 15 minutes. The prediction and stop-point sentence shown for each
    step are the last ones written in this session.
    """
    events = read_events()
    stop1 = _first(events, "stop_point", number=1)
    stop2 = _first(events, "stop_point", number=2)
    sentence1 = _last(events, "stop_point", number=1)
    sentence2 = _last(events, "stop_point", number=2)
    if stop2:
        level = "Complete"
    elif stop1:
        level = "Index built"
    else:
        level = "Not yet at Index built"
    setups = [event for event in events if event["event"] == "setup"]
    start = setups[0]["time"] if setups else ""
    ready = _first(events, "ready")
    finished = datetime.now().isoformat(timespec="seconds")
    lines = [
        "Execution level: " + level,
        "Started: " + _clock(start) + "   Finished: " + _clock(finished),
        _time_line("Time to Ready", start, ready["time"] if ready else "", events),
        _time_line("Time to stop point 1", start, stop1["time"] if stop1 else "", events),
        _time_line("Time to stop point 2", start, stop2["time"] if stop2 else "", events),
        _active_line(start, finished, events),
    ]
    # A fenced block keeps one line each. Plain Markdown joins these into one paragraph.
    show_markdown("**Your session summary**\n\n```\n" + "\n".join(lines) + "\n```")
    summary = [
        "**Your predictions and sentences**",
        "",
        "- Step 2.3: " + _prediction(events, "2.3"),
        "- Step 2.4: " + _prediction(events, "2.4"),
        "- Stop point 1: " + _sentence(sentence1),
        "- Stop point 2: " + _sentence(sentence2),
    ]
    show_markdown("\n".join(summary))
    log_event("finish", level=level)
