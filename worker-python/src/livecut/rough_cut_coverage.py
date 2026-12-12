"""Source checks for whole-video edits, independent of model-supplied search terms."""

import re
import unicodedata

from .rough_cut_openings import ROUGH_SENTENCE_END

# Only standalone instructions. Do not turn quoted dialogue, a question about
# skipping, or an inferred model constraint into a command to remove a topic.
_DIRECTIVE = re.compile(
    r"^(?:请?(?:跳过|排除|去掉|删掉|不要(?!\s*(?:删|去|跳|排除|漏|忘|超|少|多|把|将)))"
    r"|(?:please\s+)?(?:skip|exclude|omit|remove)(?=\s|:))\s*:?\s*", re.I)
_QUOTED = re.compile(r'“[^”]*”|「[^」]*」|"[^"\n]*"|‘[^’]*’|(?<!\w)\x27[^\x27\n]*\x27(?!\w)')
_CLAUSE = re.compile(r"(?<!\d),|,(?!\d{3}(?:\D|$))|[、;。!?\n]|\.(?=\s|$)")
_TOKEN = re.compile(r"[\u3400-\u9fff]|[@#]?(?:[^\W_\u3400-\u9fff]|(?<=\d)\.(?=\d))+(?:\+\+|#)?")
_THOUSANDS = re.compile(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?!\d)")
_UNIT = re.compile(r"(?<=\d)(?=(?:ml|l|kg|g|gb|mb|tb|cny|rmb|usd)(?![a-z0-9]))")
_LIST = re.compile(r"(?:^|\s+)(?:and|or)\s+|\s+(?:和(?!平|谐)|以及|或者)\s*|(?<=[a-z0-9])和(?=[a-z0-9])", re.I)
_SECTION = re.compile(r"^(?:the\s+)?(.+?)\s+(?:section|segment)$|^(.+?)的(?:部分|片段|段落)$", re.I)
_RESUME = re.compile(r"^(?:请?(?:保留|留下|只要|讲解|剪出|成片|整片|总长|最多|不超过)"
                     r"|(?:keep|include|show|retain|under|within|at most)\b)", re.I)


