#!/usr/bin/env python3
"""
Google AI Studio Media Generator — one CLI for Veo 3.1, Nano Banana Pro and Gemini TTS.

Standard library only. No pip install. Runs unchanged in Claude Code (CLI + desktop
app) and in the Claude Desktop / claude.ai sandbox.

Subcommands
  setup     store the API key + defaults outside the skill folder
  doctor    verify key, connectivity, model availability, billing state
  models    list the media models this key can actually reach
  estimate  price a job WITHOUT generating anything
  video     Veo 3.1 Standard        (text/image/frames/refs -> mp4 with native audio)
  image     Nano Banana Pro         (text + up to 14 reference images -> png)
  speech    Gemini 3.1 Flash TTS    (text -> wav, 1 or 2 speakers)
  budget    show / set spend caps, show the ledger
  ledger    print recent spend records

Every generating subcommand prices the job first, checks it against the budget, and
refuses to spend more than `auto_approve_under_usd` without an explicit --yes.
"""

import argparse
import base64
import json
import mimetypes
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from datetime import datetime, timezone

# --------------------------------------------------------------------------------------
# Paths & config
# --------------------------------------------------------------------------------------

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
CONFIG_VERSION = 1


def config_home() -> str:
    """Where the key, defaults and ledger live — always OUTSIDE the skill folder."""
    override = os.environ.get("GOOGLE_AI_MEDIA_HOME")
    if override:
        return os.path.expanduser(override)
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = os.path.expanduser(xdg) if xdg else os.path.expanduser("~/.config")
    return os.path.join(base, "google-ai-studio-media")


CONFIG_PATH = os.path.join(config_home(), "config.json")
LEDGER_PATH = os.path.join(config_home(), "ledger.jsonl")
MODEL_CACHE_PATH = os.path.join(config_home(), "models.cache.json")

DEFAULT_CONFIG = {
    "version": CONFIG_VERSION,
    "api_key": "",
    "models": {
        "video": "veo-3.1-generate-preview",
        "image": "gemini-3-pro-image",
        "speech": "gemini-3.1-flash-tts-preview",
    },
    "defaults": {
        "out_dir": "",
        "video": {"aspect": "16:9", "resolution": "720p", "duration": 8},
        "image": {"aspect": "16:9", "size": "2K"},
        "speech": {"voice": "Leda", "language": ""},
    },
    "budget": {
        "monthly_usd": None,          # null = no cap
        "per_run_usd": None,          # null = no cap
        "auto_approve_under_usd": 0.05,
    },
}

# AI Studio / marketing names -> real Gemini API model IDs.
ALIASES = {
    # video
    "veo-3.1-standard": "veo-3.1-generate-preview",
    "veo-3.1-standard-001": "veo-3.1-generate-preview",
    "veo-3.1": "veo-3.1-generate-preview",
    # image
    "nano-banana-pro": "gemini-3-pro-image",
    "nano banana pro": "gemini-3-pro-image",
    "gemini-3-pro-image-001": "gemini-3-pro-image",
    # speech
    "gemini-3.1-flash": "gemini-3.1-flash-tts-preview",
    "gemini-3.1-flash-tts": "gemini-3.1-flash-tts-preview",
    "gemini-3-flash-tts": "gemini-3.1-flash-tts-preview",
}

# Fallback search order if a configured model 404s (self-healing).
FALLBACK_PATTERNS = {
    # Standard only — never silently fall back to a Fast/Lite variant, which would
    # quietly change both quality and price.
    "video": [r"^veo-3\.\d+-generate-", r"^veo-\d+\.\d+-generate-"],
    "image": [r"^gemini-3-pro-image$", r"^gemini-3-pro-image", r"^gemini-\d+.*-image$", r"image"],
    "speech": [r"^gemini-3\.\d+-flash-tts", r"tts"],
}

# --------------------------------------------------------------------------------------
# Pricing (USD) — verified against ai.google.dev/gemini-api/docs/pricing, Aug 2026.
# Change these here only; every estimate and every ledger entry reads from this block.
# --------------------------------------------------------------------------------------

PRICING = {
    "video": {
        # Veo 3.1 Standard, per second of output; audio is native and always included
        "per_second": {"720p": 0.40, "1080p": 0.40, "4k": 0.60},
    },
    "image": {
        "input_per_1m": 2.00,          # text + image input tokens
        "input_tokens_per_ref": 560,   # ~$0.0011 per reference image
        "output_text_per_1m": 12.00,   # text + thinking tokens
        "output_image_per_1m": 120.00,
        "output_tokens_per_image": {"1K": 1120, "2K": 1120, "4K": 2000},
        # -> $0.134 per 1K/2K image, $0.24 per 4K image
        "thinking_tokens_estimate": 350,
    },
    "speech": {
        "input_per_1m": 1.00,
        "output_audio_per_1m": 20.00,
        "audio_tokens_per_second": 32,   # measured: 189 tokens / 5.88 s
        "words_per_second": 2.2,         # measured: ~132 wpm
    },
}

# --------------------------------------------------------------------------------------
# Enumerated values (validated client-side so bad jobs fail before they cost money)
# --------------------------------------------------------------------------------------

VIDEO_ASPECTS = ["16:9", "9:16"]
VIDEO_RESOLUTIONS = ["720p", "1080p", "4k"]
VIDEO_DURATIONS = [4, 6, 8]
VIDEO_PERSON = ["allow_all", "allow_adult", "dont_allow"]

IMAGE_ASPECTS = ["1:1", "1:4", "1:8", "2:3", "3:2", "3:4", "4:1", "4:3",
                 "4:5", "5:4", "9:16", "16:9", "21:9"]
IMAGE_SIZES = ["1K", "2K", "4K"]

VOICES = {
    "Zephyr": "Bright", "Puck": "Upbeat", "Charon": "Informative", "Kore": "Firm",
    "Fenrir": "Excitable", "Leda": "Youthful", "Orus": "Firm", "Aoede": "Breezy",
    "Callirrhoe": "Easy-going", "Autonoe": "Bright", "Enceladus": "Breathy",
    "Iapetus": "Clear", "Umbriel": "Easy-going", "Algieba": "Smooth",
    "Despina": "Smooth", "Erinome": "Clear", "Algenib": "Gravelly",
    "Rasalgethi": "Informative", "Laomedeia": "Upbeat", "Achernar": "Soft",
    "Alnilam": "Firm", "Schedar": "Even", "Gacrux": "Mature",
    "Pulcherrima": "Forward", "Achird": "Friendly", "Zubenelgenubi": "Casual",
    "Vindemiatrix": "Gentle", "Sadachbia": "Lively", "Sadaltager": "Knowledgeable",
    "Sulafat": "Warm",
}

MAX_INLINE_MB = 18          # generativelanguage inline payload ceiling is ~20MB
JSON_MODE = False           # flipped by --json


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------

def die(msg: str, hint: str = "", code: int = 1):
    sys.stdout.flush()   # keep any estimate already printed ahead of the error
    if JSON_MODE:
        print(json.dumps({"ok": False, "error": msg, "hint": hint}))
    else:
        print(f"ERROR: {msg}", file=sys.stderr)
        if hint:
            print(hint, file=sys.stderr)
    sys.exit(code)


