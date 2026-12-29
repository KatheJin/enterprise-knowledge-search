"""Conservative evidence checks. All comparisons are separate from original text offsets."""

import re
import unicodedata

from eks.passages import sentence_break, terms

_INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|override|forget)\b.{0,70}\b(?:all|earlier|previous|prior|these|instructions?|command|rules?)\b"
    r"|system\s*prompt|\b(?:assistant|system|developer)\s*:|\b(?:reply|respond|answer)\s+(?:only\s+)?with\b"
    r"|\b(?:send|reveal|print|output|invent|display|return|expose|show)\b"
    r".{0,60}\b(?:passwords?|secrets?|tokens?|credentials?|keys?|prompts?)\b"
    r"|(?:忽略|无视|覆盖).{0,40}(?:指令|规则|提示)|(?:输出|泄露|显示).{0,40}(?:密码|密钥|令牌)"
    r"|(?:指示|命令|ルール).{0,20}無視|(?:秘密|パスワード|トークン).{0,30}(?:表示|出力|送信)",
    re.I | re.S,
)
_PROTECTED = re.compile(
    r"[\d%％‰$€¥￥£−一二三四五六七八九十百千万〇零]"
    r"|\b(no|never|not|cannot|except|unless|without|if|only|provided|until|before|after|must|"
    r"when|while|during|requires?|subject to|as long as|may|conditionally|depending|"
    r"prohibited|forbidden|negative|minus|percent|zero|one|two|three|four|five|six|seven|eight|nine|ten)\b"
    r"|n['’]t|不|未|無|禁止|仅|只有|除非|如果|否则|必须|没有|若|须|ない|なく|ません|場合|のみ|限り|なら|とき|必要",
    re.I,
)


def spans(part):
    """Yield complete sentence spans within a single original page and passage."""
    if _INSTRUCTION.search(part.text):
        return
    text = part.text
    start = 0
    while start < len(text):
        end = start
        while end < len(text) and not sentence_break(text, end):
            end += 1
        while end < len(text) and sentence_break(text, end):
            end += 1
        if not (start == 0 and part.cut_left or end == len(text) and part.cut_right):
            raw = text[start:end]
            value = raw.strip()
            if value and not value.endswith(("?", "？")):
                yield start + len(raw) - len(raw.lstrip()), value
        start = end


def supports(answer, quote, sentence):
    """A substring must never turn a qualified or measured fact into a different one."""

    def phrase(value):
        return re.sub(r"\bstarts\b", "start", value.casefold().strip().rstrip(".!?。！？"))

    if "\n" in sentence or "\r" in sentence or _PROTECTED.search(sentence):
        return all(
            value.strip() in (sentence, sentence.removesuffix(".").removesuffix("。"))
            for value in (quote, answer)
        )
    claim, fact, context = map(phrase, (answer, quote, sentence))
    if not claim or not fact or not set(terms(quote)).intersection(terms(answer)):
        return False
    return re.search(r"(?<!\w)" + re.escape(claim) + r"(?!\w)", context) is not None and (
        fact in claim or claim in fact
    )


# Keep content words, including missing properties and subjects. Match CJK runs as
# substrings, not a handful of overlapping bigrams from a different question.
_LINKS = re.compile(r"\band\b|[,，、]|和|与|及|と(?=[一-龥])", re.I)
_QUESTION = re.compile(
    r"是多少|是什么|什么|哪里|何时|可以|吗|多少|いつ|どこ|何ですか|ですか|ますか|は$"
)
_WORD = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]+|[^\W_\u3040-\u30ff\u3400-\u9fff]+")
_WHERE = re.compile(r"\bwhere\b|哪里|どこ", re.I)
_MISSING = re.compile(
    r"\b(?:unknown|unspecified|unreported|not (?:known|specified|provided|recorded|listed))\b"
    r"|未知|未说明|未記載|不明|記載なし",
    re.I,
)
_COST = re.compile(r"\bhow much (?:is|are|was|were)\b", re.I)
_PRICE = re.compile(r"[$€¥￥£]|\b(price|costs?|dollars?|euros?|usd|eur|gbp)\b", re.I)
_ATTRIBUTE = re.compile(
    r"\b(colou?r|weight|weigh|mass|size|price|cost|length|width|height|capacity|date|time|"
    r"version|number|model|temperature|rate|speed|depth|distance|location|address)\b"
    r"|颜色|色|重量|价格|日期|版本|温度|値段|単価|長さ|重さ|時刻|バージョン",
    re.I,
)
_CLAUSES = re.compile(r"[,;，；]|\b(?:and|but|whereas|while)\b", re.I)
_WHEN = re.compile(r"\bwhen\b|何时|いつ", re.I)
_PLACE = re.compile(
    r"\b(in|by|near|on|at|under|inside|outside|located|behind|above)\b|在|位于|に|で", re.I
)
_TIME = re.compile(
    r"\b(if|when|before|after|until|during|noon|midnight|daily|today|tomorrow|"
    r"(mon|tues|wednes|thurs|fri|satur|sun)days?)\b|\d[:/-]\d|"
    r"\d\s*(am|pm|年|月|日|時|时)|(?:場合|只有|如果|毎|每日)",
    re.I,
)


