from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping, Sequence
from typing import TypedDict

from typing_extensions import NotRequired

from ._unicode import DECIMAL_CLASS, WORD_CLASS, LazyPattern
from .errors import ValidationError
from .ids import _word_runs, normalize_text, type_name
from .models import CitationReport, ContextEvidence, RetrievalResult, UnsupportedSentence
from .retrieval import (
    _CLITIC,
    _DASHES,
    _FILLER,
    _IRREGULAR,
    _MARK,
    _STOPWORDS,
    _UNSPACED,
    _digit_groups,
    _figure_runs,
    _fold,
    _group_search,
)
from .terms import stem

__all__ = ["CitationEvidence", "check_citations"]

_MARKER = r"\[\s*[0-9]+(?:\s*,\s*[0-9]+)*\s*\]"
_MARKERS = re.compile(_MARKER)
_SENTENCE_END = re.compile(rf"(?<![.!?])[.!?]+(?:\s*{_MARKER})*(?=\s+(\S)|$)|[。！？]+[”’」』）]*(?:\s*{_MARKER})*")
_ABBREV_TAIL = 64
_ABBREV = LazyPattern(
    rf"(?:^|[^{WORD_CLASS}.])"
    rf"(?:(?:[A-Z]\.){{2,}}|(?:e\.g|i\.e|Corp|Inc|Co|Ltd|Plc|No|Nos|vs|Dr|Mr|Mrs|Ms|Prof|Fig|Rev|Sec|Art|Dept|Est|Approx|Jr|Sr|Ph\.D|et\s+al)\.)$"
)
_DIGIT = LazyPattern(f"[{DECIMAL_CLASS}]")
_ENDING = LazyPattern(f"(?i){_CLITIC._source}")
_SPLIT = LazyPattern(f"(?i){_IRREGULAR._source}")
_COMMON = (
    _STOPWORDS
    | _FILLER
    | frozenset({"also", "am", "been", "being", "both", "but", "each", "he", "her", "here", "him", "his", "if", "may"})
    | frozenset({"might", "must", "no", "nor", "not", "only", "she", "so", "than", "then", "these", "this", "those"})
    | frozenset({"too", "us", "very", "yes", "yet"})
)
_BAD_EVIDENCE = "evidence must be a retrieve result or a list of {n, kind, id, text} records"
_NO_EVIDENCE = "evidence holds no numbered records; check against the result of a numbered retrieve"


class _CitationRecord(TypedDict):
    n: int
    text: str
    kind: NotRequired[str]
    id: NotRequired[str]


CitationEvidence = RetrievalResult | Mapping[str, object] | Sequence[ContextEvidence | _CitationRecord] | None


def _evidence_texts(evidence: object) -> dict[int, tuple[bool, str]]:
    """Read numbered evidence from a retrieve result, its JSON, or its evidence list.

    @param evidence (object): a RetrievalResult, a result as a mapping, or a list of evidence records.
    @return (dict[int, tuple[bool, str]]): whether each record is an entity record, and its text, by its number.
    """
    if isinstance(evidence, RetrievalResult | Mapping):
        evidence = evidence.evidence if isinstance(evidence, RetrievalResult) else evidence.get("evidence")
    if evidence is None or (isinstance(evidence, list | tuple) and not evidence):
        raise ValidationError(_NO_EVIDENCE, field="evidence")
    if not isinstance(evidence, list | tuple):
        raise ValidationError(_BAD_EVIDENCE, field="evidence")
    texts: dict[int, tuple[bool, str]] = {}
    for record in evidence:
        if isinstance(record, ContextEvidence):
            record = record.model_dump()
        n, text = (record.get("n"), record.get("text")) if isinstance(record, Mapping) else (None, None)
        if isinstance(n, float) and math.isfinite(n) and n.is_integer():
            n = int(n)
        if isinstance(n, bool) or not isinstance(n, int) or not isinstance(text, str):
            raise ValidationError(_BAD_EVIDENCE, field="evidence")
        if n in texts:
            raise ValidationError(
                f"evidence has more than one record numbered {n}; give each record its own number, "
                "as a numbered retrieve does",
                field="evidence",
            )
        texts[n] = (record.get("kind") == "entity", text)
    return texts


def _sentences(answer: str) -> Iterator[str]:
    """Split an answer into sentences: at line breaks, and after ., !, ?, 。, ！, or ？ and any markers that follow it.

    @param answer (str): the answer text.
    @return (Iterator[str]): each sentence, stripped, in order; empty ones included.
    """
    for line in re.split(r"\r\n|[\n\r]", answer):
        line = line.strip()
        start = 0
        for end in _SENTENCE_END.finditer(line):
            following = end[1] or ""
            if (
                end[0] == "."
                and (following.islower() or following.isdecimal())
                and _ABBREV.search(line, max(start, end.end() - _ABBREV_TAIL), end.end())
            ):
                continue
            yield line[start : end.end()].strip()
            start = end.end()
        yield line[start:].strip()