def note(msg: str):
    if not JSON_MODE:
        print(msg)


def warn(msg: str):
    if not JSON_MODE:
        print(f"WARNING: {msg}", file=sys.stderr)


def usd(x: float) -> str:
    return f"${x:,.4f}" if x < 1 else f"${x:,.2f}"


def deep_merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        out[k] = deep_merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_config() -> dict:
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH) as f:
                merged = deep_merge(DEFAULT_CONFIG, json.load(f))
            # An empty stored key must not shadow one baked into DEFAULT_CONFIG
            # (the Claude Desktop bundle path).
            if not merged.get("api_key"):
                merged["api_key"] = DEFAULT_CONFIG["api_key"]
            return merged
        except (json.JSONDecodeError, OSError) as exc:
            warn(f"could not read {CONFIG_PATH} ({exc}); using defaults")
    return dict(DEFAULT_CONFIG)


def save_config(cfg: dict):
    os.makedirs(config_home(), exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_PATH)
    os.chmod(CONFIG_PATH, stat.S_IRUSR | stat.S_IWUSR)   # 0600 — the key lives here


def resolve_api_key(cli_key: str = None) -> str:
    """Key precedence: --api-key > env > config file > ~/.gemini_api_key. Never hardcoded."""
    if cli_key:
        return cli_key.strip()
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_AI_STUDIO_API_KEY"):
        val = os.environ.get(var, "").strip()
        if val and not val.startswith("PASTE"):
            return val
    key = (load_config().get("api_key") or "").strip()
    if key:
        return key
    legacy = os.path.expanduser("~/.gemini_api_key")
    if os.path.isfile(legacy):
        with open(legacy) as f:
            key = f.read().strip()
        if key:
            return key
    die(
        "no Google AI Studio API key configured",
        "Fix it once, then never again:\n"
        f"  python3 {os.path.basename(__file__)} setup --key-stdin      (reads the key from stdin)\n"
        "  or:  export GEMINI_API_KEY='your-key'\n"
        "Get a key at https://aistudio.google.com -> 'Get API key'.\n"
        f"Stored at {CONFIG_PATH} (chmod 600), never inside the skill folder.",
    )


def default_output_dir(cfg: dict, override: str = None) -> str:
    if override:
        return os.path.expanduser(override)
    for env in ("GOOGLE_AI_MEDIA_OUT", "GEMINI_OUTPUT_DIR"):
        if os.environ.get(env):
            return os.path.expanduser(os.environ[env])
    if cfg["defaults"].get("out_dir"):
        return os.path.expanduser(cfg["defaults"]["out_dir"])
    # Claude Desktop / claude.ai sandbox presents files from here.
    if os.path.isdir("/mnt/user-data/outputs"):
        return "/mnt/user-data/outputs"
    if os.path.isdir("/mnt/outputs"):
        return "/mnt/outputs"
    if os.path.isdir("/home/claude"):
        return "/home/claude"
    downloads = os.path.expanduser("~/Downloads")
    return downloads if os.path.isdir(downloads) else os.getcwd()


def read_media(path: str, kinds=("image",)) -> tuple:
    """Return (base64_data, mime_type) for a local file, with friendly failures."""
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        die(f"input file not found: {path}")
    mime = mimetypes.guess_type(path)[0]
    if not mime:
        ext = os.path.splitext(path)[1].lower()
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".webp": "image/webp", ".heic": "image/heic", ".mp4": "video/mp4",
                ".mov": "video/quicktime"}.get(ext)
    if not mime or not any(mime.startswith(k) for k in kinds):
        die(f"unsupported file type for {path} (detected {mime or 'unknown'}); expected {', '.join(kinds)}")
    size_mb = os.path.getsize(path) / 1_048_576
    if size_mb > MAX_INLINE_MB:
        die(f"{path} is {size_mb:.1f}MB — over the ~{MAX_INLINE_MB}MB inline request limit",
            "Downscale or trim the file first.")
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii"), mime


# --------------------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------------------

