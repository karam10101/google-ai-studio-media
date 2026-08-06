---
description: Generate video, images or speech via Google AI Studio (Veo 3.1, Nano Banana Pro, Gemini TTS) with a cost estimate first
argument-hint: [describe what to generate — type, length, size, how many, budget, any reference files]
---

Use the **google-ai-studio-media** skill to handle this request:

$ARGUMENTS

Follow the skill's workflow exactly:

1. Work out which model fits — video (Veo 3.1 Standard), image (Nano Banana Pro), or speech
   (Gemini 3.1 Flash TTS). If the request covers more than one, handle each in turn.
2. Pull every variable out of the request above — length, resolution, aspect ratio, how many,
   voice, language, budget ceiling, and any files to use as references.
3. Show the cost estimate and wait for approval before spending. Only then re-run with `--yes`.
   If the user named a budget, pass it as `--max-cost`.
4. Present every saved file properly — `SendUserFile` in Claude Code, `present_files` in the
   Claude Desktop / claude.ai sandbox. Never just print the path.

If anything essential is genuinely ambiguous *and* affects the price — how long, how large,
how many — ask before estimating. Otherwise use sensible defaults and say what you chose.
