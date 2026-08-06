# Prompting each model

The user describes what they want in conversation. Your job is to turn that into a prompt the
model actually responds to — the three models want very different things.

---

## Veo 3.1 — video

Veo reads a prompt like a shot list. Give it, in roughly this order:

1. **Subject** — who or what, described concretely
2. **Action** — one clear thing happening, not three
3. **Setting** — place, time of day, weather
4. **Camera** — shot size and movement (*slow dolly in*, *handheld tracking shot*, *static wide*, *low-angle*)
5. **Lighting & look** — *golden hour*, *harsh noon*, *neon practicals*, *shot on 35mm*, *shallow depth of field*
6. **Audio** — Veo generates sound natively, so say what it should sound like

> A weathered fisherman mends a net on a wooden dock at dawn, mist over flat water. Slow dolly
> in from a wide to a medium shot, shallow depth of field, cool blue morning light. Ambient:
> gulls, water lapping against pilings, distant boat engine. He mutters, "Almost done."

**Eight seconds is one moment.** One subject, one action, one camera move. Multi-beat ideas
should be split into separate clips — or generated as one clip and extended with `--extend`.

- **Dialogue** goes in quotes. Keep it under ~12 words for an 8s clip.
- **`--negative`** takes things to exclude as a plain list: `"subtitles, watermark, text overlay, blur"`. Don't phrase it as "no X" — just name the thing.
- **`--first-frame`** locks the opening composition; the prompt then only needs to describe the *motion*.
- **`--first-frame` + `--last-frame`** interpolates between two stills — good for controlled transformations.
- **`--ref`** (≤3) carries a character, product, or style across shots. Describe the subject in the prompt too; the reference reinforces rather than replaces it.
- **`--extend`** continues an existing mp4 — write the prompt as *what happens next*.

Veo will refuse real public figures, minors in most contexts, and likeness requests. If a
generation comes back filtered, change the subject rather than re-rolling.

---

## Nano Banana Pro — images

This model rewards specificity and handles long, structured prompts well. State the medium
first so it doesn't default to generic render:

> Editorial product photograph. A matte-black espresso machine on a travertine counter,
> backlit by a window at golden hour, steam catching the light. 85mm lens, f/2.0, shallow
> depth of field, warm neutral grade, generous negative space on the left for a headline.

Useful axes to specify: medium (photo / 3D render / watercolour / vector / pencil) · lens and
aperture · lighting direction and quality · colour palette or grade · composition and where
empty space goes · mood.

**Text inside images is this model's strongest suit.** Put the exact copy in quotes and say
where it sits and how it's set:

> A minimalist café A-frame chalkboard reading "OPEN — Fresh Croissants 7am" in clean hand-drawn
> sans-serif, centred, white chalk on matte black, slight texture.

**Editing with `--ref`:**

- One reference + an instruction = an edit. Say what changes and what must stay: *"Replace the background with an overcast beach; keep the subject, pose, and lighting on the face unchanged."*
- Multiple references = composition. Name each: *"Put the logo from the second image onto the jacket in the first, following the fabric folds."*
- For consistency across a set, reuse the same reference and `--seed`.

Aspect ratio is a flag, not a prompt instruction — `--aspect 9:16`, not "vertical image".
Same for resolution: `--size 4K`.

---

## Gemini 3.1 Flash TTS — speech

Everything about *delivery* is written into the text; only voice, language and speaker names
are flags.

**Direction as a prefix** (the model reads it as instruction, doesn't speak it):

- `Say cheerfully:` · `Whisper:` · `Speak slowly and calmly:` · `Read this like a news anchor:` · `Say this with a British accent:`
- `--style "Say warmly and unhurried"` prepends it for you.

**Punctuation is the timing track:**

- `...` — hesitation or a trailing beat
- `[pause]` — an explicit stop
- line breaks — fuller separation between thoughts
- commas do real work; over-punctuate rather than under

**Fillers** are just typed and get voiced naturally: `uh`, `um`, `hmm`, `well`, `okay so`.
They sit best at the start of a clause.

> Say this casually with natural pauses: Uh, so I checked the valve... [pause] and yeah,
> it's the actuator.

**Two-speaker dialogue** needs the labels in the text to match the flags exactly:

```bash
python3 scripts/media.py speech --speaker1 Sara --speaker2 Omar \
  --voice Leda --voice2 Charon \
  "Sara: Did the estimate come through? Omar: Yeah — three twenty for eight seconds."
```

Exactly two speakers, never one or three. For more, generate separate files and stitch them.

**Numbers, dates, and abbreviations** are read as written — spell out anything ambiguous
("twenty twenty-six", "a.m.", "dirhams") rather than trusting the expansion.

**Other languages:** write the text in that language and pass `--language` (`ar-AE`, `es-ES`,
`fr-FR`). All 30 voices speak every supported language; the accent follows the locale.

---

## Turning a request into a job

| The user says | You pass |
| --- | --- |
| "vertical" / "for TikTok" / "reels" | `--aspect 9:16` |
| "square" / "for Instagram" | `--aspect 1:1` |
| "cinematic" / "widescreen" | `--aspect 16:9` (video) or `21:9` (image) |
| "high res" / "for print" / "poster" | `--size 4K` (image) or `--resolution 4k --duration 8` (video) |
| "quick draft" / "just a test" | `--size 1K`; for video, propose a $0.13 still first |
| "a few options" / "some variations" | `--count N` — quote the multiplied price first |
| "same style as before" | reuse `--seed` and the same `--ref` |
| "make it from this photo" | `--first-frame` (video) or `--ref` (image) |
| "continue the clip" | `--extend clip.mp4` |
| "in Arabic" | `--language ar-AE` and write the script in Arabic |
| "two people talking" | `--speaker1/--speaker2` + `--voice/--voice2` |
