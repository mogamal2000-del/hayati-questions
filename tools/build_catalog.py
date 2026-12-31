#!/usr/bin/env python3
"""Builds podcasts.json and courses.json for the «حياتي» app (run weekly by GitHub Actions).

Podcasts
  * Trending: Apple Podcasts' top charts. Egypt first, then Saudi Arabia and the Emirates (Arabic),
    then the United States and Britain (English).
  * Areas of life (religion, money, health, family …): the charted shows of each area first (in the
    same country order), then Apple's search results for the area's Arabic and English words.
  * Left out: shows Apple marks explicit; Quran recitation feeds (the app has its own checked Quran
    listening, and recitations uploaded by unknown accounts can't be checked); accounts that re-upload
    other people's books and series (block list); shows without an RSS feed.
  * Each show's language is read from the <language> of its own RSS feed (first 64 KB only).

Courses
  * courses-src.json is the hand-picked list (YouTube playlists and videos). Each link is checked with
    YouTube's oEmbed, which also gives the real title, channel and picture; dead links are dropped.

Nothing here needs a key. Apple allows about 20 search calls a minute, so searches are paced.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "Hayati-catalog/1.0 (+https://github.com/mogamal2000-del/hayati-questions)"

# ------------------------------------------------------------------ areas of life

AREAS = [
    # key, title, emoji, Apple genres, Arabic search words, English search words
    ("religion", "الدين والروح", "🕌", ["Religion & Spirituality", "Islam", "Spirituality"],
     ["بودكاست ديني", "السيرة النبوية", "تزكية النفس", "تفسير"], ["Islam podcast", "Islamic history"]),
    ("self", "تطوير الذات", "🌱", ["Self-Improvement", "Education", "How To"],
     ["تطوير الذات", "تنمية بشرية", "عادات النجاح"], ["self improvement", "personal development", "productivity"]),
    ("money", "الفلوس والبزنس", "💼", ["Business", "Investing", "Entrepreneurship", "Careers", "Management", "Marketing"],
     ["ريادة أعمال", "استثمار", "ادارة الفلوس"], ["personal finance", "investing", "entrepreneurship"]),
    ("health", "الصحة والرياضة", "💪", ["Health & Fitness", "Nutrition", "Fitness", "Medicine", "Mental Health", "Alternative Health"],
     ["صحة", "تغذية", "صحة نفسية", "لياقة"], ["health", "nutrition", "mental health", "fitness"]),
    ("family", "الأسرة والتربية", "👨‍👩‍👧", ["Kids & Family", "Parenting", "Relationships", "Education for Kids", "Stories for Kids"],
     ["تربية الأطفال", "العلاقات الزوجية", "الأسرة"], ["parenting", "relationships", "marriage"]),
    ("culture", "المجتمع والثقافة", "🗣️", ["Society & Culture", "Documentary", "Personal Journals", "Philosophy", "Arts", "Books"],
     ["ثقافة", "حوار", "كتب", "فلسفة"], ["culture", "books", "philosophy"]),
    ("history", "التاريخ", "🏛️", ["History"],
     ["تاريخ", "التاريخ الاسلامي", "حضارات"], ["history"]),
    ("science", "العلوم والتقنية", "🔬", ["Science", "Technology", "Natural Sciences", "Life Sciences", "Physics", "Astronomy", "Mathematics", "Social Sciences"],
     ["علوم", "تقنية", "ذكاء اصطناعي", "برمجة"], ["science", "technology", "artificial intelligence"]),
    ("news", "الأخبار والسياسة", "📰", ["News", "Government", "Politics", "Daily News", "News Commentary", "Business News", "Tech News"],
     ["أخبار", "سياسة", "اقتصاد"], ["news", "politics", "economy"]),
    ("sports", "الرياضة", "⚽", ["Sports", "Soccer", "Football", "Basketball", "Fantasy Sports", "Running"],
     ["كرة القدم", "رياضة"], ["football", "soccer", "sports"]),
    ("stories", "القصص والجريمة", "🕵️", ["Fiction", "True Crime", "Drama", "Science Fiction", "Comedy Fiction"],
     ["قصص", "جريمة", "رعب", "روايات"], ["true crime", "stories", "mystery"]),
    ("fun", "الكوميديا والترفيه", "😄", ["Comedy", "TV & Film", "Music", "Leisure", "Games", "Film Reviews", "Improv", "Stand-Up"],
     ["كوميدي", "سينما", "مسلسلات"], ["comedy", "movies", "pop culture"]),
    ("english", "تعلّم الإنجليزي", "🇬🇧", ["Language Learning"],
     ["تعلم الانجليزية", "انجليزي"], ["learn English", "English conversation"]),
]

TRENDS = [
    ("trend-eg", "🔥 الترند في مصر", ["eg"]),
    ("trend-ar", "الترند العربي (السعودية والإمارات)", ["sa", "ae"]),
    ("trend-en", "الترند الإنجليزي (أمريكا وبريطانيا)", ["us", "gb"]),
]
COUNTRY_ORDER = ["eg", "sa", "ae", "us", "gb"]

# Recitation feeds: the app's own Quran listening is checked; these can't be. Talks about the Quran
# (tafsir, reflections) stay.
RECITATION = re.compile(
    r"تلاو|مرتل|مجود|المصحف|القرآن الكريم|القران الكريم|قرآن كريم|قران كريم|Quran|Qur'?an|Koran|recitation|"
    r"العفاسي|المنشاوي|الحصري|عبد ?الباسط|المعيقلي|السديس|الشريم|إسلام صبحي|اسلام صبحي|خالد الجليل|العجمي|"
    r"Alafasy|Afasy|Minshawi|Hosary|Husary|Abdul ?Basit|Muaiqly|Sudais|Shuraim|Islam Sobhi|Ajmi",
    re.I,
)
ABOUT_QURAN = re.compile(r"تفسير|تدبر|تدبّر|خواطر|قصص القرآن|Tafs[ie]e?r|tadabbur|reflections", re.I)
ARABIC = re.compile(r"[\u0600-\u06FF]")


def load_json(name, default):
    path = os.path.join(ROOT, name)
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get(url, limit=None, tries=3):
    # Arabic in a link (a channel's handle) is sent percent-encoded.
    url = urllib.parse.quote(url, safe=":/?&=@%#+,;~")
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read(limit) if limit else r.read()
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                print("  failed:", url[:120], e, file=sys.stderr)
                return None
            time.sleep(2 + 3 * i)


def get_json(url):
    data = get(url)
    if data is None:
        return None
    try:
        return json.loads(data.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ Apple

def chart(country, n=100):
    """Ids of a country's top podcasts, best first."""
    data = get_json(f"https://rss.marketingtools.apple.com/api/v2/{country}/podcasts/top/{n}/podcasts.json")
    if not data:
        return []
    return [str(r["id"]) for r in data.get("feed", {}).get("results", []) if r.get("id")]