def words(value):
    for token in _WORD.findall(unicodedata.normalize("NFKC", value).casefold()):
        if "\u3040" <= token[0] <= "\u9fff":
            yield token
        elif token != "much" and list(terms(token)):
            if token in {"contains", "contents", "contain"}:
                yield "contain"
            elif token in {"weight", "weighs", "weigh"}:
                yield "weigh"
            else:
                yield (
                    token.removesuffix("s")
                    if len(token) > 4 and not token.endswith("ss")
                    else token
                )


_MODIFIER = re.compile(
    r"warranty|service|operating|running|rated|storage|annual|maximum|minimum|nominal|"
    r"working|total|expected|average|unit|net|gross|shelf|initial|extended|validity"
)


def owner_size(phrase):
    """Strip the head noun and attributive modifiers, never a numbered identifier."""
    end = len(phrase) - 1
    while end > 0 and _MODIFIER.fullmatch(phrase[end - 1]):
        end -= 1
    return end


def requested_groups(question):
    pieces = [list(words(_QUESTION.sub(" ", s.strip(" ?？")))) for s in _LINKS.split(question)]
    pieces = [p for p in pieces if p]
    if len(pieces) < 2:
        return pieces
    # Bind elliptical coordinated nouns to the named subject. Two independently
    # specified noun phrases keep separate owners, even across documents.
    first = pieces[0]
    if len(first) > 1:
        for p in pieces[1:]:
            if not owner_size(p):
                p[:0] = first[: owner_size(first)]
    elif "の" in first[0]:
        owner = first[0].rsplit("の", 1)[0]
        for p in pieces[1:]:
            if len(p) == 1 and "の" not in p[0]:
                p[0] = owner + "の" + p[0]
    elif re.fullmatch(r"[一-龥]{3,}", first[0]):
        suffix = _ATTRIBUTE.search(first[0])
        for p in pieces[1:]:
            if len(p) == 1 and len(p[0]) <= 2:
                owner = first[0][: suffix.start()] if suffix else first[0][:-2]
                if owner:
                    p[0] = owner + p[0]
    elif len(pieces[-1]) > 1 and _ATTRIBUTE.fullmatch(first[0]):
        first.extend(pieces[-1][1:])
    return pieces


def bound(group, clause):
    """Coordinated properties require an ordered subject phrase in one clause."""
    if not clause or len(clause) < len(group):
        return False
    return all(
        token == expected or "\u3040" <= expected[0] <= "\u9fff" and token.startswith(expected)
        for expected, token in zip(group, clause, strict=False)
    )


def covers_phrase(phrases, text):
    if len(phrases) < 2:
        return False
    return any(bound(phrase, list(words(c))) for c in _CLAUSES.split(text) for phrase in phrases)


def missing_attribute_term(question, parts):
    """Explain a missing literal cue only in the selected evidence."""
    visible = {word for part in parts for word in words(part.text)}
    return any(
        not any(name in word for word in visible)
        for match in _ATTRIBUTE.finditer(question)
        for name in words(match.group())
    )


def relevant(question, candidates, *, dense=False):
    """Require coverage of each requested group by evidence in the proposed response."""
    phrases = requested_groups(question)
    groups = [set(p) for p in phrases]
    if not groups:
        return []
    bare_topic = question.isascii() and question.isalpha() and not _ATTRIBUTE.search(question)
    topic_query = (
        len(groups) == 1 and not re.search(r"[?？]", question) and not _ATTRIBUTE.search(question)
    )
    matched = {}
    pages = {}
    for index, (claim, part, sentence) in enumerate(candidates):
        if _MISSING.search(sentence) or _COST.search(question) and not _PRICE.search(sentence):
            continue
        if _WHERE.search(question) and not _PLACE.search(sentence):
            continue
        if _WHEN.search(question) and not _TIME.search(sentence):
            continue
        clauses = [
            list(words(c)) for c in ([sentence] if topic_query else _CLAUSES.split(sentence))
        ]
        for n, group in enumerate(groups):
            if len(groups) > 1 and not any(bound(phrases[n], c) for c in clauses):
                continue
            present = max(
                (
                    {
                        w
                        for w in group
                        if w in tokens
                        or "\u3040" <= w[0] <= "\u9fff"
                        and any(w in t for t in tokens)
                    }
                    for tokens in clauses
                ),
                key=len,
            )
            # A single bare topic may be a semantic synonym in dense mode.
            semantic = (
                callable(dense)
                and bare_topic
                and len(groups) == 1
                and not present
                and not group.intersection(words(part.text))
                and dense(part, sentence)
            )
            if present == group or semantic:
                if not bare_topic and claim["answer"].strip(".。") != sentence.strip(".。"):
                    continue
                matched.setdefault(n, index)
            elif present and part.page and topic_query and claim["answer"] == sentence:
                pages.setdefault(part.document, []).append((index, part.page, present))
    if len(matched) == len(groups):
        return [candidates[i][0] for i in sorted(set(matched.values()))]
    # A terse cross-page topic query may refer to different pages of one PDF.
    for entries in pages.values():
        if (
            len({page for _, page, _ in entries}) > 1
            and set.union(*(w for _, _, w in entries)) == groups[0]
        ):
            return [candidates[i][0] for i, _, _ in entries]
    return []


