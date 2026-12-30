# AI in Practice Hub | https://aiinpracticehub.com
"""Stop points, the working copy, project runs and the summary."""

import json
import shutil
from datetime import datetime
from pathlib import Path

from guided.setup import (
    in_this_session,
    log_event,
    project_dir,
    read_events,
    read_requests,
    require_ready,
    session_dir,
    session_events,
    settle_unknown,
    show_labeled,
    show_markdown,
    show_plain,
    stop,
)

_CHECK_PASSED = False
_SKIP_DIRS = {".git", ".venv", "__pycache__", ".ipynb_checkpoints"}
_SKIP_FILES = {".env"}
Q5_TEXT = "How long is my WH-1000 under warranty?"
KEY_PHRASES = {"12 months", "date of delivery"}
NOT_IN_CONTEXT = (
    "not in the context",
    "not in the provided context",
    "does not contain",
    "do not contain",
    "don't contain",
    "not enough information",
    "isn't in the",
)
_BREAK_SECONDS = 15 * 60
_NO_LABEL = {
    "recursive-500-0": (
        "This setting has no answers to label, and its three attempts are used. "
        "Continue with Step 3.5."
    ),
    "fixed-1000-100": (
        "This setting has no answers to label, and its three attempts are used. Go to Part 4."
    ),
}


_COMPARE = (
    "**Compare the two.** Which idea is in both answers? What did the "
    "example add? A different answer can be sound too."
)


def _show_both(sentence, example):
    """The reader's own words stay literal. The example is this notebook's text."""
    show_labeled("Your answer", str(sentence))
    show_labeled("Example answer", example)
    show_markdown(_COMPARE)


def checkpoint(n, sentence):
    require_ready()
    if not str(sentence).strip():
        stop("next", "Fill in the empty quotes in this cell, then run it again.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        _show_both(
            sentence,
            "Two of the three chunks returned mention the WH-1000 by name. "
            "The paragraph with the answer never does, and the search ranked it lower.",
        )
        show_markdown(
            '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n**Stop point 1.** This is a good place to pause. You have run a real embedding model and a real search, and explained a miss.\n\n**Going on now?** Continue with Part 2. It needs no key.\n\n**Coming back later?** The loaded model and the searches are lost when this session ends or restarts. Run Part 0 again, then go straight to Part 2. You don\'t need to run Part 1 again.\n\n</div>'
        )
        return
    _show_both(
        sentence,
        "In the project's recorded results, a larger "
        "recursive chunk size still missed the answer, while fixed-size cuts put "
        "the policy paragraph with nearby sections and returned it in the top three. "
        "Overlap left the answer's chunk and its score unchanged but changed what "
        "ranked around it. If your tables differ, compare your Before and After rows "
        "to explain what changed.",
    )
    show_markdown(
        '<div style="border-left: 4px solid #1D9E75; padding-left: 12px;">\n\n**Stop point 2.** This is a good place to pause. You changed one setting at a time and saw which change mattered. Everything so far ran on this machine.\n\n**Coming back later?** Run Part 0 again, then go to Part 3 or Part 4. You don\'t need to run Parts 1 and 2 again.\n\n</div>'
    )
    show_markdown(
        "**Going on now?** Part 3 shows how a real model answers. You can read recorded answers with no key, or ask with your own. With little time, go to Part 4. It needs no key."
    )


def _work_dir():
    return session_dir() / "work"


def _ensure_work():
    work = _work_dir()
    if (work / "part5" / "evidence_rules.json").exists():
        return work
    source = project_dir()
    for name in ("part5", "data"):
        _copy_tree(source / name, work / name)
    return work


def _copy_tree(src, dst):
    dst.mkdir(parents=True, exist_ok=True)
    for path in src.rglob("*"):
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if path.name in _SKIP_FILES:
            continue
        target = dst / path.relative_to(src)
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def _phrases(q5):
    sets = q5.get("accepted_sets") or []
    phrases = []
    for group in sets:
        phrases.extend(group)
    return phrases


