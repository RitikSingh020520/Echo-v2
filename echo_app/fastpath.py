"""Seedhe local commands (bina LLM, turant): scroll, ruk, speed, volume, haan/nahi, so jao/jago, routine."""
from __future__ import annotations

import re

DEV = {
    "रुक": "ruk", "रुको": "ruko", "बस": "bas", "स्टॉप": "stop", "स्टोप": "stop",
    "स्क्रॉल": "scroll", "स्क्रोल": "scroll", "ऊपर": "upar", "उपर": "upar", "नीचे": "neeche",
    "तेज़": "tez", "तेज": "tez", "धीरे": "dheere", "स्पीड": "speed", "वॉल्यूम": "volume", "वोल्यूम": "volume",
    "बढ़ाओ": "badhao", "बढ़ा": "badhao", "घटाओ": "kam", "कम": "kam",
    "हाँ": "haan", "हां": "haan", "हा": "haan", "जी": "ji", "ठीक": "theek", "है": "hai", "करो": "karo", "कर": "kar", "दो": "do",
    "नहीं": "nahi", "नही": "nahi", "मत": "mat", "सो": "so", "जाओ": "jao", "जा": "ja", "जागो": "jago",
    "इको": "echo", "एको": "echo", "ईको": "echo", "एकहो": "echo", "अको": "echo", "इक्को": "echo", "एक्को": "echo", "एचो": "echo",
    "यूट्यूब": "youtube", "यूट्यूब": "youtube", "खोलो": "kholo", "खोल": "khol", "ढूंढो": "dhundo", "ढूँढो": "dhundo", "लगा": "laga", "चला": "chala", "बजाओ": "bajao",
}
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
NUM = {"one": 1, "ek": 1, "two": 2, "do": 2, "three": 3, "teen": 3, "four": 4, "char": 4, "chaar": 4,
       "five": 5, "paanch": 5, "panch": 5, "six": 6, "che": 6, "chhe": 6, "seven": 7, "saat": 7,
       "eight": 8, "aath": 8, "nine": 9, "nau": 9, "ten": 10, "das": 10,
       "twenty": 20, "bees": 20, "thirty": 30, "tees": 30, "forty": 40, "chalis": 40, "fifty": 50, "pachas": 50,
       "sixty": 60, "saath": 60, "seventy": 70, "sattar": 70, "eighty": 80, "assi": 80, "ninety": 90, "nabbe": 90,
       "hundred": 100, "sau": 100}

STOP = {"ruk", "ruko", "ruk ja", "stop", "bas", "bass", "ruka", "thehro", "theher"}
YES = {"haan", "han", "ha", "yes", "yeah", "yep", "ji", "theek", "ok", "okay", "sure", "confirm", "kardo", "approve"}
NO = {"nahi", "nahin", "no", "nope", "mat", "cancel", "deny", "rehne", "rahne"}
UP = {"up", "upar", "uper", "oopar", "upwards"}
FASTER = {"tez", "fast", "faster", "teji", "badhao"}
SLOWER = {"dheere", "dhire", "slow", "slower", "kam", "dheeme"}
VOL_UP = {"badhao", "increase", "up", "zyada", "jyada", "louder", "badha"}
VOL_DOWN = {"kam", "ghatao", "down", "decrease", "low", "halka", "kamm", "kar"}
SLEEP = {"so jao", "so ja", "sleep", "sleep mode", "chup ho jao", "chup raho"}
WAKE = {"jago", "jaago", "wake", "wake up", "uth ja", "uth jao"}
WAKE_ALIASES = {"echo", "eco", "ekko", "eko", "ecko", "iko", "ico", "aeko", "echoo", "ekho", "ecco", "ekkho", "ehco", "ayko", "eyko", "aiko", "ecko", "eeko", "ikko"}


_PUNCT = re.compile(r"[!\"#$&'()*+,\-./:;<=>?@\[\\\]^_`{|}~\u0964\u0965]")  # ASCII + danda (matras bachaao)


def norm(text: str) -> list[str]:
    t = _PUNCT.sub(" ", text.translate(DIGITS).lower())
    return [DEV.get(w, w) for w in t.split()]


def _fuzzy_wake(tok: str, wake: str) -> bool:
    import difflib
    return 3 <= len(tok) <= 7 and difflib.SequenceMatcher(None, tok, wake).ratio() >= 0.74 and tok[0] in "eiay"


def strip_wake(text: str, wake_word: str = "echo") -> tuple[bool, str]:
    """Wake word mila? Mila to usse hata ke baaki text do."""
    aliases = WAKE_ALIASES | {wake_word.lower()}
    toks = text.split()
    found = False
    keep = []
    for tok in toks:
        bare = _PUNCT.sub("", tok.lower())
        core = DEV.get(bare, bare)
        if not found and (core in aliases or _fuzzy_wake(core, wake_word)):
            found = True
            continue
        keep.append(tok)
    rest = " ".join(keep).strip(" ,.!?-")
    if found:
        rest = re.sub(r"^(hey|hi|hello|ok|okay|arre|are|oye|suno|sun)\b[\s,]*", "", rest, flags=re.I).strip()
    return found, rest


def _number(words: list[str]):
    for w in words:
        if w.isdigit():
            return int(w)
        if w.endswith("%") and w[:-1].isdigit():
            return int(w[:-1])
        if w in NUM:
            return NUM[w]
    return None


