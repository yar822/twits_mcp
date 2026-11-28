# Word-overlap deduplication

## Current version: v1.3.1, modest formatting cleanup

Use `python -m twits_mcp.overlap_dedup_v13`. Its default remains **80% word
overlap, two hours and conservative English noun plurals**. It also decodes HTML
entities, removes zero-width spaces/BOM, canonicalizes `&` to `and`, removes
anchored `BREAKING:`/`JUST IN:`/`ICYMI:` wrappers and recognizes publisher suffixes
without a preceding space. Original source text is always preserved.

Articles, possessives, negation, modality, time/direction words and financial
signs are retained. Existing source/asset partitioning, retained-only references,
tie-breaks, number/correction/negation and short-text safeguards remain.

```powershell
.venv/Scripts/python.exe -m twits_mcp.overlap_dedup_v13 `
  --input research/dedup/word_overlap_validation_20261104_v1/inputs/marketfeed.jsonl `
  --output outputs/marketfeed_formatted_new
```

RapidFuzz 3.14.6 is an optional scorer, installed with the `dedup` project extra
(`uv sync --extra dedup`) or `uv pip install --python .venv/Scripts/python.exe
rapidfuzz==3.14.6`. It is not imported for the overlap scorer.

```powershell
.venv/Scripts/python.exe -m twits_mcp.overlap_dedup_v13 `
  --input research/dedup/word_overlap_validation_20261104_v1/inputs/marketfeed.jsonl `
  --output outputs/marketfeed_rapidfuzz95_new --scorer rapidfuzz --threshold .95
```

Always choose a RapidFuzz cutoff explicitly: its `token_set_ratio` score is not
the same metric as word-count overlap. The same CLI fraction scale is used, so
`.95` means RapidFuzz score95. The generic CLI threshold default is still `.8`;
it is intended for the default overlap scorer, not as an automatic calibration.
Only exact shared words are used for candidate retrieval inside the time window;
the optional scorer refines those candidates, not every possible character pair.

For RapidFuzz, v1.3.1 preserves literal word-count containment in the under-12-token
guard and checks repeated numeric counts as well as numeric sets. This prevents
a new actual figure from being hidden just because the old figure remains as a
previous/forecast value. It does not infer economic indicators or event identity.
Full runtimes include the pinned RapidFuzz package, metadata/license and platform
Python version when that scorer is used. Both prior normalizers and all prior
run outputs remain available.

## Historical v1.2.1: plurals, 80%, two hours

The earlier selected `python -m twits_mcp.overlap_dedup_v12` defaults to
**80% similarity, 120 minutes and English noun plural normalization**.
The original v1.1 module below remains unchanged for historical comparisons.

```powershell
.venv/Scripts/python.exe -m twits_mcp.overlap_dedup_v12 `
  --input research/dedup/word_overlap_validation_20261104_v1/inputs/marketfeed.jsonl `
  --output outputs/marketfeed_plurals_new
```

The dictionary-backed normalizer converts forms such as `prices → price`,
`tariffs → tariff`, `companies → company`, `analyses → analysis` and
`children → child`. It preserves known singular noun lemmas (`gas`, `news`,
`analysis`), explicit ticker/tag identifiers, unknown words and ambiguous
candidates. Some forms, including `rates` and `stocks`, remain literal because
they are also dictionary noun lemmas. This is conservative English normalization,
not a claim that every plural in every language is singularized.

The frozen lexicon is derived from Princeton WordNet 3.0 noun lemmas and noun
exceptions, with a hash pin and its original license in the package. No runtime
download, model, synonym mapping or asset/event dictionary is used. There is no
POS tagging: a form such as `reports` can normalize in noun or verb use. Past
tense such as `rose` is not changed to `rise`.

Existing refined safeguards remain, including full containment for texts shorter
than 12 tokens. A new fragment safeguard requires identical token counts when
the shorter message has fewer than four tokens, so an `AT CLOSE` wrapper cannot
suppress a complete market-close headline. Use `--no-plurals` to isolate the
effect of noun normalization with the same safeguards.
Each new output freezes the script, noun helper, dictionary and license under
`runtime/twits_mcp/`. To replay that runtime, put its `runtime` folder on
`PYTHONPATH` and run `python -m twits_mcp.overlap_dedup_v12` with new output paths.