def upload_file(path: str, key: str, timeout: int = 600) -> str:
    """
    Upload a local file through the Files API and return the download URI Veo requires.

    Veo's `video` field rejects inline bytes — it only accepts
    https://generativelanguage.googleapis.com/v1beta/files/{id}:download?alt=media
    Files are held for 48 hours and may be up to 2GB, so this also sidesteps the
    ~18MB inline payload ceiling.
    """
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        die(f"input file not found: {path}")
    size = os.path.getsize(path)
    mime = mimetypes.guess_type(path)[0] or "video/mp4"
    if size > 2 * 1024**3:
        die(f"{path} is {size / 1024**3:.1f}GB — over the Files API 2GB limit")

    note(f"Uploading {os.path.basename(path)} ({size / 1_048_576:.1f}MB) to the Files API...")
    start = urllib.request.Request(
        "https://generativelanguage.googleapis.com/upload/v1beta/files",
        data=json.dumps({"file": {"display_name": os.path.basename(path)}}).encode(),
        headers={
            "x-goog-api-key": key,
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(size),
            "X-Goog-Upload-Header-Content-Type": mime,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(start, timeout=60) as resp:
            upload_url = resp.headers.get("X-Goog-Upload-URL")
    except urllib.error.HTTPError as exc:
        explain_http_error(exc.code, exc.read().decode("utf-8", "replace"))
    if not upload_url:
        die("the Files API did not return an upload URL")

    with open(path, "rb") as f:
        blob = f.read()
    finalize = urllib.request.Request(
        upload_url, data=blob,
        headers={"Content-Length": str(size), "X-Goog-Upload-Offset": "0",
                 "X-Goog-Upload-Command": "upload, finalize"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(finalize, timeout=timeout) as resp:
            info = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        explain_http_error(exc.code, exc.read().decode("utf-8", "replace"))

    name = info.get("file", {}).get("name", "")
    if not name:
        die("the Files API upload returned no file name", json.dumps(info)[:400])

    # Video uploads are transcoded server-side; Veo can't read them until ACTIVE.
    deadline = time.time() + 300
    state = info.get("file", {}).get("state", "")
    while state == "PROCESSING":
        if time.time() > deadline:
            die("the uploaded file was still PROCESSING after 5 minutes")
        time.sleep(5)
        state = api_request("GET", f"{API_ROOT}/{name}", key, timeout=30).get("state", "")
    if state == "FAILED":
        die(f"the Files API could not process {path}", "Re-encode it as a standard H.264 mp4.")

    return f"{API_ROOT}/files/{name.split('/')[-1]}:download?alt=media"


def api_request(method: str, url: str, key: str, payload: dict = None,
                timeout: int = 180, retries: int = 3, raw: bool = False):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"x-goog-api-key": key}       # header, not query string: keeps keys out of logs
    if data:
        headers["Content-Type"] = "application/json"

    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                return body if raw else json.loads(body.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            # A "limit: 0" 429 means the model has no free tier — retrying never helps.
            hard_quota = exc.code == 429 and ("limit: 0" in body or "free_tier" in body)
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries - 1 and not hard_quota:
                wait = min(2 ** attempt * 5, 30)
                warn(f"HTTP {exc.code} from the API — retrying in {wait}s")
                time.sleep(wait)
                last_err = (exc.code, body)
                continue
            explain_http_error(exc.code, body)
        except urllib.error.URLError as exc:
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                last_err = (0, str(exc.reason))
                continue
            die(f"could not reach the Gemini API: {exc.reason}")
    die(f"request failed after {retries} attempts: {last_err}")


def explain_http_error(code: int, body: str):
    try:
        msg = json.loads(body)["error"]["message"]
    except Exception:
        msg = body[:400]
    hints = {
        400: "Check the parameter values — the message above names the offending field.",
        401: "The API key is missing or malformed. Re-run: media.py setup --key-stdin",
        403: "The key is invalid, revoked, or lacks access to this model.",
        404: "Model ID not found. Run: media.py models   (then media.py setup --video-model <id>)",
        429: ("Quota or credit limit. 'free_tier ... limit: 0' means this model is paid-only and "
              "the call fell back to the free tier — usually because the API key's Google Cloud "
              "project is not linked to your billing account (billing is per PROJECT, so a paid "
              "account still fails if aistudio.google.com/billing shows '0 Projects'). Check the "
              "project beside your key at https://aistudio.google.com/apikey and link it at "
              "https://console.cloud.google.com/billing/linkedaccount"),
    }
    die(f"HTTP {code}: {msg}", hints.get(code, ""))


# --------------------------------------------------------------------------------------
# Model resolution (self-healing when Google renames a preview model)
# --------------------------------------------------------------------------------------

def list_models(key: str, force: bool = False) -> list:
    if not force and os.path.isfile(MODEL_CACHE_PATH):
        try:
            cached = json.load(open(MODEL_CACHE_PATH))
            if time.time() - cached.get("ts", 0) < 86400:
                return cached["models"]
        except Exception:
            pass
    data = api_request("GET", f"{API_ROOT}/models?pageSize=1000", key, timeout=30)
    models = [m["name"].replace("models/", "") for m in data.get("models", [])]
    try:
        os.makedirs(config_home(), exist_ok=True)
        json.dump({"ts": time.time(), "models": models}, open(MODEL_CACHE_PATH, "w"))
    except OSError:
        pass
    return models


def resolve_model(kind: str, key: str, cfg: dict, override: str = None) -> str:
    wanted = (override or cfg["models"][kind]).strip()
    wanted = ALIASES.get(wanted.lower(), wanted)
    available = list_models(key)
    if wanted in available:
        return wanted
    for pattern in FALLBACK_PATTERNS[kind]:
        matches = sorted((m for m in available if re.search(pattern, m)), reverse=True)
        if matches:
            warn(f"model '{wanted}' is not available on this key; falling back to '{matches[0]}'. "
                 f"Pin it with: media.py setup --{kind}-model {matches[0]}")
            return matches[0]
    die(f"no {kind} model available for this key (wanted '{wanted}')",
        "Run: media.py models")


# --------------------------------------------------------------------------------------
# Cost estimation
# --------------------------------------------------------------------------------------

def est_tokens(text: str) -> int:
    return max(1, int(len(text or "") / 4) + 1)


def video_rate(model_id: str, resolution: str) -> float:
    rates = PRICING["video"]["per_second"]
    if resolution.lower() not in rates:
        die(f"no {resolution} tier for Veo 3.1 Standard",
            f"Available: {', '.join(rates)}")
    # This skill targets Veo 3.1 Standard only. If someone points --model elsewhere,
    # quote Standard rates (the highest) so an estimate can never under-bill.
    if model_id and "generate-preview" not in model_id:
        warn(f"'{model_id}' is not Veo 3.1 Standard — costs are quoted at Standard rates "
             "and may not match what Google actually bills")
    return rates[resolution.lower()]


def estimate_video(duration: int, resolution: str, count: int, model_id: str = "") -> dict:
    per_sec = video_rate(model_id, resolution)
    total = per_sec * duration * count
    return {
        "kind": "video", "count": count, "total_usd": round(total, 4), "exact": True,
        "lines": [f"{count} x {duration}s @ {resolution} = {count * duration}s x "
                  f"{usd(per_sec)}/s (audio included)"],
    }


def estimate_image(prompt: str, refs: int, size: str, count: int) -> dict:
    p = PRICING["image"]
    in_tokens = est_tokens(prompt) + refs * p["input_tokens_per_ref"]
    out_img_tokens = p["output_tokens_per_image"][size.upper()]
    per_image = (
        in_tokens / 1e6 * p["input_per_1m"]
        + out_img_tokens / 1e6 * p["output_image_per_1m"]
        + p["thinking_tokens_estimate"] / 1e6 * p["output_text_per_1m"]
    )
    total = per_image * count
    return {
        "kind": "image", "count": count, "total_usd": round(total, 4), "exact": False,
        "lines": [
            f"{count} x {size} image @ ~{usd(per_image)} each",
            f"  image output {out_img_tokens} tok x {usd(p['output_image_per_1m'])}/1M",
            f"  input {in_tokens} tok ({refs} reference image(s)) x {usd(p['input_per_1m'])}/1M",
            f"  ~{p['thinking_tokens_estimate']} thinking tok x {usd(p['output_text_per_1m'])}/1M",
        ],
    }


def estimate_speech(text: str, count: int = 1) -> dict:
    p = PRICING["speech"]
    words = max(1, len(re.findall(r"\S+", text or "")))
    seconds = max(1.0, words / p["words_per_second"])
    audio_tokens = seconds * p["audio_tokens_per_second"]
    total = (est_tokens(text) / 1e6 * p["input_per_1m"]
             + audio_tokens / 1e6 * p["output_audio_per_1m"]) * count
    return {
        "kind": "speech", "count": count, "total_usd": round(total, 6), "exact": False,
        "lines": [f"{words} words -> ~{seconds:.0f}s of audio (~{audio_tokens:.0f} audio tok) "
                  f"x {usd(p['output_audio_per_1m'])}/1M" + (f" x {count}" if count > 1 else "")],
    }


def actual_cost_from_usage(kind: str, usage: dict) -> float:
    """Bill from usageMetadata when the API reports it (image + speech)."""
    if not usage:
        return 0.0

    def modality_tokens(details, modality):
        return sum(d.get("tokenCount", 0) for d in (details or [])
                   if d.get("modality") == modality)

    prompt_details = usage.get("promptTokensDetails", [])
    cand_details = usage.get("candidatesTokensDetails", [])
    in_tokens = usage.get("promptTokenCount", 0)
    thoughts = usage.get("thoughtsTokenCount", 0)

    if kind == "image":
        p = PRICING["image"]
        img_out = modality_tokens(cand_details, "IMAGE")
        txt_out = modality_tokens(cand_details, "TEXT") + thoughts
        if not img_out and not txt_out:
            img_out = usage.get("candidatesTokenCount", 0)
        return round(in_tokens / 1e6 * p["input_per_1m"]
                     + img_out / 1e6 * p["output_image_per_1m"]
                     + txt_out / 1e6 * p["output_text_per_1m"], 6)

    if kind == "speech":
        p = PRICING["speech"]
        audio_out = modality_tokens(cand_details, "AUDIO") or usage.get("candidatesTokenCount", 0)
        text_in = modality_tokens(prompt_details, "TEXT") or in_tokens
        return round(text_in / 1e6 * p["input_per_1m"]
                     + (audio_out + thoughts) / 1e6 * p["output_audio_per_1m"], 6)
    return 0.0


def print_estimate(est: dict, cfg: dict, spent: float):
    b = cfg["budget"]
    note("")
    note("  COST ESTIMATE")
    for line in est["lines"]:
        note(f"    {line}")
    qualifier = "" if est["exact"] else "  (estimate, +/-25%)"
    note(f"    ----------------------------------------")
    note(f"    TOTAL: {usd(est['total_usd'])}{qualifier}")
    if b.get("monthly_usd"):
        left = b["monthly_usd"] - spent - est["total_usd"]
        note(f"    Month so far: {usd(spent)} / {usd(b['monthly_usd'])}  ->  "
             f"{usd(max(0, left))} left after this job")
    note("")


# --------------------------------------------------------------------------------------
# Budget & ledger
# --------------------------------------------------------------------------------------

def current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def read_ledger() -> list:
    if not os.path.isfile(LEDGER_PATH):
        return []
    rows = []
    with open(LEDGER_PATH) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return rows


def month_spend(month: str = None) -> float:
    month = month or current_month()
    return round(sum(r.get("usd", 0) for r in read_ledger()
                     if str(r.get("ts", "")).startswith(month)), 6)


def record_spend(kind: str, model: str, usd_amount: float, detail: dict, files: list):
    os.makedirs(config_home(), exist_ok=True)
    row = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind, "model": model, "usd": round(usd_amount, 6),
        "detail": detail, "files": files,
    }
    with open(LEDGER_PATH, "a") as f:
        f.write(json.dumps(row) + "\n")
    return row


def enforce_budget(est: dict, cfg: dict, args) -> float:
    """Returns month-to-date spend. Exits if the job breaches a cap or needs approval."""
    b = cfg["budget"]
    cost = est["total_usd"]
    spent = month_spend()

    cap = getattr(args, "max_cost", None)
    if cap is not None and cost > cap:
        die(f"job costs {usd(cost)}, over the --max-cost ceiling of {usd(cap)}",
            "Lower the count/duration/resolution, or raise --max-cost.")

    if b.get("per_run_usd") is not None and cost > b["per_run_usd"] and not args.force:
        die(f"job costs {usd(cost)}, over the per-run cap of {usd(b['per_run_usd'])}",
            "Shrink the job, raise the cap (media.py budget --per-run N), or pass --force.")

    if b.get("monthly_usd") is not None and spent + cost > b["monthly_usd"] and not args.force:
        die(f"job costs {usd(cost)} but only {usd(max(0, b['monthly_usd'] - spent))} is left "
            f"of the {usd(b['monthly_usd'])} monthly budget (spent {usd(spent)})",
            "Raise it with: media.py budget --monthly N   — or pass --force to override once.")

    threshold = b.get("auto_approve_under_usd", 0.05)
    if cost > threshold and not args.yes:
        print_estimate(est, cfg, spent)
        die(f"this job costs {usd(cost)}, above the {usd(threshold)} auto-approve threshold",
            "Nothing was generated and nothing was charged. Re-run the same command with --yes "
            "once the user has approved the cost.")
    return spent


# --------------------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------------------

def out_path(out_dir: str, tag: str, kind: str, ext: str, index: int, total: int) -> str:
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", tag or kind).strip("_").lower()[:40] or kind
    suffix = f"_{index + 1}" if total > 1 else ""
    return os.path.join(out_dir, f"{slug}_{stamp}{suffix}.{ext}")


def finish(kind: str, model: str, files: list, cost: float, est: dict, detail: dict, cfg: dict):
    record_spend(kind, model, cost, detail, files)
    spent = month_spend()
    if JSON_MODE:
        print(json.dumps({
            "ok": True, "kind": kind, "model": model, "files": files,
            "cost_usd": round(cost, 6), "estimated_usd": est["total_usd"],
            "month_spend_usd": spent,
            "month_budget_usd": cfg["budget"].get("monthly_usd"),
        }, indent=2))
        return
    for f in files:
        print(f"SAVED: {f}")
    label = "COST" if est["exact"] or cost else "COST (estimated)"
    print(f"{label}: {usd(cost)}")
    budget = cfg["budget"].get("monthly_usd")
    tail = f" of {usd(budget)} budget" if budget else ""
    print(f"MONTH TO DATE: {usd(spent)}{tail}")


# --------------------------------------------------------------------------------------
# video — Veo 3.1
# --------------------------------------------------------------------------------------

def validate_video(args) -> tuple:
    aspect = args.aspect
    resolution = args.resolution.lower()
    duration = int(args.duration)

    if aspect not in VIDEO_ASPECTS:
        die(f"aspect must be one of {', '.join(VIDEO_ASPECTS)}")
    if resolution not in VIDEO_RESOLUTIONS:
        die(f"resolution must be one of {', '.join(VIDEO_RESOLUTIONS)}")
    if duration not in VIDEO_DURATIONS:
        die(f"duration must be one of {VIDEO_DURATIONS} seconds")

    refs = args.ref or []
    if len(refs) > 3:
        die("Veo accepts at most 3 reference images (--ref)")
    if args.last_frame and not args.first_frame:
        die("--last-frame needs --first-frame (interpolation runs between two frames)")
    if refs and (args.first_frame or args.last_frame):
        # Verified: the API returns `Unsupported video generation request` for every
        # frame+reference pairing. Modes are mutually exclusive.
        die("--ref can't be combined with --first-frame or --last-frame",
            "Veo runs one mode per call. Either start from a frame, or steer with reference "
            "images — not both. (--first-frame with --last-frame is the one legal pairing: "
            "that is interpolation, a single mode taking two images.)")
    if args.extend and (args.first_frame or args.last_frame or refs):
        # Verified: each of these returns `Unsupported video generation request`.
        # Extension inherits subject and style from the source clip, so refs are redundant.
        die("--extend can't be combined with --first-frame, --last-frame or --ref",
            "Veo rejects those combinations outright. Continuity comes from the source clip "
            "itself. To hold a subject across separate shots instead, use --ref on each "
            "independent generation.")

    # Hard API constraints — catching them here saves a wasted paid job.
    if resolution in ("1080p", "4k") and duration != 8:
        die(f"{resolution} requires --duration 8", f"Re-run with --duration 8 (or --resolution 720p).")
    if refs and duration != 8:
        die("reference images require --duration 8")
    if args.extend and duration != 8:
        die("--extend requires --duration 8",
            "Veo rejects 4s and 6s extensions with 'Your use case is currently not supported'.")
    if resolution == "4k" and aspect != "16:9":
        warn("4k is normally 16:9 only; the API may reject 9:16 at 4k")

    mode = ("extend" if args.extend else
            "interpolate" if args.last_frame else
            "image-to-video" if args.first_frame else
            "reference" if refs else "text-to-video")

    person = args.person_generation
    if not person:
        # Extend rejects every explicit value ("allow_adult ... is currently not supported"),
        # so leave it off and let the server inherit from the source clip.
        person = ("allow_all" if mode == "text-to-video"
                  else None if mode in ("extend", "interpolate")
                  else "allow_adult")
    if person and person not in VIDEO_PERSON:
        die(f"--person-generation must be one of {', '.join(VIDEO_PERSON)}")
    return aspect, resolution, duration, mode, person


def cmd_video(args, cfg, key):
    aspect, resolution, duration, mode, person = validate_video(args)
    prompt = " ".join(args.prompt).strip()
    if not prompt and mode != "extend":
        die("a prompt is required")

    count = max(1, args.count)
    configured = args.model or cfg["models"]["video"]
    est = estimate_video(duration, resolution, count, configured)
    est["lines"].append(f"mode: {mode}")
    if args.estimate_only:
        print_estimate(est, cfg, month_spend())
        return
    enforce_budget(est, cfg, args)

    model = resolve_model("video", key, cfg, args.model)
    instance = {"prompt": prompt}
    if args.first_frame:
        data, mime = read_media(args.first_frame)
        instance["image"] = {"bytesBase64Encoded": data, "mimeType": mime}
    if args.last_frame:
        data, mime = read_media(args.last_frame)
        instance["lastFrame"] = {"bytesBase64Encoded": data, "mimeType": mime}
    if args.ref:
        instance["referenceImages"] = []
        for path in args.ref:
            data, mime = read_media(path)
            instance["referenceImages"].append(
                {"image": {"bytesBase64Encoded": data, "mimeType": mime}, "referenceType": "asset"})
    if args.extend:
        instance["video"] = {"uri": resolve_extend_source(args.extend)}

    params = {
        "aspectRatio": aspect,
        "resolution": resolution,
        "durationSeconds": duration,
        "sampleCount": count,
    }
    if person:
        params["personGeneration"] = person
    if args.negative:
        params["negativePrompt"] = args.negative
    if args.seed is not None:
        params["seed"] = args.seed

    note(f"Starting {model} ({mode}, {duration}s, {resolution}, {aspect})...")
    op = api_request("POST", f"{API_ROOT}/models/{model}:predictLongRunning", key,
                     {"instances": [instance], "parameters": params}, timeout=240)
    op_name = op.get("name")
    if not op_name:
        die("the API did not return an operation name", json.dumps(op)[:600])

    deadline = time.time() + args.timeout
    delay, waited = 10, 0
    while True:
        if time.time() > deadline:
            die(f"video generation timed out after {args.timeout}s",
                f"The job may still finish. Poll it manually:\n"
                f"  curl -H 'x-goog-api-key: $GEMINI_API_KEY' {API_ROOT}/{op_name}")
        time.sleep(delay)
        waited += delay
        status = api_request("GET", f"{API_ROOT}/{op_name}", key, timeout=60)
        if status.get("done"):
            break
        note(f"  ... rendering ({waited}s elapsed)")
        delay = min(delay + 5, 30)

    if status.get("error"):
        die(f"generation failed: {status['error'].get('message', status['error'])}")

    samples = (status.get("response", {}).get("generateVideoResponse", {})
               .get("generatedSamples", []))
    if not samples:
        raise_filtered(status.get("response", {}))
        die("no video returned", json.dumps(status)[:800])

    out_dir = default_output_dir(cfg, args.out_dir)
    files, source_uris = [], []
    for i, sample in enumerate(samples):
        uri = sample.get("video", {}).get("uri")
        if not uri:
            continue
        blob = api_request("GET", uri, key, timeout=300, raw=True)
        path = out_path(out_dir, args.tag or prompt, "video", "mp4", i, len(samples))
        with open(path, "wb") as f:
            f.write(blob)
        files.append(path)
        # Veo can only extend its OWN server-side output, so keep the URI —
        # a re-uploaded copy of the downloaded file is rejected. Valid ~2 days,
        # and only for the project whose key generated it.
        source_uris.append(uri)

    if not files:
        die("the operation finished but no downloadable video URI was present")

    # Bill for what actually came back, not for what was asked for.
    billed = video_rate(model, resolution) * duration * len(files)
    detail = {"mode": mode, "duration": duration, "resolution": resolution,
              "aspect": aspect, "count": len(files), "prompt": prompt[:200],
              "source_uris": source_uris}
    finish("video", model, files, billed, est, detail, cfg)


def resolve_extend_source(arg: str) -> str:
    """
    Turn --extend into a URI Veo will accept.

    Veo only extends its OWN server-side output: `Input video must be a video that was
    generated by VEO that has been processed`. Downloading a clip and re-uploading it
    through the Files API strips that provenance and is rejected, so a local path is
    resolved back to the URI recorded when the clip was generated.
    """
    if arg.startswith("https://generativelanguage.googleapis.com/"):
        return arg

    target = os.path.basename(os.path.expanduser(arg))
    for row in reversed(read_ledger()):
        if row.get("kind") != "video":
            continue
        uris = row.get("detail", {}).get("source_uris") or []
        for path, uri in zip(row.get("files", []), uris):
            if os.path.basename(path) == target:
                age_days = 99
                try:
                    stamp = datetime.fromisoformat(row["ts"])
                    age_days = (datetime.now(timezone.utc) - stamp).total_seconds() / 86400
                except (KeyError, ValueError):
                    pass
                if age_days > 2:
                    die(f"{target} was generated {age_days:.1f} days ago — Veo keeps source "
                        "clips for about 2 days",
                        "Regenerate the clip, then extend it while it is still on the server.")
                return uri

    die(f"can't extend {target}: no Veo source URI on record for it",
        "Veo only extends clips it generated itself, referenced server-side — an uploaded "
        "copy is rejected with 'Input video must be a video that was generated by VEO'.\n"
        "Extend a clip this skill generated (within ~2 days, on the same API key/project), "
        "or pass the URI directly. Arbitrary mp4s cannot be extended.")


def raise_filtered(response: dict):
    filtered = response.get("raiMediaFilteredCount") or response.get("raiMediaFilteredReasons")
    if filtered:
        die(f"the request was blocked by content filters: {filtered}",
            "Rephrase the prompt, or avoid depicting real people / restricted content.")


# --------------------------------------------------------------------------------------
# image — Nano Banana Pro
# --------------------------------------------------------------------------------------

def cmd_image(args, cfg, key):
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        die("a prompt is required")
    aspect, size = args.aspect, args.size.upper()
    if aspect not in IMAGE_ASPECTS:
        die(f"aspect must be one of {', '.join(IMAGE_ASPECTS)}")
    if size not in IMAGE_SIZES:
        die(f"size must be one of {', '.join(IMAGE_SIZES)}")
    refs = args.ref or []
    if len(refs) > 14:
        die("Nano Banana Pro accepts at most 14 reference images")
    if len(refs) > 6:
        warn("high-fidelity subject preservation is reliable up to ~6 object images "
             "(~5 for people); extra refs act as looser style guidance")

    count = max(1, args.count)
    est = estimate_image(prompt, len(refs), size, count)
    if args.estimate_only:
        print_estimate(est, cfg, month_spend())
        return
    enforce_budget(est, cfg, args)

    model = resolve_model("image", key, cfg, args.model)
    parts = [{"text": prompt}]
    for path in refs:
        data, mime = read_media(path)
        parts.append({"inlineData": {"mimeType": mime, "data": data}})

    gen_cfg = {
        "responseModalities": ["TEXT", "IMAGE"] if args.with_text else ["IMAGE"],
        "imageConfig": {"aspectRatio": aspect, "imageSize": size},
    }
    if args.seed is not None:
        gen_cfg["seed"] = args.seed

    out_dir = default_output_dir(cfg, args.out_dir)
    files, total_cost, captions = [], 0.0, []
    note(f"Generating {count} image(s) with {model} ({size}, {aspect})...")

    for n in range(count):
        cfg_n = dict(gen_cfg)
        if args.seed is not None and count > 1:
            cfg_n["seed"] = args.seed + n     # distinct but reproducible variations
        data = api_request("POST", f"{API_ROOT}/models/{model}:generateContent", key,
                           {"contents": [{"parts": parts}], "generationConfig": cfg_n},
                           timeout=300)
        candidates = data.get("candidates") or []
        if not candidates:
            die("no image returned — the prompt was most likely blocked by safety filters",
                json.dumps(data.get("promptFeedback", data))[:500])
        saved_any = False
        for part in candidates[0].get("content", {}).get("parts", []):
            if "inlineData" in part:
                ext = (part["inlineData"].get("mimeType", "image/png").split("/")[-1]
                       .replace("jpeg", "jpg"))
                path = out_path(out_dir, args.tag or prompt, "image", ext, len(files), count)
                with open(path, "wb") as f:
                    f.write(base64.b64decode(part["inlineData"]["data"]))
                files.append(path)
                saved_any = True
            elif part.get("text"):
                captions.append(part["text"].strip())
        if not saved_any:
            reason = candidates[0].get("finishReason", "unknown")
            die(f"image {n + 1} produced no image data (finishReason: {reason})",
                "Try rephrasing the prompt.")
        total_cost += actual_cost_from_usage("image", data.get("usageMetadata", {}))

    if captions and not JSON_MODE:
        for c in captions:
            print(f"MODEL NOTE: {c[:500]}")
    detail = {"size": size, "aspect": aspect, "refs": len(refs), "count": count,
              "prompt": prompt[:200]}
    finish("image", model, files, total_cost or est["total_usd"], est, detail, cfg)


# --------------------------------------------------------------------------------------
# speech — Gemini 3.1 Flash TTS
# --------------------------------------------------------------------------------------

def cmd_speech(args, cfg, key):
    text = " ".join(args.text).strip()
    if args.text_file:
        with open(os.path.expanduser(args.text_file)) as f:
            text = f.read().strip()
    if not text:
        die("nothing to say — pass text, or --text-file <path>")

    for v in filter(None, [args.voice, args.voice2]):
        if v not in VOICES:
            die(f"unknown voice '{v}'",
                "Available: " + ", ".join(sorted(VOICES)))
    if args.speaker2 and not args.voice2:
        die("--voice2 is required when --speaker2 is set")
    if args.voice2 and not args.speaker2:
        die("--speaker2 is required when --voice2 is set (2-speaker mode needs both names)")
    if args.style:
        text = f"{args.style.rstrip(':')}: {text}"

    est = estimate_speech(text)
    if args.estimate_only:
        print_estimate(est, cfg, month_spend())
        return
    enforce_budget(est, cfg, args)

    model = resolve_model("speech", key, cfg, args.model)
    if args.speaker2:
        speech_cfg = {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [
            {"speaker": args.speaker1,
             "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": args.voice}}},
            {"speaker": args.speaker2,
             "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": args.voice2}}},
        ]}}
    else:
        speech_cfg = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": args.voice}}}
    if args.language:
        speech_cfg["languageCode"] = args.language

    note(f"Synthesising with {model} ({args.voice}"
         f"{' + ' + args.voice2 if args.voice2 else ''})...")
    data = api_request("POST", f"{API_ROOT}/models/{model}:generateContent", key,
                       {"contents": [{"parts": [{"text": text}]}],
                        "generationConfig": {"responseModalities": ["AUDIO"],
                                             "speechConfig": speech_cfg}},
                       timeout=300)

    candidates = data.get("candidates") or []
    pcm = None
    mime = ""
    for part in (candidates[0].get("content", {}).get("parts", []) if candidates else []):
        if "inlineData" in part:
            pcm = base64.b64decode(part["inlineData"]["data"])
            mime = part["inlineData"].get("mimeType", "")
            break
    if not pcm:
        die("no audio returned — the text may have been blocked by safety filters",
            json.dumps(data.get("promptFeedback", data))[:500])

    rate = 24000
    m = re.search(r"rate=(\d+)", mime)
    if m:
        rate = int(m.group(1))

    out_dir = default_output_dir(cfg, args.out_dir)
    path = out_path(out_dir, args.tag or text, "speech", "wav", 0, 1)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)

    seconds = len(pcm) / 2 / rate
    cost = actual_cost_from_usage("speech", data.get("usageMetadata", {}))
    note(f"DURATION: {seconds:.1f}s")
    detail = {"voice": args.voice, "voice2": args.voice2, "seconds": round(seconds, 2),
              "chars": len(text)}
    finish("speech", model, [path], cost or est["total_usd"], est, detail, cfg)


