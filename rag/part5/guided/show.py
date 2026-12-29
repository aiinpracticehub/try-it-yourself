# AI in Practice Hub | https://aiinpracticehub.com
"""Show documents, chunks, scores and searches from the Part 5 modules."""

from guided.setup import require_ready, show_markdown, show_plain, stop, log_event

_SEARCHES = {}
_FIRST_SEARCH = False
_GUIDED_PAIRS = (
    (("recursive", 500, 0), ("recursive", 1000, 0)),
    (("recursive", 1000, 0), ("fixed", 1000, 0)),
    (("fixed", 1000, 0), ("fixed", 1000, 100)),
)
_WHAT_HAPPENED = {
    (("recursive", 500, 0), ("recursive", 1000, 0)): (
        "**What happened.** Size alone did not bring the answer in. "
        "A different troubleshooting chunk now ranks first, and this chunker "
        "still keeps the policy's opening paragraph as its own short chunk."
    ),
    (("recursive", 1000, 0), ("fixed", 1000, 0)): (
        "**What happened.** The method made the difference. Cut by length, "
        "the opening paragraph shares a chunk with the three sections that "
        "follow it and the start of a fourth, and that chunk is returned."
    ),
    (("fixed", 1000, 0), ("fixed", 1000, 100)): (
        "**What happened.** Find the chunk labeled **all** on each side. Its "
        "score stayed the same, but its rank improved. Adding overlap changed "
        "how other chunks were formed. Fewer of them now score above this one. A "
        "chunk can move up even when its own score stays the same."
    ),
}
_COUNT_EXAMPLE = (
    "For example, **3 of 4** means that for three of the four original "
    "questions, at least one of the top three chunks holds the whole answer. "
    "This measures the search, not a model's answers. Your own Q5, from Part "
    "4, is not counted."
)
_OTHER_SETTINGS = (
    "You can try the project's other recorded settings: the recursive chunker "
    "at 250, 500 or 1,000 characters, or the fixed one at those sizes with an "
    "overlap of 0 or 100. For example: "
    '`compare("Q1", ("fixed", 1000, 100), ("fixed", 500, 0))`. '
    "The [Chunking and Parsing Explorer]"
    "(https://aiinpracticehub.com/experiments/chunking-and-parsing/) shows them all."
)


def _modules():
    import corpus
    import evidence
    import retrieval

    return corpus, evidence, retrieval


def _allowed():
    corpus, _evidence, _retrieval = _modules()
    allowed = set()
    for build in corpus.iter_builds():
        if build["html"] == "raw":
            allowed.add((build["chunker"], build["size"], build["overlap"]))
    return allowed


def _check_setting(setting):
    if setting not in _allowed():
        stop(
            "next",
            "That setting is not recorded. Use the recursive chunker at 250, "
            "500 or 1000 with overlap 0, or the fixed chunker at one of those "
            "sizes with overlap 0 or 100.",
        )


def _question(qid, rules=None):
    _corpus, evidence, _retrieval = _modules()
    if rules is None:
        rules = evidence.load_rules()
    for item in rules["questions"]:
        if item["id"] == qid:
            return item
    stop("problem", "There is no question " + qid + " in the project's answer key.")
    return None


def _table(headers, rows):
    head = "| " + " | ".join(headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows]
    show_markdown("\n".join([head, rule, *body]))


def _label_cell(label):
    return "**" + label + "**"


def _id_cell(chunk_id):
    return "`" + chunk_id + "`"


def _score_cell(score):
    corpus, _evidence, _retrieval = _modules()
    return f"{corpus.round_score(score):.3f}"


def show_document(name):
    require_ready()
    corpus, _evidence, _retrieval = _modules()
    texts = corpus.load_source_texts()
    if name not in corpus.FILES:
        stop(
            "problem",
            "There is no document named "
            + str(name)
            + ". Use one of these: return-policy.md, warranty-terms.md, "
            "troubleshooting-guide.md, firmware-changelog.md or product-specs.html. "
            "Then run this cell again.",
        )
    text = texts[name]
    show_markdown("**" + name + "**\n\n" + str(len(text)) + " characters\n\n```\n" + text + "\n```")


def show_chunks_of(stem, chunks):
    require_ready()
    corpus, _evidence, _retrieval = _modules()
    rows = []
    for number, chunk in enumerate(chunks, start=1):
        rows.append(
            [
                _id_cell(stem + "#" + str(number)),
                str(len(chunk.text)),
                corpus.preview_text(chunk.text),
            ]
        )
    _table(["Chunk", "Length", "Preview"], rows)


def show_key(qid):
    require_ready()
    question = _question(qid)
    phrases = question["accepted_sets"][0]
    lines = ["**" + question["text"] + "**", ""]
    for phrase in phrases:
        lines.append("- `" + phrase + "`")
    show_markdown("\n".join(lines))


def label_chunks(qid, chunks):
    require_ready()
    question = _question(qid)
    _corpus, evidence, _retrieval = _modules()
    stem = question["home_file"].rsplit(".", 1)[0]
    rows = []
    for number, chunk in enumerate(chunks, start=1):
        label = evidence.label_text(chunk.text, question["accepted_sets"])
        rows.append([_id_cell(stem + "#" + str(number)), _label_cell(label)])
    _table(["Chunk", "Label"], rows)


