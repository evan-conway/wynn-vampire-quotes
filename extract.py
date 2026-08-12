#!/usr/bin/env python3
"""Turn the raw Wikiquote season pages into passages.js.

A "passage" is one unbroken run of dialogue: consecutive speaker lines in the
wikitext, which is how Wikiquote records a single exchange. Nothing is filtered
for length and nothing is deduplicated at the line level, because the point of
the exercise is reciting the whole run in order. The one requirement is
MIN_SENTENCES, so every passage can show an anchor and still leave something to
fill in.

Cleanup happens here rather than at runtime: the defects belong to the source,
so they are fixed once in the data instead of in every comparison the app makes.
A character audit runs on each build and warns about anything unexpected.

Source: en.wikiquote.org, "Interview with the Vampire (TV series)/season N",
licensed CC BY-SA. Re-run after refreshing data/raw/*.json.

    python3 extract.py
"""

import json
import re
import unicodedata
from pathlib import Path

RAW = Path("data/raw")
OUT = Path("passages.js")

# A passage needs an anchor phrase plus something left to fill in.
MIN_PHRASES = 2

# Longest phrase we are willing to reveal in one go, in words. Revealing a
# 36-word sentence can hand over most of a short passage. Chosen from the
# corpus: the median sentence is 5 words and p75 is 9, so 12 only touches the
# long tail; below about 10, most of the sentences caught have no internal
# punctuation to break on, so the limit can't be honoured anyway.
PHRASE_LIMIT = 12

# Wikiquote credits the same character under several names.
SPEAKER_ALIASES = {
    "louis de pointe du lac": "Louis",
    "louis": "Louis",
    "lestat de lioncourt": "Lestat",
    "lestat": "Lestat",
    "daniel molloy": "Daniel Molloy",
    "daniel": "Daniel Molloy",
    "molloy": "Daniel Molloy",
    "claudia": "Claudia",
    "armand": "Armand",
    "grace de pointe du lac": "Grace",
    "dr. fareed bhansali": "Fareed",
}

TERMINATOR = re.compile(r"[.!?…]+[\"'”’)]*\s*")

# Internal punctuation a long sentence may be broken at. Whitespace is required
# after the mark, which keeps "1,000" and "9.99" intact.
BREAK = re.compile(r"[,;:—]+\s+|\s+--+\s+")

HEADING = re.compile(r"^===\s*(.*?)\s*===$")
EP_CODE = re.compile(r"\[(\d+\.\d+)\]")
# Any run of apostrophes counts as the bold marker, not exactly three. Editors
# miscount them — one wrote '''' around a speaker name eleven times — and a
# stray apostrophe left behind lands at the front of the dialogue.
SPEAKER_LINE = re.compile(r"^:+'{2,}([^']{1,40}?):?'{2,}\s*:?\s*(.*)$")
CONTINUATION = re.compile(r"^:+\s*(.+)$")

# Close enough to the app's UAX #29 tokeniser for counting words against a limit.
WORD = re.compile(r"[^\W_][\w'-]*", re.UNICODE)

# Wikiquote editors have pasted in characters that *look* like Latin letters but
# aren't. They break tokenising, and a player typing the ordinary letter could
# never match them. Fold them to what they impersonate.
HOMOGLYPHS = str.maketrans(
    {
        "ս": "s",  # U+057D ARMENIAN SMALL LETTER SEH
        "е": "e",  # U+0435 CYRILLIC SMALL LETTER IE
        "і": "i",  # U+0456 CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I
        "о": "o",  # U+043E CYRILLIC SMALL LETTER O
        "’": "'",  # curly apostrophe, for one consistent form
        "“": '"',
        "”": '"',
        "‘": "'",
    }
)

# Anything outside this, other than letters and digits, is suspect in dialogue.
EXPECTED_PUNCTUATION = set(" .,'\"?!:;-—…")


