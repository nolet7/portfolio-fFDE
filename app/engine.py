"""Deterministic question answering over validated report facts.

Design rules:
* Precision over recall. A question containing any term the engine does not
  understand is refused with the unknown terms named, never guessed at.
* Every number in an answer is computed from cited facts with ``Decimal``.
* Each requested item is answered or explicitly reported as unresolved; nothing
  in a compound question is dropped silently.
* When a later filing restates a figure, the latest filing wins and the
  original figure is cited alongside it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.corpus import View
from app.schema import CONSOLIDATED, Document, Fact, Metric

CENT = Decimal("0.01")

FORWARD_LOOKING = re.compile(
    r"\b(forecast\w*|predict\w*|project(?:ed|ion|ions)|outlook|guidance|estimat\w*|expect\w*|"
    r"will|would|next\s+year|future|budget\w*)\b"
)
ADVICE = re.compile(
    r"(?<![\w-])(buy|sell|hold|invest|investing|price\s+target|valuation|recommend\w*|should\s+i)(?![\w-])"
)

YEAR_PATTERNS = (
    re.compile(r"\bfy\s*'?(\d{2})\b"),
    re.compile(r"\b(?:fy\s*)?((?:19|20)\d{2})\b"),
)

PHRASES: tuple[tuple[str, str], ...] = (
    ("net profit margin", "ratio:net_margin"),
    ("operating profit margin", "ratio:operating_margin"),
    ("operating margin", "ratio:operating_margin"),
    ("net margin", "ratio:net_margin"),
    ("operating income", "metric:operating_income"),
    ("operating profit", "metric:operating_income"),
    ("net income", "metric:net_income"),
    ("net profit", "metric:net_income"),
    ("top line", "metric:revenue"),
    ("ebit", "metric:operating_income"),
    ("earnings", "metric:net_income"),
    ("revenues", "metric:revenue"),
    ("revenue", "metric:revenue"),
    ("sales", "metric:revenue"),
    ("turnover", "metric:revenue"),
)

GROWTH = frozenset(
    [
        "grow",
        "grew",
        "grown",
        "growth",
        "change",
        "changed",
        "changes",
        "increase",
        "increased",
        "decrease",
        "decreased",
        "decline",
        "declined",
        "rise",
        "rose",
        "fall",
        "fell",
        "compare",
        "compared",
        "comparison",
        "vs",
        "versus",
        "yoy",
        "expand",
        "expanded",
        "expansion",
        "contract",
        "contracted",
        "contraction",
        "trend",
        "move",
        "moved",
    ]
)
WHY = frozenset(
    [
        "why",
        "driver",
        "drivers",
        "drove",
        "driven",
        "explain",
        "explanation",
        "reason",
        "reasons",
        "cause",
        "caused",
        "attributed",
        "behind",
    ]
)
CONSOLIDATED_WORDS = frozenset(["consolidated", "total", "group", "overall", "companywide"])
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "at",
        "for",
        "from",
        "to",
        "and",
        "or",
        "between",
        "by",
        "with",
        "over",
        "during",
        "across",
        "within",
        "as",
        "is",
        "was",
        "were",
        "be",
        "been",
        "are",
        "what",
        "whats",
        "how",
        "much",
        "many",
        "did",
        "does",
        "do",
        "our",
        "its",
        "it",
        "their",
        "northstar",
        "company",
        "company's",
        "companys",
        "me",
        "us",
        "show",
        "tell",
        "give",
        "please",
        "list",
        "fiscal",
        "year",
        "years",
        "fy",
        "report",
        "reported",
        "reports",
        "annual",
        "value",
        "amount",
        "figure",
        "figures",
        "number",
        "numbers",
        "percentage",
        "percent",
        "rate",
        "ratio",
        "level",
        "levels",
        "segment",
        "segments",
        "split",
        "breakdown",
        "statement",
        "disclosed",
        "stated",
        "say",
        "said",
        "than",
        "that",
        "this",
        "these",
        "those",
        "which",
        "when",
        "where",
        "there",
        "has",
        "have",
        "had",
        "can",
        "could",
        "you",
        "i",
        "we",
        "about",
    ]
)

RATIOS: dict[str, tuple[Metric, Metric, str]] = {
    "operating_margin": (Metric.OPERATING_INCOME, Metric.REVENUE, "operating margin"),
    "net_margin": (Metric.NET_INCOME, Metric.REVENUE, "net margin"),
}
METRIC_LABELS = {
    Metric.REVENUE: "revenue",
    Metric.OPERATING_INCOME: "operating income",
    Metric.NET_INCOME: "net income",
}
DRIVER_TOPIC = {
    Metric.REVENUE: Metric.REVENUE_DRIVERS,
    Metric.OPERATING_INCOME: Metric.MARGIN_DRIVERS,
    Metric.NET_INCOME: Metric.MARGIN_DRIVERS,
}


class Unresolvable(Exception):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail


@dataclass
class Part:
    description: str
    status: str = "answered"
    answer: str | None = None
    reason: str | None = None
    evidence: list[tuple[Fact, Document]] = field(default_factory=list)


@dataclass
class Result:
    status: str  # answered | partial | refused
    answer: str
    reason: str | None
    parts: list[Part]
    evidence: list[tuple[Fact, Document]]


@dataclass(frozen=True)
class Parsed:
    years: tuple[int, ...]
    metrics: tuple[Metric, ...]
    ratios: tuple[str, ...]
    segments: tuple[str, ...]
    growth: bool
    why: bool
    unknown: tuple[str, ...]


def refused(reason: str, message: str) -> Result:
    return Result("refused", message, reason, [], [])


def percent(numerator: Decimal, denominator: Decimal) -> Decimal:
    if not denominator:
        raise Unresolvable("zero_denominator", "the denominator is zero")
    return (numerator / denominator * 100).quantize(CENT, rounding=ROUND_HALF_UP)


def money(fact: Fact) -> str:
    if fact.value is None or fact.currency is None:
        raise Unresolvable("not_numeric", f"{fact.fact_id} has no numeric value")
    return f"{fact.currency} {fact.value:,.0f}"


def segment_label(segment: str) -> str:
    return segment.replace("_", " ")


def _years(text: str) -> tuple[str, set[int]]:
    found: set[int] = set()

    def short(m: re.Match[str]) -> str:
        found.add(2000 + int(m.group(1)))
        return " "

    def full(m: re.Match[str]) -> str:
        found.add(int(m.group(1)))
        return " "

    text = YEAR_PATTERNS[0].sub(short, text)
    text = YEAR_PATTERNS[1].sub(full, text)
    return text, found


def parse(question: str, known_segments: Iterable[str]) -> Parsed:
    text = question.lower().replace("’", "'")
    text, years = _years(text)
    tokens = re.findall(r"[a-z][a-z0-9'&-]*", text)
    tokens = [t[:-2] if t.endswith("'s") else t for t in tokens]

    segment_phrases = {segment_label(s): s for s in known_segments if s != CONSOLIDATED}
    phrases = sorted(
        [*PHRASES, *((p, f"segment:{s}") for p, s in segment_phrases.items())],
        key=lambda item: -len(item[0].split()),
    )
    metrics: list[Metric] = []
    ratios: list[str] = []
    segments: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(tokens):
        for phrase, tag in phrases:
            words = phrase.split()
            if tokens[i : i + len(words)] == words:
                kind, _, name = tag.partition(":")
                target: list[str] = ratios if kind == "ratio" else segments if kind == "segment" else metrics  # type: ignore[assignment]
                value: str = Metric(name) if kind == "metric" else name
                if value not in target:
                    target.append(value)
                i += len(words)
                break
        else:
            rest.append(tokens[i])
            i += 1

    growth = any(t in GROWTH for t in rest)
    why = any(t in WHY for t in rest)
    if any(t in CONSOLIDATED_WORDS for t in rest) and CONSOLIDATED not in segments:
        segments.insert(0, CONSOLIDATED)
    unknown = tuple(
        dict.fromkeys(t for t in rest if t not in STOPWORDS | GROWTH | WHY | CONSOLIDATED_WORDS and len(t) > 1)
    )
    return Parsed(
        years=tuple(sorted(years)),
        metrics=tuple(metrics),
        ratios=tuple(ratios),
        segments=tuple(segments) or (CONSOLIDATED,),
        growth=growth,
        why=why,
        unknown=unknown,
    )


class Resolver:
    def __init__(self, view: View) -> None:
        self.view = view
        superseded = {d.supersedes for d in view.documents.values() if d.supersedes}
        self.active = {k: d for k, d in view.documents.items() if k not in superseded}

    def _rank(self, fact: Fact) -> tuple[object, ...]:
        doc = self.view.documents[fact.doc_id]
        return (doc.filed_at, doc.revision)

    def numeric(self, metric: Metric, year: int, segment: str) -> tuple[Fact, list[Fact]]:
        """Return the authoritative fact plus earlier differing disclosures of the same item."""
        candidates = [
            f
            for f in self.view.facts
            if f.metric == metric
            and f.fiscal_year == year
            and f.segment == segment
            and f.basis == "GAAP"
            and f.doc_id in self.active
        ]
        label = f"FY{year} {self._label(metric, segment)}"
        if not candidates:
            raise Unresolvable("not_disclosed", f"{label} is not in the available reports")
        candidates.sort(key=self._rank, reverse=True)
        top = candidates[0]
        if len(candidates) > 1 and self._rank(candidates[1]) == self._rank(top) and candidates[1].value != top.value:
            raise Unresolvable("conflicting_disclosures", f"{label} has conflicting values in equally recent filings")
        earlier = [f for f in candidates[1:] if f.value != top.value]
        return top, earlier

    def narrative(self, topic: Metric, year: int) -> list[Fact]:
        facts = [f for f in self.view.facts if f.metric == topic and f.fiscal_year == year and f.doc_id in self.active]
        facts.sort(key=lambda f: (self.view.documents[f.doc_id].filed_at, f.page))
        if not facts:
            raise Unresolvable("not_disclosed", f"no management commentary on FY{year} {topic.value.replace('_', ' ')}")
        return facts

    @staticmethod
    def _label(metric: Metric, segment: str) -> str:
        base = METRIC_LABELS[metric]
        return base if segment == CONSOLIDATED else f"{segment_label(segment)} segment {base}"

    def evidence(self, facts: Iterable[Fact]) -> list[tuple[Fact, Document]]:
        return [(f, self.view.documents[f.doc_id]) for f in facts]

    def restatement_note(self, top: Fact, earlier: list[Fact]) -> str:
        if not earlier:
            return ""
        latest = self.view.documents[top.doc_id].title
        originals = "; ".join(f"originally {money(f)} in the {self.view.documents[f.doc_id].title}" for f in earlier)
        label = f"FY{top.fiscal_year} {self._label(top.metric, top.segment)}"
        return f" {label} reflects a restatement in the {latest} ({originals})."


def _value_part(r: Resolver, metric: Metric, year: int, segment: str) -> Part:
    label = r._label(metric, segment)
    part = Part(f"FY{year} {label}")
    top, earlier = r.numeric(metric, year, segment)
    part.answer = f"FY{year} {label} was {money(top)}." + r.restatement_note(top, earlier)
    part.evidence = r.evidence([top, *earlier])
    return part


def _growth_part(r: Resolver, metric: Metric, start: int, end: int, segment: str) -> Part:
    label = r._label(metric, segment)
    part = Part(f"{label} change from FY{start} to FY{end}")
    (a, a_old), (b, b_old) = r.numeric(metric, start, segment), r.numeric(metric, end, segment)
    if a.currency != b.currency:
        raise Unresolvable("currency_mismatch", f"{label} is reported in {a.currency} and {b.currency}")
    if a.value is None or b.value is None:
        raise Unresolvable("not_numeric", f"{label} has no numeric value")
    delta = b.value - a.value
    subject = label[0].upper() + label[1:]
    if a.value <= 0:
        verb = "rose" if delta > 0 else "fell" if delta < 0 else "was unchanged"
        amount = "" if delta == 0 else f" by {a.currency} {abs(delta):,.0f}"
        text = (
            f"{subject} {verb}{amount} from {money(a)} in FY{start} to {money(b)} in FY{end}; "
            "a percentage change is not meaningful from a zero or negative base."
        )
    else:
        change = percent(delta, a.value)
        if change > 0:
            text = f"{subject} increased {change}% from {money(a)} in FY{start} to {money(b)} in FY{end}."
        elif change < 0:
            text = f"{subject} decreased {abs(change)}% from {money(a)} in FY{start} to {money(b)} in FY{end}."
        else:
            text = f"{subject} was unchanged at {money(b)} between FY{start} and FY{end}."
    part.answer = text + r.restatement_note(a, a_old) + r.restatement_note(b, b_old)
    part.evidence = r.evidence([a, b, *a_old, *b_old])
    return part


def _ratio(r: Resolver, name: str, year: int) -> tuple[Decimal, list[Fact], str]:
    num_metric, den_metric, _ = RATIOS[name]
    (num, num_old), (den, den_old) = (
        r.numeric(num_metric, year, CONSOLIDATED),
        r.numeric(den_metric, year, CONSOLIDATED),
    )
    if num.currency != den.currency:
        raise Unresolvable("currency_mismatch", f"FY{year} inputs are reported in {num.currency} and {den.currency}")
    if num.value is None or den.value is None:
        raise Unresolvable("not_numeric", f"FY{year} ratio inputs are not numeric")
    notes = r.restatement_note(num, num_old) + r.restatement_note(den, den_old)
    return percent(num.value, den.value), [num, den, *num_old, *den_old], notes


def _ratio_part(r: Resolver, name: str, year: int) -> Part:
    label = RATIOS[name][2]
    part = Part(f"FY{year} {label}")
    value, facts, notes = _ratio(r, name, year)
    num, den = facts[0], facts[1]
    part.answer = (
        f"FY{year} {label} was {value}% ({money(num)} {METRIC_LABELS[num.metric]} on {money(den)} revenue)." + notes
    )
    part.evidence = r.evidence(facts)
    return part


def _ratio_change_part(r: Resolver, name: str, start: int, end: int) -> Part:
    label = RATIOS[name][2]
    part = Part(f"{label} change from FY{start} to FY{end}")
    (a, a_facts, a_notes), (b, b_facts, b_notes) = _ratio(r, name, start), _ratio(r, name, end)
    delta = (b - a).quantize(CENT, rounding=ROUND_HALF_UP)
    if delta > 0:
        verb = f"expanded by {delta} percentage points"
    elif delta < 0:
        verb = f"contracted by {abs(delta)} percentage points"
    else:
        verb = "was unchanged"
    subject = label[0].upper() + label[1:]
    part.answer = f"{subject} {verb} from {a}% in FY{start} to {b}% in FY{end}." + a_notes + b_notes
    part.evidence = r.evidence(dict.fromkeys([*a_facts, *b_facts]))
    return part


def _drivers_part(r: Resolver, topic: Metric, year: int) -> Part:
    part = Part(f"FY{year} {topic.value.replace('_', ' ')}")
    facts = r.narrative(topic, year)
    part.answer = " ".join(f.text for f in facts)
    part.evidence = r.evidence(facts)
    return part


def plan(p: Parsed) -> list[tuple[str, tuple[object, ...]]]:
    """Turn a parsed question into an ordered list of answerable items."""
    items: list[tuple[str, tuple[object, ...]]] = []
    years = list(p.years)
    if p.growth and len(years) == 1:
        years = [years[0] - 1, years[0]]  # "Why did revenue grow in FY2025?" compares with the prior year
    span = (years[0], years[-1]) if len(years) >= 2 else None

    for ratio in p.ratios:
        if p.growth and span:
            items.append(("ratio_change", (ratio, *span)))
        elif not p.why or not p.growth:
            items.extend(("ratio", (ratio, y)) for y in years)
    for metric in p.metrics:
        for segment in p.segments:
            if p.growth and span:
                items.append(("growth", (metric, *span, segment)))
            elif not p.why:
                items.extend(("value", (metric, y, segment)) for y in years)
    if p.why:
        topics: list[Metric] = []
        if p.ratios:
            topics.append(Metric.MARGIN_DRIVERS)
        topics.extend(DRIVER_TOPIC[m] for m in p.metrics)
        if not topics:
            topics.append(Metric.REVENUE_DRIVERS)
        items.extend(("drivers", (t, years[-1])) for t in dict.fromkeys(topics))
    return items


HANDLERS = {
    "value": _value_part,
    "growth": _growth_part,
    "ratio": _ratio_part,
    "ratio_change": _ratio_change_part,
    "drivers": _drivers_part,
}

MAX_ITEMS = 8


def answer(question: str, view: View) -> Result:
    text = question.lower()
    if FORWARD_LOOKING.search(text):
        return refused(
            "forward_looking", "Forward-looking questions are out of scope; the reports only cover disclosed results."
        )
    if ADVICE.search(text):
        return refused("investment_advice", "Investment advice is out of scope; ask about disclosed results instead.")

    parsed = parse(question, {f.segment for f in view.facts})
    if parsed.unknown:
        terms = ", ".join(f"'{t}'" for t in parsed.unknown[:5])
        return refused("unsupported_terms", f"The question uses terms the analyzer does not support: {terms}.")
    if not parsed.years:
        return refused("missing_period", "Name the fiscal year or years you are asking about, for example FY2025.")
    if not (parsed.metrics or parsed.ratios or parsed.why):
        return refused(
            "no_metric", "Ask about revenue, operating income, net income, a margin, or management's stated drivers."
        )
    if CONSOLIDATED not in parsed.segments and not parsed.metrics:
        return refused("unsupported_terms", "Segment figures are available for revenue only.")

    items = plan(parsed)
    if not items:
        return refused("no_metric", "The question does not map to a supported calculation.")
    if len(items) > MAX_ITEMS:
        return refused(
            "too_broad", f"The question asks for {len(items)} items; ask for {MAX_ITEMS} or fewer at a time."
        )

    resolver = Resolver(view)
    parts: list[Part] = []
    for kind, args in items:
        try:
            parts.append(HANDLERS[kind](resolver, *args))  # type: ignore[operator]
        except Unresolvable as exc:
            parts.append(Part(exc.detail[0].upper() + exc.detail[1:], status="unresolved", reason=exc.reason))

    answered = [p for p in parts if p.status == "answered"]
    missing = [p for p in parts if p.status != "answered"]
    if not answered:
        reason = missing[0].reason if missing else "no_metric"
        details = "; ".join(p.description for p in missing)
        return Result("refused", f"Not answerable from the available reports: {details}.", reason, parts, [])

    text_out = " ".join(p.answer or "" for p in answered)
    if missing:
        text_out += " Not answered: " + "; ".join(p.description for p in missing) + "."
    evidence = list(dict.fromkeys(e for p in answered for e in p.evidence))
    return Result(
        "partial" if missing else "answered", text_out, missing[0].reason if missing else None, parts, evidence
    )
