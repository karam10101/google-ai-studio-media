# 🎬 Google AI Studio Media Generator — a Claude Skill

Generate **video, images and speech** through Google AI Studio from inside Claude, with a
**cost estimate and a budget guard before anything is charged**.

| Output | Model | API ID | Cost |
| --- | --- | --- | --- |
| 🎥 Video + native audio | Veo 3.1 Standard | `veo-3.1-generate-preview` | **$3.20** / 8s @ 720p–1080p · $4.80 @ 4k |
| 🖼️ Images | Nano Banana Pro | `gemini-3-pro-image` | **$0.134** / 1K–2K image · $0.24 @ 4K |
| 🎙️ Speech | Gemini 3.1 Flash TTS | `gemini-3.1-flash-tts-preview` | **~$0.038** / minute |

One API key. One config file, stored **outside** the skill folder so updating or re-cloning the
skill never touches it. Works in **Claude Code** (CLI *and* desktop app) and in
**Claude Desktop / claude.ai**.

```
You:    /generate a vertical 8-second clip of rain on a neon Tokyo street, with ambient audio

Claude: COST ESTIMATE
          1 x 8s @ 720p = 8s x $0.4000/s (audio included)
          TOTAL: $3.20
        Generate it?

You:    yes
        → SAVED: ~/Downloads/rain_on_a_neon_tokyo_20260806_213344.mp4
        → COST: $3.20   MONTH TO DATE: $3.21 of $25.00 budget
```

---

## Contents

