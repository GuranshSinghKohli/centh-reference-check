"""Read names from the letters a reference spelled. No model is involved, so a misheard name cannot slip in."""

from __future__ import annotations

import re

ASK_REFERENCE_NAME = re.compile(r"spell your (first and last |full )?name", re.I)
ASK_ORGANIZATION = re.compile(r"spell the name of the (organization|organisation|hospital|facility|company)", re.I)
ASK_SAY_NAME = re.compile(r"\b(tell me|say|what is|what's|may i have) your (full )?name", re.I)
ASK_SAY_ORGANIZATION = re.compile(r"\b(what is|what's) the name of the (organization|organisation|hospital|facility|company)", re.I)
GREETING = re.compile(r"may i speak with", re.I)
IDENTITY_ASKS = (ASK_REFERENCE_NAME, ASK_ORGANIZATION, ASK_SAY_NAME, ASK_SAY_ORGANIZATION)
AFFIRM = re.compile(r"\b(yes|yeah|yep|yup|sure|correct|right|exactly|perfect|uh-huh|mm-hmm|that's it|you got it)\b", re.I)
DENY = re.compile(r"^\W*(no|nope|not quite|actually)\b", re.I)

# Letter names a transcriber may write out. Ambiguous ones ("you", "are", "see") only count next to other letters.
LETTER_WORDS = {
    "bee": "b", "cee": "c", "dee": "d", "gee": "g", "jay": "j", "kay": "k", "el": "l", "em": "m", "en": "n",
    "pee": "p", "cue": "q", "ess": "s", "tee": "t", "vee": "v", "ex": "x", "zee": "z", "zed": "z", "aitch": "h",
    "you": "u", "are": "r", "see": "c", "why": "y", "oh": "o",
}
AMBIGUOUS = {"you", "are", "see", "why", "oh"}
SEPARATORS = {"space", "hyphen", "dash", "apostrophe"}


def _tokens(text: str) -> list[str]:
    # "D-A-N-A" is one spelled word; "d." is the letter d.
    out = []
    for raw in re.findall(r"[A-Za-z][A-Za-z'\-\.]*", text):
        token = raw.strip(".").lower()
        if re.fullmatch(r"([a-z]\.?-?)+", token) and all(len(part) == 1 for part in re.split(r"[-.]", token) if part):
            parts = [part for part in re.split(r"[-.]", token) if part]
            out.append("-".join(parts) if len(parts) > 1 else parts[0])
        else:
            out.append(token)
    return out


def _words_from_letters(text: str) -> list[str]:
    """Group spelled letters into words. Anything that is not a letter ends the current word."""
    # "D A N A, C O L E": commas between runs of letters are word breaks. "D, A, N, A" spells one word.
    chunks = [chunk for chunk in text.split(",") if chunk.strip()]
    if len(chunks) > 1 and all(sum(len(token) == 1 for token in _tokens(chunk)) >= 2 for chunk in chunks):
        return [word for chunk in chunks for word in _words_from_letters(chunk)]
    tokens = _tokens(text)
    words: list[str] = []
    current = ""
    i = 0

    def is_letter(index: int) -> bool:
        if not 0 <= index < len(tokens):
            return False
        token = tokens[index]
        return len(token) == 1 or (token in LETTER_WORDS and token not in AMBIGUOUS) or token in {"double", "triple"}

    def close() -> None:
        nonlocal current
        if len(current.replace("-", "").replace("'", "")) >= 2:
            words.append(current)
        current = ""

    while i < len(tokens):
        token = tokens[i]
        if "-" in token and all(len(part) == 1 for part in token.split("-")):
            close()
            current = token.replace("-", "")
            close()
        elif token in {"double", "triple"} and i + 1 < len(tokens) and len(tokens[i + 1]) == 1:
            current += tokens[i + 1] * (2 if token == "double" else 3)
            i += 1
        elif len(token) == 1 and i + 2 < len(tokens) and tokens[i + 1] == token and tokens[i + 2] in {"for", "like", "as"}:
            # "c, c for cat" says the letter c once, then explains it.
            pass
        elif len(token) == 1 or token in LETTER_WORDS and (token not in AMBIGUOUS or is_letter(i - 1) or is_letter(i + 1)):
            current += LETTER_WORDS.get(token, token)
            # "D as in David", "D for David", "D like David"
            if i + 2 < len(tokens) and tokens[i + 1] == "as" and tokens[i + 2] == "in":
                i += 3
            elif i + 1 < len(tokens) and tokens[i + 1] in {"for", "like"} and i + 2 < len(tokens) and len(tokens[i + 2]) > 1:
                i += 2
        elif token in {"hyphen", "dash"} and current:
            current += "-"
        elif token == "apostrophe" and current:
            current += "'"
        else:
            close()
        i += 1
    close()
    return words


def _title(word: str) -> str:
    return re.sub(r"(^|[-'])([a-z])", lambda m: m.group(1) + m.group(2).upper(), word.lower()).replace("'S", "'s")


