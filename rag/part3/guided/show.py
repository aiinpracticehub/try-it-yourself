# AI in Practice Hub | https://aiinpracticehub.com
"""Show search hits and the prompt. These functions do not search or embed."""

from guided.setup import log_event, require_ready, show_markdown, stop

# The sentences are true only for these top chunks. Any other result stays quiet.
_WHAT_HAPPENED = {
    "troubleshooting-guide#10": (
        "**What happened.** The closest chunk is from the troubleshooting guide, "
        "not the specs table. Both state the WH-500's battery life, 8 hours, "
        "further down than the preview shows. You will read them in full in "
        "Step 2.2. A search ranks by closeness in meaning, not by the document "
        "you expected, which is why a prompt carries the top few chunks and not "
        "only the first. The search returned evidence. It did not answer the question."
    ),
    "troubleshooting-guide#2": (
        "**What happened.** No step from Part 1 ran again. The question was "
        "embedded and compared with the same 43 stored rows. Compare the times. "
        "Preparing loads the model the first time and embeds every chunk. "
        "Searching embeds one sentence. With five short documents both are "
        "quick. With thousands of documents, preparing takes minutes or hours "
        "and a search still takes a moment, which is why the two jobs are kept apart."
    ),
}


def _modules():
    import corpus

    return corpus


def _table(headers, rows):
    head = "| " + " | ".join(headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(_table_cell(value) for value in row) + " |" for row in rows]
    show_markdown("\n".join([head, rule, *body]))


def _table_cell(value):
    return str(value).replace("|", "\\|")


def _ordered(hits):
    return sorted(hits, key=lambda hit: hit["rank"])


def _record(index, chunk_id):
    for record in index["records"]:
        if record["id"] == chunk_id:
            return record
    return None


def show_hits(index, texts, hits, prediction=None, step=None):
    """Show ranked chunks. An empty prediction stops the cell. None skips that check.

    step is the stable name of this search, such as "2.1". The summary
    finds the prediction by that name. The What happened text is chosen
    from the top chunk, separately, because each sentence is true only
    for that result.
    """
    require_ready()
    if prediction is not None and not str(prediction).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. "
            "Then run this cell again.",
        )
    corpus = _modules()
    ordered = _ordered(hits)
    rows = []
    for hit in ordered:
        record = _record(index, hit["id"])
        text = corpus.chunk_text(texts, record)
        rows.append(
            [
                str(hit["rank"]),
                "`" + hit["id"] + "`",
                f"{corpus.round_score(hit['score']):.3f}",
                corpus.preview_text(text),
            ]
        )
    _table(["Rank", "Chunk", "Score", "Preview"], rows)
    top = ordered[0]["id"]
    happened = _WHAT_HAPPENED.get(top)
    if happened:
        show_markdown(happened)
    log_event(
        "search",
        top=top,
        ranks=[hit["id"] for hit in ordered],
        prediction=None if prediction is None else str(prediction),
        step=step,
    )


def hit_texts(index, texts, hits):
    """Chunk text in rank order. Nothing is shown."""
    require_ready()
    corpus = _modules()
    found = []
    for hit in _ordered(hits):
        record = _record(index, hit["id"])
        found.append(corpus.chunk_text(texts, record))
    return found


def show_prompt(messages):
    """Show the instruction and the message. Nothing is sent."""
    require_ready()
    instruction = messages[0]["content"]
    message = messages[1]["content"]
    show_markdown(
        "**Instruction**\n\n```\n"
        + instruction
        + "\n```\n\n**Message**\n\n```\n"
        + message
        + "\n```"
    )