- [What makes this different](#what-makes-this-different)
- [Step 1 — get an API key](#step-1--get-an-api-key)
- [Step 2 — billing, and Google's prepay credit system (read this)](#step-2--billing-and-googles-prepay-credit-system-read-this)
- [Step 3 — install](#step-3--install)
  - [Claude Code (CLI + desktop app)](#claude-code-cli--desktop-app)
  - [Claude Desktop / claude.ai](#claude-desktop--claudeai)
- [Step 4 — set a budget](#step-4--set-a-budget)
- [Using it](#using-it)
- [Every option](#every-option)
- [For agents: install without a human](#for-agents-install-without-a-human)
- [Where things live](#where-things-live)
- [Troubleshooting](#troubleshooting)

---

## What makes this different

**Nothing generates until you say yes.** Every job is priced first. Anything over $0.05 exits
without spending a cent unless `--yes` is passed, so Claude has to show you the number and get
a real answer before it charges your card.

**Three budget limits, all enforced locally:**

| Limit | What it does |
| --- | --- |
| `--max-cost N` | ceiling for a single run — nothing overrides it |
| `per_run_usd` | standing cap on any one job |
| `monthly_usd` | calendar-month cap, measured against a local spend ledger |

**A ledger of what you actually spent** — every generation appends the real cost (derived from
the API's own token accounting for images and speech) to
`~/.config/google-ai-studio-media/ledger.jsonl`. `budget` and `ledger` read it back.

**Bad jobs fail before they cost money.** 1080p at 4 seconds, `--last-frame` without a first
frame, an unknown voice, a missing file, 4 reference images where Veo takes 3 — all caught
client-side, no API call, no charge.

**Your key is never in the skill folder.** It lives in `~/.config/google-ai-studio-media/config.json`
at `chmod 600`, or in `$GEMINI_API_KEY`. `git pull` can never overwrite it and `git push` can
never leak it.

---

## Step 1 — get an API key

1. Go to **[aistudio.google.com](https://aistudio.google.com)** and sign in with a Google account.
2. Click **"Get API key"** (top right, or at [aistudio.google.com/apikey](https://aistudio.google.com/apikey)).
3. **Create API key** → pick or create a Google Cloud project → copy the key.

That key alone gets you Gemini 3.1 Flash TTS on the free tier. **It does not get you video or
images** — see the next step.

---

## Step 2 — billing, and Google's prepay credit system (read this)

**Veo 3.1 and Nano Banana Pro have no free tier at all.** A key without billing returns:

```
429 ... Quota exceeded for metric: generate_content_free_tier_requests, limit: 0,
model: gemini-3-pro-image
```

`limit: 0` is not a rate limit you can wait out — it means the model is paid-only and the call
was routed to the free tier. Gemini 3.1 Flash TTS *does* have a free tier, so voice may work
while video and images don't.

### ⚠️ The trap: billing is per **project**, not per account

You can have a funded, fully paid billing account and still get `limit: 0` on every call.
Billing attaches to a **Google Cloud project**, and your API key belongs to one specific
project. If that project isn't linked, the key stays on the free tier no matter what the
billing page says. The tell is **`0 Projects`** on
[aistudio.google.com/billing](https://aistudio.google.com/billing).

To fix it:

1. Open [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and note the
   **project** shown next to your key.
2. If that row offers **"Set up Billing"**, click it and choose your billing account. Done.
3. Otherwise link it from the Cloud side —
   [console.cloud.google.com/billing/linkedaccount](https://console.cloud.google.com/billing/linkedaccount)
   → select that project → **Link a billing account**.
4. If it still fails, enable the **Generative Language API** on that project:
   [console.cloud.google.com/apis/library/generativelanguage.googleapis.com](https://console.cloud.google.com/apis/library/generativelanguage.googleapis.com)
5. Verify: `python3 scripts/media.py doctor`, then try a 1K image.

### Prepay or postpay?

AI Studio offers two billing modes, and which one you're on changes your risk profile:

| | **Prepay** | **Postpay** |
| --- | --- | --- |
| How it works | buy credits up front, calls draw them down | pay-as-you-go, billed after the fact |
| When you're charged | at top-up | when you cross a payment threshold, or monthly |
| What happens at the limit | **API stops** when the balance hits zero | nothing stops — the bill just grows |
| Runaway-job exposure | capped at your balance | capped only by your threshold |

**On postpay, this skill's monthly cap is your only hard ceiling** — there's no balance to run
out. Set one before your first video.

### How prepay works

Since **April 2026**, AI Studio bills Gemini API usage through **prepaid credits** rather than
an open-ended monthly invoice — and since **23 March 2026**, new AI Studio accounts may be
required to use it. You buy credit up front, calls draw down against the balance in near
real time, and when it hits zero the API stops rather than running up a bill.

| | |
| --- | --- |
| Minimum top-up | **$10** |
| Maximum top-up | **$5,000** |
| Auto-reload | optional — refills when the balance runs low |
| Credits expire | **1 year** after purchase, then they're forfeited |
| Closing a prepay account | any remaining credits are forfeited unless you're upgrading to postpay |
| Google Cloud welcome credits | **not usable** for Gemini API / AI Studio if the account was opened after 2 March 2026 |

### Setting prepay up

1. Open **[aistudio.google.com/billing](https://aistudio.google.com/billing)** (or **Settings → Plan / Billing** in AI Studio).
2. Set up or link a **Google Cloud Billing Account**.
3. Choose **Prepay** and buy credits — $10 is enough for ~3 video clips or ~70 images.
4. Optionally turn on **auto-reload** so long jobs don't die halfway.
5. **Confirm your key's project is linked** — see the trap above. This is the step people miss.
6. Verify: `python3 scripts/media.py doctor`

### Two budgets, and you want both

Prepay caps your **total exposure** — Google stops when the balance is gone. This skill's
`monthly_usd` cap and approval gate stop things **before** the money leaves, and tell you what
each job costs first. Prepay is the seatbelt; the estimate is the speedometer. On postpay
there is no seatbelt at all, only the speedometer — so the monthly cap matters more, not less.

> **Reality check on price:** $10 of credit is about three 8-second clips. Video is the
> expensive one by an order of magnitude — 1 clip ≈ 24 images ≈ 84 minutes of narration.

---

## Step 3 — install

### Claude Code (CLI + desktop app)

Both share `~/.claude/`, so this one install covers them.

**1. Clone into your skills folder**

```bash
git clone https://github.com/karam10101/google-ai-studio-media.git ~/.claude/skills/google-ai-studio-media
```

**2. Store your key** — pick one. Either keeps it out of the repo.

```bash
python3 ~/.claude/skills/google-ai-studio-media/scripts/media.py setup --key-stdin
```

Paste the key at the prompt and press Enter. It's written to
`~/.config/google-ai-studio-media/config.json` at `chmod 600`.

<details>
<summary>Or use an environment variable instead</summary>

Add to the `env` block of `~/.claude/settings.json`:

```json
{
  "env": {
    "GEMINI_API_KEY": "your-key-here"
  }
}
```

If an `env` block already exists, add the line to it rather than creating a second one. This
also works if you already set `GEMINI_API_KEY` for other Gemini skills — the same key is reused
automatically. An env var beats the config file when both are present.
</details>

**3. Enable `/generate`** (optional but recommended — the skill also triggers on plain
language without it):

```bash
mkdir -p ~/.claude/commands && cp ~/.claude/skills/google-ai-studio-media/commands/generate.md ~/.claude/commands/generate.md
```

**4. Restart Claude Code**, then check everything:

```bash
python3 ~/.claude/skills/google-ai-studio-media/scripts/media.py doctor
```

You should see `OK` beside all three models and your key source. If a model shows `MISSING`,
run `media.py models` and pin the right ID with `setup --video-model <id>`.

### Claude Desktop / claude.ai

The sandbox can't read your machine's environment or config directory, so the key goes into a
**private copy** of the script that you upload — never into a repo you push.

1. Clone and enter it:
   ```bash
   git clone https://github.com/karam10101/google-ai-studio-media.git
   cd google-ai-studio-media
   ```

2. Open `scripts/media.py`, find `DEFAULT_CONFIG` near the top, and put your key in:
   ```python
   "api_key": "AQ.your-real-key-here",
   ```
   ⚠️ Local copy only. Never commit this. `git status` before every commit.

3. Build the `.skill` bundle:
   ```bash
   mkdir -p bundle/google-ai-studio-media
   cp -R SKILL.md scripts reference bundle/google-ai-studio-media/
   (cd bundle && zip -r ../google-ai-studio-media.skill google-ai-studio-media)
   rm -rf bundle
   ```

4. Upload it: **Settings → Capabilities → Skills → Upload skill**, pick
   `google-ai-studio-media.skill`. Uploading again later replaces it — no need to delete first.

5. Start a new chat and ask for something. The skill activates on its own; slash commands
   aren't available in this environment, so just describe what you want.

Files land in `/mnt/user-data/outputs/` and are presented with a download button. Attach
reference photos to the chat and Claude will find them in `/mnt/user-data/uploads/`.

<details>
<summary>Updating the Desktop copy later</summary>

Your pasted key conflicts with incoming changes, so drop it, pull, then redo steps 2–4:

```bash
git checkout scripts/media.py
git pull
```
</details>

---

## Step 4 — set a budget

Optional, and strongly recommended before the first video.

```bash
python3 ~/.claude/skills/google-ai-studio-media/scripts/media.py budget --monthly 25 --per-run 5
```

| Setting | Effect |
| --- | --- |
| `--monthly 25` | refuses any job that would push this calendar month past $25 |
| `--per-run 5` | refuses any single job over $5 (≈ one 4k clip) |
| `--auto-approve-under 0.05` | jobs cheaper than this skip the confirmation step (default) |

Set `--auto-approve-under 0` to be asked about literally everything, or `-1` on either cap to
remove it. Check in any time:

```bash
python3 scripts/media.py budget      # this month's spend vs cap, by media type
python3 scripts/media.py ledger      # every job, with cost and output files
```

The ledger is a local record of what this skill spent — it won't see usage from anywhere else.
Google's own number is at [aistudio.google.com/usage](https://aistudio.google.com/usage).

---

## Using it

**With the slash command** (Claude Code):

```
/generate a 9:16 product shot of a matte black espresso machine, 4K, two variations
/generate an 8 second clip from this photo — slow push in, rain ambience   [attach photo]
/generate a warm 30-second voiceover in Arabic for our ad script
/generate three thumbnail options, 16:9, 2K, keep my logo in the corner    [attach logo]
```

**Without it** — the skill triggers on plain language too:

> make me a video of a horse running through surf at sunset
> turn this photo into a poster with "GRAND OPENING" across the top
> read this paragraph out loud in a calm voice
> how much would ten 8-second clips cost?

**Say your budget out loud** and it gets enforced: *"generate 4 images, keep it under a dollar"*
becomes `--max-cost 1.00`.

**Reference files** — attach them or give paths. Multiple files work everywhere: up to 14
reference images for Nano Banana Pro, 3 for Veo, plus first-frame / last-frame / extend-a-clip
for video.

**Run it directly** if you'd rather skip Claude:

```bash
cd ~/.claude/skills/google-ai-studio-media
python3 scripts/media.py image "a red bicycle against a white wall" --size 2K --yes
```

---

## Every option

```
media.py video  PROMPT  [--duration 4|6|8] [--resolution 720p|1080p|4k] [--aspect 16:9|9:16]
                        [--count N] [--negative "..."] [--seed N]
                        [--person-generation allow_all|allow_adult|dont_allow]
                        [--first-frame IMG] [--last-frame IMG] [--ref IMG]x3 [--extend MP4]
                        [--timeout 900]

media.py image  PROMPT  [--size 1K|2K|4K] [--aspect 1:1|2:3|3:2|3:4|4:3|4:5|5:4|9:16|16:9|21:9|1:4|4:1|1:8|8:1]
                        [--count N] [--ref IMG]x14 [--seed N] [--with-text]

media.py speech TEXT    [--voice NAME] [--voice2 NAME --speaker2 LABEL] [--speaker1 LABEL]
                        [--language en-US|ar-AE|...] [--style "Say warmly"] [--text-file PATH]

  shared: --yes  --estimate-only  --max-cost N  --force  --out-dir DIR  --tag NAME  --model ID

media.py estimate video|image|speech [same sizing flags]   price a job, generate nothing
media.py budget  [--monthly N] [--per-run N] [--auto-approve-under N]
media.py ledger  [--limit N]
media.py setup   [--key-stdin|--key K] [--video-model ID] [--image-model ID]
                 [--speech-model ID] [--out-dir DIR] [--show]
media.py doctor                                            key, models, budget, billing
media.py models                                            what this key can actually reach

  global: --json   --api-key K
```

Hard constraints, enforced before any charge: 1080p and 4k need `--duration 8` · reference
images need `--duration 8` · `--last-frame` needs `--first-frame` · Veo takes at most 3
reference images · TTS multi-speaker is exactly 2 voices.

Full parameter details are in [`reference/models.md`](reference/models.md); pricing maths in
[`reference/pricing.md`](reference/pricing.md); prompt craft in
[`reference/prompting.md`](reference/prompting.md).

---

## For agents: install without a human

If you're an AI agent setting this up on a user's machine, this is the whole procedure.

```bash
# 1. Install (Claude Code — covers CLI and desktop app, they share ~/.claude/)
git clone https://github.com/karam10101/google-ai-studio-media.git ~/.claude/skills/google-ai-studio-media
SKILL=~/.claude/skills/google-ai-studio-media

# 2. Slash command (optional)
mkdir -p ~/.claude/commands && cp $SKILL/commands/generate.md ~/.claude/commands/generate.md

# 3. Key — ONLY if the user supplies one. Never invent, guess, or reuse a key from elsewhere.
#    Prefer stdin so the key never enters shell history or the transcript:
#      python3 $SKILL/scripts/media.py setup --key-stdin
#    If GEMINI_API_KEY is already exported, nothing to do — it's picked up automatically.

# 4. Verify
python3 $SKILL/scripts/media.py doctor
```

Rules for operating it:

- **Never pass `--yes` on the first attempt** for video or image jobs. Run without it, show the
  user the printed estimate, get a real answer, then re-run the identical command with `--yes`.
  Speech jobs under $0.05 run unattended by design.
- **Never pass `--force`.** It overrides the user's own budget caps. Only they can ask for that.
- **Never ask the user to paste an API key into the chat.** Point them at
  `setup --key-stdin` or `$GEMINI_API_KEY`.
- **`--json` on any command** gives structured output: `{ok, files[], cost_usd, month_spend_usd,
  month_budget_usd}` on success, `{ok: false, error, hint}` on failure. Every failure carries an
  actionable `hint` — read it before retrying.
- **Do not retry a `429` that says `limit: 0`.** It's a billing state, not a transient failure;
  the script already declines to retry it. Tell the user to add prepay credits.
- **Always present output files** — `SendUserFile` in Claude Code, `present_files` in the
  claude.ai sandbox. A path printed in a transcript is not a delivered file.

---

## Where things live

| Path | What | Survives reinstall? |
| --- | --- | --- |
| `~/.claude/skills/google-ai-studio-media/` | the skill itself | replaced on update |
| `~/.config/google-ai-studio-media/config.json` | **API key**, model IDs, defaults, budget (chmod 600) | ✅ yes |
| `~/.config/google-ai-studio-media/ledger.jsonl` | every generation and its cost | ✅ yes |
| `~/.config/google-ai-studio-media/models.cache.json` | 24h cache of reachable models | regenerated |
| `~/Downloads/` | generated files (Claude Code default) | — |
| `/mnt/user-data/outputs/` | generated files (claude.ai sandbox) | — |

Overrides: `$GOOGLE_AI_MEDIA_HOME` moves the config directory, `$GOOGLE_AI_MEDIA_OUT` or
`--out-dir` changes where media is saved, `setup --out-dir` makes that permanent.

Key precedence: `--api-key` → `$GEMINI_API_KEY` → `$GOOGLE_API_KEY` →
`$GOOGLE_AI_STUDIO_API_KEY` → `config.json` → `~/.gemini_api_key`.

---

## Troubleshooting

| Symptom | Cause & fix |
| --- | --- |
| `no Google AI Studio API key configured` | Run `media.py setup --key-stdin`, or export `GEMINI_API_KEY`. On Desktop, confirm you edited `DEFAULT_CONFIG`, **rebuilt** the `.skill`, and **re-uploaded** it — editing alone changes nothing. |
| `429 ... free_tier ... limit: 0` | The model is paid-only and the call was routed to the free tier. Usually the key's **project isn't linked to your billing account** — even a paid account shows this if AI Studio's billing page says `0 Projects`. → [Step 2](#step-2--billing-and-googles-prepay-credit-system-read-this). |
| `429 ... Please retry in Ns` | Per-minute rate limit. The script backs off and retries on its own. |
| `prepayment credits are depleted` | Balance hit zero. Top up, or enable auto-reload. |
| `404 Model is not found` | Preview model renamed. `media.py models`, then `media.py setup --video-model <id>`. The script also auto-falls-back and warns. |
| `404 Requested entity was not found` on speech | Invalid `--voice`. Names are case-sensitive; see the [voice table](reference/models.md#voices). |
| `1080p requires --duration 8` | Real API constraint, caught locally. Use `--duration 8` or `--resolution 720p`. |
| `over the per-run cap` / `monthly budget` | Working as intended. Shrink the job or raise the cap with `media.py budget`. |
| `above the $0.05 auto-approve threshold` | Also intended — nothing was charged. Re-run with `--yes`. |
| Video times out | Veo occasionally runs long. Raise `--timeout`; the printed poll URL still works after the script exits. |
| No image/audio returned on a `200` | Safety filter. Rephrase; avoid real people and likenesses. |
| Skill won't activate in Claude Code | Confirm `~/.claude/skills/google-ai-studio-media/SKILL.md` exists, then restart Claude Code. |
| `/generate` not recognised | Copy `commands/generate.md` to `~/.claude/commands/` and restart. Not available on claude.ai — just describe what you want. |
| Ledger looks wrong | It only records what this skill spent. Google's figure: [aistudio.google.com/usage](https://aistudio.google.com/usage). |

---

## Requirements

**Python 3.8+ and nothing else.** Standard library only — no `pip install`, no SDK, no
dependencies to keep current.

## Security

This repo ships a placeholder, never a real key. Recommended setup keeps the key in
`~/.config/` or the environment, where git cannot see it. If you paste a key into
`scripts/media.py` for a Desktop bundle, keep that copy local. If a key is ever exposed,
revoke it at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and issue a new one.

Prices are hard-coded from Google's published rates (August 2026) and live in the `PRICING`
dict at the top of `scripts/media.py`. Estimates are close, not contractual — the authoritative
number is always [Google's own usage page](https://aistudio.google.com/usage).

## Licence

Free to use, modify and share. No warranty — your API usage and costs are your own.
