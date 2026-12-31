"""[volk] YouTube import: description parser and helpers (no network)."""
from pathlib import Path

import pytest

from app import youtube as yt

FIX = Path(__file__).parent / "fixtures" / "youtube"


def load(name):
    return (FIX / f"{name}.txt").read_text(encoding="utf-8")


def test_beef_stew_bullets_prose_steps_and_sub_recipe():
    r = yt.parse_recipe_text(load("beef_stew"))
    assert len(r["ingredients"]) == 21
    assert r["sections"] == ["Stew", "Beef stock dupe / flavorful cooking liquid"]
    assert r["ingredients"][0] == "5lb/2.5kg beef chuck (Stew)"
    assert "4 packets powdered gelatin (Stew)" in r["ingredients"]          # unbulleted line
    assert r["ingredients"][-1].endswith("(Beef stock dupe / flavorful cooking liquid)")
    assert len(r["steps"]) == 11
    assert r["steps"][0] == "Preheat oven to 500F/260C."
    assert r["steps"][-1].startswith("Beef stock dupe / flavorful cooking liquid: Stir")
    joined = " ".join(r["ingredients"] + r["steps"])
    for noise in ("amzn.to", "EPIDEMIC", "Intro", "#beefstew", "DISCLAIMER", "Athletic Greens"):
        assert noise not in joined


def test_chickpea_soup_ingredients_without_steps():
    text = load("chickpea_soup")
    r = yt.parse_recipe_text(text)
    assert len(r["ingredients"]) == 13 and r["steps"] == []
    assert r["ingredients"][5] == "4 15-ounce cans chickpeas - drained"
    assert "salt and pepper - to taste" in r["ingredients"]
    assert r["intro"].startswith("Today, we're making")
    assert yt.recipe_links(text) == ["https://www.sipandfeast.com/greek-inspired-chickpea-soup/"]


def test_numbered_steps_sections_and_meta():
    text = load("numbered_steps")
    r = yt.parse_recipe_text(text)
    assert r["ingredients"][:2] == ["2 lb baby potatoes", "3 tbsp olive oil"]
    assert "1 cup parsley leaves (Herb sauce)" in r["ingredients"]
    assert len(r["ingredients"]) == 7
    assert len(r["steps"]) == 5 and r["steps"][0].startswith("Boil the potatoes")
    assert yt.find_meta(text) == {"servings": 4, "prep_time": 10, "cook_time": 45}
    links = yt.recipe_links(text)
    assert links[0] == "https://example-cook.com/crispy-smashed-potatoes-recipe/"
    assert not any("helloknife" in l or "newsletter" in l for l in links)


def test_no_recipe():
    text = load("no_recipe")
    r = yt.parse_recipe_text(text)
    assert len(r["ingredients"]) < 3 and r["steps"] == []
    assert yt.recipe_links(text) == []


@pytest.mark.parametrize("url,vid", [
    ("https://www.youtube.com/watch?v=NLXYJZBR_HU", "NLXYJZBR_HU"),
    ("https://youtu.be/NLXYJZBR_HU?si=abc", "NLXYJZBR_HU"),
    ("https://www.youtube.com/shorts/NLXYJZBR_HU", "NLXYJZBR_HU"),
    ("https://m.youtube.com/watch?v=NLXYJZBR_HU&t=30", "NLXYJZBR_HU"),
    ("youtube.com/watch?v=NLXYJZBR_HU", "NLXYJZBR_HU"),
    ("https://www.youtube.com/@brianlagerstrom", None),
    ("https://example.com/watch?v=NLXYJZBR_HU", None),
])
def test_video_id(url, vid):
    assert yt.video_id(url) == vid


@pytest.mark.parametrize("raw,clean", [
    ("COMFORTING 1 POT BEEF STEW (My Best Recipe of 2022)", "Comforting 1 Pot Beef Stew"),
    ("Greek-Inspired Chickpea Soup | Sip and Feast", "Greek-Inspired Chickpea Soup"),
    ("The BEST Smashed Potatoes 🥔 #shorts", "The BEST Smashed Potatoes"),
])
def test_clean_title(raw, clean):
    assert yt.clean_title(raw) == clean


class _Resp:
    def __init__(self, status, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}


def test_blocked_reason():
    from app.scrapers import blocked_reason
    assert "Cloudflare" in blocked_reason(_Resp(403, "<title>Just a moment...</title>", {"server": "cloudflare"}))
    assert "HTTP 403" in blocked_reason(_Resp(403, "nope", {"server": "nginx"}))
    assert blocked_reason(_Resp(200, "<html>recipe</html>", {"server": "cloudflare"})) == ""
