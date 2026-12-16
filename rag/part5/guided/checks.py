# AI in Practice Hub | https://aiinpracticehub.com
"""Stop points, the working copy, project runs and the summary."""

import json
import shutil
from pathlib import Path

from guided.setup import (
    log_event,
    project_dir,
    read_events,
    read_requests,
    require_ready,
    session_dir,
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


def checkpoint(n, sentence):
    require_ready()
    if not str(sentence).strip():
        stop("next", "Fill in the empty quotes in this cell, then run it again.")
    log_event("stop_point", number=n, sentence=str(sentence))
    if n == 1:
        show_markdown(
            "Compare with your sentence: two of the three chunks returned mention "
            "the WH-1000 by name. The paragraph with the answer never does, and "
            "the search ranked it lower."
        )
        show_markdown(
            '<div style="border-left: 4px solid #0F6E56; padding-left: 12px;">\n\n'
            "**Stop point 1.** You can stop here. You have run a real embedding "
            "model and a real search, and explained a miss. Part 2 takes about "
            "[AUTHOR RUN: minutes] minutes and needs no key.\n\n</div>"
        )
        return
    show_markdown(
        '<div style="border-left: 4px solid #0F6E56; padding-left: 12px;">\n\n'
        "**Stop point 2.** You can stop here. You changed one setting at a time "
        "and saw which change mattered. Everything so far ran on this machine.\n\n"
        "</div>"
    )
    show_markdown(
        "Next: Part 3 asks a real model and needs your own API key. It takes "
        "about [AUTHOR RUN: minutes] minutes. With no key or little time, go to "
        "Part 4. It needs no key."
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


def run_project(setting):
    require_ready()
    if not _has_q5():
        stop("next", "Add Q5 first, in Step 4.1.")
    import os
    import subprocess
    import sys

    import generation

    env = os.environ.copy()
    env.pop("GENERATION_PROVIDER", None)
    for spec in generation.PROVIDERS.values():
        if spec.get("key_env"):
            env.pop(spec["key_env"], None)
    env["PYTHONUTF8"] = "1"
    env["HF_HUB_VERBOSITY"] = "error"
    env["PYTHONWARNINGS"] = "ignore:unauthenticated requests to the HF Hub"
    work_part5 = _work_dir() / "part5"
    result = subprocess.run(
        [sys.executable, "part5_rag.py", *_setting_flags(setting)],
        cwd=work_part5,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "part5_rag.py failed")
    output = result.stdout
    if "Generator:" not in output or "disabled" not in output.split("Generator:", 1)[1].splitlines()[0]:
        raise RuntimeError("Generator was not disabled")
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
        'Your key matches the frozen evidence: "12 months" and "date of delivery".'
    )
    from guided.show import _make_search, top3_details

    import evidence

    loaded = evidence.load_rules(rules_path)
    any_some = False
    stored = {}
    for setting in (("recursive", 500, 0), ("fixed", 1000, 100)):
        search = _make_search(setting)
        rows = top3_details(search, "Q5", loaded)
        name = setting[0] + "-" + str(setting[1]) + "-" + str(setting[2])
        stored[name] = rows
        show_markdown("**" + name + "**")
        table = []
        for row in rows:
            phrase = row["phrase"] if row["label"] == "some" else ""
            table.append(
                [
                    str(row["rank"]),
                    "`" + row["id"] + "`",
                    f"{row['score']:.3f}",
                    "**" + row["label"] + "**",
                    phrase,
                ]
            )
            if row["label"] == "some":
                any_some = True
        from guided.setup import show_markdown as _md

        head = "| Rank | Chunk | Score | Label | Phrase |"
        rule = "|---|---|---|---|---|"
        body = ["| " + " | ".join(item) + " |" for item in table]
        _md("\n".join([head, rule, *body]))
    if any_some:
        show_markdown(
            "A chunk labeled **some** holds only part of the key. Here that part "
            'is "date of delivery". The phrase also appears in the warranty '
            "file's opening sentence and in the return policy. It tells you when "
            "a period starts, not how long the warranty lasts."
        )
    show_markdown("A better ranking is not required. Check what each chunk actually says.")
    added = [event for event in read_events() if event["event"] == "q5_added"]
    expected = added[-1]["requests"] if added else 0
    if len(read_requests()) != expected:
        raise RuntimeError("Part 4 changed the request count")
    show_plain("No model requests were made in Part 4.")
    _CHECK_PASSED = True
    log_event("task_checked", result="pass", rows=stored)


def check_passed():
    return _CHECK_PASSED


def last_task_rows():
    events = [event for event in read_events() if event["event"] == "task_checked"]
    if not events:
        return {}
    return events[-1].get("rows", {})


def record_review(q5_review, q5_explanation):
    require_ready()
    if not _CHECK_PASSED:
        stop("next", "Run the check above first.")
    rows = last_task_rows()
    for name, answers in q5_review.items():
        for index, answer in enumerate(answers):
            label = rows.get(name, [{}, {}, {}])[index].get("label", "none")
            if label in {"all", "some"} and str(answer).strip().lower() not in {"yes", "no"}:
                stop(
                    "next",
                    "For each chunk labeled all or some, write yes or no, and "
                    "write your explanation. Then run this cell again.",
                )
    if not str(q5_explanation).strip():
        stop(
            "next",
            "For each chunk labeled all or some, write yes or no, and write "
            "your explanation. Then run this cell again.",
        )
    log_event("review", answers=q5_review, explanation=str(q5_explanation))
    show_plain("Recorded. Compare your answers with the reasoned solution at the end.")


def compare_labels(setting, labels):
    require_ready()
    from guided import live as live_mod

    name = setting[0] + "-" + str(setting[1]) + "-" + str(setting[2])
    answers = live_mod.answers_for(name)
    if not answers:
        stop(
            "next",
            "There are no answers to label for this setting yet. Run the cell above first.",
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
    log_event("labels", setting=name, labels=used)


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
        if event["event"] != kind:
            continue
        if all(event.get(key) == value for key, value in match.items()):
            return event
    return None


def finish(what_failed, what_changed, how_you_know):
    events = read_events()
    requests = read_requests()
    live = [item for item in requests if item.get("kind") == "live" and item.get("outcome") == "ok"]
    labeled = [event for event in events if event["event"] == "labels"]
    labeled_live = 0
    for event in labeled:
        labeled_live += sum(
            1
            for item in live
            if item.get("setting") == event.get("setting")
        )
    # Count labeled live answers, not the product of events and requests.
    labeled_count = 0
    for event in labeled:
        matches = [
            item
            for item in live
            if item.get("setting") == event.get("setting")
        ]
        labeled_count += min(len(event.get("labels", [])), len(matches))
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
    if len(live) == 6 and labeled_count >= 6 and q5_passed:
        level = "Complete"
    elif labeled_count >= 1:
        level = "Generation partial"
    elif first_search and guided <= comparisons and q5_passed:
        level = "Search complete"
    else:
        done = []
        if first_search:
            done.append("the first search")
        if comparisons:
            done.append(str(len(comparisons)) + " comparison(s)")
        if q5_passed:
            done.append("the Q5 check")
        level = "Not yet at Search complete"
        if done:
            show_markdown("So far: " + ", ".join(done) + ".")
    viewed_record = any(event["event"] == "recorded_run_viewed" for event in events)
    stand_in = [item for item in requests if item.get("kind") == "stand-in"]
    if live:
        show_markdown("You received " + str(len(live)) + " live answer(s).")
    elif stand_in:
        show_markdown(
            "You saw " + str(len(stand_in)) + " stand-in answer(s). No live model call was made."
        )
    elif viewed_record:
        show_markdown("You viewed a recorded run. No model call was made from this notebook.")
    else:
        show_markdown("You did not call a model. The search ran on this machine.")
    setups = [event for event in events if event["event"] == "setup"]
    start = setups[0]["time"] if setups else ""
    ready = _first(events, "ready")
    stop1 = _first(events, "stop_point", number=1)
    stop2 = _first(events, "stop_point", number=2)
    connect = next(
        (event for event in events if event["event"] == "connect" and event.get("result") == "ok"),
        None,
    )
    first_live = next((item for item in requests if item.get("kind") == "live" and item.get("outcome") == "ok"), None)
    q5_added = _first(events, "q5_added")
    review = _first(events, "review")
    filled = sum(
        1
        for value in (what_failed, what_changed, how_you_know)
        if str(value).strip()
    )
    lines = [
        "Execution level: " + level,
        "Recorded run viewed: " + ("yes" if viewed_record else "no"),
        "Started: " + _clock(start) + "   Finished: " + _clock(datetime_now()),
        "Time to Ready: " + _span(start, ready["time"] if ready else ""),
        "Time to first search: " + _span(start, first_search["time"] if first_search else ""),
        "Time to stop point 1: " + _span(start, stop1["time"] if stop1 else ""),
        "Time to stop point 2: " + _span(start, stop2["time"] if stop2 else ""),
        "Key setup time: " + _span(stop2["time"] if stop2 else "", connect["time"] if connect else ""),
        "Time to first model answer: "
        + _span(stop2["time"] if stop2 else "", first_live["time"] if first_live else ""),
        "Requests used: " + str(len(requests)) + " of 6",
        "Live answers labeled: " + str(labeled_count) + " of 6",
        "Q5: key added "
        + ("yes" if q5_added else "no")
        + ", check passed "
        + ("yes" if q5_passed else "no")
        + ", review recorded "
        + ("yes" if review else "no"),
        "Explain-back lines filled: " + str(filled) + " of 3",
    ]
    show_markdown("**For the feedback form**\n\n" + "\n".join(lines))
    predictions = [event for event in events if event["event"] == "prediction"]
    if predictions:
        pred_lines = ["**Your predictions and answers**", ""]
        for event in predictions:
            text = event.get("text") or "not filled"
            pred_lines.append("- " + event.get("step", "") + ": " + text)
        for label, value in (
            ("what failed", what_failed),
            ("what changed", what_changed),
            ("how you know", how_you_know),
        ):
            pred_lines.append("- " + label + ": " + (str(value).strip() or "not filled"))
        show_markdown("\n".join(pred_lines))
    show_markdown("The reasoned solution: [AUTHOR RUN: link].")
    log_event(
        "finish",
        level=level,
        lines=[str(what_failed), str(what_changed), str(how_you_know)],
    )


def datetime_now():
    from datetime import datetime

    return datetime.now().isoformat(timespec="seconds")
