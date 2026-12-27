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

_PART1_NAMES = ("time", "texts", "index", "prepare_seconds")

# A gap longer than this, between two logged events, is left out of the estimate.
_BREAK_SECONDS = 15 * 60


def needs_part(n):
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


def checkpoint(n, sentence):
    require_ready()
    if not str(sentence).strip():
        stop("next", "There is no answer yet. Type one sentence between the quotes in this cell, then run it again. The example answer appears after that, so you have your own words to compare with it.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        show_markdown("**Your answer**")
        show_plain(str(sentence))
        show_markdown("**Example answer**")
        show_markdown(
            "None of the four has to run again on the "
            "documents when a question arrives. The document embeddings are already "
            "stored in the index, and each question searches that same index. The "
            "question itself is embedded when it is asked, a separate step that Part 2 "
            'runs, so an answer of "embed, for the question" is right about that step.'
        )
        show_markdown(
            "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
        )
        _stop_block(
            "**Stop point 1.** This is a good place to pause. You have prepared five real documents for search: parsed, chunked, embedded and stored.\n\n**Going on now?** Continue with Part 2. The index is still in memory, and Part 2 needs no key.\n\n**Coming back later?** The index is lost when this session ends or restarts. Run Part 0, then Part 1, to build it again. Then continue with Part 2. You don't need to answer the Stop point 1 question again. Saving your own copy of the notebook keeps the text you typed. It does not keep the index, even if you still see old results on the page."
        )
        return
    if n == 2:
        show_markdown("**Your answer**")
        show_plain(str(sentence))
        show_markdown("**Example answer**")
        show_markdown(
            "Parsing, chunking, embedding and storing "
            "happen once, when the documents are prepared. For every question, the "
            "system embeds the question, searches the stored index and assembles a "
            "prompt. A model then generates the answer from that prompt, which this "
            "exercise does not run."
        )
        show_markdown(
            "**Compare the two.** Which idea is in both answers? What did the example add? A different answer can be sound too."
        )
        _stop_block(
            "**Stop point 2.** This is the end of the exercise. You ran the preparation and the retrieval of a RAG pipeline and saw what each step produces. Generation is the one step you did not run. Before you leave, run the last cell. It prints your session summary, which covers only this session."
        )
        return
    return


def _stop_block(text):
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n'
        + text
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
    minutes = max(0, int(seconds)) // 60
    return str(minutes // 60) + ":" + f"{minutes % 60:02d}"


def _breaks(events, start, end):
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


# Prediction 1 is Step 2.1 and Prediction 2 is Step 2.3. The step id is
# the identity, so a search that returns a different top chunk still counts.
# A rerun of one step must not shift the other, so call order is not an identity.
_PREDICTION_STEPS = ("2.1", "2.3")


def _prediction_text(events, step):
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


def finish():
    """Report how far this session got. This call never stops the run."""
    # Earlier sessions stay in the log and are not part of this summary.
    events = session_events()
    stop1 = _first(events, "stop_point", number=1)
    stop2 = _first(events, "stop_point", number=2)
    if stop2:
        level = "Complete"
    elif stop1:
        level = "Prepared"
    else:
        level = "Not yet at Prepared"
    # The first setup is Started. Running Step 0.1 again does not move it.
    setups = [event for event in events if event["event"] == "setup"]
    start = setups[0]["time"] if setups else ""
    ready = _first(events, "ready")
    sentence1 = _last(events, "stop_point", number=1)
    sentence2 = _last(events, "stop_point", number=2)
    now = _now()
    lines = [
        "Execution level: " + level,
        "Started: " + _clock(start) + "   Finished: " + _clock(now),
        _time_line("Time to Ready", start, ready["time"] if ready else "", events),
        _time_line("Time to stop point 1", start, stop1["time"] if stop1 else "", events),
        _time_line("Time to stop point 2", start, stop2["time"] if stop2 else "", events),
        _active_line(start, now, events),
    ]
    show_markdown("**Your session summary**\n\n```\n" + "\n".join(lines) + "\n```")
    later = [
        "Prediction 1: " + _prediction_text(events, _PREDICTION_STEPS[0]),
        "Prediction 2: " + _prediction_text(events, _PREDICTION_STEPS[1]),
        "Sentence 1: " + (sentence1.get("sentence") if sentence1 else "not reached"),
        "Sentence 2: " + (sentence2.get("sentence") if sentence2 else "not reached"),
    ]
    show_markdown("```\n" + "\n".join(later) + "\n```")
    log_event("finish", level=level)


def _now():
    return datetime.now().isoformat(timespec="seconds")