def _letters(value: str | None) -> str:
    return re.sub(r"[^a-z]", "", (value or "").lower())


def letters_to_name(text: str, record: str | None = None) -> str | None:
    """The name the letters spell. A spelling of the record's letters returns the record as written."""
    words = _words_from_letters(text)
    if not words:
        return None
    joined = "".join(words)
    if record and _letters(joined) == _letters(record):
        return record
    if len(words) == 1 and record:
        lengths = [len(_letters(part)) for part in record.split()]
        if len(lengths) > 1 and sum(lengths) == len(words[0]):
            pieces, start = [], 0
            for length in lengths:
                pieces.append(words[0][start : start + length])
                start += length
            words = pieces
    return " ".join(_title(word) for word in words)


def _spelled_form(name: str) -> str:
    return " ".join("-".join(letter.upper() for letter in word if letter.isalpha()) for word in name.split())


def _replace_closest(name: str, words: list[str]) -> str:
    """A partial correction ("No, it's C H R I S") replaces the word it sounds closest to, not always the last one."""
    parts = name.split()
    for word in words:
        if len(word.replace("-", "")) < 3:
            continue
        index = min(range(len(parts)), key=lambda i: _edit_distance(_confused(word), _confused(parts[i])))
        parts[index] = word
    return " ".join(_title(part) for part in parts)


def _answer(transcript: list[dict], ask: re.Pattern, record: str | None) -> tuple[str | None, bool, list[str]]:
    """Letters from the reference's reply to the ask, with any correction after the read-back.

    Also returns every spelling the reference agreed to, including an agent read-back they said yes to.
    """
    start = next((i for i, line in enumerate(transcript) if line["speaker"] == "agent" and ask.search(line["text"])), None)
    if start is None:
        return None, False, []
    turns: list[tuple[str, str]] = []
    for line in transcript[start + 1 :]:
        if line["speaker"] == "agent" and any(pattern.search(line["text"]) for pattern in IDENTITY_ASKS):
            break
        if turns and turns[-1][0] == line["speaker"]:
            turns[-1] = (line["speaker"], turns[-1][1] + " " + line["text"])
        else:
            turns.append((line["speaker"], line["text"]))
    name = None
    confirmed = False
    agreed: list[str] = []
    # Turns alternate: reference spells, agent reads back, reference confirms or corrects.
    for index, (speaker, text) in enumerate(turns[:12]):
        if speaker != "reference":
            continue
        after_read_back = name is not None and index > 0 and turns[index - 1][0] == "agent"
        agrees = after_read_back and bool(AFFIRM.search(text)) and not DENY.search(text)
        if agrees:
            read_back = _words_from_letters(turns[index - 1][1])
            if read_back:
                agreed.append(letters_to_name(" ".join(read_back), record) if len(read_back) >= len(name.split()) else _replace_closest(name, read_back))
        words = _words_from_letters(text)
        if not words:
            # "It's Mercy General" before the letters, or "No, I'll repeat it": the spelling is still to come.
            if not agrees and (name is None or DENY.search(text)):
                continue
            confirmed = agrees
            break
        spelled = letters_to_name(text, record)
        if after_read_back and len(words) < len(name.split()) and len(_letters(spelled)) < len(_letters(name)):
            spelled = _replace_closest(name, words)
        if agrees and _letters(spelled) == _letters(name):
            confirmed = True
            break
        name, confirmed = spelled, False
    if confirmed and name:
        agreed.append(name)
    return name, confirmed, agreed


def _edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1]


