# Pricing & budget

Rates below are the paid-tier list prices from
[ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing),
checked August 2026. They live in one place in code — the `PRICING` dict at the top of
`scripts/media.py`. If Google changes a price, edit that dict and every estimate, guard and
ledger entry updates with it.

## Headline numbers

| Job | Cost |
| --- | --- |
| 8s video, 720p or 1080p | **$3.20** |
| 8s video, 4k | **$4.80** |
| 4s video, 720p | $1.60 |
| One 1K or 2K image | **~$0.134** |
| One 4K image | **~$0.24** |
| One minute of speech | **~$0.038** |
| 1000 words of speech (~7.5 min) | ~$0.29 |

One 8-second clip costs about the same as 24 images or 84 minutes of narration. That
asymmetry is the whole reason this skill asks before it spends.

## Veo 3.1 Standard

Billed per second of output. Audio is native and included — there is no cheaper silent mode.

| Resolution | $/second | 4s | 6s | 8s |
| --- | --- | --- | --- | --- |
| 720p | $0.40 | $1.60 | $2.40 | $3.20 |
| 1080p | $0.40 | — | — | $3.20 |
| 4k | $0.60 | — | — | $4.80 |

1080p and 4k only exist at 8 seconds, so the dashes are unreachable combinations — the script
blocks them client-side before any request goes out.

**No free tier.**

### Extending costs full price for 7 seconds

An extend request bills as a full 8-second generation but adds **7 seconds** of new footage
(measured: an 8.00s clip came back at 15.00s). The returned file already contains the original
plus the new material, so you're not paying twice for the old footage — but the effective rate
is 8 seconds billed per 7 gained.

| Target length | Calls | Cost |
| --- | --- | --- |
| 8s | 1 | $3.20 |
| 15s | 2 | $6.40 |
| 22s | 3 | $9.60 |
| 36s | 5 | $16.00 |

Video is the one place where an unplanned sequence gets expensive fast. Agree the shot count
before generating, not after.

## Nano Banana Pro

| Stream | Rate |
| --- | --- |
| Input (text + reference images) | $2.00 / 1M tokens — a reference image is ~560 tokens ≈ $0.0011 |
| Output — images | $120.00 / 1M tokens |
| Output — text & thinking | $12.00 / 1M tokens |

An image is a fixed token count: **1120 tokens at 1K/2K → $0.134**, **2000 tokens at 4K →
$0.24**. The estimator adds ~350 thinking tokens (≈$0.004) and the input tokens on top, so a
plain 2K image estimates at ~$0.139.

**No free tier.** Batch mode halves everything, but `media.py` uses the interactive path.

After each image the script reads `usageMetadata` and records the *actual* token-derived cost
in the ledger, so the running total is exact rather than estimated.

## Gemini 3.1 Flash TTS

| Stream | Rate |
| --- | --- |
| Input (text) | $1.00 / 1M tokens |
| Output (audio) | $20.00 / 1M tokens |

Audio bills at a measured **32 tokens per second** (calibrated against a real generation:
189 tokens for 5.88s). That works out to **$0.00064 per second**, or $0.038/minute.

Duration is estimated from word count at ~132 wpm (2.2 words/second) — accurate to about ±25%
before generation, then replaced with the exact figure from `usageMetadata` afterwards.

**This model does have a free tier**, so short clips may cost nothing on an unbilled key.

## How the guard works

Three independent limits, checked in this order before any paid call:

1. **`--max-cost N`** — a ceiling for one invocation. Nothing overrides it.
2. **`per_run_usd`** — a standing per-job cap. `--force` overrides it.
3. **`monthly_usd`** — a calendar-month cap measured against the ledger. `--force` overrides it.

Then the approval gate: any job costing more than **`auto_approve_under_usd`** (default $0.05)
exits without spending unless `--yes` is present. Under the threshold, it just runs — so short
voice lines never nag, while every image and every video needs a deliberate yes.

```bash
python3 scripts/media.py budget --monthly 25 --per-run 5
python3 scripts/media.py budget --auto-approve-under 0        # approve everything explicitly
python3 scripts/media.py budget --monthly -1                  # remove the monthly cap
python3 scripts/media.py budget                               # spend so far this month
python3 scripts/media.py ledger --limit 50                    # every job, with files and cost
```

## The ledger

`~/.config/google-ai-studio-media/ledger.jsonl` — one JSON object per generation:

```json
{"ts":"2026-08-06T17:26:06+00:00","kind":"speech","model":"gemini-3.1-flash-tts-preview",
 "usd":0.002934,"detail":{"voice":"Sulafat","seconds":4.51,"chars":54},
 "files":["/Users/you/Downloads/guardtest_20260806_212606.wav"]}
```

Costs come from `usageMetadata` for images and speech (exact) and from the per-second rate ×
the number of videos actually returned for video (also exact — Veo doesn't report usage).
Monthly spend is the sum of rows whose `ts` starts with the current UTC month.

This is a local record of *your* usage, not Google's invoice. It won't include calls made
outside this skill. Cross-check the real number at
[aistudio.google.com/usage](https://aistudio.google.com/usage).

## Keeping the bill down

- **Block out shots in Nano Banana Pro first.** A $0.13 still tells you whether the composition,
  subject and lighting are right before you commit $3.20 to animating it. Feed the keeper in as
  `--first-frame`.
- Iterate images at **1K/2K**; go 4K only for the keeper. 4K costs 79% more for the same content.
- 4-second clips cost half of 8-second ones — but forfeit 1080p/4k.
- `--seed` makes a good result reproducible, so you refine instead of re-rolling blind.
- Ask for `--count 1` first. Approving "four variations" of an 8s video is $12.80.