def _key(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    text = _THOUSANDS.sub(lambda m: m[0].replace(",", ""), text)
    return " ".join(_TOKEN.findall(_UNIT.sub(" ", text)))


def _mask_quotes(part):
    return _QUOTED.sub(lambda m: "x" * len(m[0]), part)


def _terms(part):
    section = _SECTION.fullmatch(part)
    if section:
        part = (section[1] or section[2]).strip()
    # Leave quoted names such as "research and development" intact.
    start = 0
    for sep in _LIST.finditer(_mask_quotes(part) + " and "):
        term = part[start:sep.start()].strip()
        start = sep.end()
        if _RESUME.match(term):
            break
        # An unqualified verb such as 关注 is also ordinary technical speech.
        if term not in {"关注", "点赞", "分享", "收藏", "评论"}:
            yield term


def _phrases(instruction):
    text = unicodedata.normalize("NFKC", instruction)
    # Mask punctuation inside quotes without changing source offsets.
    masked = _mask_quotes(text)
    start, skipping = 0, False
    for sep in _CLAUSE.finditer(masked + "\n"):
        part = text[start:sep.start()].strip()
        start = sep.end()
        command = _DIRECTIVE.match(part)
        if command:
            skipping = True
            part = part[command.end():].strip()
        elif _RESUME.match(part):
            skipping = False
        if skipping and part and len(part) <= 120 and sep[0] != "?":
            for term in _terms(part):
                key = _key(term)
                if key:
                    yield key
        skipping = skipping and sep[0] in ",、"


def literal_exclusions(instruction: str, items: list[dict]) -> set[str]:
    """Match whole words or Han phrases within a bounded run of subtitle cues."""
    phrases = tuple(f" {phrase} " for phrase in dict.fromkeys(_phrases(instruction)))
    if not phrases:
        return set()
    blocked = set()
    first = 0
    for i, item in enumerate(items):
        if (i + 1 < len(items) and not ROUGH_SENTENCE_END.search(item["text"])
                and items[i + 1]["start_ms"] - item["end_ms"] <= 800):
            following = items[i + 1]
            if following["end_ms"] - items[first]["start_ms"] <= 18_000:
                continue
            # A grouping timeout must not hide a phrase split over two cues.
            left, right = _key(item["text"]), _key(following["text"])
            if any(phrase in f" {left} {right} " and phrase not in f" {left} " and phrase not in f" {right} "
                   for phrase in phrases):
                blocked.update((item["utterance_id"], following["utterance_id"]))
        group = items[first:i + 1]
        line = " " + _key(" ".join(row["text"] for row in group)) + " "
        if any(phrase in line for phrase in phrases):
            blocked.update(row["utterance_id"] for row in group)
        first = i + 1
    return blocked


def repair_citations(rows, order, blocked, *, source_trim):
    """Keep distinct anchors across calls. A source-only trim can re-evaluate
    a blanket citation of an entire passage, unless it conflicts with a skip.
    """
    anchors = {}
    for row in rows:
        ids = row["evidence_utterance_ids"]
        if source_trim and not blocked.intersection(ids):
            size = sum(order[p["end_utterance_id"]] - order[p["start_utterance_id"]] + 1 for p in row["parts"])
            if size == len(ids):
                continue
        anchors[row["goal_id"]] = ids
    return anchors


def check_citations(row, citations, order, *, variant):
    """Count primary citations that no longer play, even if the next edit says FOUND."""
    if row["status"] != "FOUND" or not citations:
        return row
    intervals = [(order[p["start_utterance_id"]], order[p["end_utterance_id"]]) for p in row["parts"]]
    missing = sum(not any(a <= order[uid] <= b for a, b in intervals) for uid in citations)
    if not missing:
        return row
    return {**row, "status": "NEEDS_REVIEW",
            "reason": f"{variant}未保留主方案引用的 {missing} 条原句，请核对条件和结论是否完整。"}


def overlaps_exclusion(parts, blocked, items):
    """Check final playback times independently of how each range was assembled."""
    return any(row["utterance_id"] in blocked and any(
        part["start_ms"] < row["end_ms"] and row["start_ms"] < part["end_ms"] for part in parts)
        for row in items)


def exclude_from_selection(row, blocked, items, order):
    """Subtract only complete cues inside the already validated model selection."""
    if not blocked or not row["parts"]:
        return row
    removed, kept = [], []
    for part in row["parts"]:
        start, end = order[part["start_utterance_id"]], order[part["end_utterance_id"]]
        for i in range(start, end + 1):
            uid = items[i]["utterance_id"]
            if uid in blocked:
                removed.append(uid)
                start = i + 1
            elif i == end or items[i + 1]["utterance_id"] in blocked:
                kept.append({"start_utterance_id": items[start]["utterance_id"], "end_utterance_id": uid,
                             "start_ms": items[start]["start_ms"], "end_ms": items[i]["end_ms"]})
    if not removed:
        return row
    evidence = [uid for uid in row["evidence_utterance_ids"] if uid not in blocked]
    lost = len(evidence) != len(row["evidence_utterance_ids"])
    note = "已按要求跳过命中排除词的原句。"
    if lost and not evidence and kept:
        note += "原引用均已移除，请重新选择能说明目标的原句，再保存核对。"
    elif lost or not kept:
        note += "排除内容与原选段重合，请核对是否缺少必要讲解。"
    else:
        note += row["reason"]
    return {**row, "parts": kept, "evidence_utterance_ids": evidence,
            "status": "NEEDS_REVIEW" if lost or not kept else row["status"], "reason": note[:1000],
            "excluded": [*row["excluded"], *({"utterance_id": uid, "reason": "按剪辑要求跳过包含排除词的句子。"}
                                             for uid in removed)]}