def add_question(q5):
    global _CHECK_PASSED
    require_ready()
    if (
        q5.get("id") != "Q5"
        or q5.get("text") != Q5_TEXT
        or q5.get("home_file") != "warranty-terms.md"
    ):
        stop(
            "problem",
            "Q5 must keep the given id, question and home file. Change only the two phrases.",
        )
    phrases = _phrases(q5)
    if any(not str(phrase).strip() for phrase in phrases) or phrases == ["", ""]:
        stop("next", "Fill in the empty quotes in this cell, then run it again.")
    if len(phrases) != 2:
        stop(
            "next",
            "Use two separate phrases: one for how long, one for from when.",
        )
    warranty = (project_dir() / "data" / "warranty-terms.md").read_text(encoding="utf-8")
    for phrase in phrases:
        if phrase not in warranty:
            stop(
                "next",
                '"'
                + phrase
                + '" is not in warranty-terms.md exactly as written. '
                "Copy it from the text above, including capital letters.",
            )
    work = _ensure_work()
    rules_path = work / "part5" / "evidence_rules.json"
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    kept = [item for item in rules["questions"] if item["id"] != "Q5"]
    kept.append(
        {
            "id": "Q5",
            "text": Q5_TEXT,
            "home_file": "warranty-terms.md",
            "accepted_sets": [list(phrases)],
        }
    )
    rules["questions"] = kept
    # A pass belongs to the Q5 it checked, so a newly saved Q5 needs its own check.
    _CHECK_PASSED = False
    rules_path.write_text(json.dumps(rules, indent=2) + "\n", encoding="utf-8")
    log_event("q5_added", phrases=list(phrases), requests=len(read_requests()))
    show_plain("Q5 added to your working copy of evidence_rules.json.")


def _setting_flags(setting):
    chunker, size, overlap = setting
    flags = ["--chunker", chunker, "--size", str(size)]
    if chunker == "fixed":
        flags.extend(["--overlap", str(overlap)])
    return flags


def _has_q5():
    path = _work_dir() / "part5" / "evidence_rules.json"
    if not path.exists():
        return False
    rules = json.loads(path.read_text(encoding="utf-8"))
    return any(item["id"] == "Q5" for item in rules["questions"])


def _dotenv_blocks_search(folder):
    """True when a .env entry is present or the name cannot be checked.

    The entry is never opened. FileNotFoundError is the only absent result.
    """
    import os

    try:
        os.lstat(folder / ".env")
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _search_child_env():
    """Child environment for the search-only project command. No generation import."""
    import os

    env = os.environ.copy()
    env["GENERATION_PROVIDER"] = ""
    for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY"):
        env.pop(name, None)
    env["PYTHON_DOTENV_DISABLED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["HF_HUB_VERBOSITY"] = "error"
    env["PYTHONWARNINGS"] = "ignore:unauthenticated requests to the HF Hub"
    return env


def run_project(setting):
    require_ready()
    if not _has_q5():
        stop("next", "Add Q5 first, in Step 4.1.")
    import subprocess
    import sys

    work_part5 = _work_dir() / "part5"
    if _dotenv_blocks_search(work_part5):
        stop(
            "problem",
            "The working copy holds an entry named .env, "
            + str(work_part5)
            + "/.env, that could turn a model provider on, so this search-only run was not started. The entry was not opened, and this notebook does not change it. Move it out of that folder, then run Step 4.2 again.",
        )
    result = subprocess.run(
        [sys.executable, "part5_rag.py", *_setting_flags(setting)],
        cwd=work_part5,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_search_child_env(),
    )
    if result.returncode != 0:
        # The program's own text stays off the screen and out of the log.
        stop(
            "problem",
            "The project's command did not finish. It loads the embedding model, "
            "so check your internet connection. Then run this step again.",
            detail="Exit code: " + str(result.returncode),
        )
    output = result.stdout
    if "Generator:" not in output or "disabled" not in output.split("Generator:", 1)[1].splitlines()[0]:
        stop(
            "problem",
            "The project's command did not confirm that model providers are off, and this step is search only. Its output is not shown. Restart the session or the kernel, run Steps 0.1 and 0.2, then run Step 4.2 again.",
            detail="Exit code: " + str(result.returncode),
        )
    name = setting[0] + "-" + str(setting[1]) + "-" + str(setting[2])
    show_markdown("**" + name + "**")
    generator = [
        line for line in output.splitlines() if line.startswith("Generator:")
    ]
    show_plain(generator[0].strip() if generator else "Generator: disabled")
    show_plain(_question_block(output, "Q5"))
    for qid in ("Q1", "Q2", "Q3", "Q4"):
        block = _question_block(output, qid).splitlines()
        show_plain(block[0] if block else qid)
    log_event("project_run", setting=name, result="pass")


def _question_block(output, qid):
    lines = output.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.startswith(qid + "  "):
            start = index
            break
    if start is None:
        return qid
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index][:2] in {"Q1", "Q2", "Q3", "Q4", "Q5"} and lines[index][2:4] == "  ":
            end = index
            break
    return "\n".join(lines[start:end]).strip()


