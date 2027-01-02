"""The regular expressions of JSON Schema (the ECMAScript dialect with Unicode) as Python ones."""

from __future__ import annotations

import functools
import itertools
import re
import sys
import unicodedata
from collections.abc import Iterator

_EVERY = "\\x00-\\U0010ffff"
_WORD = "A-Za-z0-9_"
# What an escape stands for inside a character class; in Python the same letters mean more or fewer characters.
_SETS = {
    "d": "0-9",
    "D": "\\x00-/:-\\U0010ffff",
    "w": _WORD,
    "W": "\\x00-/:-@\\[-\\^`{-\\U0010ffff",
    "s": "\\t-\\r \\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff",
    "S": "\\x00-\\x08\\x0e-\\x1f!-\\x9f\\xa1-\\u167f\\u1681-\\u1fff\\u200b-\\u2027\\u202a-\\u202e\\u2030-\\u205e"
         "\\u2060-\\u2fff\\u3001-\\ufefe\\uff00-\\U0010ffff",
}
_OUTSIDE = {
    "$": "\\Z",
    ".": "[^\\n\\r\\u2028\\u2029]",
    "\\b": f"(?:(?<=[{_WORD}])(?![{_WORD}])|(?<![{_WORD}])(?=[{_WORD}]))",
    "\\B": f"(?:(?<=[{_WORD}])(?=[{_WORD}])|(?<![{_WORD}])(?![{_WORD}]))",
}
_CATEGORIES = {
    "Other": "C", "Control": "Cc", "cntrl": "Cc", "Format": "Cf", "Unassigned": "Cn", "Private_Use": "Co", "Surrogate": "Cs",
    "Letter": "L", "Cased_Letter": "LC", "Lowercase_Letter": "Ll", "Modifier_Letter": "Lm", "Other_Letter": "Lo",
    "Titlecase_Letter": "Lt", "Uppercase_Letter": "Lu", "Mark": "M", "Combining_Mark": "M", "Spacing_Mark": "Mc",
    "Enclosing_Mark": "Me", "Nonspacing_Mark": "Mn", "Number": "N", "Decimal_Number": "Nd", "digit": "Nd",
    "Letter_Number": "Nl", "Other_Number": "No", "Punctuation": "P", "punct": "P", "Connector_Punctuation": "Pc",
    "Dash_Punctuation": "Pd", "Close_Punctuation": "Pe", "Final_Punctuation": "Pf", "Initial_Punctuation": "Pi",
    "Other_Punctuation": "Po", "Open_Punctuation": "Ps", "Symbol": "S", "Currency_Symbol": "Sc", "Modifier_Symbol": "Sk",
    "Math_Symbol": "Sm", "Other_Symbol": "So", "Separator": "Z", "Line_Separator": "Zl", "Paragraph_Separator": "Zp",
    "Space_Separator": "Zs",
}
_PART = re.compile(r"""
    \\(?P<set>[dDwWsS] | [pP]\{(?P<property>[^{}]*)\}) (?P<dash>-(?!\]))?
  | \\u\{(?P<code>[0-9A-Fa-f]{1,8})\}
  | \\u(?P<high>[Dd][89ABab][0-9A-Fa-f]{2})\\u(?P<low>[Dd][C-Fc-f][0-9A-Fa-f]{2})
  | \\c(?P<control>[A-Za-z])
  | \\k<(?P<again>[^<>]+)>
  | \\(?P<escaped>.)
  | (?P<group>\(\?)(?P<named><(?![=!]))? (?=(?P<next>.{0,8}))
  | (?P<class>\[\^?\]?)
  | (?P<twice>-- | && | \|\| | ~~)
  | [*+?}](?P<possessive>\+)
  | [\].$]
""", re.S | re.X)


class PatternError(ValueError):
    """A pattern that is not valid, or that asks for what Python does not know."""


def compile_pattern(pattern: str) -> re.Pattern[str]:
    """A JSON Schema pattern as a Python one.

    ``$`` matches only at the very end, ``.`` no line end, ``\\d``, ``\\w``
    and ``\\b`` know only ASCII, ``\\p{...}`` takes a general category, and
    named groups are written ``(?<name>...)``. The anchors and flags that
    only Python has keep the meaning they have in Python.
    """
    compiled = _compiled(pattern)
    if isinstance(compiled, str):
        raise PatternError(compiled)
    return compiled


@functools.lru_cache(maxsize=512)
def _compiled(pattern: str) -> re.Pattern[str] | str:
    """The pattern for Python, or why there is none: either is worked out once."""
    try:
        return re.compile(_translate(pattern))
    except (re.error, ValueError, OverflowError) as error:
        return f"the pattern {pattern if len(pattern) <= 200 else pattern[:197] + '...'!r} cannot be checked: {error}"


