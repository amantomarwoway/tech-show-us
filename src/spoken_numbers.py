"""
Numbers and symbols the way a person SAYS them. Text-to-speech reads "3:14 AM", "#4", "1998", "$20", "24/7" and "911" in unpredictable
ways (digits one by one, "hash four", "one thousand nine hundred ninety-eight"); a horror story is full of them. This turns them into
words BEFORE synthesis, so the narrator says "three fourteen A M", "number four", "nineteen ninety-eight", "twenty dollars",
"twenty-four seven" and "nine one one". Pure Python, no dependencies, deterministic.
"""
import re

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen",
         "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_ORD = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
_NOT_YEAR_BEFORE = {"about", "over", "under", "around", "nearly", "only", "just", "than", "roughly", "almost", "another", "exactly"}
_NOT_YEAR_AFTER = {"feet", "foot", "miles", "mile", "dollars", "people", "times", "pounds", "words", "yards", "meters", "steps", "hours",
                   "minutes", "days", "cars", "men", "women", "calls", "pages", "bucks", "degrees", "years"}


def cardinal(n: int) -> str:
    """0 -> zero, 21 -> twenty-one, 1200 -> one thousand two hundred (up to 999,999,999)."""
    if n < 0:
        return "minus " + cardinal(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")
    if n < 1000:
        return f"{_ONES[n // 100]} hundred" + (f" {cardinal(n % 100)}" if n % 100 else "")
    for size, name in ((10 ** 6, "million"), (10 ** 3, "thousand")):
        if n >= size:
            return f"{cardinal(n // size)} {name}" + (f" {cardinal(n % size)}" if n % size else "")
    return str(n)


def ordinal(n: int) -> str:
    words = cardinal(n)
    head, _, last = words.rpartition(" ")
    last_part = last.split("-")[-1]
    prefix = last[: len(last) - len(last_part)]
    if last_part in _ORD:
        last_part = _ORD[last_part]
    elif last_part.endswith("y"):
        last_part = last_part[:-1] + "ieth"
    else:
        last_part += "th"
    return (head + " " if head else "") + prefix + last_part


def year_words(y: int) -> str:
    """1998 -> nineteen ninety-eight, 1905 -> nineteen oh five, 1900 -> nineteen hundred, 2007 -> two thousand seven, 2015 -> twenty fifteen."""
    if 2000 <= y <= 2009:
        return "two thousand" + (f" {_ONES[y - 2000]}" if y > 2000 else "")
    hi, lo = divmod(y, 100)
    if lo == 0:
        return f"{cardinal(hi)} hundred"
    return f"{cardinal(hi)} {'oh ' + _ONES[lo] if lo < 10 else cardinal(lo)}"


def _digits(s: str) -> str:
    return " ".join(_ONES[int(c)] for c in s if c.isdigit())


def _ampm(token: str | None) -> str:
    return "" if not token else (" A M" if token[0].lower() == "a" else " P M")


def _time_words(hour: int, minute: int, ampm: str | None) -> str | None:
    if hour > 24 or minute > 59:
        return None
    h = cardinal(hour if hour != 0 else 12) if hour <= 12 or ampm else cardinal(hour)
    if minute == 0:
        return h + (_ampm(ampm) if ampm else " o'clock")
    return f"{h} {'oh ' + _ONES[minute] if minute < 10 else cardinal(minute)}" + _ampm(ampm)


def _stop(token: str | None) -> str:
    """"p.m." can end a sentence: keep the full stop so the pause after it survives."""
    return "." if token and token.endswith(".") else ""


def speak_numbers(text: str) -> str:
    """The text with every number, time, year, currency, percentage, ordinal and common symbol written out as spoken English."""
    t = str(text or "")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)                                              # 1,200 -> 1200
    t = re.sub(r"\$(\d+)(?:\.(\d{2}))?", lambda m: cardinal(int(m.group(1))) + (" dollar" if m.group(1) == "1" else " dollars")
               + (f" and {cardinal(int(m.group(2)))} cents" if m.group(2) and m.group(2) != "00" else ""), t)
    t = re.sub(r"(\d+(?:\.\d+)?)\s*%", lambda m: (speak_numbers(m.group(1))) + " percent", t)
    t = re.sub(r"\b(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*([AaPp]\.?[Mm]\.?))?",
               lambda m: ((_time_words(int(m.group(1)), int(m.group(2)), m.group(3)) or m.group(0)) + _stop(m.group(3))), t)
    t = re.sub(r"\b(\d{1,2})\s*([AaPp]\.?[Mm]\.?)(?=\W|$)", lambda m: cardinal(int(m.group(1))) + _ampm(m.group(2)) + _stop(m.group(2)), t)
    t = re.sub(r"\b(\d+)(st|nd|rd|th)\b", lambda m: ordinal(int(m.group(1))), t)
    t = re.sub(r"#\s?(\d+)", lambda m: "number " + cardinal(int(m.group(1))), t)
    t = re.sub(r"\b9-?1-?1\b", "nine one one", t)
    t = re.sub(r"\b24\s*/\s*7\b", "twenty-four seven", t)
    t = re.sub(r"\b(\d{3})-(\d{4})\b", lambda m: _digits(m.group(1)) + ", " + _digits(m.group(2)), t)       # 555-0142
    t = re.sub(r"\b(1[89]\d0)s\b", lambda m: year_words(int(m.group(1))).replace("hundred", "hundreds") if m.group(1).endswith("00")
               else year_words(int(m.group(1)))[:-1] + "ies" if year_words(int(m.group(1))).endswith("y") else year_words(int(m.group(1))) + "s", t)

    def year_or_number(m):
        n = int(m.group(0))
        before = t[: m.start()].split()[-1:] and t[: m.start()].split()[-1].lower().strip(".,;:!?\"'")
        after = t[m.end():].split()[:1] and t[m.end():].split()[0].lower().strip(".,;:!?\"'")
        if 1100 <= n <= 2099 and before not in _NOT_YEAR_BEFORE and after not in _NOT_YEAR_AFTER:
            return year_words(n)
        return cardinal(n)

    t = re.sub(r"\b\d{4}\b", year_or_number, t)
    t = re.sub(r"\b(\d+)\.(\d+)\b", lambda m: cardinal(int(m.group(1))) + " point " + _digits(m.group(2)), t)
    t = re.sub(r"\b\d{1,9}\b", lambda m: cardinal(int(m.group(0))), t)
    t = re.sub(r"\b\d{10,}\b", lambda m: _digits(m.group(0)), t)
    for old, new in (("&", " and "), ("@", " at "), ("°F", " degrees Fahrenheit"), ("°C", " degrees Celsius"), ("°", " degrees"),
                     (" + ", " plus "), (" = ", " equals "), ("~", "about ")):
        t = t.replace(old, new)
    t = re.sub(r"\b(Mr|Mrs|Ms|Dr)\.", lambda m: {"Mr": "Mister", "Mrs": "Missus", "Ms": "Miss", "Dr": "Doctor"}[m.group(1)], t)
    t = re.sub(r"\bvs\.?\b", "versus", t)
    return re.sub(r"\s+", " ", t).strip()