def check_task():
    global _CHECK_PASSED
    # An earlier pass never covers a later check, whatever stops this one.
    _CHECK_PASSED = False
    require_ready()
    if not _has_q5():
        stop("next", "Add Q5 first, in Step 4.1.")
    rules_path = _work_dir() / "part5" / "evidence_rules.json"
    rules = json.loads(rules_path.read_text(encoding="utf-8"))
    q5 = next(item for item in rules["questions"] if item["id"] == "Q5")
    phrases = _phrases(q5)
    if set(phrases) != KEY_PHRASES:
        stop(
            "next",
            "Your phrases are in the file, but together they don't answer this "
            "question. Read the sentence that names the WH-1000 again. Choose "
            "the phrase that says how long and the phrase that says from when, "
            "then run Step 4.1 again.",
        )
    show_plain(
        'Your key is correct: "12 months" and "date of delivery".'
    )
    from guided.show import _make_search

    import corpus
    import evidence
    import retrieval

    loaded = evidence.load_rules(rules_path)
    question = next(item for item in loaded["questions"] if item["id"] == "Q5")
    stored = {}
    for setting in (("recursive", 500, 0), ("fixed", 1000, 100)):
        search = _make_search(setting)
        hits = retrieval.search(search.index, question["text"], top_k=len(search.records))
        name = setting[0] + "-" + str(setting[1]) + "-" + str(setting[2])
        rows = []
        table = []
        for hit in hits:
            record = next(item for item in search.records if item["id"] == hit["id"])
            text = corpus.chunk_text(search.texts, record)
            label = evidence.label_text(text, question["accepted_sets"])
            if label not in {"all", "some"}:
                continue
            phrase = ""
            if label == "some":
                for group in question["accepted_sets"]:
                    for piece in group:
                        if piece in text:
                            phrase = piece
                            break
            returned = "returned" if hit["rank"] <= 3 else "not returned"
            rows.append(
                {
                    "id": hit["id"],
                    "label": label,
                    "phrase": phrase,
                    "rank": hit["rank"],
                    "returned": returned,
                }
            )
            table.append(
                [
                    "`" + hit["id"] + "`",
                    "**" + label + "**",
                    phrase,
                    str(hit["rank"]),
                    returned,
                ]
            )
        stored[name] = rows
        show_markdown("**" + name + "**")
        head = "| Chunk | Label | Phrase | Rank | Returned |"
        rule = "|---|---|---|---|---|"
        body = ["| " + " | ".join(item) + " |" for item in table]
        show_markdown("\n".join([head, rule, *body]))
    show_markdown(
        "An id is a position, not a fixed piece of text. Changing the chunking "
        "settings changes the chunks themselves, so `warranty-terms#1` is the "
        "short opening section under the first setting and a longer chunk that "
        "includes the coverage sentence under the second."
    )
    show_markdown("A better ranking is not required. Check what each chunk actually says.")
    added = [event for event in read_events() if event["event"] == "q5_added"]
    expected = added[-1]["requests"] if added else 0
    if len(read_requests()) == expected:
        show_plain("Part 4 added no request to your attempt record.")
    _CHECK_PASSED = True
    log_event("task_checked", result="pass", rows=stored)


def check_passed():
    """True only while the latest check of the saved Q5 has passed in this kernel."""
    return _CHECK_PASSED


def _require_current_check():
    if not _CHECK_PASSED:
        stop("next", "Run the check above first.")


def show_review_chunk(chunk_id, setting=None):
    """Show one chunk for the review, only while the current check is passed."""
    require_ready()
    _require_current_check()
    from guided.show import show_chunk

    show_chunk(chunk_id, setting)


def last_task_rows():
    events = [event for event in read_events() if event["event"] == "task_checked"]
    if not events:
        return {}
    return events[-1].get("rows", {})


_Q5_REVIEW_IDS = ("warranty-terms#2", "warranty-terms#1", "return-policy#1")


