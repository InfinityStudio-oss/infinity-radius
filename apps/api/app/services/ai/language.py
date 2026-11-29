"""English / Kiswahili handling for Infinity AI.

Reply-language priority (deterministic, decided before the model runs):
  1. an explicit request in the current message ("kwa Kiswahili", "in English")
  2. the user's Infinity Billing EN/SW preference
  3. the language detected in the message
  4. English
Mixed Tanzanian usage ("Customer huyu amelipa lakini subscription
haija-activate") is detected as Kiswahili when Swahili markers dominate.
"""

import re
from typing import Literal

Language = Literal["en", "sw"]

_EXPLICIT_SW = re.compile(
    r"\b(kwa\s+kiswahili|in\s+(kis)?wahili|answer\s+in\s+swahili|reply\s+in\s+swahili|"
    r"jibu\s+kwa\s+kiswahili)\b",
    re.I,
)
_EXPLICIT_EN = re.compile(
    r"\b(in\s+english|kwa\s+kiingereza|answer\s+in\s+english|reply\s+in\s+english|"
    r"jibu\s+kwa\s+kiingereza)\b",
    re.I,
)

# Common Swahili function words and domain vocabulary. Kept to words that
# are not also ordinary English words.
_SW_WORDS = frozenset(
    [
        "nionyeshe",
        "nipe",
        "nielezee",
        "naomba",
        "tafadhali",
        "habari",
        "mambo",
        "asante",
        "sana",
        "je",
        "nini",
        "gani",
        "lini",
        "wapi",
        "kwa",
        "nini",
        "vipi",
        "ngapi",
        "ya",
        "wa",
        "za",
        "la",
        "cha",
        "vya",
        "kwa",
        "na",
        "ni",
        "si",
        "hii",
        "huyu",
        "hawa",
        "hizi",
        "hiyo",
        "leo",
        "jana",
        "kesho",
        "wiki",
        "mwezi",
        "mwaka",
        "saa",
        "malipo",
        "yaliyofanikiwa",
        "yaliyoshindwa",
        "yaliyochelewa",
        "wateja",
        "mteja",
        "usajili",
        "unaisha",
        "zinaisha",
        "inaisha",
        "ruta",
        "hazipo",
        "mtandaoni",
        "mtandao",
        "hali",
        "muhtasari",
        "shughuli",
        "amelipa",
        "amelipia",
        "hajalipa",
        "lakini",
        "bado",
        "haija",
        "haijaanza",
        "imeshindwa",
        "imefanikiwa",
        "pochi",
        "salio",
        "utoaji",
        "vocha",
        "kifurushi",
        "vifurushi",
        "huduma",
        "tatizo",
        "shida",
        "msaada",
        "nisaidie",
        "naweza",
        "unaweza",
        "kuna",
        "hakuna",
        "yangu",
        "yako",
        "wangu",
        "wako",
        "zangu",
        "zako",
        "ipi",
        "zipi",
        "upi",
        "kipi",
        "mpya",
        "zote",
        "yote",
        "wote",
        "kwanza",
        "tena",
        "sasa",
    ]
)
_SW_PREFIX = re.compile(r"^(haija|hai|ali|ame|ana|ata|ili|ime|ina|ita|ni|tu|wa|ku)[a-z]{3,}$")


def explicit_language(text: str) -> Language | None:
    if _EXPLICIT_SW.search(text):
        return "sw"
    if _EXPLICIT_EN.search(text):
        return "en"
    return None


def detect_language(text: str) -> Language | None:
    """Best-effort guess; None when the text gives too little signal."""
    words = re.findall(r"[a-zA-Z']+", text.lower())
    if not words:
        return None
    sw = sum(1 for w in words if w in _SW_WORDS or (_SW_PREFIX.match(w) and w not in _EN_COMMON))
    ratio = sw / len(words)
    if sw >= 2 and ratio >= 0.3:
        return "sw"
    if sw == 1 and len(words) <= 3:
        return "sw"
    if sw == 0 and len(words) >= 2:
        return "en"
    return None


# English words the Swahili prefix heuristic would otherwise misfire on.
_EN_COMMON = frozenset(
    [
        "nothing",
        "notice",
        "number",
        "winter",
        "window",
        "wallet",
        "water",
        "warning",
        "wanted",
        "kudos",
        "animal",
        "anything",
        "another",
        "tunnel",
        "turned",
        "items",
        "itself",
        "time",
        "timer",
        "tuning",
        "without",
        "wireless",
    ]
)


def normalize_preference(value: str | None) -> Language | None:
    if not value:
        return None
    value = value.strip().lower()[:2]
    return "sw" if value == "sw" else "en" if value == "en" else None


def resolve_language(message: str, preference: str | None) -> Language:
    return (
        explicit_language(message)
        or normalize_preference(preference)
        or detect_language(message)
        or "en"
    )
