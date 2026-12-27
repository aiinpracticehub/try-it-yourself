# AI in Practice Hub | https://aiinpracticehub.com
"""Show search hits. The cell does the search. This module only displays it."""

from guided.setup import log_event, require_ready, show_markdown, stop

_FIRST_SEARCH = False
_HOLIDAY = "## Holiday Returns"
_EMPTY_PREDICTION = (
    "Find **Predict** in the text of this step. Write your prediction in the code cell below that text and run it. Then run this cell again."
)
_WHAT_HAPPENED = {
    "2.3": (
        "**What happened.** The rule is in the document now, but its text was never "
        "embedded, so no search of this index can return it. The search gave no "
        "warning. It returned its three closest chunks, as it always does, from the "
        "documents as they were. A model answering this customer would be given these "
        "three chunks as its evidence, and the new rule is not among them."
    ),
    "2.4": (
        "**What happened.** The new index has one more chunk, the holiday rule, and "
        "the search can now return it. Nothing about the search changed. Only the "
        "snapshot did. You rebuilt everything, which is fine for five documents. With "
        "many documents, a pipeline rebuilds only the ones whose fingerprint changed."
    ),
}


def _table(headers, rows):
    head = "| " + " | ".join(headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows]
    show_markdown("\n".join([head, rule, *body]))


def _record_first_search():
    global _FIRST_SEARCH
    if _FIRST_SEARCH:
        return
    _FIRST_SEARCH = True
    log_event("first_search")


def show_hits(index, texts, hits, prediction=None):
    """Show rank, chunk, score, and the first 70 characters. Compute nothing."""
    require_ready()
    if prediction is not None and not str(prediction).strip():
        stop("next", _EMPTY_PREDICTION)
    # Imported here so `import guided.show` needs nothing but Python.
    import corpus

    holiday = any(
        _HOLIDAY in corpus.chunk_text(texts, record) for record in index["records"]
    )
    rows = []
    for hit in hits:
        record = next(
            (item for item in index["records"] if item["id"] == hit["id"]),
            None,
        )
        if record is None:
            stop(
                "problem",
                "A result named "
                + str(hit.get("id"))
                + " is not in this index. Run the search step again.",
            )
        preview = corpus.preview_text(corpus.chunk_text(texts, record)).replace("|", "/")
        rows.append(
            [
                str(hit["rank"]),
                "`" + str(hit["id"]) + "`",
                f"{corpus.round_score(hit['score']):.3f}",
                preview,
            ]
        )
    if prediction is not None:
        step = "2.4" if holiday else "2.3"
        log_event("prediction", step=step, text=str(prediction).strip())
    _record_first_search()
    _table(["Rank", "Chunk", "Score", "Start of text"], rows)
    if prediction is not None:
        show_markdown(_WHAT_HAPPENED[step])