def record_review(q5_review, q5_explanation):
    require_ready()
    _require_current_check()
    answers = q5_review if isinstance(q5_review, dict) else {}
    missing = False
    recorded = {}
    for chunk_id in _Q5_REVIEW_IDS:
        value = str(answers.get(chunk_id, "")).strip().lower()
        if value not in {"yes", "no"}:
            missing = True
        else:
            recorded[chunk_id] = value
    for value in answers.values():
        if str(value).strip().lower() not in {"yes", "no"}:
            missing = True
    if missing or not str(q5_explanation).strip():
        stop(
            "next",
            "Write yes or no for each of the three chunks, and write your explanation. "
            "Then run this cell again.",
        )
    log_event("review", answers=recorded, explanation=str(q5_explanation))
    show_markdown(
        "**What happened.** Under the default setting, only `warranty-terms#2` states the period. "
        '`warranty-terms#1` and `return-policy#1` hold "date of delivery" alone, which says when '
        "a period starts, not how long the warranty lasts. A partial match can look like evidence "
        "without answering the question."
    )


def compare_labels(setting, labels):
    require_ready()
    from guided import live as live_mod

    name = setting[0] + "-" + str(setting[1]) + "-" + str(setting[2])
    settle_unknown()
    answers = live_mod.answers_for(name)
    if not answers:
        if len(live_mod.requests_for(name)) >= 3 and name in _NO_LABEL:
            stop("next", _NO_LABEL[name])
        stop(
            "next",
            "There are no answers to label for this setting yet. Run the cell above first.",
        )
    refused = any(
        item.get("error_type") in ("EmptySavedAnswer", "UnusableSavedAnswer")
        for item in live_mod.requests_for(name)
    )
    if refused and sum(1 for item in labels if str(item).strip()) > len(answers):
        # Labels written before a reply was refused no longer line up with the answers.
        stop(
            "next",
            "A reply for this setting had no usable answer text, so it can't be labeled. "
            "Answers you can label: " + str(len(answers)) + ". Run the cell above to see them. "
            "Write one label for each, in that order, and leave the other labels empty. "
            "Then run this cell again.",
        )
    used = list(labels)[: len(answers)]
    allowed = {"cited", "lacks", "unsupported"}
    if len(used) < len(answers) or any(item not in allowed for item in used):
        stop(
            "next",
            "Label each answer with one word: cited, lacks or unsupported. "
            "Then run this cell again.",
        )
    import corpus

    rows = []
    for label, answer in zip(used, answers):
        text = answer["text"].lower()
        names_file = any(
            file_name.rsplit(".", 1)[0].replace("-", " ") in text
            or file_name.rsplit(".", 1)[0] in text
            or file_name.lower() in text
            for file_name in corpus.FILES
        )
        states_delivery = "15" in text and "delivery" in text
        not_in_context = any(phrase in text for phrase in NOT_IN_CONTEXT)
        rows.append(
            [
                label,
                "yes" if names_file else "no",
                "yes" if states_delivery else "no",
                "yes" if not_in_context else "no",
            ]
        )
    from guided.show import _table

    _table(
        ["Your label", "Names a source", 'States "15" with "delivery"', "Not in the context"],
        rows,
    )
    show_markdown(
        "The signals are hints, not a grade. Where they differ from your label, "
        "read that answer again."
    )
    # A later labeling of the same answers replaces these labels. The log keeps
    # the history; the summary counts the latest labels once.
    records = live_mod.read_requests()
    paired = 0
    for record in records:
        if record.get("setting") == name and record.get("outcome") == "ok":
            if paired < len(used):
                record["label"] = used[paired]
                paired += 1
    live_mod.write_requests(records)
    log_event("labels", setting=name, labels=used)


def _clock(value):
    if not value:
        return "not reached"
    return value.replace("T", " ")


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


def _active_value(start, end, events):
    if start is None or end is None:
        return "not reached"
    seconds = max(0, (end - start).total_seconds())
    count, left_out = _breaks(events, start, end)
    active = max(0, seconds - left_out)
    if count == 0:
        return _hm(active) + " (no break left out)"
    noun = "break" if count == 1 else "breaks"
    return (
        _hm(active)
        + " ("
        + str(count)
        + " "
        + noun
        + " of "
        + _hm(left_out)
        + " in total left out)"
    )


def _shown_once(events):
    """Each stored answer once per session, however often its cell is run."""
    seen = set()
    unlabeled = 0
    for event in events:
        if event.get("event") != "shown_again":
            continue
        setting = str(event.get("setting") or "")
        number = event.get("number")
        if not setting or number is None:
            unlabeled += 1
            continue
        seen.add((setting, number))
    return len(seen) + unlabeled