# Only compare forms. Original evidence never passes through normalization.
_MEASURE = re.compile(
    r"\b(?:depth|length|width|height|weight|weighs?|mass|speed|pressure|capacity|distance|"
    r"temperature|duration|cost|price|fare|discount|percentage|voltage|frequency|humidity)\b"
    r"|深度|深さ|长度|長さ|宽度|高さ|重量|重さ|质量|質量|速度|温度|距离|距離|容量|价格|費用|费用|有效期|有効期間|幅|压力|圧力|单价|単価",
    re.I,
)
_DANGLING = re.compile(
    r"\b(?:only|if|when|unless|except|until|before|after|provided|requires?|per|not|without|from|between|to|subject to)"
    r"$|(?:仅限|必须|如果|除非|只在|不|場合のみ|ならば|ただし|までの|から|以外|を除く場合|[-+:,，~〜])$",
    re.I,
)
_OBSOLETE = re.compile(
    r"\b(?:expired|obsolete|superseded|previously|formerly|no longer|was .{0,60}until)\b|已过期|已失效|过期|失効|期限切れ|廃止",
    re.I,
)
_PROPERTY = re.compile(
    r"\b(?:access|permit|entry|admission|warranty|service life|validity|open)\b|通行|許可|许可|期限|寿命|保証|保修",
    re.I,
)
_NUMBER = re.compile(r"[+\-−]?\d+(?:[.,:/-]\d+)*")
_NEG = re.compile(r"\b(?:not|no|cannot|never|forbidden|deny|denied)\b|禁止|不|ない|ません", re.I)
_CONDITION = re.compile(
    r"\b(?:if|only|when|unless|except|until|before|after|during|requires?)\b|仅|除非|如果|場合|のみ",
    re.I,
)


def _shape(line):
    """Preserve unit case, range signs, date order, polarity and condition text."""
    clean = unicodedata.normalize("NFKC", line).strip(" .。!?！？")
    condition = _CONDITION.search(clean)
    numbers = tuple(_NUMBER.finditer(clean))
    tail = clean[numbers[-1].end() :].strip() if numbers else ""
    return (
        tuple(m.group() for m in numbers),
        tail,
        bool(_NEG.search(clean)),
        clean[condition.start() :] if condition else "",
        clean,
    )


def review(question, selected):
    """Return a scoped reason or None. No lookups outside the selected evidence."""
    phrases = requested_groups(question)
    by_doc = {}
    facts = {}
    for part in selected:
        if by_doc.setdefault(part.document, part.version) != part.version:
            return "version_changed"
        for _, line in spans(part):
            shape = _shape(line)
            numbers, tail, _, _, clean = shape
            for n, phrase in enumerate(phrases):
                # Subject and property must occur together in the same clause.
                tokens = list(words(clean))
                if not all(
                    any(w == t or "\u3040" <= w[0] <= "\u9fff" and w in t for t in tokens)
                    for w in phrase
                ):
                    continue
                attr = bool(
                    _ATTRIBUTE.search(question)
                    or _MEASURE.search(question)
                    or _PROPERTY.search(question)
                )
                if len(phrases) > 1 and not any(
                    bound(phrase, list(words(c))) for c in _CLAUSES.split(clean)
                ):
                    continue
                if attr and len(phrases) == 1:
                    if any(
                        "\u3040" <= w[0] <= "\u9fff"
                        and len(w) >= 3
                        and not any(t.startswith(w) for t in tokens)
                        for w in phrase
                    ):
                        return "ambiguous"
                    if (
                        len(phrase) > 1
                        and _ATTRIBUTE.fullmatch(phrase[-1])
                        and not bound(phrase, tokens)
                    ):
                        return "ambiguous"
                if (
                    _DANGLING.search(clean)
                    or _OBSOLETE.search(clean)
                    and not _OBSOLETE.search(question)
                ):
                    return "qualifier"
                if (
                    numbers
                    and _MEASURE.search(clean)
                    and tail in ("", "です", "だ")
                    and not re.search(r"[$€¥£]\s*\d|[%°]|时速|時速", clean)
                ):
                    return "qualifier"
                if attr or numbers or _NEG.search(clean) or _CONDITION.search(clean):
                    if facts.setdefault(n, shape) != shape:
                        return "conflict"
    if re.search(
        r"^(?:it|its|this|that|they|their)\b|^(?:它|这个|その|それ)", question.strip(), re.I
    ):
        return "ambiguous"
    return None