def strip_markup(text: str) -> str:
    """Reduce a wikitext dialogue line to plain spoken words."""
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\{\{[^}]*\}\}", "", text)
    # [[target|shown]] and [[target]]
    text = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)  # bold / italic markers
    # Stage directions: [he laughs] / (beat)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = re.sub(r"\([^)]*\)", " ", text)
    text = text.replace("&nbsp;", " ").replace("&mdash;", "—")
    text = text.replace("&quot;", '"').replace("&amp;", "&")
    text = text.replace("*", "")  # leftover emphasis markers: *both*
    text = text.translate(HOMOGLYPHS)
    # Nested or unbalanced stage directions can leave an orphan bracket behind.
    text = re.sub(r"[\[\]{}<>]", " ", text)
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    # Only whitespace is trimmed. An earlier version also stripped leading and
    # trailing quotation marks, on the theory that Wikiquote wraps whole
    # quotations in them — but it destroyed half the quotation marks in the
    # corpus, including dialogue where one character quotes another.
    return re.sub(r"\s+", " ", text).strip()


def normalize_speaker(name: str) -> str:
    cleaned = strip_markup(name).strip().rstrip(":")
    return SPEAKER_ALIASES.get(cleaned.lower(), cleaned) or "Unknown"


def split_sentences(text: str) -> list:
    """Slice a line at sentence terminators, keeping the punctuation attached.

    Slices are contiguous: joining them reproduces the line exactly.
    """
    parts, last = [], 0
    for match in TERMINATOR.finditer(text):
        end = match.end()
        # A decimal like "9.99" is one word, not a sentence boundary.
        before = text[match.start() - 1 : match.start()]
        after = text[end : end + 1]
        if before.isdigit() and after.isdigit():
            continue
        parts.append(text[last:end])
        last = end
    if last < len(text):
        parts.append(text[last:])
    return parts or [text]


def split_at_middle(text: str):
    """Break at the internal punctuation mark nearest the middle, or None."""
    marks = [(m.start(), m.end()) for m in BREAK.finditer(text)]
    if not marks:
        return None
    middle = len(text) / 2
    _, end = min(marks, key=lambda span: abs((span[0] + span[1]) / 2 - middle))
    left, right = text[:end], text[end:]
    if not left.strip() or not right.strip():
        return None
    return left, right


def split_phrases(text: str) -> list:
    """Break a long sentence down until every piece is within PHRASE_LIMIT.

    Splitting at the most central mark each time keeps the halves balanced,
    rather than shaving one clause off the front repeatedly. A sentence with no
    internal punctuation is left whole — breaking mid-clause would read worse
    than an over-long phrase.
    """
    if len(WORD.findall(text)) <= PHRASE_LIMIT:
        return [text]
    halves = split_at_middle(text)
    if not halves:
        return [text]
    return split_phrases(halves[0]) + split_phrases(halves[1])


def phrases_for(text: str) -> list:
    """The display units of a line: sentences, long ones broken into phrases."""
    return [
        phrase
        for sentence in split_sentences(text)
        for phrase in split_phrases(sentence)
    ]


def parse_season(path: Path):
    wikitext = json.loads(path.read_text())["parse"]["wikitext"]
    episode_code = episode_title = None
    passages, block = [], []

    def flush():
        # Segmentation happens here, not in the browser: passages.js ships the
        # display units ready to render, and there is one implementation of the
        # rules rather than one per language.
        lines = [{"s": speaker, "p": phrases_for(text)} for speaker, text in block]
        if sum(len(line["p"]) for line in lines) >= MIN_PHRASES:
            passages.append(
                {"e": episode_code or "", "n": episode_title or "", "l": lines}
            )
        block.clear()

    for raw_line in wikitext.split("\n"):
        line = raw_line.strip()

        heading = HEADING.match(line)
        if heading:
            flush()
            title = heading.group(1)
            code = EP_CODE.search(title)
            episode_code = code.group(1) if code else None
            episode_title = strip_markup(EP_CODE.sub("", title))
            continue

        if not line:
            flush()
            continue

        match = SPEAKER_LINE.match(line)
        if match:
            text = strip_markup(match.group(2))
            if text:
                block.append((normalize_speaker(match.group(1)), text))
            continue

        # A ':' line with no speaker continues whoever spoke last.
        cont = CONTINUATION.match(line)
        if cont and block:
            text = strip_markup(cont.group(1))
            if text:
                speaker, previous = block[-1]
                block[-1] = (speaker, f"{previous} {text}")
            continue

        flush()

    flush()
    return passages