def is_pattern(text: str) -> bool:
    """Whether ``text`` is a regular expression of ECMAScript."""
    try:
        re.compile(_translate(text, strict=True))
    except re.error as error:
        return "look-behind requires fixed-width" in str(error)  # a demand of Python alone
    except (ValueError, OverflowError):
        return False
    return True


def looks_around(pattern: str) -> bool:
    """Whether a pattern looks ahead, behind or back at a group, which an engine without backtracking cannot do."""
    return any(part["again"] or (part["escaped"] or "0") in "123456789" or
               (part["group"] and re.match(r"<?[=!]", part["next"])) for part, inside, _ in _scan(pattern) if not inside)


def _scan(pattern: str) -> Iterator[tuple[re.Match[str], bool, bool]]:
    """The special parts of a pattern: each one, whether it stands in a character class, and whether it opens its content."""
    opened = -1
    for part in _PART.finditer(pattern):
        yield part, opened >= 0, part.start() == opened
        if part[0][-1] == "]" and not part["escaped"]:
            opened = -1
        elif part["class"] and opened < 0:
            opened = part.end()


def _translate(pattern: str, strict: bool = False) -> str:
    out: list[str] = []
    end = 0
    for part, inside, first in _scan(pattern):
        out += pattern[end:part.start()], _piece(part, inside, first, strict)
        end = part.end()
    return "".join(out) + pattern[end:]


def _piece(part: re.Match[str], inside: bool, first: bool, strict: bool) -> str:
    """What Python calls one special part of a pattern."""
    text = part[0]
    if part["set"]:
        if part["set"] in "DWS" and not inside:  # the same characters, in the form that Python compiles faster
            return f"[^{_SETS[part['set'].lower()]}]{part['dash'] or ''}"
        content = _SETS.get(part["set"]) or _property(part["property"], part["set"][0] == "p")
        return content + ("\\-" if part["dash"] else "") if inside else f"[{content}]{part['dash'] or ''}"
    if part["code"]:
        return f"\\U{int(part['code'], 16):08x}"
    if part["high"]:
        return f"\\U{0x10000 + ((int(part['high'], 16) & 0x3FF) << 10) + (int(part['low'], 16) & 0x3FF):08x}"
    if part["control"]:
        return f"\\x{ord(part['control']) % 32:02x}"
    if part["again"]:
        return f"(?P={part['again']})"
    if part["escaped"]:
        if strict and part["escaped"] in "aANUZz":
            raise ValueError(f"{text} means nothing in ECMAScript")
        return text if inside else _OUTSIDE.get(text, text)
    if inside:
        if part["twice"]:  # Python warns that these may get another meaning
            return "\\x2d-" if text == "--" and first else f"{text[0]}\\x{ord(text[1]):02x}"
        return text.replace("[", "\\[")
    if part["class"] and text[-1] == "]":  # an empty class, which matches nothing, or its opposite
        return f"[{_EVERY}]" if "^" in text else f"[^{_EVERY}]"
    if part["named"]:
        return "(?P<"
    if strict and part["group"] and not re.match(r"[:=!]|<[=!]|[ims]*(-[ims]*)?:", part["next"]):
        raise ValueError(f"(?{part['next']} is no group of ECMAScript")
    if strict and part["possessive"]:
        raise ValueError(f"{text} is no quantifier of ECMAScript")
    return _OUTSIDE.get(text, text)


@functools.lru_cache(maxsize=64)
def _property(name: str, inside: bool) -> str:
    """The characters with a property such as ``Lu`` (or all others), as the ranges of a character class."""
    value = re.sub(r"\A(General_Category|gc)=", "", name)
    short = _CATEGORIES.get(value, value)
    if short not in _CATEGORIES.values():
        raise ValueError(f"the property {name} is not known")
    wanted = ("Lu", "Ll", "Lt") if short == "LC" else (short,)
    return "".join(f"\\U{first:08x}-\\U{last:08x}" for category, first, last in _stretches()
                   if category.startswith(wanted) is inside)


@functools.lru_cache(maxsize=1)
def _stretches() -> list[tuple[str, int, int]]:
    """The general category of every character, for each stretch of neighbours of the same category."""
    out, first = [], 0
    for category, group in itertools.groupby(map(unicodedata.category, map(chr, range(sys.maxunicode + 1)))):
        after = first + sum(1 for _ in group)
        out.append((category, first, after - 1))
        first = after
    return out
