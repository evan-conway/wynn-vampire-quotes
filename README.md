# wynn-vampire-quotes

A quote-recall page for *Interview with the Vampire* (AMC). One sentence of a
dialogue exchange is shown as an anchor; every other word is a blank to be typed
from memory. Words turn gold as they land, and a sentence collapses into prose
once all of its words are filled.

Static HTML, CSS and JavaScript. No build step, no dependencies, no server.

## Running it

Open `index.html` in a browser. That's it — it works from `file://` as well as
over HTTP.

## Layout

| Path | What it is |
| --- | --- |
| `index.html` | The page |
| `styles.css` | Theme and layout |
| `app.js` | Tokenising, matching, reveals, the passage deck |
| `passages.js` | **Generated.** The quote data. Don't hand-edit |
| `extract.py` | Builds `passages.js` from `data/raw/` |
| `data/raw/` | Wikitext pulled from the Wikiquote API |

## How it works

A **passage** is one unbroken run of dialogue. `extract.py` reconstructs those
from the Wikiquote wikitext, keeping speaker attribution and episode metadata,
and requires at least two sentences so there is always an anchor plus something
left to fill.

At runtime, word boundaries come from `Intl.Segmenter` (Unicode Annex #29)
rather than a hand-rolled regex, so contractions and grouped numbers stay whole
while dashes and quotation marks stay outside the blanks. Answer matching
ignores case, accents and punctuation, but is otherwise exact — a fuzzy match
would lock a blank while the word was still half-typed.

Passages are dealt from a shuffled deck held in `localStorage`, so none repeats
until all have been seen, and progress survives closing the tab. Adding `#12` to
the URL pins a specific passage, which is handy for bookmarking or linking.

## Regenerating the data

```sh
python3 extract.py
```

Reads `data/raw/season*.json` and rewrites `passages.js`. Python 3, no packages
required.

To refresh the source first:

```sh
for s in 1 2 3; do
  curl -sS -G "https://en.wikiquote.org/w/api.php" \
    --data-urlencode "action=parse" \
    --data-urlencode "page=Interview with the Vampire (TV series)/season $s" \
    --data-urlencode "prop=wikitext" \
    --data-urlencode "formatversion=2" \
    --data-urlencode "format=json" \
    -o "data/raw/season$s.json"
done
```

`extract.py` cleans the source rather than defending against it at runtime: it
folds homoglyphs (editors have pasted Cyrillic and Armenian characters that look
like Latin letters, which would be impossible to type), strips leftover markup,
and normalises quote characters. It also audits the character set on every build
and warns about anything unexpected, so new episodes surface oddities instead of
shipping them quietly.

Note that changing the number of passages invalidates any saved deck order, so
progress resets once after a regeneration that adds or removes passages.

## Coverage

Wikiquote's per-episode coverage is uneven — a couple of episodes are
transcribed in depth while others are thin or absent. Adding sources means
dropping more files into `data/raw/` and teaching `extract.py` to parse them;
nothing in the app needs to change.

## Deploying

GitHub Pages serves this directly: Settings → Pages → *Deploy from a branch*,
branch `main`, folder `/ (root)`.

For a custom subdomain, add a `CNAME` file at the repo root containing just the
hostname, and point a DNS `CNAME` record at `<username>.github.io`.

## Licensing

Two different things live in this repo.

**The code** — `index.html`, `styles.css`, `app.js`, `extract.py` — is MIT
licensed. See `LICENSE`.

**The quote data** — `passages.js` and `data/raw/` — is derived from
[English Wikiquote](https://en.wikiquote.org/wiki/Interview_with_the_Vampire_(TV_series))
and remains under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
Reuse it under those terms, with attribution. The page footer carries that
attribution for visitors.

The underlying dialogue is © AMC. This is a non-commercial fan project and is
not affiliated with or endorsed by AMC.