def line_text(line: dict) -> str:
    """The phrases of a line rejoined — exactly the original line."""
    return "".join(line["p"])


def audit_leftovers(passages) -> list:
    """Lines that open with stray punctuation, which means markup leaked through.

    Dialogue starts with a word, a quote or an ellipsis. Anything else — a
    colon, a lone apostrophe — is a sign the speaker pattern didn't consume all
    of its markup, as happened with mismatched bold markers.
    """
    return [
        (p["e"], line["s"], line_text(line)[:24])
        for p in passages
        for line in p["l"]
        if re.match(r"^[:;,)\]}]|^'[^\w]", line_text(line))
    ]


def audit_characters(passages) -> dict:
    """Anything that isn't a Latin letter, a digit, or expected punctuation."""
    suspect = {}
    for passage in passages:
        for line in passage["l"]:
            for ch in line_text(line):
                if ch.isalnum():
                    if not unicodedata.name(ch, "").startswith(("LATIN", "DIGIT")):
                        suspect[ch] = suspect.get(ch, 0) + 1
                elif ch not in EXPECTED_PUNCTUATION:
                    suspect[ch] = suspect.get(ch, 0) + 1
    return suspect


def main():
    passages, seen = [], set()
    for path in sorted(RAW.glob("season*.json")):
        found = parse_season(path)
        kept = 0
        for p in found:
            key = re.sub(r"[^a-z0-9]", "", "".join(line_text(x) for x in p["l"]).lower())
            if key in seen:
                continue
            seen.add(key)
            passages.append(p)
            kept += 1
        lines = sum(len(p["l"]) for p in found)
        print(f"{path.name}: {len(found)} passages ({lines} lines), {kept} kept")

    body = ",\n".join(
        "  " + json.dumps(p, ensure_ascii=False, sort_keys=True) for p in passages
    )
    OUT.write_text(
        "// Generated by extract.py — do not edit by hand.\n"
        "// Quotes from English Wikiquote, licensed CC BY-SA 4.0.\n"
        "// Interview with the Vampire (TV series) is (c) AMC.\n\n"
        f"const PASSAGES = [\n{body}\n];\n",
        encoding="utf-8",
    )

    # Surface anything unexpected, so a future re-run with new episodes flags
    # oddities instead of quietly shipping them.
    leftovers = audit_leftovers(passages)
    if leftovers:
        print("\n  WARNING — lines starting with stray punctuation, which"
              " suggests markup leaked through:")
        for episode, speaker, start in leftovers[:10]:
            print(f"    {episode} {speaker}: {start!r}")

    suspect = audit_characters(passages)
    if suspect:
        print("\n  WARNING — unexpected characters (add to HOMOGLYPHS or the")
        print("  expected punctuation set in extract.py):")
        for ch, count in sorted(suspect.items(), key=lambda x: -x[1]):
            print(f"    U+{ord(ch):04X} {unicodedata.name(ch, '?'):<40} x{count}")

    def median(xs):
        return xs[len(xs) // 2] if xs else 0

    lines = sorted(len(p["l"]) for p in passages)
    words = sorted(sum(len(line_text(x).split()) for x in p["l"]) for p in passages)
    counts = sorted(sum(len(x["p"]) for x in p["l"]) for p in passages)
    phrase_words = sorted(
        len(WORD.findall(phrase))
        for p in passages
        for line in p["l"]
        for phrase in line["p"]
    )
    over = [n for n in phrase_words if n > PHRASE_LIMIT]

    print(f"\nwrote {OUT} — {len(passages)} passages")
    print(f"  lines:   median {median(lines)}, max {lines[-1]}")
    print(f"  words:   median {median(words)}, max {words[-1]}")
    print(f"  phrases: median {median(counts)}, max {counts[-1]}")
    print(
        f"  phrase length: median {median(phrase_words)}, max {phrase_words[-1]}"
        f" — {len(over)} over the {PHRASE_LIMIT}-word limit"
        " (no internal punctuation to break on)"
    )


if __name__ == "__main__":
    main()