_last_search = [0.0]


def search(term, country, limit=25):
    # Apple asks for about 20 calls a minute at most.
    wait = 3.2 - (time.time() - _last_search[0])
    if wait > 0:
        time.sleep(wait)
    _last_search[0] = time.time()
    q = urllib.parse.urlencode({"term": term, "media": "podcast", "entity": "podcast", "country": country, "limit": limit})
    data = get_json("https://itunes.apple.com/search?" + q)
    return (data or {}).get("results", [])


def lookup(ids):
    out = {}
    ids = list(dict.fromkeys(ids))
    for i in range(0, len(ids), 150):
        part = ",".join(ids[i:i + 150])
        wait = 3.2 - (time.time() - _last_search[0])
        if wait > 0:
            time.sleep(wait)
        _last_search[0] = time.time()
        data = get_json("https://itunes.apple.com/lookup?entity=podcast&id=" + part)
        for r in (data or {}).get("results", []):
            if r.get("kind") == "podcast" or r.get("wrapperType") == "track":
                out[str(r.get("collectionId") or r.get("trackId"))] = r
    return out


def feed_language(url):
    """The <language> of a feed, from its first 64 KB; '' when not found."""
    head = get(url, limit=65536, tries=2)
    if not head:
        return ""
    m = re.search(rb"<language>\s*([A-Za-z\-]{2,8})\s*</language>", head)
    return m.group(1).decode().lower() if m else ""