def close_to_records(spelled: str, record: str) -> bool:
    """A typo (one edit per five letters, at least one) or the listing inside a longer spelling, or the reverse."""
    a, b = _letters(spelled), _letters(record)
    if not a or not b:
        return False
    shorter, longer = sorted((a, b), key=len)
    if len(shorter) >= 4 and shorter in longer:
        return True
    return _edit_distance(a, b) <= max(1, len(b) // 5)


# Letters a phone line and a transcriber confuse: B/C/D/E/G/P/T/V/Z, M/N, F/S, I/Y, A/J/K.
CONFUSABLE = {letter: group[0] for group in ("BCDEGPTVZ", "MN", "FS", "IY", "AJK") for letter in group}


def _confused(value: str) -> str:
    return "".join(CONFUSABLE.get(letter, letter) for letter in _letters(value).upper())


def close_letters(spelled: str, record: str) -> bool:
    """Equal once confusable letters are folded together, allowing one more slip per five letters."""
    a, b = _confused(spelled), _confused(record)
    if not a or not b:
        return False
    return a == b or _edit_distance(a, b) <= max(1, len(b) // 5)


def _clearly_differs(spelled: str, record: str) -> bool:
    return _edit_distance(_confused(spelled), _confused(record)) > len(_letters(record)) // 3


STOP_WORDS = {
    "yes", "yeah", "yep", "this", "is", "it's", "its", "i", "i'm", "im", "am", "speaking", "my", "name", "names", "first",
    "last", "full", "the", "a", "an", "sure", "of", "and", "that", "that's", "it", "called", "at", "we", "worked", "work",
    "together", "hi", "hello", "which", "so", "um", "uh", "well", "oh", "correct", "right", "here", "me", "you", "there",
    "no", "not", "for", "okay", "ok", "she", "he", "they", "was", "were", "space", "spell", "spelled", "by", "with",
}


def _spoken_words(text: str) -> list[str]:
    return [word for word in re.findall(r"[a-z][a-z']+", text.lower()) if word not in STOP_WORDS and word not in LETTER_WORDS]


def _sounds_alike(said: str, listed: str) -> bool:
    from metaphone import doublemetaphone

    if said == listed or _edit_distance(said, listed) <= max(1, len(listed) // 4):
        return True
    heard = {code for code in doublemetaphone(said) if code}
    wanted = {code for code in doublemetaphone(listed) if code}
    if heard & wanted:
        return True
    # "Kolts" for "Cole": one code extends the other.
    return any(len(short) >= 2 and long.startswith(short) for a in heard for b in wanted for short, long in ((a, b), (b, a)))


def spoken_match(text: str, record: str, *, letters: bool = True) -> str | None:
    """match when every word of the listing is heard (phonetically or with a small slip), said or spelled out in passing;
    differ only when a word they said sounds like no part of the listing; None when the answer is only partial."""
    words = _spoken_words(text)
    # A deliberate spelling (the reply to "could you spell") is judged letter by letter elsewhere, never by sound.
    spelled = [word.replace("-", "") for word in _words_from_letters(text)] if letters else []
    if not words and not spelled:
        return None
    listed = [_letters(part) for part in record.split() if _letters(part)]
    heard = words + spelled
    if all(any(_sounds_alike(word, part) for word in heard) for part in listed):
        return "match"
    # "My name is Chris c h r I s h a l e e": the letters run the whole name together.
    if spelled and close_letters("".join(spelled), record):
        return "match"
    if any(not any(_sounds_alike(word, part) for part in listed) for word in words):
        return "differ"
    return None


def _replies(transcript: list[dict], pattern: re.Pattern, *, first_only: bool = False) -> list[str]:
    """What the reference said right after each agent line matching the pattern."""
    replies = []
    for index, line in enumerate(transcript):
        if line["speaker"] != "agent" or not pattern.search(line["text"]):
            continue
        said = []
        for later in transcript[index + 1 :]:
            if later["speaker"] == "agent":
                if said:
                    break
                continue
            said.append(later["text"])
        if said:
            replies.append(" ".join(said))
            if first_only:
                break
    return replies


def _identity_item(transcript: list[dict], spell_ask: re.Pattern, say_ask: re.Pattern, record: str | None, *, greeting: bool) -> dict:
    said = _replies(transcript, say_ask)
    # Names heard anywhere they were offered: the greeting ("Yes, this is Dana Cole") or before the letters ("It's Mercy General, M E R C Y").
    heard = [(text, True) for text in said + (_replies(transcript, GREETING, first_only=True) if greeting else [])]
    heard += [(text, False) for text in _replies(transcript, spell_ask, first_only=True)]
    spoken = None
    if record:
        if any(spoken_match(text, record, letters=letters) == "match" for text, letters in heard):
            spoken = "match"
        elif any(spoken_match(text, record) == "differ" for text in said):
            spoken = "differ"
    name, confirmed, agreed = _answer(transcript, spell_ask, record)
    if spoken == "match":
        return {"value": record, "spelled": _spelled_form(name) if name else None, "source": "spoken_matches_records", "status": "confirmed"}
    if name is None:
        return {"value": record or None, "spelled": None, "source": "records" if record else None, "status": "unconfirmed"}
    exact = bool(record) and _letters(name) == _letters(record)
    close = not exact and bool(record) and any(close_to_records(item, record) or close_letters(item, record) for item in [name, *agreed])
    if exact or close:
        return {
            "value": record,
            "spelled": _spelled_form(name),
            "source": "spelled_matches_records" if exact else "spelled_close_to_records",
            "status": "confirmed",
        }
    if not record:
        status = "confirmed" if confirmed else "unconfirmed"
    else:
        # A mismatch needs the spelling they agreed to, and what they said if they said anything, to clearly differ.
        status = "mismatch" if confirmed and all(_clearly_differs(item, record) for item in [name, *agreed]) else "unconfirmed"
    return {"value": name, "spelled": _spelled_form(name), "source": "spelled", "status": status}


def verify_identity(transcript: list[dict], *, reference_name: str | None, organization: str | None) -> dict:
    return {
        "reference_name": _identity_item(transcript, ASK_REFERENCE_NAME, ASK_SAY_NAME, reference_name, greeting=True),
        "organization": _identity_item(transcript, ASK_ORGANIZATION, ASK_SAY_ORGANIZATION, organization, greeting=False),
    }
