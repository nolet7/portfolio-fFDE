"""Data contract for tenant report corpora (schema version 2.0).

Every corpus file is validated against these models at load time, in CI and by
``python -m app.ingest validate``. A corpus that fails validation is never served.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TENANT_PATTERN = r"^[a-z][a-z0-9-]{1,62}$"
TENANT_RE = re.compile(TENANT_PATTERN)
ID_PATTERN = r"^[a-z0-9][a-z0-9-]{2,79}$"
SEGMENT_PATTERN = r"^[a-z][a-z0-9_]{1,40}$"
CONSOLIDATED = "consolidated"
RECONCILIATION_TOLERANCE = Decimal("0.005")  # segments must sum to within 0.5% of consolidated


class Role(StrEnum):
    ANALYST = "analyst"
    CONTROLLER = "controller"


class Metric(StrEnum):
    REVENUE = "revenue"
    OPERATING_INCOME = "operating_income"
    NET_INCOME = "net_income"
    REVENUE_DRIVERS = "revenue_drivers"
    MARGIN_DRIVERS = "margin_drivers"


NUMERIC_METRICS = frozenset({Metric.REVENUE, Metric.OPERATING_INCOME, Metric.NET_INCOME})
NARRATIVE_METRICS = frozenset({Metric.REVENUE_DRIVERS, Metric.MARGIN_DRIVERS})


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class Extraction(Strict):
    method: Literal["manual", "table_parser", "ocr"]
    extracted_by: str = Field(min_length=1, max_length=120)
    reviewed_by: str = Field(min_length=1, max_length=120)
    reviewed_at: date
    confidence: Decimal = Field(ge=0, le=1)

    @model_validator(mode="after")
    def reviewer_is_independent(self) -> Extraction:
        if self.reviewed_by == self.extracted_by:
            raise ValueError("reviewed_by must differ from extracted_by (four-eyes check)")
        return self


class Document(Strict):
    doc_id: str = Field(pattern=ID_PATTERN)
    title: str = Field(min_length=3, max_length=200)
    fiscal_year: int = Field(ge=1990, le=2100)
    period_end: date
    filed_at: date
    revision: int = Field(ge=1)
    supersedes: str | None = Field(default=None, pattern=ID_PATTERN)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    classification: Literal["public", "internal", "confidential", "restricted"]
    allowed_roles: tuple[Role, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def dates_are_consistent(self) -> Document:
        if self.filed_at < self.period_end:
            raise ValueError(f"{self.doc_id}: filed_at precedes period_end")
        if self.supersedes == self.doc_id:
            raise ValueError(f"{self.doc_id}: a document cannot supersede itself")
        return self


class Fact(Strict):
    fact_id: str = Field(pattern=ID_PATTERN)
    doc_id: str = Field(pattern=ID_PATTERN)
    fiscal_year: int = Field(ge=1990, le=2100)
    period_type: Literal["annual"] = "annual"
    metric: Metric
    segment: str = Field(default=CONSOLIDATED, pattern=SEGMENT_PATTERN)
    basis: Literal["GAAP", "IFRS", "non-GAAP"] = "GAAP"
    value: Decimal | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    page: int = Field(ge=1, description="1-based page index in the source PDF")
    printed_page: str | None = Field(default=None, max_length=12, description="Page label printed on the page")
    text: str = Field(min_length=10, max_length=2000)
    extraction: Extraction

    @field_validator("value", mode="before")
    @classmethod
    def value_must_be_string(cls, raw: object) -> object:
        # Floats lose precision; the contract requires decimal strings.
        if isinstance(raw, float):
            raise ValueError("value must be a decimal string, not a float")
        return raw

    @model_validator(mode="after")
    def numeric_shape(self) -> Fact:
        if self.metric in NUMERIC_METRICS:
            if self.value is None or self.currency is None:
                raise ValueError(f"{self.fact_id}: numeric metric requires value and currency")
            if not self.value.is_finite():
                raise ValueError(f"{self.fact_id}: value must be finite")
        elif self.value is not None or self.currency is not None:
            raise ValueError(f"{self.fact_id}: narrative metric must not carry value or currency")
        return self

    @property
    def key(self) -> tuple[Metric, int, str, str, str]:
        return (self.metric, self.fiscal_year, self.segment, self.basis, self.period_type)


class Corpus(Strict):
    schema_version: Literal["2.0"]
    tenant: str = Field(pattern=TENANT_PATTERN)
    documents: tuple[Document, ...] = Field(min_length=1)
    facts: tuple[Fact, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def referential_integrity(self) -> Corpus:
        docs = {}
        for doc in self.documents:
            if doc.doc_id in docs:
                raise ValueError(f"duplicate doc_id {doc.doc_id}")
            docs[doc.doc_id] = doc
        for doc in self.documents:
            if doc.supersedes is not None:
                prior = docs.get(doc.supersedes)
                if prior is None:
                    raise ValueError(f"{doc.doc_id} supersedes unknown document {doc.supersedes}")
                if prior.fiscal_year != doc.fiscal_year or prior.revision >= doc.revision:
                    raise ValueError(f"{doc.doc_id} must supersede an earlier revision of the same fiscal year")
        seen_facts: set[str] = set()
        seen_keys: set[tuple[object, ...]] = set()
        for fact in self.facts:
            if fact.fact_id in seen_facts:
                raise ValueError(f"duplicate fact_id {fact.fact_id}")
            seen_facts.add(fact.fact_id)
            owner = docs.get(fact.doc_id)
            if owner is None:
                raise ValueError(f"{fact.fact_id} references unknown document {fact.doc_id}")
            if fact.fiscal_year > owner.fiscal_year:
                raise ValueError(f"{fact.fact_id}: a report cannot disclose a later fiscal year")
            if fact.metric in NUMERIC_METRICS:
                key = (fact.doc_id, *fact.key)
                if key in seen_keys:
                    raise ValueError(f"{fact.fact_id}: duplicate numeric fact for {key}")
                seen_keys.add(key)
        self._reconcile_segments()
        return self

    def _reconcile_segments(self) -> None:
        groups: dict[tuple[object, ...], dict[str, Fact]] = defaultdict(dict)
        for fact in self.facts:
            if fact.metric in NUMERIC_METRICS:
                groups[(fact.doc_id, fact.metric, fact.fiscal_year, fact.basis)][fact.segment] = fact
        for key, by_segment in groups.items():
            segments = [f for name, f in by_segment.items() if name != CONSOLIDATED]
            if not segments:
                continue
            total = by_segment.get(CONSOLIDATED)
            if total is None:
                raise ValueError(f"segment facts for {key} have no consolidated total in the same document")
            if {f.currency for f in segments} != {total.currency}:
                raise ValueError(f"segment currencies for {key} differ from the consolidated total")
            if total.value is None:  # unreachable: enforced by Fact.numeric_shape
                raise ValueError(f"consolidated total for {key} has no value")
            summed = sum((f.value for f in segments if f.value is not None), Decimal(0))
            if total.value and abs(summed - total.value) / abs(total.value) > RECONCILIATION_TOLERANCE:
                raise ValueError(f"segments for {key} sum to {summed}, consolidated is {total.value}")

    def document(self, doc_id: str) -> Document:
        for doc in self.documents:
            if doc.doc_id == doc_id:
                return doc
        raise KeyError(doc_id)


def corpus_json_schema() -> dict[str, object]:
    return Corpus.model_json_schema()