def show_vector(chunk_id, vector):
    require_ready()
    values = []
    count = 0
    for value in vector:
        count += 1
        if len(values) < 8:
            values.append(f"{float(value):.3f}")
    show_plain(
        str(count)
        + " numbers. The first eight: "
        + ", ".join(values)
    )


def _home_records(qid, chunks, rules=None):
    corpus, _evidence, _retrieval = _modules()
    question = _question(qid, rules)
    texts = corpus.load_source_texts()
    home = question["home_file"]
    stem = home.rsplit(".", 1)[0]
    records = []
    for number, chunk in enumerate(chunks, start=1):
        source = texts[home]
        if chunk.text != source[chunk.start:chunk.end]:
            stop(
                "problem",
                "A chunk's text is not the slice of " + home + " it claims.",
            )
        records.append(
            {
                "id": stem + "#" + str(number),
                "file": home,
                "n": number,
                "source_key": home,
                "start": chunk.start,
                "end": chunk.end,
            }
        )
    return records, texts, question


def show_scores(qid, chunks, scores, prediction):
    """Display scores the cell already computed. This function computes none."""
    require_ready()
    if not str(prediction).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. "
            "Then run this cell again.",
        )
    values = [float(score) for score in scores]
    if len(values) != len(chunks):
        stop(
            "problem",
            "The scores and the chunks are different lengths, so they cannot be lined up. "
            "Check the scoring lines in Step 1.5, then run this step again.",
        )
    _corpus, evidence, _retrieval = _modules()
    question = _question(qid)
    stem = question["home_file"].rsplit(".", 1)[0]
    order = sorted(range(len(values)), key=lambda index: (-values[index], index))
    rows = []
    for rank, index in enumerate(order, start=1):
        label = evidence.label_text(chunks[index].text, question["accepted_sets"])
        rows.append(
            [
                str(rank),
                _id_cell(stem + "#" + str(index + 1)),
                f"{values[index]:.3f}",
                _label_cell(label),
            ]
        )
    _table(["Rank", "Chunk", "Score", "Label"], rows)
    log_event("prediction", step="1.5", text=str(prediction))
    show_markdown(
        "**What happened.** The chunk with the answer scored lowest of the five. "
        "The top score went to `return-policy#3`, which explains how to start a return. "
        "Close in meaning is not the same as holding the answer."
    )


_SHOW_CHUNK_GUIDANCE = (
    'Add the setting of the table this id comes from, copied from the cell that made the table, '
    'for example show_chunk("troubleshooting-guide#10", ("recursive", 500, 0)). '
    "The same id can be a different chunk under another setting. Then run this cell again."
)


def show_chunk(chunk_id, setting=None):
    """Id, length and full text of one chunk. Computes no score."""
    require_ready()
    # Shape first: a quoted name is a string, even when it has three characters.
    if not isinstance(setting, (tuple, list)) or len(setting) != 3:
        stop("next", _SHOW_CHUNK_GUIDANCE)
    chosen = tuple(setting)
    _check_setting(chosen)
    corpus, _evidence, _retrieval = _modules()
    search = _make_search(chosen)
    record = next((item for item in search.records if item["id"] == chunk_id), None)
    if record is None:
        stop(
            "next",
            "There is no chunk "
            + str(chunk_id)
            + " under "
            + _setting_name(chosen)
            + ". Copy an id from a table made with that setting. Then run this cell again.",
        )
    text = corpus.chunk_text(search.texts, record)
    show_markdown(
        "**"
        + str(chunk_id)
        + "** under "
        + _setting_name(chosen)
        + "\n\n"
        + str(len(text))
        + " characters\n\n```\n"
        + text
        + "\n```"
    )


def build_search(chunker, size, overlap, rules_path=None):
    require_ready()
    setting = (chunker, size, overlap)
    _check_setting(setting)
    corpus, _evidence, retrieval = _modules()
    texts = corpus.load_source_texts()
    if rules_path is not None:
        # A working-copy run still chunks the same sources. The path is
        # accepted so check_task can pass its rules file without a second index.
        texts = corpus.load_source_texts()
    search = _make_search(setting)
    records = search.records
    counts = corpus.chunk_counts(records)
    lines = ["| File | Chunks |", "|---|---|"]
    for name in corpus.FILES:
        lines.append("| `" + name + "` | " + str(counts[name]) + " |")
    lines.append("| total | " + str(counts["total"]) + " |")
    show_markdown("\n".join(lines))
    return search


class Search:
    def __init__(self, setting, records, texts, index):
        self.setting = setting
        self.records = records
        self.texts = texts
        self.index = index


