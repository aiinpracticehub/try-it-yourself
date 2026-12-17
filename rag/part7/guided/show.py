# AI in Practice Hub | https://aiinpracticehub.com
"""Show a question, a rank, and an evaluation. These functions do not search.

hit_texts reads chunk text in rank order. The three display helpers only
format values the notebook already computed. A What happened sentence is
printed only for the ranks it was written about.
"""

from guided.setup import log_event, require_ready, show_markdown, stop

# A question in the table is shortened so the row stays one line.
_QUESTION_LIMIT = 42

WHAT_13 = (
    "**What happened.** The chunk with the full answer exists, so nothing is missing: "
    "the chunking kept both facts in one chunk. But the search ranked it 25th of 45, "
    "outside the top 3 and outside the top 10. That is a ranking miss, and Step 1.4 "
    "names the other kind."
)
WHAT_21 = (
    "**What happened.** The chunk for Q1 rose from 25th to 15th, still outside the top 10: "
    "a ranking miss, as before. Q2 and Q3 now miss for the other reason: the fixed cuts fall "
    "inside the pairing steps and inside the changelog entry, so no single chunk holds either "
    "full answer, and no search or reranker could return one. Recall at 3 fell from 75% to 25%, "
    "and only the rows and the line **Full answer in one chunk** say which misses are which."
)
WHAT_22 = (
    "**What happened.** Every question has a complete chunk again, and each one is in the top 3: "
    "Q1 went from 25th to 1st, and Q3 is 3rd, the last place that still counts. Read this result "
    "with care, because four questions prove little, and a set of 20 to 50 could show failures "
    "these four do not. The numbers also do not show the cost: the three chunks given to the model "
    "now hold about twice as much text as in the starting setting, for every question."
)


def _modules():
    import corpus

    return corpus


def _ordered(hits):
    return sorted(hits, key=lambda hit: hit["rank"])


def _record(index, chunk_id):
    for record in index["records"]:
        if record["id"] == chunk_id:
            return record
    return None


def hit_texts(index, texts, hits):
    """Chunk text in rank order. Nothing is shown."""
    require_ready()
    corpus = _modules()
    found = []
    for hit in _ordered(hits):
        record = _record(index, hit["id"])
        found.append(corpus.chunk_text(texts, record))
    return found


def _require_prediction(prediction):
    """Stop before any result when the reader left the prediction blank."""
    if prediction is not None and not str(prediction).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. "
            "Then run this cell again.",
        )


def _rank_value(rank):
    if rank is None:
        return None
    if isinstance(rank, str):
        if not rank.strip() or rank.strip().lower() == "none":
            return None
        return int(rank)
    return int(rank)


def _rank_label(rank):
    if rank is None:
        return "no single chunk"
    return str(rank)


def _yes_no(rank, limit):
    if rank is not None and rank <= limit:
        return "yes"
    return "no"


def _reciprocal(rank):
    if rank is None:
        return "0.00"
    return f"{1 / rank:.2f}"


def _shorten(text):
    compact = " ".join(str(text).split())
    if len(compact) <= _QUESTION_LIMIT:
        return compact
    cut = compact[:_QUESTION_LIMIT].rsplit(" ", 1)[0]
    if not cut:
        cut = compact[:_QUESTION_LIMIT]
    return cut + "..."


def _covered(ranks):
    return sum(1 for rank in ranks if rank is not None)


def _percent(value):
    return str(int(round(float(value) * 100))) + "%"


def _signed(number, places=None):
    if places is None:
        text = str(number)
    else:
        text = f"{number:.{places}f}"
    if number > 0:
        return "+" + text
    return text


