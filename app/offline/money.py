# What: finds money amounts in text ("€52,000 – €60,000 per year", "65k EUR", "4.500 € pro
#       Monat brutto") and reads what stands around them: currency, pay period and gross/net.
# Why: two offline rules need it: the posting extraction (the salary a posting states) and the
#      salary extraction (figures in web results). Amounts are copied exactly as written and
#      never converted or rounded here; the app's own Python does that (app/tools/salary.py).
# Used by: app/offline/posting.py, app/offline/research.py.

import re
from dataclasses import dataclass

_NUMBER = r"\d{1,3}(?:[.,'  ]\d{3})+|\d+(?:[.,]\d+)?"
_CURRENCY_WORD = r"€|eur\b|euro\b|euros\b|chf\b|usd\b|gbp\b|\$|£|pln\b|czk\b"
_AMOUNT = re.compile(
    rf"(?P<pre>[€$£])\s?(?P<a>{_NUMBER})\s?(?P<ka>k|tsd\.?)?(?![\w])"
    rf"|(?P<b>{_NUMBER})\s?(?P<kb>k|tsd\.?)?\s?(?P<post>{_CURRENCY_WORD})",
    re.IGNORECASE,
)
# The low end of a range often has no currency of its own: "50.000 - 70.000 €".
_RANGE_LOW = re.compile(
    rf"(?P<n>{_NUMBER})\s?(?P<k>k|tsd\.?)?\s?(?:[-–—]|to|bis)\s?$", re.IGNORECASE
)
_CODES = {"€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR", "$": "USD", "usd": "USD",
          "£": "GBP", "gbp": "GBP", "chf": "CHF", "pln": "PLN", "czk": "CZK"}  # fmt: skip
_THOUSANDS = re.compile(r"\d{1,3}(?:[.,'  ]\d{3})+")
_MONTHLY = re.compile(r"month|monat|/\s?mo\b|mtl\.?", re.IGNORECASE)
_HOURLY = re.compile(r"hour|stunde|/\s?h\b|hourly|stündlich", re.IGNORECASE)
_NET = re.compile(r"\bnetto\b|\bnet\b|take[- ]home", re.IGNORECASE)
_GROSS = re.compile(r"\bbrutto\b|\bgross\b", re.IGNORECASE)
_SALARY_CUE = re.compile(
    r"salary|gehalt|compensation|vergütung|per year|pro jahr|p\.\s?a\.|annual|brutto|gross|"
    r"per month|pro monat|jahresgehalt|pay\b|verdienst|median",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Amount:
    """One money amount found in a text."""

    value: float  # the number as written: "55.000" → 55000.0, "65k" → 65000.0
    currency: str  # "EUR", "USD", "GBP", "CHF", …
    start: int
    end: int


def _value(digits: str, thousand: str | None) -> float:
    if _THOUSANDS.fullmatch(digits):
        value = float(re.sub(r"[.,'  ]", "", digits))
    else:
        value = float(digits.replace(",", "."))
    return value * 1000 if thousand else value


def find_amounts(text: str) -> list[Amount]:
    """Every money amount in a text, in order; a range gives its low and its high amount.

    Example: "50.000 - 70.000 € brutto" → [Amount(50000.0, "EUR", …), Amount(70000.0, "EUR", …)].
    Numbers without a currency are not amounts (years, team sizes, percentages).
    """
    found: list[Amount] = []
    for match in _AMOUNT.finditer(text):
        digits = match.group("a") or match.group("b")
        thousand = match.group("ka") or match.group("kb")
        mark = (match.group("pre") or match.group("post")).lower()
        currency = _CODES.get(mark, "EUR")
        low = _RANGE_LOW.search(text[: match.start()])
        already = found and low and found[-1].end > low.start()
        if low and not already:
            # "65 - 75k": the "k" of the high end belongs to both numbers.
            small = float_like(low.group("n")) < 1000
            low_thousand = low.group("k") or (thousand if small else None)
            found.append(
                Amount(_value(low.group("n"), low_thousand), currency, low.start(), low.end())
            )
        found.append(Amount(_value(digits, thousand), currency, match.start(), match.end()))
    return [amount for amount in found if amount.value > 0]


def float_like(digits: str) -> float:
    """A number as written, read with its thousand separators."""
    return _value(digits, None)


def period_of(context: str) -> str:
    """ "monthly", "hourly" or "yearly" (the default) from the words around an amount."""
    if _MONTHLY.search(context):
        return "monthly"
    return "hourly" if _HOURLY.search(context) else "yearly"


def basis_of(context: str) -> str:
    """ "gross", "net" or "unknown" from the words around an amount."""
    if _NET.search(context):
        return "net"
    return "gross" if _GROSS.search(context) else "unknown"


def salary_phrase(line: str) -> str | None:
    """The part of a line that states pay, exactly as written, or None.

    Example: "Salary: €52,000 – €60,000 per year" → "€52,000 – €60,000 per year".
    A line with money but no word about pay ("a €1,500 learning budget") is not a salary.
    """
    amounts = find_amounts(line)
    if not amounts or not _SALARY_CUE.search(line):
        return None
    if re.search(r"budget|bonus|funding|revenue|umsatz|allowance|zuschuss", line, re.IGNORECASE):
        return None
    start = amounts[0].start
    tail = line[amounts[-1].end :]
    extra = re.match(
        r"(?:\s?,?\s?(?:(?:per|pro|a|/)\s?(?:year|annum|jahr|month|monat|hour|stunde)|p\.\s?a\."
        r"|brutto|gross|netto|net))*",
        tail,
        re.IGNORECASE,
    )
    end = amounts[-1].end + (extra.end() if extra else 0)
    return line[start:end].strip(" .,;") or None