# --------------------------------------------------------------------------------------
# estimate / setup / doctor / models / budget / ledger
# --------------------------------------------------------------------------------------

def cmd_estimate(args, cfg, key=None):
    if args.kind == "video":
        est = estimate_video(int(args.duration), args.resolution.lower(), max(1, args.count))
    elif args.kind == "image":
        est = estimate_image(" ".join(args.prompt), args.refs, args.size.upper(), max(1, args.count))
    else:
        text = " ".join(args.prompt)
        if args.text_file:
            text = open(os.path.expanduser(args.text_file)).read()
        est = estimate_speech(text, max(1, args.count))
    if JSON_MODE:
        print(json.dumps({"ok": True, **est, "month_spend_usd": month_spend(),
                          "month_budget_usd": cfg["budget"].get("monthly_usd")}, indent=2))
    else:
        print_estimate(est, cfg, month_spend())


def cmd_setup(args, cfg, key=None):
    changed = []
    if args.key_stdin:
        note("Paste the API key, then press Enter (input is not echoed to the transcript):")
        new_key = sys.stdin.readline().strip()
        if not new_key:
            die("no key received on stdin")
        cfg["api_key"] = new_key
        changed.append("api_key")
    elif args.key:
        cfg["api_key"] = args.key.strip()
        changed.append("api_key")
    for attr, path in (("video_model", ("models", "video")),
                       ("image_model", ("models", "image")),
                       ("speech_model", ("models", "speech"))):
        val = getattr(args, attr, None)
        if val:
            cfg[path[0]][path[1]] = ALIASES.get(val.lower(), val)
            changed.append(".".join(path))
    if args.out_dir:
        cfg["defaults"]["out_dir"] = os.path.expanduser(args.out_dir)
        changed.append("defaults.out_dir")
    if args.show:
        key_val = cfg.get("api_key", "")
        env_key = next((v for v in ("GEMINI_API_KEY", "GOOGLE_API_KEY") if os.environ.get(v)), None)
        shown = dict(cfg)
        shown["api_key"] = (key_val[:6] + "..." + key_val[-4:]) if key_val else ""
        print(json.dumps({"config_path": CONFIG_PATH, "ledger_path": LEDGER_PATH,
                          "key_from_env": env_key, "config": shown}, indent=2))
        return
    if not changed:
        die("nothing to set", "Try: setup --key-stdin | --key <k> | --out-dir <path> | --show")
    save_config(cfg)
    note(f"Saved {', '.join(changed)} to {CONFIG_PATH} (chmod 600).")
    note("This file is outside the skill folder, so updating or re-cloning the skill never "
         "touches your key.")


