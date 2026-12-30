"""The formats that JSON Schema names, each checked by the grammar of its own standard."""

from __future__ import annotations

import functools
import ipaddress
import re
import unicodedata
from collections.abc import Callable
from datetime import date

from .patterns import is_pattern

_LABEL = "[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_HOSTNAME = rf"(?=.{{1,253}}\Z){_LABEL}(?:\.{_LABEL})*"
_DATE = "([0-9]{4})-([0-9]{2})-([0-9]{2})"
_TIME = r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9]|60)(?:\.[0-9]+)?(?:[Zz]|([+-])([01][0-9]|2[0-3]):([0-5][0-9]))"
_DAYS = "[0-9]+Y(?:[0-9]+M(?:[0-9]+D)?)?|[0-9]+M(?:[0-9]+D)?|[0-9]+D"
_HOURS = "[0-9]+H(?:[0-9]+M(?:[0-9]+S)?)?|[0-9]+M(?:[0-9]+S)?|[0-9]+S"
_DURATION = f"P(?:[0-9]+W|(?:{_DAYS})(?:T(?:{_HOURS}))?|T(?:{_HOURS}))"
_UUID = "[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}"
_POINTER = "(?:/(?:[^~/]|~[01])*)*"
_ATOM = "[-A-Za-z0-9!#$%&'*+/=?^_`{|}~%s]+"
_MAILBOX = rf'(?:{_ATOM}(?:\.{_ATOM})*|"(?:[ !#-\[\]-~%s]|\\[ -~])*")'.replace("%&", "%%&")
_ESCAPED = "%[0-9A-Fa-f]{2}"
_FOREIGN = "\xa0-\ud7ff\uf900-\ufdcf\ufdf0-\uffef" + "".join(
    f"{chr(plane + (0x1000 if plane == 0xE0000 else 0))}-{chr(plane + 0xFFFD)}" for plane in range(0x10000, 0xF0000, 0x10000))
_PRIVATE = "\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd"
_VARIABLE = f"(?:[A-Za-z0-9_]|{_ESCAPED})(?:\\.?(?:[A-Za-z0-9_]|{_ESCAPED}))*(?::[1-9][0-9]{{0,3}}|\\*)?"
_TEMPLATE = rf"(?:[!#$&-;=?-\[\]_a-z~{_FOREIGN}{_PRIVATE}]|{_ESCAPED}|{{[+#./;?&=,!@|]?{_VARIABLE}(?:,{_VARIABLE})*}})*"

# IDNA 2008 (RFC 5892): what is left out or never allowed besides the rules that the Unicode categories give.
_LEFT_OUT = re.compile("[\xad\u034f\u180b-\u180f\u200b\u2060\u2064\ufe00-\ufe0f\ufeff\U000e0100-\U000e01ef]")
_NEVER = re.compile("[\u034f\u0640\u07fa\u1100-\u11ff\u17b4\u17b5\u180b-\u180f\u20d0-\u20ff\u302e\u302f\u3031-\u3035\u303b"
                    "\ua960-\ua97c\ud7b0-\ud7fb\ufe00-\ufe0f\U0001d100-\U0001d24f\U000e0100-\U000e01ef]")
_ALWAYS = re.compile("[a-z0-9\xdf\u03c2\u06fd\u06fe\u0f0b\u3007-]")


def is_format(name: str, value: str) -> bool:
    """Whether ``value`` has the format ``name``; a format that JSON Schema does not know says nothing about a value."""
    try:
        return _CHECKS[name](value) if name in _CHECKS else True
    except ValueError:
        return False


def _date(value: str) -> bool:
    found = re.fullmatch(_DATE, value)
    return found is not None and bool(date(int(found[1]) or 2000, int(found[2]), int(found[3])))  # Python has no year 0


def _time(value: str) -> bool:
    found = re.fullmatch(_TIME, value)
    if found is None or found[3] != "60":
        return found is not None
    offset = int(f"{found[4]}1") * (int(found[5]) * 60 + int(found[6])) if found[4] else 0
    return (int(found[1]) * 60 + int(found[2]) - offset) % 1440 == 1439  # a leap second ends a day of UTC


def _date_time(value: str) -> bool:
    return value[10:11] in ("T", "t") and _date(value[:10]) and _time(value[11:])


def _ipv4(value: str) -> bool:
    return bool(ipaddress.IPv4Address(value))


def _ipv6(value: str) -> bool:
    return "%" not in value and ipaddress.IPv6Address(value) is not None


def _email(value: str, foreign: str = "") -> bool:
    name, _, host = value.rpartition("@")
    if not re.fullmatch(_MAILBOX % ((foreign,) * 3), name):
        return False
    if host[:1] == "[" and host[-1:] == "]":
        return _ipv6(host[6:-1]) if host[:6].lower() == "[ipv6:" else _ipv4(host[1:-1])
    return _idn_hostname(host) if foreign else bool(re.fullmatch(_HOSTNAME, host))


def _uri(value: str, relative: bool, foreign: str = "", private: str = "") -> bool:
    found = _uri_pattern(relative, foreign, private).fullmatch(value)
    return found is not None and (not found["ipv6"] or _ipv6(found["ipv6"]))


@functools.lru_cache(maxsize=4)
def _uri_pattern(relative: bool, foreign: str, private: str) -> re.Pattern[str]:
    def some(more: str = "") -> str:
        return f"(?:[A-Za-z0-9._~!$&'()*+,;={foreign}{more}-]|{_ESCAPED})*"

    scheme = "[A-Za-z][A-Za-z0-9+.-]*:" + ("|(?![^/?#]*:)" if relative else "")
    host = rf"\[(?:(?P<ipv6>[0-9A-Fa-f:.]+)|[Vv][0-9A-Fa-f]+\.[A-Za-z0-9._~!$&'()*+,;=:-]+)\]|{some()}"
    return re.compile(rf"(?:{scheme})(?://(?:{some(':')}@)?(?:{host})(?::[0-9]*)?(?=[/?#]|\Z)|(?!//)){some(':@/')}"
                      rf"(?:\?{some(':@/?' + private)})?(?:#{some(':@/?')})?")