YT_WORDS = {"yt", "youtube", "you", "tube"}
PLAY_VERBS = {"laga", "lagade", "lagado", "lagao", "laga", "chala", "chalao", "chalade", "chalado", "bajao", "play", "baja", "bajade", "dikhao", "dikha", "lagana", "chalana"}
OPEN_VERBS = {"kholo", "khol", "open", "kholna", "kholkar", "kholke", "start", "chalu"}
FIND_VERBS = {"dhundo", "dhoondo", "dhund", "dhundh", "dhoond", "dhundna", "find"}
JOIN = {"aur", "and", "phir", "then", "uske", "baad"}
FILLER = {"karo", "kar", "do", "de", "dena", "please", "plz", "na", "ji", "zara", "jara", "bhai", "yaar", "mujhe", "meri", "mera", "mere",
          "wali", "wala", "waali", "ka", "ki", "ko", "ke", "par", "pe", "per", "uspar", "usper", "us", "isme", "iske", "me", "mein", "se",
          "ek", "kuch", "hai", "ho", "toh", "to", "ab", "abhi", "video", "song", "gana", "ye", "wo", "woh", "jo", "kaam", "bas", "jaldi"}
VOL_RE = re.compile(r"(\d{1,3})\s*(?:%|percent|prati|volume|voice|awaaz|awaz|vol)\b|(?:volume|voice|awaaz|awaz|vol)\s*(?:to|par|pe|per)?\s*(\d{1,3})", re.I)


def _clean(words, drop):
    return [w for w in words if w not in drop and not w.isdigit()]


def parse(text: str, *, scrolling: bool = False, pending: bool = False, routines: set[str] | None = None, has_results: bool = False):
    """Returns tuple ya None (None = LLM ko do)."""
    words = norm(text)
    if not words:
        return None
    joined = " ".join(words)
    n = len(words)
    wset = set(words)

    if pending and n <= 4:
        if wset & NO:
            return ("no",)
        if wset & YES or joined in ("kar do", "kar de", "chalo kar do"):
            return ("yes",)

    if n <= 3 and (wset & STOP or joined in STOP):
        return ("stop",)
    if joined in SLEEP:
        return ("sleep",)
    if joined in WAKE:
        return ("wake",)

    if routines and joined in routines:
        return ("routine", joined)

    # ---- seedhe kaam (bina LLM) ----
    if n <= 16 and not (wset & JOIN):
        if wset & YT_WORDS and wset & (PLAY_VERBS - {"dikhao", "dikha"}):
            vol = None
            m = VOL_RE.search(" ".join(words))
            if m:
                vol = max(0, min(100, int(m.group(1) or m.group(2))))
            body = VOL_RE.sub(" ", " ".join(words)).split()
            q = _clean(body, YT_WORDS | PLAY_VERBS | OPEN_VERBS | FILLER | {"volume", "voice", "awaaz", "awaz", "kholkar", "kholke", "on", "the", "in", "at", "to", "and"})
            if q:
                return ("youtube", " ".join(q), vol)
        if wset & {"time", "baje", "samay"} and wset & {"kya", "kitne", "what", "tell", "batao", "bata"} and n <= 5:
            return ("time",)
        if "number" in wset and has_results:
            num = _number([w for w in words if w != "number"])
            if num and 1 <= num <= 9:
                return ("open_result", num)
        if wset & FIND_VERBS and "search" not in wset:
            q = _clean(words, FIND_VERBS | FILLER | {"file", "files", "folder", "document", "dikhao", "dikha", "bata", "batao", "find", "show"})
            if q and len(q) <= 4:
                return ("find", " ".join(q))
        if n <= 5 and (wset & OPEN_VERBS) and not (wset & YT_WORDS and wset & PLAY_VERBS):
            q = _clean(words, OPEN_VERBS | FILLER)
            if q and len(q) <= 3:
                return ("open", " ".join(q))
        if n <= 3 and wset & {"pause", "resume", "play", "next", "previous", "mute", "unmute", "pichla", "agla"}:
            act = {"pause": "play_pause", "resume": "play_pause", "play": "play_pause", "next": "next", "agla": "next",
                   "previous": "previous", "pichla": "previous", "mute": "mute", "unmute": "mute"}
            return ("media", act[[w for w in words if w in act][0]])
        if wset & {"video", "window", "youtube", "yt"} and wset & {"dikhao", "dikha", "show", "saamne", "lao", "dikhana"} and not (wset & PLAY_VERBS - {"dikhao", "dikha"}) and n <= 6:
            return ("media_window", "show")
        if wset & {"video", "window", "youtube", "yt"} and wset & {"chhupa", "chupa", "hide", "minimize", "hata", "chhupao", "chupao"} and n <= 6:
            return ("media_window", "hide")
        if wset & {"screenshot", "स्क्रीनशॉट"} and n <= 4:
            return ("screenshot",)

    if "volume" in wset and n <= 6:
        num = _number(words)
        if num is not None:
            return ("volume_abs", max(0, min(100, num)))
        if wset & VOL_UP:
            return ("volume_rel", 10)
        if wset & VOL_DOWN:
            return ("volume_rel", -10)
        return None

    if "scroll" in wset and n <= 6:
        direction = "up" if wset & UP else "down"
        return ("scroll", direction, _number(words))

    if ("speed" in wset or scrolling) and n <= 4:
        num = _number(words)
        if "speed" in wset and num is not None:
            return ("speed_abs", max(1, min(10, num)))
        if wset & FASTER:
            return ("speed_rel", 2)
        if wset & SLOWER:
            return ("speed_rel", -2)
    return None
