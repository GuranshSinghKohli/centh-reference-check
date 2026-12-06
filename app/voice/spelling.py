"""Read names from the letters a reference spelled. No model is involved, so a misheard name cannot slip in."""

from __future__ import annotations

import re

ASK_REFERENCE_NAME = re.compile(r"spell your (first and last |full )?name", re.I)
ASK_ORGANIZATION = re.compile(r"spell the name of the (organization|organisation|hospital|facility|company)", re.I)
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


def _answer(transcript: list[dict], ask: re.Pattern, record: str | None) -> tuple[str | None, bool]:
    """Letters from the reference's reply to the ask, with any correction after the read-back."""
    start = next((i for i, line in enumerate(transcript) if line["speaker"] == "agent" and ask.search(line["text"])), None)
    if start is None:
        return None, False
    turns: list[tuple[str, str]] = []
    for line in transcript[start + 1 :]:
        if line["speaker"] == "agent" and (ASK_REFERENCE_NAME.search(line["text"]) or ASK_ORGANIZATION.search(line["text"])):
            break
        if turns and turns[-1][0] == line["speaker"]:
            turns[-1] = (line["speaker"], turns[-1][1] + " " + line["text"])
        else:
            turns.append((line["speaker"], line["text"]))
    name = None
    confirmed = False
    # Turns alternate: reference spells, agent reads back, reference confirms or corrects.
    for index, (speaker, text) in enumerate(turns[:10]):
        if speaker != "reference":
            continue
        after_read_back = name is not None and index > 0 and turns[index - 1][0] == "agent"
        agrees = after_read_back and bool(AFFIRM.search(text)) and not DENY.search(text)
        words = _words_from_letters(text)
        if not words:
            # "It's Mercy General" before the letters, or "No, I'll repeat it": the spelling is still to come.
            if not agrees and (name is None or DENY.search(text)):
                continue
            confirmed = agrees
            break
        spelled = letters_to_name(text, record)
        if after_read_back and len(words) < len(name.split()) and len(_letters(spelled)) < len(_letters(name)):
            # "No, the last name is C O L E" replaces the last word only.
            kept = " ".join(name.split()[: len(name.split()) - len(words)])
            spelled = letters_to_name(f"{_spelled_form(kept)} {text}", record)
        if agrees and _letters(spelled) == _letters(name):
            confirmed = True
            break
        name, confirmed = spelled, False
    return name, confirmed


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


def _identity_item(transcript: list[dict], ask: re.Pattern, record: str | None) -> dict:
    name, confirmed = _answer(transcript, ask, record)
    if name is None:
        return {"value": record or None, "spelled": None, "source": "records" if record else None, "status": "unconfirmed"}
    exact = bool(record) and _letters(name) == _letters(record)
    close = not exact and bool(record) and close_to_records(name, record)
    if exact or close:
        return {
            "value": record,
            "spelled": _spelled_form(name),
            "source": "spelled_matches_records" if exact else "spelled_close_to_records",
            "status": "confirmed",
        }
    return {
        "value": name,
        "spelled": _spelled_form(name),
        "source": "spelled",
        "status": "mismatch" if confirmed and record else "confirmed" if confirmed else "unconfirmed",
    }


def verify_identity(transcript: list[dict], *, reference_name: str | None, organization: str | None) -> dict:
    return {
        "reference_name": _identity_item(transcript, ASK_REFERENCE_NAME, reference_name),
        "organization": _identity_item(transcript, ASK_ORGANIZATION, organization),
    }