def _rows_for(search, qid, top_k, rules=None):
    corpus, evidence, retrieval = _modules()
    question = _question(qid, rules)
    hits = retrieval.search(search.index, question["text"], top_k=top_k)
    rows = []
    for hit in hits:
        record = next(item for item in search.records if item["id"] == hit["id"])
        text = corpus.chunk_text(search.texts, record)
        label = evidence.label_text(text, question["accepted_sets"])
        phrase = ""
        if label == "some":
            for group in question["accepted_sets"]:
                for piece in group:
                    if piece in text:
                        phrase = piece
                        break
        rows.append(
            {
                "rank": hit["rank"],
                "id": hit["id"],
                "score": corpus.round_score(hit["score"]),
                "label": label,
                "phrase": phrase,
            }
        )
    return rows


def show_top3(search, qid, prediction):
    global _FIRST_SEARCH
    require_ready()
    if not str(prediction).strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. "
            "Then run this cell again.",
        )
    rows = _rows_for(search, qid, 3)
    _table(
        ["Rank", "Chunk", "Score", "Label"],
        [
            [str(row["rank"]), _id_cell(row["id"]), f"{row['score']:.3f}", _label_cell(row["label"])]
            for row in rows
        ],
    )
    if not any(row["label"] == "all" for row in rows):
        corpus, evidence, retrieval = _modules()
        question = _question(qid)
        full = retrieval.search(search.index, question["text"], top_k=len(search.records))
        for hit in full:
            record = next(item for item in search.records if item["id"] == hit["id"])
            text = corpus.chunk_text(search.texts, record)
            if evidence.label_text(text, question["accepted_sets"]) == "all":
                show_plain(
                    "Not returned: "
                    + hit["id"]
                    + ", rank "
                    + str(hit["rank"])
                    + ", score "
                    + f"{corpus.round_score(hit['score']):.3f}."
                )
                break
    if not _FIRST_SEARCH:
        _FIRST_SEARCH = True
        log_event("first_search", question=qid)
    log_event("prediction", step="1.7", text=str(prediction))


def _all_in_top3(search, rules):
    count = 0
    total = 0
    for question in rules["questions"]:
        if question["id"] == "Q5":
            continue
        total += 1
        rows = _rows_for(search, question["id"], 3, rules)
        if any(row["label"] == "all" for row in rows):
            count += 1
    return count, total


def _make_search(setting):
    if setting in _SEARCHES:
        return _SEARCHES[setting]
    corpus, _evidence, retrieval = _modules()
    texts = corpus.load_source_texts()
    records = corpus.chunk_records(texts, "raw", *setting)
    index = retrieval.build_index(records, texts, corpus.chunk_text)
    search = Search(setting, records, texts, index)
    _SEARCHES[setting] = search
    return search


def _get_search(setting, rules_path=None):
    if rules_path is None and setting in _SEARCHES:
        return _SEARCHES[setting]
    return _make_search(setting)


def compare(qid, before, after, prediction=None):
    require_ready()
    pair = (tuple(before), tuple(after))
    guided = pair in _GUIDED_PAIRS
    if guided and not str(prediction or "").strip():
        stop(
            "next",
            "Write your prediction in the cell above and run that cell. "
            "Then run this cell again.",
        )
    _check_setting(tuple(before))
    _check_setting(tuple(after))
    _corpus, evidence, _retrieval = _modules()
    rules = evidence.load_rules()
    left = _get_search(tuple(before))
    right = _get_search(tuple(after))
    left_rows = _rows_for(left, qid, 3, rules)
    right_rows = _rows_for(right, qid, 3, rules)
    combined = []
    for index in range(3):
        one = left_rows[index]
        two = right_rows[index]
        combined.append(
            [
                str(one["rank"]),
                _id_cell(one["id"]),
                f"{one['score']:.3f}",
                _label_cell(one["label"]),
                str(two["rank"]),
                _id_cell(two["id"]),
                f"{two['score']:.3f}",
                _label_cell(two["label"]),
            ]
        )
    names = _setting_name(before) + " | " + _setting_name(after)
    show_markdown("**" + names + "**")
    _table(
        ["Rank", "Before", "Score", "Label", "Rank", "After", "Score", "Label"],
        combined,
    )
    left_count, total = _all_in_top3(left, rules)
    right_count, _total = _all_in_top3(right, rules)
    show_markdown(
        "**Questions with the whole answer in the top three.** "
        + _setting_name(before)
        + ": "
        + str(left_count)
        + " of "
        + str(total)
        + ". "
        + _setting_name(after)
        + ": "
        + str(right_count)
        + " of "
        + str(total)
        + "."
    )
    if guided and prediction:
        step = {0: "2.1", 1: "2.2", 2: "2.3"}[_GUIDED_PAIRS.index(pair)]
        log_event("prediction", step=step, text=str(prediction))
    log_event("comparison", before=list(before), after=list(after))
    if pair == _GUIDED_PAIRS[0]:
        show_markdown(_COUNT_EXAMPLE)
    if pair in _WHAT_HAPPENED:
        show_markdown(_WHAT_HAPPENED[pair])
    if pair == _GUIDED_PAIRS[2]:
        show_markdown(_OTHER_SETTINGS)


def _setting_name(setting):
    return str(setting[0]) + "-" + str(setting[1]) + "-" + str(setting[2])


def top3_details(search, qid, rules=None):
    """Return rank rows for tests and for the Q5 check. Not shown on its own."""
    return _rows_for(search, qid, 3, rules)