This choice applies to the standalone deduplication script. It does not change
MCP readers, LLM workflows or the legacy exact-copy filter.

## Historical v1.1 usage and algorithm

`python -m twits_mcp.overlap_dedup` is a standalone offline filter for any asset
or source. It makes no model calls and does not change the database, saved
judgments, MCP readers or the existing 48-hour exact-copy preparation helper.

Input is UTF-8 JSONL, one original message per line:

```json
{"source_id":"marketfeed:123","publication_time":"2026-01-01T12:00:00Z","text":"Original message"}
```

All other input fields survive unchanged. An optional `asset` field partitions
comparisons; the filter never infers an asset or event. Messages from different
sources are always isolated. For the full marketfeed validation there is no asset
partition: all messages in that source are eligible for comparison.

```powershell
.venv/Scripts/python.exe -m twits_mcp.overlap_dedup `
  --input research/dedup/word_overlap_validation_20261104_v1/inputs/background.jsonl `
  --output outputs/background_overlap_new `
  --window-minutes 60 --threshold 0.9
```

The output directory must be new. Files:

- `kept.jsonl`: retained originals, oldest first.
- `skipped.jsonl`: skipped originals plus earlier retained ID/text, score and time gap.
- `review.jsonl`: best-overlap review candidate per message when score >=0.75,
  including any veto. This candidate is diagnostic; `duplicate_of` in skipped.jsonl
  is the authoritative chosen match, which can differ when another candidate passes.
- `summary.json` and `frozen_script.py`: parameters, counts, timings and input/code hashes.

## Exact rule

Normalize Unicode/case/whitespace/punctuation, US/U.S. formatting, common
publisher suffixes, per-ounce/oz and percent/% formatting. Normalize numeric
thousands separators and trailing decimal zeroes. Preserve signs, currency and
percent markers. Date/version-like tokens remain literal when not decimals.
There is no stemming, synonym replacement, keyword/event classification or LLM.

Token counts include repeated words and numbers:

`score = sum(min(countA[token], countB[token])) / min(totalA, totalB)`

An identical message or full shorter-text containment scores 1.0, even when
the longer message adds details. Token order does not affect the score.

Process chronological UTC order with numeric ID tie-breaks. A candidate must
be from a retained message in the same partition, no more than 60 minutes
earlier (inclusive). At score >=0.90, skip the later message. Among passing
matches choose the highest score, then the earliest retained message. Skipped
messages do not anchor future matches or extend the window. Empty text is kept.

The default `--policy refined` adds three conservative safeguards:

1. Keep messages with numeric tokens missing on **both** sides: possible changed
   figures. A strict subset of numbers is allowed, as extra detail.
2. Keep changed negation (`no`, `not`, `never`, `without`, `не`, `нет`;
   English n't contractions are normalized) or changed explicit correction
   markers (`correction`, `corrected`, `исправление`). These are generic text
   safeguards, not event dictionaries. Added negation in unrelated details may
   conservatively keep a genuine repetition.
3. If the shorter message has fewer than 12 tokens, require full 100% containment.

`--policy baseline` provides the original pure overlap rule without safeguards.
Window and threshold are configurable; thresholds are fractions, not percentages.

## Limits

This is lexical containment, not proof that two messages report the same fact.
Paraphrases with few shared words will be missed. Reordered statements and
changed numbers attached to different facts can have identical word bags.
An isolated added number is treated as detail, even if it could be a real update.
Generic boilerplate and different names can also produce misleading overlap.
The earliest message wins even when the later message is more informative.
Keep the audit and use a high threshold; changing settings requires another
offline review. No automatic production integration was performed.

See the dated validation report under
`research/dedup/word_overlap_validation_20261104_v1/REPORT.md` for baseline,
refinement, threshold comparison, the user's examples and actual archive scope.
