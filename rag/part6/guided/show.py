# AI in Practice Hub | https://aiinpracticehub.com
"""Show the search. Scores come from the project."""

from guided.setup import require_ready, show_markdown

SETTING = ("fixed", 1000, 100)
_SEARCH = None


class Result:
    """One returned chunk. The notebook reads .id, .score and .text."""

    def __init__(self, chunk_id, score, text):
        self.id = chunk_id
        self.score = score
        self.text = text


def _modules():
    import corpus
    import retrieval

    return corpus, retrieval


def _search():
    global _SEARCH
    if _SEARCH is not None:
        return _SEARCH
    corpus, retrieval = _modules()
    texts = corpus.load_source_texts()
    records = corpus.chunk_records(texts, "raw", *SETTING)
    index = retrieval.build_index(records, texts, corpus.chunk_text)
    _SEARCH = (records, texts, index)
    return _SEARCH


def find(question: str) -> list:
    """Search the fixed-1000-100 index. The index is built once and kept."""
    require_ready()
    corpus, retrieval = _modules()
    records, texts, index = _search()
    hits = retrieval.search(index, question, top_k=3)
    rows = []
    table = []
    for hit in hits:
        record = next(item for item in records if item["id"] == hit["id"])
        text = corpus.chunk_text(texts, record)
        score = corpus.round_score(hit["score"])
        rows.append(Result(hit["id"], score, text))
        table.append(
            [
                str(hit["rank"]),
                "`" + hit["id"] + "`",
                f"{score:.3f}",
                corpus.preview_text(text),
            ]
        )
    head = "| Rank | Chunk | Score | Preview |"
    rule = "|---|---|---|---|"
    body = ["| " + " | ".join(item) + " |" for item in table]
    show_markdown("\n".join([head, rule, *body]))
    return rows