# ------------------------------------------------------------------ podcasts

def keep(r, block):
    sid = str(r.get("collectionId") or r.get("trackId") or "")
    title = r.get("collectionName") or r.get("trackName") or ""
    author = r.get("artistName") or ""
    if not sid or sid in block["ids"]:
        return False, "blocked"
    if author.strip() in block["authors"]:
        return False, "re-uploader"
    if not r.get("feedUrl"):
        return False, "no feed"
    if "explicit" in (r.get("collectionExplicitness"), r.get("trackExplicitness")) or r.get("contentAdvisoryRating") == "Explicit":
        return False, "explicit"
    text = title + " " + author
    if RECITATION.search(text) and not ABOUT_QURAN.search(text):
        return False, "recitation"
    if (r.get("trackCount") or 0) < 2:
        return False, "too few episodes"
    return True, ""


def build_podcasts():
    block = load_json("podcasts-block.json", {"ids": [], "authors": []})
    block = {"ids": set(map(str, block.get("ids", []))), "authors": set(block.get("authors", []))}
    picks = load_json("podcasts-picks.json", {})

    charts = {}
    for c in COUNTRY_ORDER:
        charts[c] = chart(c)
        print(f"chart {c}: {len(charts[c])}")

    found = {}  # area -> list of (country, ids) from searches
    searched = []
    for key, _t, _e, _g, ar_words, en_words in AREAS:
        lst = []
        for w in ar_words:
            for c in ("eg", "sa"):
                res = search(w, c)
                lst += [str(r.get("collectionId")) for r in res if r.get("collectionId")]
                searched += res
        for w in en_words:
            res = search(w, "us")
            lst += [str(r.get("collectionId")) for r in res if r.get("collectionId")]
            searched += res
        found[key] = lst
        print(f"search {key}: {len(lst)}")

    all_ids = []
    for c in COUNTRY_ORDER:
        all_ids += charts[c]
    for key in found:
        all_ids += found[key]
    for key, ids in picks.items():
        all_ids += [str(i) for i in ids]
    info = lookup(all_ids)
    # Search results already carry everything; use them where the lookup missed.
    for r in searched:
        sid = str(r.get("collectionId"))
        info.setdefault(sid, r)
    print("shows looked up:", len(info))

    reasons = {}
    shows = {}
    for sid, r in info.items():
        ok, why = keep(r, block)
        if not ok:
            reasons[why] = reasons.get(why, 0) + 1
            continue
        shows[sid] = r
    print("kept:", len(shows), "left out:", reasons)

    # Languages from the feeds themselves.
    out_shows = {}
    for sid, r in shows.items():
        title = r.get("collectionName") or ""
        author = r.get("artistName") or ""
        lang = feed_language(r["feedUrl"])
        if lang.startswith("ar"):
            l = "ar"
        elif lang:
            l = "ar" if ARABIC.search(title + author) else "en"
        else:
            l = "ar" if ARABIC.search(title + author) else "en"
        out_shows[sid] = {
            "t": title,
            "a": author,
            "f": r["feedUrl"],
            "i": r.get("artworkUrl600") or r.get("artworkUrl100") or "",
            "g": r.get("primaryGenreName") or "",
            "gs": [g for g in (r.get("genres") or []) if g != "Podcasts"],
            "l": l,
            "n": r.get("trackCount") or 0,
            "d": (r.get("releaseDate") or "")[:10],
        }

    def ranked(ids):
        return [i for i in dict.fromkeys(ids) if i in out_shows]

    shelves = []
    for key, title, countries in TRENDS:
        ids = []
        for c in countries:
            ids += charts[c]
        ids = ranked(ids)
        shelves.append({"key": key, "title": title, "kind": "trend", "ids": ids[:100]})

    chart_order = []
    for c in COUNTRY_ORDER:
        chart_order += charts[c]
    chart_order = ranked(chart_order)
    for key, title, emoji, genres, _ar, _en in AREAS:
        g = set(genres)
        in_area = [i for i in chart_order if out_shows[i]["g"] in g or g & set(out_shows[i]["gs"])]
        ids = ranked([str(i) for i in picks.get(key, [])] + in_area + found.get(key, []))
        shelves.append({"key": key, "title": title, "emoji": emoji, "kind": "area", "ids": ids[:60]})

    used = set(i for s in shelves for i in s["ids"])
    out_shows = {k: v for k, v in out_shows.items() if k in used}
    for v in out_shows.values():
        v.pop("gs", None)
    return {"v": 1, "updated": date.today().isoformat(), "shelves": shelves, "shows": out_shows}