def _markdown_table(headers, rows):
    head = "| " + " | ".join(headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = []
    for row in rows:
        cells = [str(value).replace("|", "\\|") for value in row]
        body.append("| " + " | ".join(cells) + " |")
    show_markdown("\n".join([head, rule, *body]))


def _questions_for(ranks):
    # Imported here so the helper module itself does not load the project.
    from evidence import load_rules

    questions = load_rules()["questions"]
    if len(questions) != len(ranks):
        return None
    return questions


def _log_display(kind, prediction, step, **fields):
    payload = dict(fields)
    if step is not None:
        payload["step"] = step
    # A missing prediction is not logged. Call order is not an identity.
    if prediction is not None:
        payload["prediction"] = str(prediction)
    log_event(kind, **payload)


def show_question(question: dict) -> None:
    """Show one evaluation question: id, text, and the facts in each accepted set."""
    require_ready()
    groups = question.get("accepted_sets") or []
    blocks = []
    for group in groups:
        blocks.append("\n".join("- " + str(fact) for fact in group))
    facts = "\n\nor\n\n".join(blocks)
    show_markdown(
        "\n\n".join(
            [
                "**id**",
                "`" + str(question.get("id", "")) + "`",
                "**text**",
                str(question.get("text", "")),
                "**accepted_sets**",
                facts,
            ]
        )
    )


def show_rank(question: dict, rank, prediction=None, step: str | None = None) -> None:
    """Show one rank, then the Step 1.3 note when the rank is the recorded one."""
    require_ready()
    _require_prediction(prediction)
    value = _rank_value(rank)
    if value is None:
        rank_line = "no single chunk holds the full answer"
    else:
        rank_line = str(value)
    show_markdown(
        "\n\n".join(
            [
                "**" + str(question.get("id", "")) + ".** " + str(question.get("text", "")),
                "Rank: " + rank_line,
                "In the top 3: " + _yes_no(value, 3),
                "In the top 10: " + _yes_no(value, 10),
            ]
        )
    )
    if step == "1.3" and value == 25:
        show_markdown(WHAT_13)
    _log_display("rank", prediction, step, rank=value)


def _metric_line(label, value, before_value, percent):
    if percent:
        shown = _percent(value)
        if before_value is None:
            return label + ": " + shown
        change = int(round(float(value) * 100)) - int(round(float(before_value) * 100))
        return (
            label
            + ": "
            + shown
            + ", was "
            + _percent(before_value)
            + ", change "
            + _signed(change)
            + " percentage points."
        )
    shown = f"{float(value):.2f}"
    if before_value is None:
        return label + ": " + shown
    change = float(shown) - float(f"{float(before_value):.2f}")
    return (
        label
        + ": "
        + shown
        + ", was "
        + f"{float(before_value):.2f}"
        + ", change "
        + _signed(change, 2)
        + "."
    )


def _what_happened(step, ranks, before):
    if step == "2.1" and ranks == (15, None, None, 1) and before is not None:
        before_ranks = tuple(_rank_value(rank) for rank in before[0])
        if before_ranks == (25, 1, 3, 1):
            return WHAT_21
    if step == "2.2" and ranks == (1, 1, 3, 1):
        return WHAT_22
    return None


def show_evaluation(
    name: str,
    result,
    before=None,
    prediction=None,
    step: str | None = None,
) -> None:
    """Show the ranks and the three numbers the notebook's evaluate returned.

    Recall and MRR are taken from result. This function does not compute them
    again. From each rank it derives only the row: in the top 3, in the top 10,
    and 1 divided by the rank. It also counts ranks that are not missing, and
    the differences from before.
    """
    require_ready()
    _require_prediction(prediction)
    ranks = [_rank_value(rank) for rank in result[0]]
    questions = _questions_for(ranks)
    before_ranks = None
    if before is not None:
        before_ranks = [_rank_value(rank) for rank in before[0]]
    numbered = questions is None
    headers = ["Rank", "In top 3", "In top 10", "Reciprocal rank"]
    if numbered:
        headers = ["#", *headers]
    else:
        headers = ["Id", "Question", *headers]
    if before_ranks is not None:
        headers.append("Was, now")
    rows = []
    for index, rank in enumerate(ranks):
        row = []
        if numbered:
            row.append(str(index + 1))
        else:
            question = questions[index]
            row.append("`" + str(question["id"]) + "`")
            row.append(_shorten(question["text"]))
        row.extend(
            [
                _rank_label(rank),
                _yes_no(rank, 3),
                _yes_no(rank, 10),
                _reciprocal(rank),
            ]
        )
        if before_ranks is not None:
            old = before_ranks[index] if index < len(before_ranks) else None
            row.append("was " + _rank_label(old) + ", now " + _rank_label(rank))
        rows.append(row)
    show_markdown("**" + str(name) + "**")
    _markdown_table(headers, rows)
    total = len(ranks)
    coverage = "Full answer in one chunk: " + str(_covered(ranks)) + " of " + str(total) + " questions"
    if before_ranks is not None:
        coverage += ", was " + str(_covered(before_ranks)) + " of " + str(len(before_ranks))
    lines = [
        coverage,
        _metric_line("Recall at 3", result[1], None if before is None else before[1], True),
        _metric_line("Recall at 10", result[2], None if before is None else before[2], True),
        _metric_line("MRR", result[3], None if before is None else before[3], False),
    ]
    show_markdown("\n\n".join(lines))
    happened = _what_happened(step, tuple(ranks), before)
    if happened:
        show_markdown(happened)
    _log_display(
        "evaluation",
        prediction,
        step,
        name=str(name),
        ranks=ranks,
        recall_3=result[1],
        recall_10=result[2],
        mrr=result[3],
    )
