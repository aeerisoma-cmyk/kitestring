# kitestring

Keep an AI answer tied to the text it came from.

A model summarises a document and slips in one number that is not in it, or a
quote with two words changed. You would have to re-read the whole source to
catch it. kitestring does that read for you: it pulls every checkable claim out
of the draft and looks for it in the source.

Checkable claims are numbers, quoted phrases and names. Anything that does not
appear in the source is printed with the sentence it came from, so you can fix
it in one pass.

No model, no API key, no network. One file, Python standard library only.

```
TETHER SCORE   71  [#################.......]  5 of 7 checkable claims found in the source

NO SUPPORT IN SOURCE (2)
  number  '71'
          in: Average handling time dropped to 71 seconds per parcel.
  quote   'returns processing is the biggest cost in the chain'
          in: The briefing says that "returns processing is the biggest cost in the chain".
```

## Install

Python 3.9 or newer. There is nothing to install:

```bash
curl -O https://raw.githubusercontent.com/aeerisoma-cmyk/kitestring/main/kitestring.py
chmod +x kitestring.py
```

Or clone it and run it in place:

```bash
git clone https://github.com/aeerisoma-cmyk/kitestring.git
cd kitestring
./kitestring.py --version
```

## Use

```bash
kitestring.py DRAFT -s SOURCE [-s MORE_SOURCES...] [options]
```

`DRAFT` is what the model wrote. Each `-s` is a document it was supposed to be
working from. Pass `-` as the draft to read it from stdin, so you can pipe:

```bash
pbpaste | kitestring.py - -s contract.txt
```

Options:

| Flag | What it does |
| --- | --- |
| `--json` | full report as JSON: score, counts, every claim with its verdict |
| `--fail-under N` | exit 1 when the score is below N (use 80 in a pipeline) |
| `--quiet` | print only the score, for scripts |
| `--no-colour` | never use terminal colours (also honours `NO_COLOR`) |
| `--version` | print the version |

Exit codes: `0` fine, `1` score below `--fail-under`, `2` a file could not be
read.

## Worked example

Two files, a briefing and an AI summary of it that got two things wrong.

`briefing.txt`:

```
Quarterly operations briefing, prepared 4 June 2026.

Warehouse throughput rose from 1,850 parcels a day in January to 2,310 in May.
The night shift, run by Northgate Logistics, handled 38% of all volume.
Average handling time fell to 94 seconds per parcel. The report notes that
"returns processing remains the slowest part of the chain". Staff turnover was
11% for the quarter, down from 17% a year earlier.
```

`summary.txt`:

```
Warehouse throughput climbed from 1,850 parcels a day to 2,310 by May. The night
shift, operated by Northgate Logistics, handled 38% of volume. Average handling
time dropped to 71 seconds per parcel. The briefing says that "returns
processing is the biggest cost in the chain". Staff turnover fell to 11%.
```

Run it:

```bash
$ python3 kitestring.py summary.txt -s briefing.txt
kitestring 1.0.0
draft: summary.txt (50 words)   source: briefing.txt (68 words)

TETHER SCORE   71  [#################.......]  5 of 7 checkable claims found in the source

NO SUPPORT IN SOURCE (2)
  number  '71'
          in: Average handling time dropped to 71 seconds per parcel.
  quote   'returns processing is the biggest cost in the chain'
          in: The briefing says that "returns processing is the biggest cost in the chain".
```

Both problems are real: the briefing says 94 seconds, not 71, and the quote was
rewritten. The five claims that do check out (1,850, 2,310, 38%, Northgate
Logistics, 11%) are not printed, so the list stays short.

The same run as JSON, cut down:

```bash
$ python3 kitestring.py summary.txt -s briefing.txt --json | head -20
{
  "kitestring_version": "1.0.0",
  "draft": { "name": "summary.txt", "words": 50 },
  "sources": [ { "name": "briefing.txt", "words": 68 } ],
  "score": 71,
  "counts": { "claims": 7, "supported": 5, "weak": 0, "missing": 2 },
  ...
```

And in a pipeline, where the score decides whether the draft is allowed through:

```bash
$ python3 kitestring.py summary.txt -s briefing.txt --fail-under 80
...
$ echo $?
1
```

## How the score works

Every claim is one of three things:

- **supported**: it is in the source. Numbers compare by value, so `1,200` and
  `1200` match, and `42%` matches `42 percent`.
- **partial**: the pieces are there but not as claimed. A name whose words all
  appear in the source but never as that phrase, a quote that is 75% of the
  source wording, or a percentage claim where the source has the bare number.
- **missing**: nothing in the source matches.

The tether score is `(supported + 0.5 * partial) / total claims`, as a
percentage. A draft with no numbers, quotes or names scores 100 and says so:
there was nothing to check.

## What it does not do

kitestring is a rule-based checker, so it is fast, private and free, and it is
also narrow. It reads literal claims. A paraphrase that drops all the numbers
and names cannot be checked this way. A claim that is true of the world but not
in the source is still flagged, because the point is whether the draft is
faithful to *this* document. Treat it as a cheap first pass over model output,
not as a fact checker for the world.

## Tests

```bash
python3 -m unittest -v
```

19 tests covering number formats, quote matching, name extraction, scoring and
the CLI.

## Licence

MIT. See [LICENSE](LICENSE).