# ------------------------------------------------------------------ courses

def oembed(url):
    q = urllib.parse.urlencode({"url": url, "format": "json"})
    return get_json("https://www.youtube.com/oembed?" + q)


def channel_meta(url):
    """A channel page's name and picture (its og: tags); None when the page isn't a channel."""
    data = get(url, tries=2)
    if not data:
        return None
    html = data.decode("utf-8", "replace")

    def meta(prop):
        m = re.search(r'<meta property="og:%s" content="([^"]*)"' % prop, html)
        return m.group(1) if m else ""

    import html as _html
    title = _html.unescape(meta("title"))
    og_url = meta("url")
    if not title or ("/channel/" not in og_url and "/@" not in og_url):
        return None
    return {"title": title, "author_name": title, "thumbnail_url": meta("image")}


def build_courses():
    src = load_json("courses-src.json", {"categories": [], "courses": []})
    out = []
    dropped = []
    for c in src.get("courses", []):
        urls = c.get("urls") or [c.get("url")]
        meta = None
        used = None
        for u in urls:
            if not u:
                continue
            meta = channel_meta(u) if c.get("kind") == "channel" else oembed(u)
            time.sleep(0.5)
            if meta:
                used = u
                break
        if not meta:
            dropped.append(c.get("id"))
            continue
        item = {k: v for k, v in c.items() if k != "urls"}
        item["url"] = used
        item["open"] = used.rstrip("/") + "/playlists" if c.get("kind") == "channel" else used
        item["t"] = c.get("t") or meta.get("title", "")
        item["c"] = c.get("c") or meta.get("author_name", "")
        item["img"] = meta.get("thumbnail_url", "")
        out.append(item)
        print("  course:", item["id"], "->", item["t"], "|", item["c"])
    print("courses kept:", len(out), "dropped:", dropped)
    return {"v": 1, "updated": date.today().isoformat(), "categories": src.get("categories", []), "courses": out}


def write(name, data):
    path = os.path.join(ROOT, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


if __name__ == "__main__":
    what = sys.argv[1:] or ["podcasts", "courses"]
    if "podcasts" in what:
        p = build_podcasts()
        # A failed run (Apple not answering) must never empty the app's list.
        if sum(len(s["ids"]) for s in p["shelves"]) >= 100:
            write("podcasts.json", p)
        else:
            print("too few podcasts; podcasts.json left as it was")
    if "courses" in what:
        c = build_courses()
        if len(c["courses"]) >= 10:
            write("courses.json", c)
        else:
            print("too few courses; courses.json left as it was")
