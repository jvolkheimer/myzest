"""[volk] YouTube recipe import.

YouTube pages carry no recipe markup, so the generic tiers in scrapers.py
always fail on them. This module, tried first for YouTube links:

  1. reads the video's metadata (title, channel, full description) from the
     page's ytInitialPlayerResponse, or from yt-dlp if the page doesn't work;
  2. tries a written-recipe page linked from the description (structured
     tiers only: recipe-scrapers, JSON-LD, microdata);
  3. otherwise parses the recipe out of the description itself;
  4. with the AI assistant enabled: writes steps (or the whole recipe) from
     the video's captions when the description has none, and tidies steps
     the parser couldn't separate cleanly.

parse_recipe_text() is plain text in, lists out, so it is unit-tested with real
descriptions in tests/fixtures/youtube/.
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# URL handling
# ---------------------------------------------------------------------------

_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def video_id(url: str) -> Optional[str]:
    """The 11-character id of a YouTube watch/short/live/embed/youtu.be link, else None."""
    try:
        p = urlparse(url if "://" in url else "https://" + url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if host not in _YT_HOSTS:
        return None
    if host.endswith("youtu.be"):
        cand = p.path.strip("/").split("/")[0]
    elif p.path == "/watch":
        cand = (parse_qs(p.query).get("v") or [""])[0]
    else:
        m = re.match(r"^/(shorts|live|embed|v)/([^/?#]+)", p.path)
        cand = m.group(2) if m else ""
    return cand if _ID_RE.match(cand or "") else None


def is_youtube_url(url: str) -> bool:
    return video_id(url) is not None


# ---------------------------------------------------------------------------
# Description parser
# ---------------------------------------------------------------------------

_BULLET_RE = re.compile(r"^\s*(?:[▪•·◦●○▫■□◆◇✓✔➤►▶→⁃∙*]|[-–—](?![-–—]))\s*")
_NUMBERED_RE = re.compile(r"^\s*(?:step\s*)?(\d{1,2})\s*[.):]\s+(?=\S)", re.I)
_URL_RE = re.compile(r"https?://\S+|www\.\S+|\b[a-z0-9-]+\.(?:com|net|org|co|io|ly|me|gg|tv|to)/\S*", re.I)
_TIMESTAMP_RE = re.compile(r"^\s*\(?\d{1,2}:\d{2}(?::\d{2})?\)?\s*[-–—:]?\s*\S")
_HASHTAGS_RE = re.compile(r"^(?:\s*#\w+)+\s*$")
_FRAC = "½¼¾⅓⅔⅛⅜⅝⅞"
_QTY_START_RE = re.compile(
    rf"^\s*(?:\d|[{_FRAC}]|(?:a|an|one|two|three|four|five|six|half|a few|few|several|pinch|dash|handful|"
    rf"splash|drizzle|glug|knob)\b)", re.I)

# Headings that start / switch a recipe part.
_ING_HEAD_RE = re.compile(r"\b(ingredients?|ingredientes|you(?:'|’)ll need|what you need|shopping list)\b", re.I)
_STEP_HEAD_RE = re.compile(r"\b(instructions?|method|directions?|steps?|preparation|how to make( it)?|procedure|"
                           r"instrucciones|preparación|elaboración)\b", re.I)
_RECIPE_HEAD_RE = re.compile(r"\b(recipes?|receta)\b", re.I)
# Headings that start a non-recipe block (skipped until the next recipe heading).
_NOISE_HEAD_RE = re.compile(
    r"\b(music|chapters?|timestamps?|gear|equipment i use|products?( used)?|tools?|kitchen (gear|tools)|"
    r"my (gear|store|shop|kit)|amazon|shop|store|merch|support|patreon|membership|follow|socials?|"
    r"instagram|tiktok|facebook|twitter|subscribe|newsletter|business|contact|sponsor(ed)?|"
    r"disclaimer|disclosure|editor|credits?|filmed|camera|affiliate|links?|cookbook|connect)\b", re.I)
# Lines that are noise wherever they appear.
_NOISE_LINE_RE = re.compile(
    r"(affiliate|amazon associate|commission|sponsor|promo code|discount code|use code\b|% off|"
    r"free trial|subscribe|patreon|ko-?fi|buy me a|follow (me|us)|instagram|tiktok|"
    r"#ad\b|this video is|thanks for watching|thank you for watching|business inquir|"
    r"all rights reserved|disclaimer|disclosure)", re.I)


def _strip_decor(line: str) -> str:
    """Drop emoji / decorative symbols at the ends and surrounding *, -, = runs."""
    s = re.sub(r"^[^\w(\u00BC-\u00BE\u2150-\u215E\"'¡¿]+", "", line.strip())
    s = re.sub(r"[\s*=~_\-–—\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]+$", "", s)
    return s.strip()


def _is_heading(line: str) -> bool:
    s = _strip_decor(line).rstrip(":").strip()
    if not s or len(s) > 60 or _URL_RE.search(s):
        return False
    if line.strip().endswith(":") and len(s.split()) <= 7:
        return True
    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8 and len(letters) >= 3:
        return not _QTY_START_RE.match(s)  # "2 CUPS FLOUR" is an ingredient
    if re.match(r"^for the\b", s, re.I) and len(s.split()) <= 6:
        return True
    return bool((_ING_HEAD_RE.search(s) or _STEP_HEAD_RE.search(s)) and len(s.split()) <= 4)


def _section_name(head: str) -> str:
    s = _strip_decor(head).rstrip(":").strip()
    s = re.sub(r"\b(recipes?|ingredients?|instructions?|method|directions?)\b", "", s, flags=re.I)
    s = re.sub(r"^for the\b", "", s, flags=re.I)
    s = re.sub(r"\s{2,}", " ", s).strip(" -–—:/")
    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        s = s.capitalize()
    return s[:1].upper() + s[1:]


def _is_noise(line: str) -> bool:
    s = line.strip()
    return bool(_URL_RE.search(s) or _TIMESTAMP_RE.match(s) or _HASHTAGS_RE.match(s) or _NOISE_LINE_RE.search(s))


def _looks_like_ingredient(s: str) -> bool:
    return bool(_QTY_START_RE.match(s)) and len(s) <= 110 and not re.search(r"[.!?]\s*$", s.rstrip(")"))


def _looks_like_step(s: str) -> bool:
    return len(s) >= 25 and (s.rstrip().endswith((".", "!", ")")) or len(s) >= 60)


def parse_recipe_text(text: str) -> Dict[str, Any]:
    """Pull ingredients and steps out of free text (a video description, a pasted recipe).

    Returns {ingredients: [...], steps: [...], sections: [...], intro: str, block: str}.
    Ingredients of a named sub-recipe get the section in parentheses, which
    Zest's ingredient parser stores as the ingredient's note.
    """
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    mode = None            # None | 'ing' | 'step' | 'noise'
    section = ""
    started = False        # saw a recipe heading or the first ingredient
    ings: List[Tuple[str, str]] = []      # (section, text)
    steps: List[Tuple[str, str]] = []
    intro: List[str] = []
    block: List[str] = []  # the recipe part of the text, for the AI tidy-up

    for raw in lines:
        line = raw.strip()
        if not line or re.fullmatch(r"[-–—=_*~.•▪]+", line):
            continue
        plain = _strip_decor(line)

        if _is_heading(line):
            if _ING_HEAD_RE.search(plain):
                mode, started = "ing", True
                block.append(plain)
                continue
            if _STEP_HEAD_RE.search(plain) and not _NOISE_HEAD_RE.search(plain):
                mode, started = "step", True
                block.append(plain)
                continue
            if _NOISE_HEAD_RE.search(plain) and not _RECIPE_HEAD_RE.search(plain):
                mode = "noise"
                continue
            # A named part ("STEW RECIPE", "BEEF STOCK DUPE", "For the glaze:").
            name = _section_name(line)
            if _RECIPE_HEAD_RE.search(plain) or started:
                started = True
                section = name if name else section
                mode = None
                block.append(plain)
                continue
            mode = None
            continue

        if _is_noise(line):
            continue
        if mode == "noise":
            continue

        bullet = bool(_BULLET_RE.match(line)) and not _NUMBERED_RE.match(line)
        body = _BULLET_RE.sub("", line, count=1).strip() if bullet else plain
        numbered = _NUMBERED_RE.match(line)
        if numbered and mode == "ing":          # "1. 2 cups flour" in a numbered ingredient list
            body, numbered = _NUMBERED_RE.sub("", line, count=1).strip(), None

        if numbered and (mode == "step" or (started and not _looks_like_ingredient(line))):
            steps.append((section, _NUMBERED_RE.sub("", line, count=1).strip()))
            block.append(line)
            continue
        if bullet and mode != "step" and len(body) <= 140 and not _looks_like_step_sentence(body):
            ings.append((section, body))
            started = True
            block.append(body)
            continue
        if mode == "ing" and len(body) <= 120 and not _looks_like_step_sentence(body):
            ings.append((section, body))
            block.append(body)
            continue
        if _looks_like_ingredient(body) and (started or mode == "ing") and mode != "step":
            ings.append((section, body))
            started = True
            block.append(body)
            continue
        if (mode == "step" or ings) and _looks_like_step(body):
            steps.append((section, body))
            block.append(body)
            mode = "step" if mode == "step" else mode
            continue
        if not started and len(body) >= 40:
            intro.append(body)

    sections = []
    for sec, _ in ings:
        if sec not in sections:
            sections.append(sec)
    label = len([s for s in sections if s]) >= 2 or (len(sections) >= 2)

    def tag(sec: str, txt: str) -> str:
        return f"{txt} ({sec})" if label and sec else txt

    step_secs = {sec for sec, _ in steps}
    return {
        "ingredients": [tag(sec, t) for sec, t in ings],
        "steps": [(f"{sec}: {t}" if len(step_secs) >= 2 and sec and sec != (sections[0] if sections else "") else t)
                  for sec, t in steps],
        "sections": [s for s in sections if s],
        "intro": " ".join(intro)[:500],
        "block": "\n".join(block),
    }


def _looks_like_step_sentence(s: str) -> bool:
    """A bulleted line that is really an instruction ("• Preheat the oven to 400F.")."""
    return len(s) > 70 and s.rstrip().endswith(".") and not _QTY_START_RE.match(s)


# ---------------------------------------------------------------------------
# Servings / times / title
# ---------------------------------------------------------------------------

def _minutes(txt: str) -> Optional[int]:
    h = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b", txt, re.I)
    m = re.search(r"(\d+)\s*(?:m|min|mins|minute|minutes)\b", txt, re.I)
    if not h and not m:
        return None
    return int(round(float(h.group(1)) * 60 if h else 0)) + (int(m.group(1)) if m else 0)


def find_meta(text: str) -> Dict[str, Optional[int]]:
    out: Dict[str, Optional[int]] = {"servings": None, "prep_time": None, "cook_time": None}
    m = re.search(r"\b(?:serves|servings?|yield|makes|portions?)\s*[:\-]?\s*(?:about\s*)?(\d{1,3})\b", text, re.I)
    if m:
        out["servings"] = int(m.group(1))
    for key, pat in (("prep_time", r"prep(?:aration)?\s*time"), ("cook_time", r"cook(?:ing)?\s*time")):
        m = re.search(pat + r"\s*[:\-]?\s*([^\n|,;]{1,30})", text, re.I)
        if m:
            out[key] = _minutes(m.group(1))
    return out


def clean_title(title: str) -> str:
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", title or "")
    t = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", t)          # (My Best Recipe of 2022)
    t = re.sub(r"\s*#\w+", "", t)
    t = re.split(r"\s+[|•]\s+", t)[0]                        # "Title | Channel"
    t = re.sub(r"\s{2,}", " ", t).strip(" -–—:|")
    letters = [c for c in t if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        small = {"a", "an", "and", "of", "the", "with", "in", "on", "for", "to", "or"}
        words = t.lower().split()
        t = " ".join(w if (i and w in small) else w[:1].upper() + w[1:] for i, w in enumerate(words))
    return t or (title or "").strip()


# ---------------------------------------------------------------------------
# Linked written recipe
# ---------------------------------------------------------------------------

_SKIP_DOMAINS = re.compile(
    r"(^|\.)(youtube\.com|youtu\.be|amzn\.to|amazon\.[a-z.]+|instagram\.com|facebook\.com|fb\.me|tiktok\.com|"
    r"twitter\.com|x\.com|threads\.net|pinterest\.[a-z.]+|patreon\.com|ko-fi\.com|buymeacoffee\.com|"
    r"linktr\.ee|spotify\.com|apple\.com|discord\.gg|discord\.com|twitch\.tv|epidemicsound\.com|"
    r"geni\.us|shopmy\.us|liketk\.it|rstyle\.me|bit\.ly)$", re.I)
_SKIP_PATHS = re.compile(r"/(cookbooks?|subscribe|newsletter|shop|store|merch|about|contact|courses?|"
                         r"membership|products?|gear|tools|collections?|category|tag)(/|$)", re.I)


def recipe_links(description: str) -> List[str]:
    """Links in a description that probably point at the written recipe, best first."""
    lines = (description or "").splitlines()
    scored: Dict[str, int] = {}
    for i, line in enumerate(lines):
        for m in re.finditer(r"https?://[^\s)\]>\"']+", line):
            url = m.group(0).rstrip(".,;:!")
            p = urlparse(url)
            host = (p.hostname or "").lower()
            if not host or _SKIP_DOMAINS.search(host) or _SKIP_PATHS.search(p.path):
                continue
            # Only the words just before the link (and the line above when the link
            # stands alone) say what it is; a long line can mention "recipe" elsewhere.
            before = line[:m.start()][-70:]
            ctx = before + " " + (lines[i - 1] if i and not before.strip() else "")
            if re.search(r"offer|sponsor|code\b|discount|% off|free trial|deal", ctx, re.I):
                continue
            score = 0
            if re.search(r"recipe|receta|printable|print\b|full instructions|written", ctx, re.I):
                score += 2
            if re.search(r"/[a-z0-9]+(?:-[a-z0-9]+){2,}/?$", p.path, re.I):
                score += 1
            if "recipe" in p.path.lower():
                score += 1
            if score >= 2:
                scored[url] = max(score, scored.get(url, 0))
    return [u for u, _ in sorted(scored.items(), key=lambda kv: -kv[1])][:2]


def _scrape_linked(url: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """(recipe, '') from a linked page via the structured tiers, or (None, reason)."""
    from bs4 import BeautifulSoup
    from .scrapers import (_HEADERS, _validate_url_ssrf, _scrape_with_library, _scrape_jsonld,
                           _scrape_microdata, blocked_reason)
    if _validate_url_ssrf(url):
        return None, "blocked address"
    try:
        r = requests.get(url, headers=_HEADERS, timeout=15, allow_redirects=True)
    except requests.exceptions.RequestException as e:
        return None, f"could not be reached ({e.__class__.__name__})"
    why = blocked_reason(r)
    if why:
        return None, why
    if r.status_code >= 400:
        return None, f"returned HTTP {r.status_code}"
    soup = BeautifulSoup(r.text, "html.parser")
    for fn in (lambda: _scrape_with_library(r.url, r.text), lambda: _scrape_jsonld(r.url, soup),
               lambda: _scrape_microdata(r.url, soup)):
        try:
            data = fn()
        except Exception as e:  # a broken site must not break the import
            logger.debug(f"linked tier failed for {url}: {e}")
            data = None
        if data and len(data.get("ingredients") or []) >= 2:
            return data, ""
    return None, "has no recipe data Zest can read"


# ---------------------------------------------------------------------------
# Video metadata and captions
# ---------------------------------------------------------------------------

class YouTubeError(Exception):
    pass


BOT_CHECK_MSG = ("YouTube asked for a bot check (\u201cSign in to confirm you\u2019re not a bot\u201d), so the video "
                 "can't be read right now. Try again later; it usually happens on VPN or datacenter addresses.")


def _meta_from_page(vid: str) -> Dict[str, Any]:
    from .scrapers import _HEADERS
    headers = dict(_HEADERS, **{"Accept-Language": "en-US,en;q=0.9"})
    r = requests.get(f"https://www.youtube.com/watch?v={vid}&hl=en", headers=headers, timeout=20,
                     cookies={"CONSENT": "YES+1", "SOCS": "CAI"})
    r.raise_for_status()
    m = re.search(r"ytInitialPlayerResponse\s*=\s*(\{.+?\})\s*;\s*(?:var\s|</script>)", r.text)
    if not m:
        raise YouTubeError("no player data on the page")
    player = json.loads(m.group(1))
    status = player.get("playabilityStatus") or {}
    reason = " ".join(str(status.get(k, "")) for k in ("status", "reason"))
    details = player.get("videoDetails") or {}
    if not details.get("title"):
        if re.search(r"bot|LOGIN_REQUIRED", reason, re.I):
            raise YouTubeError(BOT_CHECK_MSG)
        raise YouTubeError(f"YouTube didn't return the video ({status.get('reason') or status.get('status') or 'unknown'})")
    return {
        "title": details.get("title", ""),
        "author": details.get("author", ""),
        "description": details.get("shortDescription", ""),
        "length": int(details.get("lengthSeconds") or 0),
    }


def _ytdlp_info(vid: str) -> Dict[str, Any]:
    try:
        import yt_dlp
    except ImportError:
        raise YouTubeError("yt-dlp is not installed")
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.sanitize_info(ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False))
    except Exception as e:
        msg = str(e)
        if re.search(r"not a bot|sign in to confirm", msg, re.I):
            raise YouTubeError(BOT_CHECK_MSG)
        raise YouTubeError(f"yt-dlp could not read the video: {msg[:200]}")


def video_meta(vid: str) -> Dict[str, Any]:
    try:
        return _meta_from_page(vid)
    except (YouTubeError, requests.exceptions.RequestException, ValueError) as page_err:
        logger.info(f"YouTube page metadata failed for {vid} ({page_err}); trying yt-dlp")
        try:
            info = _ytdlp_info(vid)
        except YouTubeError as e:
            if "bot check" in str(e) or not isinstance(page_err, YouTubeError):
                raise
            raise page_err
        return {"title": info.get("title", ""), "author": info.get("uploader") or info.get("channel") or "",
                "description": info.get("description") or "", "length": int(info.get("duration") or 0)}


def transcript(vid: str, max_chars: int = 30000) -> Tuple[str, str]:
    """(caption text, '') or ('', reason). Prefers the creator's own subtitles over auto-captions."""
    try:
        import yt_dlp
    except ImportError:
        return "", "yt-dlp is not installed in this Zest image"
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
            lang = (info.get("language") or "en").split("-")[0]
            track = None
            for pool in (info.get("subtitles") or {}, info.get("automatic_captions") or {}):
                keys = [k for k in pool if k == lang or k.startswith(lang + "-")] or \
                       [k for k in pool if k.startswith("en")]
                keys.sort(key=lambda k: (not k.endswith("-orig"), k != lang, k))
                for k in keys:
                    track = next((f for f in pool[k] if f.get("ext") == "json3"), None)
                    if track:
                        break
                if track:
                    break
            if not track:
                return "", "the video has no captions"
            data = json.loads(ydl.urlopen(track["url"]).read().decode("utf-8", "replace"))
    except Exception as e:
        msg = str(e)
        if re.search(r"not a bot|sign in to confirm", msg, re.I):
            return "", "YouTube asked for a bot check"
        return "", f"captions could not be downloaded ({msg[:120]})"
    words = []
    for ev in data.get("events", []):
        t = "".join(s.get("utf8", "") for s in ev.get("segs") or []).replace("\n", " ").strip()
        if t and t != "[Music]":
            words.append(t)
    text = re.sub(r"\s{2,}", " ", " ".join(words)).strip()
    if not text:
        return "", "the captions are empty"
    return text[:max_chars], ""