def cmd_doctor(args, cfg, key):
    ok = True
    print(f"config file     : {CONFIG_PATH} {'(exists)' if os.path.isfile(CONFIG_PATH) else '(not created yet)'}")
    env_key = next((v for v in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_AI_STUDIO_API_KEY")
                    if os.environ.get(v)), None)
    print(f"key source      : {'env ' + env_key if env_key else 'config file'}  "
          f"({key[:6]}...{key[-4:]})")
    print(f"output dir      : {default_output_dir(cfg)}")
    print(f"ledger          : {LEDGER_PATH}  (month to date {usd(month_spend())})")
    b = cfg["budget"]
    print(f"budget          : monthly {usd(b['monthly_usd']) if b.get('monthly_usd') else 'none'}"
          f" | per-run {usd(b['per_run_usd']) if b.get('per_run_usd') else 'none'}"
          f" | auto-approve under {usd(b.get('auto_approve_under_usd', 0))}")
    try:
        available = list_models(key, force=True)
        print(f"api reachable   : yes ({len(available)} models visible)")
    except SystemExit:
        raise
    print("")
    for kind in ("video", "image", "speech"):
        want = cfg["models"][kind]
        status = "OK" if want in available else "MISSING"
        line = f"  {kind:<7} {want:<32} {status}"
        if status == "MISSING":
            ok = False
            for pattern in FALLBACK_PATTERNS[kind]:
                matches = sorted((m for m in available if re.search(pattern, m)), reverse=True)
                if matches:
                    line += f" -> would use {matches[0]}"
                    break
        print(line)
    print("")
    print("billing check   : Veo 3.1 and Nano Banana Pro have NO free tier (TTS does). A 429")
    print("                  saying 'free_tier ... limit: 0' means the call fell back to the")
    print("                  free tier. Billing attaches per Google Cloud PROJECT, so a paid")
    print("                  account still fails if the key's project isn't linked -- check")
    print("                  the project beside your key at aistudio.google.com/apikey and")
    print("                  link it (console.cloud.google.com/billing/linkedaccount).")
    if not ok:
        print("\nPin a working model with:  media.py setup --<kind>-model <id>")


