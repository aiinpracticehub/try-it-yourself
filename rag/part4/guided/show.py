# AI in Practice Hub | https://aiinpracticehub.com
"""Show result lists. This function does not search, score, or combine."""

from guided.setup import log_event, require_ready, show_markdown, show_plain, stop

# These sentences are true only for the positions recorded with the reader copy.
# A different question, or any other positions, stays quiet.
_RECORDED = {
    "1.4": {"Semantic": 2, "Keyword": None},
    "1.5": {"Semantic": 4, "Keyword": 1},
    "2.2": {"Semantic": 4, "Keyword": 1, "Combined": 1},
    "2.3": {"Semantic": 2, "Keyword": None, "Combined": 5},
}

_WHAT_HAPPENED = {
    "1.4": "**What happened.** The semantic search ranked the refund rule second. The keyword search did not return it at all: the chunk says \"Refunds\", the customer said \"money back\", and the chunk contains none of the question's words. Its top two chunks are there only because they contain \"can\" and \"back\".",
    "1.5": "**What happened.** The keyword search ranked the chunk first, because it contains \"SB-300\", a rare word that counts for a lot. The semantic search ranked it fourth, behind three other warranty chunks: they are all about the warranty, and a product name is a small part of a chunk's meaning. Fourth is a near miss, but a prompt that keeps three chunks would not include it.",
    "2.2": "**What happened.** The chunk is first, by a small margin. Both searches returned it, the keyword search in first place and the semantic search in fourth, so it collected an amount from each list. Step 2.3 checks the other question.",
    "2.3": "**What happened.** The refund rule fell from second to fifth, so a prompt that keeps three chunks would not include it. Only the semantic search returned it, so it collected one amount, while two chunks that both searches returned collected two and moved to the top. Those two were on the keyword list only because they contain \"get\" or \"can\": combining sees positions, not the reason for a match.",
}

_NONE = "No chunk contains the fact."
_MANY = "More than one chunk contains the fact."


def _table_md(headers, rows) -> str:
    head = "| " + " | ".join(headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]
    return "\n".join([head, rule, *body])


def _cell(value) -> str:
    return str(value).replace("|", "\\|")


def _preview(text: str) -> str:
    # The first 70 characters. A line break would split the Markdown row.
    snippet = text[:70].replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return snippet.replace("|", "\\|")


def _positions(results, fact_id):
    found = {}
    for name, ranked in results.items():
        ids = [chunk_id for chunk_id, _score in ranked]
        if fact_id in ids:
            found[name] = ids.index(fact_id) + 1
        else:
            found[name] = None
    return found


def show_results(results: dict, chunk_by_id: dict, fact: str, prediction: str | None = None, step: str | None = None) -> None:
    """Show each list's three best, then where the fact's chunk sits.

    prediction None means this step does not ask for one, so it never stops
    for a prediction. An empty prediction stops before any table. A prediction
    is stored under step, which is the only name the summary uses to find it.
    """
    require_ready()
    if prediction is not None and not str(prediction).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. "
            "Then run this cell again.",
        )
    if prediction is not None:
        log_event("search", step=step, prediction=str(prediction))

    for name, ranked in results.items():
        places = 4 if name == "Combined" else 3
        rows = []
        for rank, (chunk_id, score) in enumerate(list(ranked)[:3], start=1):
            rows.append(
                [
                    str(rank),
                    "`" + str(chunk_id) + "`",
                    format(score, "." + str(places) + "f"),
                    _preview(str(chunk_by_id.get(chunk_id, ""))),
                ]
            )
        show_markdown("**" + str(name) + "**\n\n" + _table_md(["Rank", "Chunk", "Score", "Start of text"], rows))

    holders = [chunk_id for chunk_id, text in chunk_by_id.items() if fact in text]
    if len(holders) != 1:
        show_plain(_NONE if len(holders) == 0 else _MANY)
        return

    positions = _positions(results, holders[0])
    fact_rows = []
    for name, ranked in results.items():
        position = positions[name]
        if position is None:
            fact_rows.append([str(name), "not returned", "no"])
        else:
            fact_rows.append([str(name), str(position), "yes" if position <= 3 else "no"])
    show_markdown(
        "**Where is the chunk with the fact?**\n\n"
        + _table_md(["Search", "Position", "In the top 3"], fact_rows)
    )
    happened = _WHAT_HAPPENED.get(step) if positions == _RECORDED.get(step) else None
    if happened:
        show_markdown(happened)
