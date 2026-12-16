import hashlib
import re
from decimal import Decimal, ROUND_HALF_UP

TOKEN = re.compile(r"[a-z0-9]+")
YEAR = re.compile(r"\b(?:fy\s*)?(20\d{2})\b", re.IGNORECASE)
UNSUPPORTED = re.compile(r"\b(forecast|predict|projection|buy|sell|invest|price target)\b")


def terms(text):
    return set(TOKEN.findall(text.lower()))


def source_id(row):
    identity = "|".join(str(row[key]) for key in ("tenant", "source", "page", "topic"))
    return hashlib.sha256(identity.encode()).hexdigest()[:16]


def retrieve(question, records, tenant, limit=5):
    years = {int(year) for year in YEAR.findall(question)}
    query = terms(question)
    if {"operating", "margin"} <= query:
        query.update({"income", "revenue"})
    candidates = []
    for row in records:
        if row["tenant"] != tenant or (years and row["year"] not in years):
            continue
        topic = terms(row["topic"])
        score = len(query & terms(row["text"])) + 3 * len(query & topic)
        if score:
            candidates.append((score, row))
    candidates.sort(key=lambda item: (-item[0], source_id(item[1])))
    return [row for _, row in candidates[:limit]]


def cited(row):
    return {"id": source_id(row), **{key: row[key] for key in ("source", "page", "text", "year")}}


def percent(numerator, denominator):
    if not denominator:
        raise ValueError("The denominator is zero.")
    return (numerator / denominator * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def answer(question, records, tenant):
    query = question.lower()
    years = sorted({int(year) for year in YEAR.findall(query)})
    rejected = {"status": "refused", "answer": "The requested answer is outside the available reports or supported calculations.", "sources": []}
    if UNSUPPORTED.search(query) or not years:
        return rejected
    rows = retrieve(query, records, tenant)

    def fact(year, topic):
        choices = [row for row in rows if row["year"] == year and row["topic"] == topic and "value" in row]
        if len(choices) != 1:
            raise ValueError("The report evidence must resolve to one numeric fact.")
        return choices[0]

    try:
        if ("growth" in query or "grow" in query) and "revenue" in query and len(years) == 2:
            prior, current = [fact(year, "revenue") for year in years]
            previous, latest = Decimal(prior["value"]), Decimal(current["value"])
            change = percent(latest - previous, previous)
            text = f"Revenue grew {change}% from USD {previous:,.0f} in FY{years[0]} to USD {latest:,.0f} in FY{years[1]}."
            evidence = [prior, current]
            if "why" in query or "driver" in query:
                drivers = [row for row in rows if row["topic"] == "revenue drivers" and row["year"] == years[1]]
                if not drivers:
                    return rejected
                evidence.extend(drivers)
                text += " " + " ".join(row["text"] for row in drivers)
        elif len(years) == 1 and "operating margin" in query:
            income, revenue = fact(years[0], "operating income"), fact(years[0], "revenue")
            margin = percent(Decimal(income["value"]), Decimal(revenue["value"]))
            text, evidence = f"FY{years[0]} operating margin was {margin}%.", [income, revenue]
        elif len(years) == 1 and ("driver" in query or "why" in query) and "revenue" in query:
            evidence = [row for row in rows if row["topic"] == "revenue drivers"]
            if not evidence:
                return rejected
            text = " ".join(row["text"] for row in evidence)
        elif len(years) == 1 and re.fullmatch(
            r"(?:what (?:was|is) )?(?:the )?(?:fy\s*)?20\d{2}\s+(?:consolidated )?revenue[?.]?"
            r"|(?:what (?:was|is) )?(?:the )?(?:consolidated )?revenue (?:in|for) (?:fy\s*)?20\d{2}[?.]?", query.strip()
        ):
            evidence = [fact(years[0], "revenue")]
            text = evidence[0]["text"]
        else:
            return rejected
    except ValueError:
        return rejected
    return {"status": "answered", "answer": text, "sources": [cited(row) for row in evidence]}