def _stored_sentence(count):
    if count == 1:
        return "1 stored answer was shown again."
    return str(count) + " stored answers were shown again."


def _opening(live_n, sent_n, shown_n, stand_n, viewed, any_sent):
    """One sentence for what this session did with a model.

    A request that was sent is never described as no call.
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
    if stand_n >= 1:
        noun = "stand-in answer" if stand_n == 1 else "stand-in answers"
        return "You saw " + str(stand_n) + " " + noun + ". The notebook's attempt record shows no live request for this session."
    if shown_n >= 1 and not any_sent:
        return "The notebook's attempt record shows no live request for this session. " + _stored_sentence(shown_n)
    if viewed and not any_sent:
        return "You viewed recorded answers. The notebook's attempt record shows no live request for this session."
    if any_sent:
        noun = "request" if any_sent == 1 else "requests"
        return (
            "You sent "
            + str(any_sent)
            + " "
            + noun
            + " to a model in this session, and no answer was received."
        )
    return "The notebook's attempt record shows no live request for this session."


def _first(events, kind, **match):
    for event in events:
        if event["event"] != kind:
            continue
        if all(event.get(key) == value for key, value in match.items()):
            return event
    return None


# Last text kept for each step. Order is the step, not the order of calls.
_SUMMARY_STEPS = (
    "1.5",
    "1.7",
    "2.1",
    "2.2",
    "2.3",
    "3.3",
    "3.6",
    "Stop point 1",
    "Stop point 2",
)


_NOT_REACHED = (
    "**Not reached** beside a time means the notebook couldn't measure that "
    "interval. You may have skipped one of the steps it uses to start or "
    "stop the timer."
)
_CLOSING_EXAMPLE = (
    "**Example answer**\n\n"
    "**What failed:** with chunks of up to 500 characters, the paragraph "
    "that answers Q1 was not in the top three."
    "\n\n"
    "**What changed it:** cutting the text every 1,000 characters put that "
    "paragraph in a longer chunk with the sections after it."
    "\n\n"
    "**How you know:** in the Step 2.2 table, the chunk labeled **all** is "
    "in the top three on the After side only."
)


def _key_found(events):
    """Whether Step 3.1 found a key in this session. Ollama needs none."""
    providers = [
        event.get("provider")
        for event in events
        if event["event"] == "connect" and event.get("result") == "ok"
    ]
    if any(provider != "ollama" for provider in providers):
        return "yes"
    return "Not applicable" if providers else "no"


def finish(what_failed, what_changed, how_you_know):
    # Live answers and the labels on them persist, so the level counts them
    # from every session. The search, the comparisons and the Q5 check are
    # steps of this session only. Generation partial also needs this session
    # to have received an answer, shown one again, or recorded labels.
    events = session_events()
    all_events = read_events()
    requests = settle_unknown()
    live = [item for item in requests if item.get("kind") == "live" and item.get("outcome") == "ok"]
    this_requests = [item for item in requests if in_this_session(item)]
    live_now = [item for item in live if in_this_session(item)]
    live_sent = [item for item in this_requests if item.get("kind") == "live"]
    stand_in_now = [
        item for item in this_requests if item.get("kind") == "stand-in" and item.get("outcome") == "ok"
    ]
    latest_labels = {}
    for event in all_events:
        if event["event"] == "labels":
            latest_labels[event.get("setting")] = event.get("labels", [])
    labeled_count = 0
    for setting, labels in latest_labels.items():
        matches = [item for item in live if item.get("setting") == setting]
        labeled_count += min(len(labels), len(matches))
    q5_passed = any(event["event"] == "task_checked" and event.get("result") == "pass" for event in events)
    first_search = _first(events, "first_search")
    comparisons = {
        (tuple(event["before"]), tuple(event["after"]))
        for event in events
        if event["event"] == "comparison"
    }
    guided = {
        (("recursive", 500, 0), ("recursive", 1000, 0)),
        (("recursive", 1000, 0), ("fixed", 1000, 0)),
        (("fixed", 1000, 0), ("fixed", 1000, 100)),
    }
    shown_n = _shown_once(events)
    labels_now = any(event["event"] == "labels" for event in events)
    received_now = any(item.get("outcome") == "ok" for item in this_requests)
    if len(live) == 6 and labeled_count >= 6 and q5_passed:
        level = "Complete"
    elif labeled_count >= 1 and (received_now or shown_n or labels_now):
        level = "Generation partial"
    elif first_search and guided <= comparisons and q5_passed:
        level = "Search complete"
    else:
        level = "Not yet at Search complete"
    viewed_record = any(event["event"] == "recorded_run_viewed" for event in events)
    opening = _opening(
        len(live_now),
        len(live_sent),
        shown_n,
        len(stand_in_now),
        viewed_record,
        len(this_requests),
    )
    setups = [event for event in events if event["event"] == "setup"]
    start = _parse(setups[0]["time"]) if setups else None
    ready = _first(events, "ready")
    stop1 = _first(events, "stop_point", number=1)
    stop2 = _first(events, "stop_point", number=2)
    connect = next(
        (event for event in events if event["event"] == "connect" and event.get("result") == "ok"),
        None,
    )
    first_answer = None
    for item in this_requests:
        if item.get("outcome") != "ok":
            continue
        if first_answer is None or str(item.get("time") or "") < str(first_answer.get("time") or ""):
            first_answer = item
    q5_added = _first(events, "q5_added")
    review = _first(events, "review")
    filled = sum(
        1
        for value in (what_failed, what_changed, how_you_know)
        if str(value).strip()
    )
    answers = sum(1 for item in requests if item.get("outcome") == "ok")
    failed = sum(1 for item in requests if item.get("outcome") == "error")
    unknown = sum(1 for item in requests if item.get("outcome") == "unknown")
    now_text = datetime_now()
    now = _parse(now_text)
    lines = [
        "This session",
        "  Execution level: " + level,
        "  Recorded answers viewed: " + ("yes" if viewed_record else "no"),
        "  API key found during this session: " + _key_found(events),
        "  Started: " + _clock(setups[0]["time"] if setups else "") + "   Finished: " + _clock(now_text),
        "  Time to Ready: " + _time_value(start, _parse(ready["time"]) if ready else None, events),
        "  Time to first search: "
        + _time_value(start, _parse(first_search["time"]) if first_search else None, events),
        "  Time to stop point 1: " + _time_value(start, _parse(stop1["time"]) if stop1 else None, events),
        "  Time to stop point 2: " + _time_value(start, _parse(stop2["time"]) if stop2 else None, events),
        "  Key setup time: "
        + _time_value(
            _parse(stop2["time"]) if stop2 else None,
            _parse(connect["time"]) if connect else None,
            events,
        ),
        "  Time to first model answer: "
        + _time_value(start, _parse(first_answer["time"]) if first_answer else None, events),
        "  New live answers received: " + str(len(live_now)),
        "  Earlier answers shown again: " + str(shown_n),
        "  Q5: key added "
        + ("yes" if q5_added else "no")
        + ", review recorded "
        + ("yes" if review else "no"),
        "  Q5 check passed at least once this session: " + ("yes" if q5_passed else "no"),
        "  Ready to review Q5 now: " + ("yes" if check_passed() else "no"),
        "  Explain-back lines filled: " + str(filled) + " of 3",
        "  Estimated active learning time: " + _active_value(start, now, events),
        "Attempt record (a restart keeps it)",
        "  Attempts used: " + str(len(requests)) + " of 6",
        "  Answers received: " + str(answers),
        "  Attempts failed: " + str(failed),
        "  Outcome unknown: " + str(unknown),
        "  Live answers labeled: " + str(labeled_count) + " of 6",
        "Your predictions and answers",
    ]
    latest = {}
    for event in events:
        if event["event"] == "prediction":
            latest[str(event.get("step", ""))] = event.get("text") or "not filled"
        elif event["event"] == "stop_point":
            latest["Stop point " + str(event.get("number"))] = event.get("sentence") or "not filled"
    ordered = [step for step in _SUMMARY_STEPS if step in latest]
    for step in latest:
        if step not in ordered:
            ordered.append(step)
    for step in ordered:
        lines.append("  " + step + ": " + str(latest[step]))
    for label, value in (
        ("what failed", what_failed),
        ("what changed", what_changed),
        ("how you know", how_you_know),
    ):
        lines.append("  " + label + ": " + (str(value).strip() or "not filled"))
    if filled == 3:
        show_markdown(_CLOSING_EXAMPLE)
    show_markdown(opening)
    show_markdown("**Your session summary**\n\n```\n" + "\n".join(lines) + "\n```")
    show_markdown(_NOT_REACHED)
    log_event(
        "finish",
        level=level,
        lines=[str(what_failed), str(what_changed), str(how_you_know)],
    )


def datetime_now():
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")