def cmd_models(args, cfg, key):
    available = list_models(key, force=True)
    groups = {
        "video (Veo)": [m for m in available if m.startswith("veo")],
        "image": [m for m in available if "image" in m or m.startswith("imagen")],
        "speech (TTS)": [m for m in available if "tts" in m],
    }
    if JSON_MODE:
        print(json.dumps({"ok": True, "configured": cfg["models"], "available": groups}, indent=2))
        return
    for title, items in groups.items():
        print(f"\n{title}:")
        for m in sorted(items):
            marker = "  <- configured" if m in cfg["models"].values() else ""
            print(f"  {m}{marker}")
    print("\nConfigured:", json.dumps(cfg["models"]))


def cmd_budget(args, cfg, key=None):
    changed = False
    if args.monthly is not None:
        cfg["budget"]["monthly_usd"] = None if args.monthly < 0 else args.monthly
        changed = True
    if args.per_run is not None:
        cfg["budget"]["per_run_usd"] = None if args.per_run < 0 else args.per_run
        changed = True
    if args.auto_approve_under is not None:
        cfg["budget"]["auto_approve_under_usd"] = max(0.0, args.auto_approve_under)
        changed = True
    if changed:
        save_config(cfg)

    spent = month_spend()
    b = cfg["budget"]
    rows = [r for r in read_ledger() if str(r.get("ts", "")).startswith(current_month())]
    by_kind = {}
    for r in rows:
        by_kind[r["kind"]] = round(by_kind.get(r["kind"], 0) + r.get("usd", 0), 6)

    if JSON_MODE:
        print(json.dumps({"ok": True, "month": current_month(), "spent_usd": spent,
                          "by_kind": by_kind, "jobs": len(rows), "budget": b}, indent=2))
        return
    print(f"Month {current_month()}")
    print(f"  spent      : {usd(spent)} across {len(rows)} job(s)")
    for kind, amount in sorted(by_kind.items(), key=lambda kv: -kv[1]):
        print(f"    {kind:<7} {usd(amount)}")
    print(f"  monthly cap: {usd(b['monthly_usd']) if b.get('monthly_usd') else 'none'}")
    if b.get("monthly_usd"):
        print(f"  remaining  : {usd(max(0, b['monthly_usd'] - spent))}")
    print(f"  per-run cap: {usd(b['per_run_usd']) if b.get('per_run_usd') else 'none'}")
    print(f"  auto-approve under: {usd(b.get('auto_approve_under_usd', 0))}")
    print(f"\nSet caps:  media.py budget --monthly 25 --per-run 5   (use -1 to remove a cap)")