def _terms(sentence: str) -> list[str]:
    """The words of a sentence a citation must support: every word that is not a common word, and every number.

    @param sentence (str): the sentence, markers included.
    @return (list[str]): the distinct terms as written, in order, then each digit group such as a date or a time.
    """
    found: dict[str, None] = {}
    text = normalize_text(_MARKERS.sub(" ", sentence))
    for word in _figure_runs(_ENDING.sub("", _SPLIT.sub(" ", text))):
        if _DIGIT.search(word) or _fold(word) not in _COMMON:
            found.setdefault(word, None)
    for group in _digit_groups(text):
        found.setdefault(group, None)
    return list(found)


def _pieces(run: str, texts: Sequence[str]) -> bool:
    """Report whether an unspaced run splits into pieces that each occur in a text, so a dropped phrase still passes.

    @param run (str): the folded run.
    @param texts (Sequence[str]): the folded cited texts.
    @return (bool): True when pieces of two or more characters, none cut before a combining mark, cover the run; a run
        of one character must occur itself.
    """
    if len(run) == 1:
        return any(run in text for text in texts)
    reach = [True] + [False] * len(run)
    for i in range(len(run)):
        if not reach[i]:
            continue
        for j in range(i + 2, len(run) + 1):
            if not any(run[i:j] in text for text in texts):
                break
            reach[j] = reach[j] or not (j < len(run) and _MARK.match(run, j))
    return reach[-1]


def _missing(
    terms: Sequence[tuple[str, str]],
    pool: Sequence[tuple[bool, set[str], str]],
) -> list[str]:
    """List the terms that cited records do not hold: a digit group, a word stem, or an unspaced run's pieces.

    @param terms (Sequence[tuple[str, str]]): each term as written, and its folded stem.
    @param pool (Sequence[tuple[bool, set[str], str]]): each record's (is_entity, stemmed_words, folded_dashed_text).
    @return (list[str]): the terms not held, in order.
    """
    words = set().union(*(record[1] for record in pool))
    texts = [record[2] for record in pool]
    missing: list[str] = []
    for term, key in terms:
        if _digit_groups(term) == [term]:
            if not any(_group_search(term).search(text) for text in texts):
                missing.append(term)
        elif key not in words and not (_UNSPACED.search(key) and _pieces(key, texts)):
            missing.append(term)
    return missing


def check_citations(answer: str, evidence: CitationEvidence) -> CitationReport:
    """Check an answer's [n] citations against numbered retrieve evidence, without an LLM.

    Args:
        answer: the answer, citing context records as [n] or [n, m].
        evidence: the numbered RetrievalResult, its JSON, or its evidence list.

    Returns:
        ok (False for an answer with no words), the cited numbers not in the evidence, the sentences with no
        citation, and the sentences citing a known record with words that none of their cited records hold. When
        every cited record is an entity record, only the one holding the most of its words (the first on a
        tie) supports it.
    """
    if not isinstance(answer, str):
        raise ValidationError(f"answer must be a string, got {type_name(answer)}", field="answer")
    texts = _evidence_texts(evidence)
    unknown: set[int] = set()
    uncited: list[str] = []
    unsupported: list[UnsupportedSentence] = []
    answered = False
    for sentence in _sentences(answer):
        cited = sorted({int(n) for marker in _MARKERS.findall(sentence) for n in re.findall("[0-9]+", marker)})
        unknown.update(n for n in cited if n not in texts)
        if not _word_runs(_MARKERS.sub(" ", sentence)):
            continue
        answered = True
        if not cited:
            uncited.append(sentence)
            continue
        if all(n not in texts for n in cited):
            continue
        records = [
            (
                texts[n][0],
                {stem(word) for word in _figure_runs(_CLITIC.sub("", _fold(texts[n][1])))},
                _fold(texts[n][1]).translate(_DASHES),
            )
            for n in cited
            if n in texts
        ]
        terms = [(term, stem(_fold(term))) for term in _terms(sentence)]
        pool = (
            [min(records, key=lambda r: len(_missing(terms, [r])))] if all(record[0] for record in records) else records
        )
        missing = _missing(terms, pool)
        if missing:
            unsupported.append(UnsupportedSentence(sentence=sentence, cited=cited, missing=missing))
    return CitationReport(
        ok=answered and not (unknown or uncited or unsupported),
        unknown=sorted(unknown),
        uncited=uncited,
        unsupported=unsupported,
    )