def thumbnail_url(vid: str) -> str:
    for name in ("maxresdefault", "sddefault", "hqdefault"):
        url = f"https://i.ytimg.com/vi/{vid}/{name}.jpg"
        try:
            if requests.head(url, timeout=6).status_code == 200:
                return url
        except requests.exceptions.RequestException:
            break
    return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"


# ---------------------------------------------------------------------------
# The YouTube tier
# ---------------------------------------------------------------------------

def _messy(steps: List[str]) -> bool:
    if not steps:
        return False
    return any(len(s) > 900 for s in steps) or (len(steps) >= 4 and sum(len(s) for s in steps) / len(steps) < 30)


def scrape_youtube(url: str, ai_settings=None) -> Dict[str, Any]:
    """Returns {success, data, method, error, warnings, ai_assisted}."""
    from . import ai as ai_mod

    vid = video_id(url)
    warnings: List[str] = []
    try:
        meta = video_meta(vid)
    except YouTubeError as e:
        return {"success": False, "error": str(e)}
    except requests.exceptions.RequestException as e:
        return {"success": False, "error": f"Could not reach YouTube ({e.__class__.__name__})."}

    desc = meta["description"]
    title = clean_title(meta["title"])
    byline = f"From the video by {meta['author']}." if meta["author"] else "From a YouTube video."
    use_ai = bool(ai_settings and ai_settings.usable)
    base = {"title": title, "image_url": thumbnail_url(vid), "servings": None, "prep_time": None, "cook_time": None}

    # 1) A written recipe linked from the description.
    blocked = []
    for link in recipe_links(desc):
        data, why = _scrape_linked(link)
        if data:
            data = dict(data)
            data["title"] = data.get("title") or title
            data["image_url"] = data.get("image_url") or base["image_url"]
            data["description"] = "\n\n".join(x for x in (data.get("description", ""), byline,
                                                          f"Written recipe: {link}") if x)
            return {"success": True, "data": data, "method": "youtube + linked recipe", "warnings": warnings,
                    "ai_assisted": False}
        blocked.append(f"{urlparse(link).hostname} {why}")
    if blocked:
        warnings.append("The written recipe linked in the description couldn't be used: " + "; ".join(blocked) + ".")

    # 2) The description itself.
    parsed = parse_recipe_text(desc)
    meta_nums = find_meta(desc)
    ings, steps = parsed["ingredients"], parsed["steps"]
    method, ai_used = "youtube description", False

    def finish(ings, steps, extra=None):
        data = dict(base)
        data.update({k: v for k, v in meta_nums.items() if v})
        data.update({k: v for k, v in (extra or {}).items() if v})
        data["ingredients"], data["steps"] = ings, steps
        data["description"] = "\n\n".join(x for x in (parsed["intro"], byline) if x)
        return data

    if len(ings) >= 3 and len(steps) >= 2 and not _messy(steps):
        return {"success": True, "data": finish(ings, steps), "method": method, "warnings": warnings,
                "ai_assisted": False}

    # 3) AI: tidy messy steps, or write steps / the whole recipe from the captions.
    if use_ai and len(ings) >= 3 and _messy(steps):
        try:
            out = ai_mod.tidy_recipe_text(ai_settings, title, parsed["block"])
            if out.get("steps"):
                return {"success": True, "ai_assisted": True, "warnings": warnings,
                        "method": "youtube description + AI tidy-up",
                        "data": finish(out.get("ingredients") or ings, out["steps"],
                                       {"servings": out.get("servings"), "prep_time": out.get("prep_minutes"),
                                        "cook_time": out.get("cook_minutes")})}
        except ai_mod.AIError as e:
            warnings.append(f"AI tidy-up skipped: {e}.")

    if use_ai and len(steps) < 2:
        text, why = transcript(vid)
        if text:
            try:
                out = ai_mod.recipe_from_transcript(ai_settings, title, text, ings if len(ings) >= 3 else None)
                if out.get("steps") and (len(ings) >= 3 or len(out.get("ingredients") or []) >= 2):
                    note = ("Steps were written by AI from the video's captions."
                            if len(ings) >= 3 else
                            "Ingredients and steps were written by AI from the video's captions; amounts may be missing.")
                    warnings.append(note + " Check them against the video.")
                    return {"success": True, "ai_assisted": True, "warnings": warnings,
                            "method": "youtube captions + AI",
                            "data": finish(out.get("ingredients") or ings, out["steps"],
                                           {"servings": out.get("servings"), "prep_time": out.get("prep_minutes"),
                                            "cook_time": out.get("cook_minutes")})}
            except ai_mod.AIError as e:
                warnings.append(f"AI step-writing failed: {e}.")
        else:
            warnings.append(f"Couldn't use the captions: {why}.")

    # 4) Whatever the description gave, or a clear error.
    if len(ings) >= 3:
        if len(steps) < 2:
            warnings.append("The description lists ingredients but no steps." +
                            ("" if use_ai else " Turn on the AI assistant in Settings to write steps from the video's captions."))
        return {"success": True, "data": finish(ings, steps), "method": method, "warnings": warnings,
                "ai_assisted": False}

    parts = ["This video's description doesn't contain a recipe."]
    if blocked:
        parts.append("The written recipe it links to couldn't be read (" + "; ".join(blocked) + ").")
    if not use_ai:
        parts.append("Turn on the AI assistant in Settings to build the recipe from the video's captions.")
    else:
        parts += [w for w in warnings if w.startswith(("Couldn't use", "AI "))]
    return {"success": False, "error": " ".join(parts)}