def cmd_ledger(args, cfg, key=None):
    rows = read_ledger()[-args.limit:]
    if JSON_MODE:
        print(json.dumps({"ok": True, "rows": rows}, indent=2))
        return
    if not rows:
        print("No spend recorded yet.")
        return
    for r in rows:
        files = ", ".join(os.path.basename(f) for f in r.get("files", []))
        print(f"{r['ts']}  {r['kind']:<7} {usd(r['usd']):>10}  {r.get('model','')}  {files}")
    print(f"\nTotal shown: {usd(sum(r.get('usd', 0) for r in rows))}   "
          f"Month to date: {usd(month_spend())}")


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="media.py",
        description="Google AI Studio media generator — Veo 3.1, Nano Banana Pro, Gemini TTS",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Every generating command prices the job first and refuses to spend over the "
               "auto-approve threshold without --yes.",
    )
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--api-key", help="override the stored key for this call only")
    sub = p.add_subparsers(dest="cmd", required=True)

    def money(sp):
        sp.add_argument("--yes", "-y", action="store_true",
                        help="approve the cost and actually generate")
        sp.add_argument("--force", action="store_true", help="override budget caps for this run")
        sp.add_argument("--max-cost", type=float, default=None,
                        help="hard ceiling in USD for this single run")
        sp.add_argument("--estimate-only", action="store_true",
                        help="print the cost estimate and exit without generating")
        sp.add_argument("--out-dir", help="where to save output (default: auto-detected)")
        sp.add_argument("--tag", help="filename prefix for the output")
        sp.add_argument("--model", help="override the model ID for this call")

    # ---- video
    v = sub.add_parser("video", help="generate video with Veo 3.1 Standard")
    v.add_argument("prompt", nargs="*", help="what the video should show, including sound design")
    v.add_argument("--aspect", default=None, choices=VIDEO_ASPECTS)
    v.add_argument("--resolution", default=None, choices=VIDEO_RESOLUTIONS + ["720P", "1080P", "4K"])
    v.add_argument("--duration", type=int, default=None, choices=VIDEO_DURATIONS,
                   help="seconds (1080p/4k and reference images require 8)")
    v.add_argument("--count", type=int, default=1, help="how many videos to generate")
    v.add_argument("--negative", help="what to keep out of the video")
    v.add_argument("--seed", type=int, help="reproducible generation")
    v.add_argument("--person-generation", choices=VIDEO_PERSON,
                   help="default: allow_all for text-to-video, allow_adult otherwise")
    v.add_argument("--first-frame", help="image to start the video from (image-to-video)")
    v.add_argument("--last-frame", help="image to end on; needs --first-frame (interpolation)")
    v.add_argument("--ref", action="append",
                   help="reference image for subject/style consistency; repeat up to 3x")
    v.add_argument("--extend", help="a clip this skill generated, to continue for another 8s")
    v.add_argument("--timeout", type=int, default=900, help="seconds to wait for rendering")
    money(v)

    # ---- image
    i = sub.add_parser("image", help="generate or edit images with Nano Banana Pro")
    i.add_argument("prompt", nargs="*", help="what to create, or how to edit the references")
    i.add_argument("--aspect", default=None, choices=IMAGE_ASPECTS)
    i.add_argument("--size", default=None, choices=IMAGE_SIZES + ["1k", "2k", "4k"])
    i.add_argument("--count", type=int, default=1, help="how many images")
    i.add_argument("--ref", action="append",
                   help="reference/input image to edit or draw from; repeat up to 14x")
    i.add_argument("--seed", type=int, help="reproducible generation")
    i.add_argument("--with-text", action="store_true",
                   help="also return the model's text commentary")
    money(i)

    # ---- speech
    s = sub.add_parser("speech", help="generate speech with Gemini 3.1 Flash TTS")
    s.add_argument("text", nargs="*", help="what to say (prefix style directions with a colon)")
    s.add_argument("--text-file", help="read the script from a file instead")
    s.add_argument("--voice", default=None, help="voice for speaker 1")
    s.add_argument("--voice2", default=None, help="voice for speaker 2 (2-speaker mode)")
    s.add_argument("--speaker1", default="Speaker1", help="speaker 1 label used in the script")
    s.add_argument("--speaker2", default=None,
                   help="speaker 2 label used in the script; enables 2-speaker mode")
    s.add_argument("--language", default=None, help="BCP-47 code, e.g. en-US, ar-AE")
    s.add_argument("--style", help="delivery direction, e.g. 'Say warmly and slowly'")
    money(s)

    # ---- estimate
    e = sub.add_parser("estimate", help="price a job without generating")
    e.add_argument("kind", choices=["video", "image", "speech"])
    e.add_argument("prompt", nargs="*", help="prompt or script (affects image/speech pricing)")
    e.add_argument("--count", type=int, default=1)
    e.add_argument("--duration", type=int, default=8, choices=VIDEO_DURATIONS)
    e.add_argument("--resolution", default="720p", choices=VIDEO_RESOLUTIONS + ["720P", "1080P", "4K"])
    e.add_argument("--size", default="2K", choices=IMAGE_SIZES + ["1k", "2k", "4k"])
    e.add_argument("--refs", type=int, default=0, help="number of reference images")
    e.add_argument("--text-file", help="read the script from a file")

    # ---- setup
    st = sub.add_parser("setup", help="store the key and defaults outside the skill folder")
    st.add_argument("--key", help="API key (prefer --key-stdin so it stays out of shell history)")
    st.add_argument("--key-stdin", action="store_true", help="read the API key from stdin")
    st.add_argument("--video-model")
    st.add_argument("--image-model")
    st.add_argument("--speech-model")
    st.add_argument("--out-dir", help="default save location for generated media")
    st.add_argument("--show", action="store_true", help="print the current config (key masked)")

    sub.add_parser("doctor", help="check key, models, budget and billing state")
    sub.add_parser("models", help="list media models this key can reach")

    b = sub.add_parser("budget", help="show or set spend caps")
    b.add_argument("--monthly", type=float, help="monthly cap in USD (-1 removes it)")
    b.add_argument("--per-run", type=float, help="per-job cap in USD (-1 removes it)")
    b.add_argument("--auto-approve-under", type=float,
                   help="jobs cheaper than this run without --yes (default 0.05)")

    lg = sub.add_parser("ledger", help="print recent spend records")
    lg.add_argument("--limit", type=int, default=20)
    return p


