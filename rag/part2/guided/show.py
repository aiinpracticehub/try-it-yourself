# AI in Practice Hub | https://aiinpracticehub.com
"""Show a document, the search, and the two prompts. Scores come from the project."""

import textwrap

from guided.setup import current_session_id, log_event, read_events, require_ready, show_markdown, show_plain, stop

SETTING = ("fixed", 1000, 100)
_SEARCH = None
_PROMPT_TITLES = (
    "Prompt 1: question only",
    "Prompt 2: question with the policy passage",
)
_shown_prompts = 0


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


def show_document(name):
    require_ready()
    corpus, _retrieval = _modules()
    texts = corpus.load_source_texts()
    if name not in corpus.FILES:
        stop(
            "problem",
            "There is no document named " + name + ". Use one of the five project files.",
        )
    text = texts[name]
    show_markdown("**" + name + "**\n\n" + str(len(text)) + " characters\n\n```\n" + text + "\n```")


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


def find(question):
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
    session = current_session_id()
    seen = any(
        event.get("event") == "first_search" and event.get("session") == session
        for event in read_events()
    )
    if not seen:
        log_event("first_search", question=str(question))
    return rows


def _literal_block(text):
    wrapped = []
    for line in str(text).splitlines() or [""]:
        wrapped.extend(textwrap.wrap(line, width=72) or [""])
    return "\n".join(wrapped)


def show_prompt(messages):
    """Show one titled prompt as literal text. Sends nothing."""
    global _shown_prompts
    require_ready()
    if _shown_prompts >= len(_PROMPT_TITLES):
        _shown_prompts = 0
    title = _PROMPT_TITLES[_shown_prompts]
    _shown_prompts += 1
    instruction = str(messages[0].get("content", ""))
    message = str(messages[1].get("content", ""))
    show_markdown("**" + title + "**")
    show_markdown("**Instruction**")
    show_plain(_literal_block(instruction))
    show_markdown("**Message**")
    show_plain(_literal_block(message))