def _hostname(value: str) -> bool:
    if not re.fullmatch(_HOSTNAME, value):
        return False
    labels = value.lower().split(".")
    return not any(label.startswith("xn--") for label in labels) or _labels(labels, strict=False)


def _idn_hostname(value: str) -> bool:
    mapped = _LEFT_OUT.sub("", unicodedata.normalize("NFKC", value)).lower().replace("\u3002", ".")
    return _labels(unicodedata.normalize("NFC", mapped).split("."))


def _labels(labels: list[str], strict: bool = True) -> bool:
    """Whether the labels are a domain name by IDNA 2008; only a strict check forbids ``--`` after two letters of ASCII."""
    names, length = [], -1
    for label in labels:
        name = label
        if label.startswith("xn--"):
            name = label[4:].encode("ascii").decode("punycode")
            if name.isascii() or name.encode("punycode").decode("ascii") != label[4:]:
                return False
        size = len(label) if label.isascii() else 4 + len(label.encode("punycode"))
        if size > 63 or not ((not strict and label.isascii() and name == label) or _label(name)):
            return False
        length += size + 1
        names.append(name)
    kinds = [[unicodedata.bidirectional(char) for char in name] for name in names]
    mixed = any(kind in ("R", "AL", "AN") for label_kinds in kinds for kind in label_kinds)
    return 0 < length <= 253 and (not mixed or all(map(_direction, kinds)))


def _label(name: str) -> bool:
    return bool(name) and name[0] != "-" != name[-1] and name[2:4] != "--" and unicodedata.category(name[0])[0] != "M" \
        and unicodedata.normalize("NFC", name) == name and all(_allowed(name, index) for index in range(len(name)))


def _allowed(name: str, index: int) -> bool:
    """Whether IDNA 2008 allows the character at ``index``: by itself, or because of its neighbours."""
    char, before, after = name[index], name[:index], name[index + 1:]
    if _ALWAYS.match(char):
        return True
    if char in "\u200c\u200d" and before and unicodedata.combining(before[-1]) == 9:
        return True
    if char == "\u200c":
        left, right = (next((c for c in part if unicodedata.category(c) != "Mn"), "") for part in (before[::-1], after))
        return left in _joining("<initial>") and right in _joining("<final>") and bool(left and right)
    if char == "\xb7":
        return before[-1:] == "l" == after[:1]
    if char == "\u0375":
        return _named(after[:1], "GREEK")
    if char in "\u05f3\u05f4":
        return _named(before[-1:], "HEBREW")
    if char == "\u30fb":
        return any(_named(other, "HIRAGANA", "KATAKANA LETTER", "CJK UNIFIED") for other in name)
    if "\u0660" <= char <= "\u0669":
        return not re.search("[\u06f0-\u06f9]", name)
    if _NEVER.match(char) or unicodedata.category(char) not in ("Ll", "Lo", "Lm", "Mn", "Mc", "Nd"):
        return False
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", char).casefold()) == char


def _named(char: str, *scripts: str) -> bool:
    return bool(char) and unicodedata.name(char, "").startswith(scripts)


@functools.lru_cache(maxsize=2)
def _joining(form: str) -> str:
    """The Arabic letters that join their neighbour, known by the presentation forms that Unicode has for them."""
    parts = (unicodedata.decomposition(chr(code)).split() for code in range(0xFB50, 0xFEFD))
    return "".join(chr(int(part[1], 16)) for part in parts if part[:1] == [form] and len(part) == 2)


def _direction(kinds: list[str]) -> bool:
    """The Bidi rule of RFC 5893 for one label, given the direction of each of its characters."""
    last = next((kind for kind in reversed(kinds) if kind != "NSM"), "")
    common = {"EN", "ES", "CS", "ET", "ON", "BN", "NSM"}
    if kinds[0] in ("R", "AL"):
        return {*kinds} <= common | {"R", "AL", "AN"} and last in ("R", "AL", "EN", "AN") and not {"EN", "AN"} <= {*kinds}
    return kinds[0] == "L" and {*kinds} <= common | {"L"} and last in ("L", "EN")


def _matches(pattern: str) -> Callable[[str], bool]:
    return lambda value: re.fullmatch(pattern, value) is not None


_CHECKS: dict[str, Callable[[str], bool]] = {
    "date": _date,
    "time": _time,
    "date-time": _date_time,
    "duration": _matches(_DURATION),
    "email": _email,
    "idn-email": lambda value: _email(value, "\x80-\U0010ffff"),
    "hostname": _hostname,
    "idn-hostname": _idn_hostname,
    "ipv4": _ipv4,
    "ipv6": _ipv6,
    "uri": lambda value: _uri(value, relative=False),
    "uri-reference": lambda value: _uri(value, relative=True),
    "iri": lambda value: _uri(value, False, _FOREIGN, _PRIVATE),
    "iri-reference": lambda value: _uri(value, True, _FOREIGN, _PRIVATE),
    "uri-template": _matches(_TEMPLATE),
    "uuid": _matches(_UUID),
    "json-pointer": _matches(_POINTER),
    "relative-json-pointer": _matches(f"(?:0|[1-9][0-9]*)(?:#|{_POINTER})"),
    "regex": is_pattern,
}
FORMATS = frozenset(_CHECKS)