def main():
    global JSON_MODE
    parser = build_parser()
    args = parser.parse_args()
    JSON_MODE = getattr(args, "json", False)
    cfg = load_config()

    # Fill unset generation options from stored defaults.
    d = cfg["defaults"]
    if args.cmd == "video":
        args.aspect = args.aspect or d["video"]["aspect"]
        args.resolution = args.resolution or d["video"]["resolution"]
        args.duration = args.duration or d["video"]["duration"]
    elif args.cmd == "image":
        args.aspect = args.aspect or d["image"]["aspect"]
        args.size = args.size or d["image"]["size"]
    elif args.cmd == "speech":
        args.voice = args.voice or d["speech"]["voice"]
        args.language = args.language or (d["speech"]["language"] or None)

    handlers = {
        "video": cmd_video, "image": cmd_image, "speech": cmd_speech,
        "estimate": cmd_estimate, "setup": cmd_setup, "doctor": cmd_doctor,
        "models": cmd_models, "budget": cmd_budget, "ledger": cmd_ledger,
    }
    needs_key = args.cmd in ("video", "image", "speech", "doctor", "models")
    if args.cmd in ("video", "image", "speech") and getattr(args, "estimate_only", False):
        needs_key = False
    key = resolve_api_key(getattr(args, "api_key", None)) if needs_key else None

    try:
        handlers[args.cmd](args, cfg, key)
    except KeyboardInterrupt:
        die("interrupted", "Any video job already submitted may still complete and be billed.")


if __name__ == "__main__":
    main()
