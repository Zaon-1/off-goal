#!/usr/bin/env python3
"""OFF GOAL — сборщик автоленты «Прямо сейчас».

Что делает скрипт:
1. Читает data/sources.json (источники) и data/manual.json (ручные материалы).
2. Забирает RSS/Atom и JSON-ленту ESPN (только стандартная библиотека Python).
3. Фильтрует по свежести и виду спорта, убирает дубли.
4. Определяет рубрику по ключевым словам.
5. Переводит и готовит выжимку + контекст через OpenAI-совместимый LLM
   (переменные окружения LLM_API_KEY, LLM_BASE_URL, LLM_MODEL).
   Результаты кэшируются в data/enrich-cache.json, чтобы не тратить токены
   на уже обработанные материалы. Без LLM — бесплатный перевод (опционально)
   или оригинал с пометкой.
6. Пишет data/news.json и офлайн-копию js/news-fallback.js.

Запуск:  python scripts/fetch_news.py
Проверка без записи:  python scripts/fetch_news.py --dry-run
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import email.utils
import gzip
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES_PATH = ROOT / "data" / "sources.json"
MANUAL_PATH = ROOT / "data" / "manual.json"
NEWS_PATH = ROOT / "data" / "news.json"
FALLBACK_PATH = ROOT / "js" / "news-fallback.js"
CACHE_PATH = ROOT / "data" / "enrich-cache.json"

USER_AGENT = (
    "Mozilla/5.0 (compatible; OffGoalNewsBot/1.0; +https://github.com/) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
ALLOWED_CATEGORIES = (
    "rpl",
    "epl",
    "laliga",
    "seriea",
    "bundesliga",
    "ucl",
    "transfers",
    "world",
)
CATEGORY_LABELS = {
    "rpl": "РПЛ",
    "epl": "АПЛ",
    "laliga": "Ла Лига",
    "seriea": "Серия А",
    "bundesliga": "Бундеслига",
    "ucl": "Еврокубки",
    "transfers": "Трансферы",
    "world": "Мир",
}
# При равенстве очков приоритет у трансферов, еврокубков и РПЛ.
CATEGORY_PRIORITY = (
    "transfers",
    "ucl",
    "rpl",
    "epl",
    "laliga",
    "seriea",
    "bundesliga",
    "world",
)
FALLBACK_SOURCE = {
    "id": "manual",
    "name": "Редакция OFF GOAL",
    "country": "Россия",
    "lang": "ru",
    "homepage": "",
}


# ---------------------------------------------------------------------------
# Утилиты
# ---------------------------------------------------------------------------


def log(message: str) -> None:
    print(message, flush=True)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso_z(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off")


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def html_to_text(value: str) -> str:
    if not value:
        return ""
    s = str(value)
    s = re.sub(r"<!\[CDATA\[|\]\]>", " ", s)
    s = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", s, flags=re.I | re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def clean_text(value, limit: int = 0) -> str:
    s = html_to_text("" if value is None else str(value))
    if limit and len(s) > limit:
        cut = s[: max(1, limit - 1)]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(" ,;:.-—–(") + "…"
    return s


def parse_date(value):
    """Возвращает datetime в UTC или None."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(s)
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
            return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    iso = s.replace("Z", "+00:00").replace("z", "+00:00")
    iso = re.sub(r"(\.\d{6})\d+", r"\1", iso)
    try:
        parsed = dt.datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%d.%m.%Y %H:%M",
        "%d.%m.%Y",
    ):
        try:
            return dt.datetime.strptime(s, fmt).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
    return None


def normalize_text_key(text: str) -> str:
    s = (text or "").lower().replace("ё", "е")
    return re.sub(r"[^a-zа-я0-9]+", " ", s).strip()


def normalize_url(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url.strip())
        host = (parts.netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        path = parts.path.rstrip("/")
        query = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            if not k.lower().startswith("utm_")
            and k.lower() not in ("fbclid", "gclid", "yclid", "_gl", "ref")
        ]
        qs = urllib.parse.urlencode(sorted(query))
        return host + path + ("?" + qs if qs else "")
    except ValueError:
        return (url or "").split("?")[0].rstrip("/")


def short_hash(value: str, length: int = 8) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:length]


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def http_get(url: str, timeout: int = 25) -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": (
            "application/rss+xml, application/atom+xml, application/xml, "
            "application/json, text/xml;q=0.9, */*;q=0.8"
        ),
        "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8,es;q=0.7,it;q=0.6,de;q=0.5",
        "Accept-Encoding": "gzip",
    }
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        encoding_header = (response.headers.get("Content-Encoding") or "").lower()
        charset = None
        try:
            charset = response.headers.get_content_charset()
        except Exception:
            charset = None
    if "gzip" in encoding_header or raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError:
            pass
    return decode_body(raw, charset)


def decode_body(raw: bytes, charset=None) -> str:
    if raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig", errors="replace")
    if charset and charset.lower() not in ("iso-8859-1", "latin-1", "cp1252"):
        try:
            return raw.decode(charset, errors="replace")
        except (LookupError, UnicodeDecodeError):
            pass
    match = re.search(rb'encoding=["\']([A-Za-z0-9_\-]+)["\']', raw[:500])
    if match:
        declared = match.group(1).decode("ascii", errors="ignore")
        try:
            return raw.decode(declared, errors="replace")
        except (LookupError, UnicodeDecodeError):
            pass
    return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Парсеры источников
# ---------------------------------------------------------------------------


def _node_text(node) -> str:
    return "".join(node.itertext())


def parse_feed(text: str):
    """RSS 2.0 / RDF / Atom → список словарей title, summary, url, published, image."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text.lstrip("\ufeff \r\n\t"))
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError:
        # Некоторые ленты содержат несколько корней или мусор в начале — ищем <rss>/<feed>.
        start = -1
        for marker in ("<rss", "<feed", "<rdf:RDF"):
            pos = cleaned.find(marker)
            if pos != -1 and (start == -1 or pos < start):
                start = pos
        if start == -1:
            raise
        root = ET.fromstring(cleaned[start:])

    entries = []
    nodes = [node for node in root.iter() if local_name(node.tag) in ("item", "entry")]
    for node in nodes:
        data = {"title": "", "summary": "", "url": "", "published": "", "image": ""}
        for child in list(node):
            name = local_name(child.tag)
            if name == "title" and not data["title"]:
                data["title"] = _node_text(child).strip()
            elif name in ("description", "summary", "encoded", "content") and not data["summary"]:
                chunk = _node_text(child).strip()
                if chunk:
                    data["summary"] = chunk
            elif name == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").strip().lower()
                text_link = (child.text or "").strip()
                candidate = href or text_link
                if candidate:
                    if not data["url"] or (rel == "alternate" and href):
                        data["url"] = candidate
            elif name in ("pubdate", "published", "updated", "date", "issued", "modified"):
                stamp = _node_text(child).strip()
                if stamp and not data["published"]:
                    data["published"] = stamp
            elif name == "guid" and not data["url"]:
                guid = _node_text(child).strip()
                if guid.startswith("http://") or guid.startswith("https://"):
                    data["url"] = guid
        if not data["image"]:
            for child in list(node):
                name = local_name(child.tag)
                if name not in ("enclosure", "thumbnail", "content", "image"):
                    continue
                url = (child.attrib.get("url") or child.attrib.get("href") or "").strip()
                mime = (child.attrib.get("type") or "").lower()
                medium = (child.attrib.get("medium") or "").lower()
                if url and (
                    mime.startswith("image")
                    or medium == "image"
                    or name in ("thumbnail", "image")
                ):
                    data["image"] = url
                    break
        entries.append(data)
    return entries


def parse_espn_json(text: str):
    payload = json.loads(text)
    articles = payload.get("articles") if isinstance(payload, dict) else None
    if not isinstance(articles, list):
        return []
    entries = []
    for article in articles:
        if not isinstance(article, dict):
            continue
        kind = str(article.get("type") or "").lower()
        if kind == "media":
            continue
        headline = article.get("headline") or article.get("title") or ""
        description = article.get("description") or ""
        links = article.get("links") or {}
        web = links.get("web") if isinstance(links, dict) else None
        url = (web or {}).get("href") if isinstance(web, dict) else ""
        if not url and article.get("id"):
            url = "https://www.espn.com/soccer/story/_/id/%s" % article["id"]
        image = ""
        images = article.get("images") or []
        if isinstance(images, list) and images and isinstance(images[0], dict):
            image = images[0].get("url") or ""
        entries.append(
            {
                "title": headline,
                "summary": description,
                "url": url or "",
                "published": article.get("published") or "",
                "image": image,
            }
        )
    return entries


# ---------------------------------------------------------------------------
# Фильтры и классификация
# ---------------------------------------------------------------------------

FOOTBALL_UNAMBIGUOUS_RE = re.compile(
    r"футбол|футбольн|футболист|\bфк\b|\bрпл\b|\bапл\b|ла\s+лиг|"
    r"лиг[аиуе]\s+(?:чемпионов|европы|конференц)|еврокуб|уефа|фифа|трансфер|"
    r"аренд|пенальти|дерби|football|soccer|premier league|la liga|serie a|"
    r"bundesliga|champions league|europa league|world cup|fifa|uefa|transfer|loan|"
    r"fichaje|mercado de (?:fichajes|invierno)|calciomercato|mercato|"
    r"matchday|kick-off|full-time",
    re.I,
)
FOOTBALL_AMBIGUOUS_RE = re.compile(
    r"\bгол(ы|а|ов|ом|е)?\b|забил|мяч|голкипер|вратар|хавбек|вингер|нападающ|"
    r"форвард|полузащит|защитник|\bgoal(s)?\b|striker|midfielder|defender|"
    r"goalkeeper|winger|derby|head coach|signing|offside|corner kick|"
    r"penalty|match ball",
    re.I,
)
FOOTBALL_CLUBS_RE = re.compile(
    r"зенит|спартак|цска|локомотив|краснодар|барселон|барс[аыуе]\b|реал\s+мадрид|"
    r"атлетико|севиль|бетис|валенси|бавари|дортмунд|борусси|леверкузен|байер\w*|"
    r"лейпциг|ювентус|наполи|лацио|аталанта|фиорентина|арсенал|ливерпул|челси|"
    r"тоттенхэм|тоттенхем|ньюкасл|эвертон|манчестер|ман\s+юнайтед|\bмю\b|\bпсж\b|"
    r"barcelona|real madrid|atletico|sevilla|bayern|dortmund|juventus|napoli|"
    r"arsenal|liverpool|chelsea|tottenham|newcastle|manchester|everton|psg|marseille|"
    r"milan|inter|roma|lazio|atalanta",
    re.I,
)
OTHER_SPORT_RE = re.compile(
    r"хокке|\bкхл\b|\bнхл\b|\bнба\b|баскетбол|теннис|\bбокс\b|боксёр|боксер|\bмма\b|"
    r"\bufc\b|формул[аы]\s*-?\s*1|биатлон|лыжн|фигурн|волейбол|гандбол|регби|крикет|"
    r"дартс|снукер|шахмат|киберспорт|лёгк(ая|ой)\s+атлетик|легк(ая|ой)\s+атлетик|"
    r"плаван|дзюдо|тхэквондо|борьб|basketball|hockey|tennis|boxing|\bmma\b|"
    r"formula one|nascar|\bgolf\b|baseball|cricket|rugby|\bnba\b|\bnfl\b|\bmlb\b|"
    r"volleyball|handball|biathlon|skiing|skating|swimming|balonmano|ciclismo|boxeo|"
    r"tenis|f1\b|moto gp|motogp|atletismo|nataci[oó]n|esgrima|ajedrez",
    re.I,
)
# Слаги разделов в URL: помогают отсечь другие виды спорта в общих лентах.
FOOTBALL_SLUGS = {"football", "soccer", "futbol", "fútbol", "calcio", "fussball", "futebol"}
OTHER_SPORT_SLUGS = {
    "basketball", "hockey", "boxing", "mma", "ufc", "tennis", "figure-skating",
    "figureskating", "athletics", "aquatics", "cybersport", "esports", "auto",
    "formula-1", "motorsport", "volleyball", "handball", "biathlon", "skiing",
    "skating", "gymnastics", "chess", "rugby", "cricket", "darts", "snooker",
    "table-tennis", "badminton", "wrestling", "judo", "taekwondo", "swimming",
    "fencing", "weightlifting", "triathlon", "sailing", "golf", "nascar", "nfl",
    "nba", "mlb", "nhl", "boxeo", "tenis", "balonmano", "ciclismo", "motor", "f1",
    "atletismo", "natacion", "mas-deportes", "otros-deportes", "polideportivo",
}

CATEGORY_PATTERNS = {
    "transfers": [
        r"трансфер",
        r"аренд",
        r"шорт[\s-]?лист",
        r"short[\s-]?list",
        r"\btransfer",
        r"\btransfer talk\b",
        r"\bloan\b",
        r"\bbid\b",
        r"\bfee\b",
        r"переход(?:ит|а|у|ом|е|ы|ов)?\b",
        r"перейд(?:ет|ёт|ут)",
        r"переш[её]л",
        r"покупк",
        r"купит|купить|продаст|продать",
        r"интересуется|интерес к",
        r"претендует",
        r"хочет\s+(?:купить|арендовать|подписать|видеть|получить)",
        r"готов[ыа]?\s+(?:купить|заплатить|предложить|продать)",
        r"предложени[ея]\s+(?:по|о)",
        r"свободн\w+\s+агент",
        r"here we go",
        r"€\s?\d",
        r"\bмлн\b|\bмиллион",
        r"\beye(?:s|ing)?\b",
        r"\bshortlist\b",
        r"\bjoin(?:s|ed|ing)?\b",
        r"\bmove to\b",
        r"\b(?:sign|signs|signed)\s+(?:a\s+)?(?:deal|contract)\b",
        r"\b(?:target|targets)\b",
        r"fichaje|fichar|traspaso|cesi[oó]n|mercado\s+de\s+(?:fichajes|invierno)|"
        r"rumores\s+de\s+(?:fichajes|mercado)",
        r"mercato|acquist|cession|prestito|offerta",
        r"wechsel|gerücht|verpflicht",
    ],
    "ucl": [
        r"лиг[аиуе]\s+чемпионов",
        r"champions league",
        r"лиг[аиуе]\s+европы",
        r"europa league",
        r"conference league",
        r"лиг[аиуе]\s+конференц",
        r"еврокуб",
        r"\buefa\b|\bуефа\b",
        r"суперкубок\s+уефа",
        r"финал\s+лч",
        r"плей-офф\s+лч",
    ],
    "rpl": [
        r"\bрпл\b",
        r"российск\w+\s+премьер|премьер-лиг\w*\s+россии",
        r"зенит",
        r"спартак",
        r"цска",
        r"локомотив",
        r"динамо",
        r"краснодар",
        r"рубин",
        r"ростов",
        r"крыль[яев]+\s+советов",
        r"балтик",
        r"акрон",
        r"оренбург",
        r"пари\s*нн",
        r"ахмат",
        r"сочи\b",
        r"кубок\s+россии",
        r"\bрфс\b",
        r"махачкал",
        r"черноморец",
        r"урал\w*",
        r"факел",
        r"торпедо",
        r"шиник",
        r"родина\b",
    ],
    "epl": [
        r"\bапл\b",
        r"premier league",
        r"манчестер\s+юнайтед",
        r"ман\s+юнайтед",
        r"\bман\s+сити\b",
        r"манчестер\s+сити",
        r"арсенал",
        r"ливерпул",
        r"челси",
        r"тоттенхэм|тоттенхем|шпор",
        r"ньюкасл",
        r"астон\s+вилл",
        r"вест\s+хэм",
        r"эвертон",
        r"бритон",
        r"кристал\s+пэлас",
        r"фулхэм",
        r"борнмут",
        r"вулверхэмптон|вулвз",
        r"рэшфорд",
        r"эдегор|odegaard",
        r"почеттино|pochettino",
        r"артета|arteta",
        r"гвардиол|guardiola",
        r"man utd|man united|manchester united|manchester city|tottenham|newcastle|"
        r"liverpool|chelsea|arsenal|everton|brighton|aston villa|west ham|rashford",
    ],
    "laliga": [
        r"ла\s+лиг",
        r"\blaliga\b",
        r"\bla liga\b",
        r"примера",
        r"барселон|барс[аыуе]\b|barcelona|barca",
        r"реал\s+мадрид|real madrid",
        r"\bреал(?:е|а|у|ом)?\b",
        r"реал\s+сосьедад|real sociedad",
        r"атлетико|atletico",
        r"севиль|sevilla",
        r"бетис|betis",
        r"валенси|valencia",
        r"вильярреал|villarreal",
        r"жирона|girona",
        r"атлетик\s+бильбао|athletic",
        r"осасун|osasuna",
        r"сельта|celta",
        r"эспаньол|espanyol",
        r"мальорк|mallorca",
        r"райо|rayo",
        r"алавес|alaves",
        r"хетафе|getafe",
        r"ямаль|yamal",
        r"флик|flick",
        r"кам?авинга|camavinga",
        r"моуринью|mourinho",
        r"\bиспан\w*|spain",
    ],
    "seriea": [
        r"сери[июя]\s*а\b",
        r"serie a",
        r"\bинтер(?:а|у|ом|е)?\b|\binter\b",
        r"милан\w*|\bmilan\b",
        r"ювентус|juventus",
        r"наполи|napoli",
        r"р[ио]м[аеу]?\b|\broma\b",
        r"лацио|lazio",
        r"аталанта|atalanta",
        r"фиорентина|fiorentina",
        r"болонь|bologna",
        r"торно|toro",
        r"дзаниоло|zaniolo",
        r"де\s+бр[ёе]йне|de bruyne",
        r"\bитали[яию]\w*|italy",
    ],
    "bundesliga": [
        r"бундеслиг|bundesliga",
        r"бавари|bayern",
        r"дортмунд|dortmund",
        r"борусси|borussia",
        r"леверкузен|leverkusen",
        r"байер\w*|\bbayer\b",
        r"лейпциг|leipzig",
        r"айнтрахт|frankfurt",
        r"фрайбург|freiburg",
        r"штутгарт|stuttgart",
        r"вольфсбург|wolfsburg",
        r"вердер|werder",
        r"хоффенхайм|hoffenheim",
        r"санкт-паули|st\s*pauli",
        r"унион|union berlin",
        r"\bгерман\w*|germany",
    ],
}
COMPILED_CATEGORY_PATTERNS = {
    category: [re.compile(pattern, re.I) for pattern in patterns]
    for category, patterns in CATEGORY_PATTERNS.items()
}

RUMOR_RE = re.compile(
    r"transfer rumors|transfer talk|rumou?r|слух|инсайд|по данным|"
    r"reportedly|linked with|short[\s-]?list|шорт[\s-]?лист|интересуется|"
    r"претендует|мониторит|готов[ыа]?\s+(?:купить|заплатить|предложить)|"
    r"может\s+(?:перейти|стать|покинуть)|якобы|unconfirmed|не\s+подтвержд|"
    r"sources\s*:|continues to be linked|eye(?:s|ing)?\s+(?:a|five|new|winter)",
    re.I,
)
WORLD_RE = re.compile(
    r"сборн(?:ая|ой|ую|ые)|чемпионат мира|чм\s*(?:-|\s)?\s*20\d\d|чм\s+по\s+футболу|"
    r"\bчм\b|world cup|лиг[аиуе]\s+1\b|ligue 1|марсель|псж|пари\s+сен-жермен|"
    r"млс\b|\bmls\b|саудовск|кубок\s+(?:азии|африки)|олимпиад|товарищеск|"
    r"отбор\w*\s+(?:к|на)\s+(?:чм|евро)|евро[-\s]?20\d\d|лига наций|"
    r"сша\b|\bсша\b|катар|аргентин|бразил|селесао|копа америка|кубок америки|"
    r"клубный чемпионат мира|лига чемпионов азии|лига чемпионов конкакаф",
    re.I,
)


def is_football(title: str, summary: str, url: str) -> bool:
    """Определяет, относится ли материал к футболу (для общих лент)."""
    title = title or ""
    text_all = title + " " + (summary or "")
    try:
        path = urllib.parse.urlsplit(url or "").path.lower()
    except ValueError:
        path = ""
    segments = [segment for segment in path.split("/") if segment]
    first = segments[0] if segments else ""
    has_football_slug = (
        any(segment in FOOTBALL_SLUGS for segment in segments)
        or "/football" in path
        or "football" in first
        or "/soccer" in path
    )
    other_slug = (
        first in OTHER_SPORT_SLUGS
        or any(segment in OTHER_SPORT_SLUGS for segment in segments[:2])
    )
    unambiguous_title = bool(FOOTBALL_UNAMBIGUOUS_RE.search(title))
    unambiguous_any = bool(FOOTBALL_UNAMBIGUOUS_RE.search(text_all))
    ambiguous_title = bool(FOOTBALL_AMBIGUOUS_RE.search(title))
    clubs_any = bool(FOOTBALL_CLUBS_RE.search(title))

    if has_football_slug and not other_slug:
        return True
    if other_slug and not unambiguous_title:
        return False
    if unambiguous_title:
        return True
    # Явный футбольный раздел, но в тексте, возможно, другой вид спорта.
    if has_football_slug:
        return ambiguous_title or clubs_any or bool(FOOTBALL_AMBIGUOUS_RE.search(text_all))
    # Подсказки в URL нет — решаем по тексту.
    if OTHER_SPORT_RE.search(text_all) and not unambiguous_any:
        return False
    if unambiguous_any:
        return True
    if OTHER_SPORT_RE.search(text_all):
        return False
    return ambiguous_title or clubs_any


def score_category(text: str, category: str) -> int:
    if not text:
        return 0
    return sum(1 for pattern in COMPILED_CATEGORY_PATTERNS[category] if pattern.search(text))


def classify_category(title: str, summary: str, source: dict) -> str:
    title = title or ""
    summary = summary or ""
    if re.search(
        r"чемпионат мира|чм\s+по\s+футболу|чм\s*(?:-|\s)?\s*20\d\d|\bworld cup\b",
        title,
        re.I,
    ):
        return "world"
    best_category = ""
    best_score = 0
    for category in CATEGORY_PRIORITY:
        if category == "world":
            continue
        score = score_category(title, category) * 2 + score_category(summary, category)
        if score > best_score:
            best_score = score
            best_category = category
    if best_score > 0 and best_category:
        return best_category
    if WORLD_RE.search(title + " " + summary):
        return "world"
    default = str(source.get("default_category") or "world").lower()
    return default if default in ALLOWED_CATEGORIES else "world"


def detect_rumor(title: str, summary: str) -> bool:
    return bool(RUMOR_RE.search((title or "") + " " + (summary or "")))


# ---------------------------------------------------------------------------
# Загрузка источников
# ---------------------------------------------------------------------------


def load_sources(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    sources = data.get("sources") if isinstance(data, dict) else data
    if not isinstance(sources, list):
        raise ValueError("sources.json: ожидается список в поле 'sources'")
    return [source for source in sources if isinstance(source, dict) and source.get("id")]


def make_source_meta(source: dict) -> dict:
    return {
        "id": source.get("id", "manual"),
        "name": source.get("name", "Источник"),
        "country": source.get("country", ""),
        "lang": source.get("lang", "ru"),
        "homepage": source.get("homepage", ""),
    }


def fetch_source(source: dict, now: dt.datetime, only_ids=None):
    """Возвращает (source_id, candidates, fetched_count, error)."""
    source_id = source.get("id", "?")
    if not source.get("enabled", True):
        return source_id, [], 0, None
    if source.get("mode") == "manual" or source.get("type") == "manual":
        return source_id, [], 0, None
    if only_ids and source_id not in only_ids:
        return source_id, [], 0, None
    url = (source.get("url") or "").strip()
    if not url:
        return source_id, [], 0, "пустой url"
    try:
        body = http_get(url)
        source_type = (source.get("type") or "rss").lower()
        if source_type == "espn_json":
            raw_items = parse_espn_json(body)
        else:
            raw_items = parse_feed(body)
    except Exception as exc:  # noqa: BLE001 — источник не должен ронять весь запуск
        return source_id, [], 0, "%s: %s" % (type(exc).__name__, exc)

    max_age = int(source.get("max_age_days") or 5)
    max_items = max(1, int(source.get("max_items") or 4))
    cutoff = now - dt.timedelta(days=max_age)
    filter_football = bool(source.get("filter_football"))
    homepage = source.get("homepage") or url

    candidates = []
    seen = set()
    for raw in raw_items:
        title = clean_text(raw.get("title"), 240)
        summary = clean_text(raw.get("summary"), 400)
        link = (raw.get("url") or "").strip()
        if not title or not link:
            continue
        if link.startswith("/"):
            link = urllib.parse.urljoin(homepage, link)
        if not link.startswith(("http://", "https://")):
            continue
        # ESPN occasionally publishes HTTP links in its feed even though the
        # same article is available over HTTPS. Keep canonical links secure.
        parts = urllib.parse.urlsplit(link)
        if parts.scheme == "http" and (parts.hostname or "").lower() in ("espn.com", "www.espn.com"):
            link = urllib.parse.urlunsplit(("https", parts.netloc, parts.path, parts.query, parts.fragment))
        # A headline without any source description cannot support a useful
        # OFF GOAL summary. Skip it instead of generating an empty article page.
        if not summary:
            continue
        published = parse_date(raw.get("published"))
        if published is None:
            continue
        if published > now + dt.timedelta(hours=6):
            published = now
        if published < cutoff:
            continue
        if filter_football and not is_football(title, summary, link):
            continue
        dedupe_key = normalize_url(link) or normalize_text_key(title)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        category = classify_category(title, summary, source)
        rumor = detect_rumor(title, summary)
        image = (raw.get("image") or "").strip() or None
        candidates.append(
            {
                "source": source,
                "source_meta": make_source_meta(source),
                "title_original": title,
                "summary_original": summary,
                "url": link,
                "published_dt": published,
                "published_at": iso_z(published),
                "image": image,
                "category": category,
                "is_rumor": rumor,
            }
        )
    candidates.sort(key=lambda item: item["published_dt"], reverse=True)
    return source_id, candidates[:max_items], len(raw_items), None


def dedupe_candidates(candidates):
    """Убирает дубли по URL и по нормализованному заголовку (оставляя более свежий)."""
    ordered = sorted(candidates, key=lambda item: item["published_dt"], reverse=True)
    seen_urls = set()
    seen_titles = set()
    result = []
    for item in ordered:
        url_key = normalize_url(item["url"])
        title_key = normalize_text_key(item["title_original"])
        if url_key in seen_urls:
            continue
        if title_key and title_key in seen_titles:
            continue
        seen_urls.add(url_key)
        if title_key:
            seen_titles.add(title_key)
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# Кэш обогащения
# ---------------------------------------------------------------------------


def item_hash(title: str, summary: str) -> str:
    return short_hash((title or "").strip() + "\n" + (summary or "").strip(), 16)


def load_cache(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict):
        entries = data.get("entries")
        if isinstance(entries, dict):
            return {str(k): v for k, v in entries.items() if isinstance(v, dict)}
        if all(isinstance(v, dict) for v in data.values()):
            return data
    return {}


def save_cache(path: Path, entries: dict) -> None:
    # Ограничиваем размер кэша, оставляя последние записи.
    keys = list(entries.keys())
    if len(keys) > 600:
        for key in keys[: len(keys) - 600]:
            entries.pop(key, None)
    payload = {"version": 1, "entries": entries}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_existing_enrichment(news_path: Path) -> dict:
    """Возвращает {normalized_url: enrichment} из прошлого data/news.json."""
    if not news_path.exists():
        return {}
    try:
        data = json.loads(news_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = data.get("items") if isinstance(data, dict) else None
    result = {}
    if not isinstance(items, list):
        return result
    for item in items:
        if not isinstance(item, dict):
            continue
        url = item.get("url") or ""
        title_ru = item.get("title_ru") or ""
        if not url or not title_ru or not item.get("enriched"):
            continue
        category = item.get("category")
        if category not in ALLOWED_CATEGORIES:
            category = "world"
        result[normalize_url(url)] = {
            "title_ru": title_ru,
            "summary_ru": item.get("summary_ru") or "",
            "context": item.get("context") if isinstance(item.get("context"), dict) else None,
            "category": category,
            "is_rumor": item.get("is_rumor") if isinstance(item.get("is_rumor"), bool) else None,
        }
    return result


# ---------------------------------------------------------------------------
# LLM-обогащение
# ---------------------------------------------------------------------------


def llm_config():
    load_local_env()
    if not env_flag("OFFGOAL_LLM", default=True):
        return "", "", ""
    # Keep the project-wide name, but accept Google's documented key names too.
    key = (os.environ.get("LLM_API_KEY") or os.environ.get("GEMINI_API_KEY")
           or os.environ.get("GOOGLE_API_KEY") or "").strip()
    base = (os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/")
    base = base or "https://api.openai.com/v1"
    model = (os.environ.get("LLM_MODEL") or "").strip() or "gpt-4o-mini"
    return key, base, model


def load_local_env(path: Path | None = None) -> None:
    """Load a tiny .env file without a dependency; existing process env wins."""
    env_path = Path(path) if path else ROOT / ".env"
    try:
        lines = env_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or name in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].rstrip()
        os.environ[name] = value


LLM_SYSTEM_PROMPT = (
    "Ты — выпускающий редактор футбольного медиа «OFF GOAL» (Россия). Ты переводишь и "
    "кратко пересказываешь сообщения зарубежных и российских изданий для русскоязычной "
    "ленты новостей. Стиль: коротко, по делу, без кликбейта и без воды. Не копируй полный "
    "текст и не выдумывай факты, цифры, цитаты, даты и имена, которых нет в исходнике. "
     "Пиши уверенно и прямо, но не усиливай факт сверх источника. Названия клубов, лиг и игроков — в принятом в русских спортивных СМИ написании.\n\n"
    "Верни ТОЛЬКО JSON-объект (без markdown и пояснений) такой структуры:\n"
    "{\n"
    '  "title_ru": "заголовок на русском, 6–14 слов, без CAPS и восклицательных знаков",\n'
     '  "summary_ru": "суть в 2–4 фактических предложениях, до 480 знаков; не повторяй заголовок",\n'
    '  "context": {\n'
    '    "what": "что случилось, 1 предложение",\n'
    '    "why": "почему это важно, 1 предложение",\n'
    '    "next": "что дальше / за чем следить, 1 предложение"\n'
    "  },\n"
    '  "category": "одна из: rpl, epl, laliga, seriea, bundesliga, ucl, transfers, world",\n'
    '  "is_rumor": true или false\n'
    "}\n\n"
    "Правила:\n"
    "- Если исходник на русском, бережно отредактируй заголовок и выжимку, сохранив смысл "
    "и факты.\n"
    "- context — только выводы из фактов исходника и общего футбольного контекста. Если "
    "данных для «что дальше» нет, сформулируй аккуратно («следим за официальными "
    "заявлениями»), не выдумывай даты и суммы.\n"
    "- is_rumor = true, если это трансферный слух, сообщение инсайдера или неподтверждённая "
    "информация; false — для официальных заявлений, матчей, составов, решений УЕФА и "
    "подтверждённых событий.\n"
    "- category: трансферы и слухи о переходах → transfers; еврокубки и УЕФА → ucl; матчи и "
    "новости клубов конкретной лиги → её категория; сборные, ЧМ и общие темы → world.\n"
    "- Не используй слово «таблоид», эмодзи и Markdown. Пиши по-русски."
)


def normalize_enrichment(raw, computed_category: str):
    if not isinstance(raw, dict):
        return None
    title_ru = clean_text(raw.get("title_ru") or "", 200)
    if not title_ru:
        return None
    summary_ru = clean_text(raw.get("summary_ru") or "", 520)
    context = None
    ctx = raw.get("context")
    if isinstance(ctx, dict):
        what = clean_text(ctx.get("what") or "", 300)
        why = clean_text(ctx.get("why") or "", 300)
        nxt = clean_text(ctx.get("next") or "", 300)
        if what or why or nxt:
            context = {"what": what, "why": why, "next": nxt}
    category = str(raw.get("category") or "").strip().lower()
    if category not in ALLOWED_CATEGORIES:
        category = computed_category
    rumor = raw.get("is_rumor") if isinstance(raw.get("is_rumor"), bool) else None
    return {
        "title_ru": title_ru,
        "summary_ru": summary_ru,
        "context": context,
        "category": category,
        "is_rumor": rumor,
    }


def extract_json_object(text: str):
    if not text:
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except ValueError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except ValueError:
                return None
    return None


def http_post_json(url: str, payload: dict, headers: dict, timeout: int = 60):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("User-Agent", USER_AGENT)
    for key, value in headers.items():
        request.add_header(key, value)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw.decode("utf-8", errors="replace"))


def call_llm(candidate: dict, api_key: str, base_url: str, model: str):
    """Возвращает (result|None, error|None, fatal|bool)."""
    source = candidate.get("source") or {}
    source_name = source.get("name") or "Источник"
    endpoint = base_url
    if not endpoint.endswith("/chat/completions"):
        endpoint = endpoint + "/chat/completions"
    user_content = (
        "Источник: %s (%s, язык: %s)\n"
        "Рубрика по эвристике: %s\n"
        "Заголовок: %s\n"
        "Анонс: %s\n"
        "Ссылка: %s"
        % (
            source_name,
            source.get("country") or "—",
            source.get("lang") or "—",
            candidate.get("category") or "world",
            candidate.get("title_original") or "",
            candidate.get("summary_original") or "(нет)",
            candidate.get("url") or "",
        )
    )
    messages = [
        {"role": "system", "content": LLM_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    headers = {"Authorization": "Bearer " + api_key}
    last_error = None
    for attempt in range(2):
        payload = {
            "model": model,
            "messages": messages,
            "max_completion_tokens": 700,
        }
        if not model.lower().startswith("gpt-6"):
            payload["temperature"] = 0.2
            payload["response_format"] = {"type": "json_object"}
        try:
            data = http_post_json(endpoint, payload, headers)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                detail = ""
            last_error = "HTTP %s %s" % (exc.code, detail.strip())
            if exc.code == 400 and "response_format" in payload:
                # Провайдер не поддерживает response_format — пробуем без него.
                payload.pop("response_format", None)
                try:
                    data = http_post_json(endpoint, payload, headers)
                except Exception as exc2:  # noqa: BLE001
                    last_error = "%s: %s" % (type(exc2).__name__, exc2)
                    break
            elif exc.code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(3)
                continue
            elif exc.code in (401, 403, 404):
                return None, last_error, True
            else:
                break
        except Exception as exc:  # noqa: BLE001
            last_error = "%s: %s" % (type(exc).__name__, exc)
            if attempt == 0:
                time.sleep(2)
                continue
            break
        try:
            choices = data.get("choices") or []
            content = choices[0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None, "неожиданный ответ LLM: %s" % str(data)[:200], False
        raw = extract_json_object(content)
        result = normalize_enrichment(raw, candidate.get("category") or "world")
        if result:
            return result, None, False
        last_error = "не удалось разобрать JSON ответа LLM"
        break
    return None, last_error, False


def free_translate(text: str, timeout: int = 12) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    query = urllib.parse.urlencode(
        {"client": "gtx", "sl": "auto", "tl": "ru", "dt": "t", "q": text[:1500]}
    )
    url = "https://translate.googleapis.com/translate_a/single?" + query
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", errors="replace")
    data = json.loads(raw)
    chunks = []
    for part in data[0] or []:
        if isinstance(part, list) and part and isinstance(part[0], str):
            chunks.append(part[0])
    return clean_text("".join(chunks), 0)


# ---------------------------------------------------------------------------
# Сборка материалов
# ---------------------------------------------------------------------------


def build_auto_item(candidate: dict, enrichment, translated: bool, enriched: bool) -> dict:
    source = candidate["source"]
    category = candidate.get("category") or "world"
    is_rumor = candidate.get("is_rumor", False)
    title_ru = candidate.get("title_original") or ""
    summary_ru = candidate.get("summary_original") or ""
    context = None
    if enrichment:
        if enrichment.get("category") in ALLOWED_CATEGORIES:
            category = enrichment["category"]
        title_ru = enrichment.get("title_ru") or title_ru
        summary_ru = enrichment.get("summary_ru") or summary_ru
        context = enrichment.get("context") or None
        if isinstance(enrichment.get("is_rumor"), bool):
            is_rumor = enrichment["is_rumor"]
        enriched = enriched or bool(context) or bool(enrichment.get("title_ru"))
    item = {
        "id": "%s-%s" % (source.get("id", "src"), short_hash(normalize_url(candidate["url"]))),
        "source": make_source_meta(source),
        "category": category,
        "category_label": CATEGORY_LABELS.get(category, "Футбол"),
        "title_ru": title_ru,
        "summary_ru": summary_ru,
        "title_original": candidate.get("title_original") or "",
        "summary_original": candidate.get("summary_original") or "",
        "context": context,
        "is_rumor": bool(is_rumor),
        "url": candidate["url"],
        "image": candidate.get("image"),
        "published_at": candidate["published_at"],
        "translated": bool(translated),
        "enriched": bool(enriched),
        "manual": False,
    }
    return item


def normalize_manual_item(raw: dict, sources_by_id: dict, now: dt.datetime, max_age_days: int):
    if not isinstance(raw, dict):
        return None
    url = (raw.get("url") or "").strip()
    title_ru = clean_text(raw.get("title_ru") or raw.get("title") or "", 220)
    if not url.startswith(("http://", "https://")) or not title_ru:
        return None
    source_ref = raw.get("source") if isinstance(raw.get("source"), dict) else None
    if source_ref and source_ref.get("name"):
        source = {
            "id": source_ref.get("id") or "manual",
            "name": source_ref.get("name"),
            "country": source_ref.get("country") or "",
            "lang": source_ref.get("lang") or "ru",
            "homepage": source_ref.get("homepage") or "",
        }
    else:
        source_id = raw.get("source_id") or "manual"
        found = sources_by_id.get(source_id)
        source = dict(found) if found else dict(FALLBACK_SOURCE)
        if raw.get("source_name") and not found:
            source["name"] = raw["source_name"]
    published = parse_date(raw.get("published_at")) or now
    if published > now + dt.timedelta(hours=6):
        published = now
    item_max_age = int(raw.get("max_age_days") or max_age_days)
    if now - published > dt.timedelta(days=item_max_age):
        return None
    category = str(raw.get("category") or source.get("default_category") or "world").lower()
    if category not in ALLOWED_CATEGORIES:
        category = "world"
    summary_ru = clean_text(raw.get("summary_ru") or "", 520)
    context = None
    ctx = raw.get("context")
    if isinstance(ctx, dict):
        what = clean_text(ctx.get("what") or "", 300)
        why = clean_text(ctx.get("why") or "", 300)
        nxt = clean_text(ctx.get("next") or "", 300)
        if what or why or nxt:
            context = {"what": what, "why": why, "next": nxt}
    item_id = raw.get("id") or "%s-%s" % (
        source.get("id", "manual"),
        short_hash(normalize_url(url)),
    )
    return {
        "id": str(item_id),
        "source": make_source_meta(source),
        "category": category,
        "category_label": CATEGORY_LABELS.get(category, "Футбол"),
        "title_ru": title_ru,
        "summary_ru": summary_ru,
        "title_original": clean_text(raw.get("title_original") or title_ru, 240),
        "summary_original": clean_text(raw.get("summary_original") or summary_ru, 400),
        "context": context,
        "is_rumor": bool(raw.get("is_rumor")),
        "url": url,
        "image": raw.get("image") or None,
        "published_at": iso_z(published),
        "translated": True,
        "enriched": bool(context),
        "manual": True,
        "_published_dt": published,
    }


def load_manual_items(path: Path, sources_by_id: dict, now: dt.datetime, max_age_days: int):
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log("WARN: не удалось прочитать %s: %s" % (path.name, exc))
        return []
    raw_items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        return []
    result = []
    for raw in raw_items:
        item = normalize_manual_item(raw, sources_by_id, now, max_age_days)
        if item:
            result.append(item)
    return result


# ---------------------------------------------------------------------------
# Запись результатов
# ---------------------------------------------------------------------------


def write_outputs(news_path: Path, fallback_path: Path, payload: dict) -> None:
    json_text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    news_path.parent.mkdir(parents=True, exist_ok=True)
    news_path.write_text(json_text, encoding="utf-8")
    fallback_path.parent.mkdir(parents=True, exist_ok=True)
    fallback_text = (
        "/* Автоматически сгенерированная офлайн-копия data/news.json.\n"
        "   Нужна для локального открытия index.html через file:// (там fetch запрещён).\n"
        "   Обновляется скриптом scripts/fetch_news.py вместе с data/news.json. */\n"
        "window.OFFGOAL_NEWS = " + json_text.rstrip() + ";\n"
    )
    fallback_path.write_text(fallback_text, encoding="utf-8")


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="OFF GOAL — сборщик автоленты")
    parser.add_argument("--sources", default=str(SOURCES_PATH))
    parser.add_argument("--manual", default=str(MANUAL_PATH))
    parser.add_argument("--out", default=str(NEWS_PATH))
    parser.add_argument("--fallback", default=str(FALLBACK_PATH))
    parser.add_argument("--cache", default=str(CACHE_PATH))
    parser.add_argument(
        "--limit",
        type=int,
        default=env_int("OFFGOAL_MAX_ITEMS", 60),
        help="Максимум материалов в data/news.json",
    )
    parser.add_argument(
        "--max-enrich",
        type=int,
        default=env_int("LLM_MAX_PER_RUN", 24),
        help="Сколько новых материалов отдавать LLM за один запуск",
    )
    parser.add_argument("--source", action="append", default=None, help="Только указанные id")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--no-free-translate", action="store_true")
    args = parser.parse_args(argv)

    sources_path = Path(args.sources)
    manual_path = Path(args.manual)
    news_path = Path(args.out)
    fallback_path = Path(args.fallback)
    cache_path = Path(args.cache)

    now = utcnow()
    sources = load_sources(sources_path)
    sources_by_id = {source["id"]: source for source in sources}
    log("OFF GOAL: запуск %s, источников: %d" % (iso_z(now), len(sources)))

    # 1. Забираем включённые источники параллельно.
    all_candidates = []
    fetch_stats = {}
    only_ids = set(args.source) if args.source else None
    enabled_sources = [
        source
        for source in sources
        if source.get("enabled", True)
        and source.get("mode") != "manual"
        and source.get("type") != "manual"
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(fetch_source, source, now, only_ids) for source in enabled_sources]
        for future in futures:
            source_id, candidates, fetched, error = future.result()
            fetch_stats[source_id] = {
                "ok": error is None,
                "fetched": fetched,
                "error": error,
                "candidates": candidates,
            }
            if error:
                log("  ! %-14s ошибка: %s" % (source_id, error))
            else:
                log("  · %-14s получено %3d, в ленту %2d" % (source_id, fetched, len(candidates)))
            all_candidates.extend(candidates)

    for source in sources:
        if source["id"] in fetch_stats:
            continue
        if not source.get("enabled", True):
            fetch_stats[source["id"]] = {
                "ok": True,
                "fetched": 0,
                "error": None,
                "candidates": [],
                "disabled": True,
            }
        elif source.get("mode") == "manual" or source.get("type") == "manual":
            fetch_stats[source["id"]] = {
                "ok": True,
                "fetched": 0,
                "error": None,
                "candidates": [],
                "manual": True,
            }

    # 2. Дедупликация и ограничение общего количества.
    candidates = dedupe_candidates(all_candidates)
    if len(candidates) > args.limit:
        candidates = candidates[: args.limit]

    # 3. Кэш и прошлые обогащения.
    cache = load_cache(cache_path)
    cache_dirty = False
    existing = load_existing_enrichment(news_path)
    for key in list(cache.keys()):
        entry = cache[key]
        # Совместимость со старым форматом кэша.
        if not isinstance(entry, dict) or "result" not in entry or "hash" not in entry:
            cache.pop(key, None)
            cache_dirty = True

    # Переносим обогащения из прошлого news.json в кэш (по URL).
    for candidate in candidates:
        url_key = normalize_url(candidate["url"])
        if url_key in existing and url_key not in cache:
            digest = item_hash(candidate["title_original"], candidate["summary_original"])
            cache[url_key] = {"hash": digest, "result": existing[url_key]}
            cache_dirty = True

    api_key, base_url, model = llm_config()
    if args.no_llm:
        api_key = ""
    llm_enabled = bool(api_key)
    free_translate_enabled = (
        not llm_enabled
        and not args.no_free_translate
        and env_flag("OFFGOAL_FREE_TRANSLATE", default=True)
    )
    if llm_enabled:
        log("LLM: включён (%s, модель %s), лимит новых за запуск: %d" % (base_url, model, args.max_enrich))
    else:
        log(
            "LLM: не настроен (LLM_API_KEY пуст) — %s"
            % ("используем бесплатный автоперевод" if free_translate_enabled else "оставляем оригиналы")
        )

    items = []
    llm_calls = 0
    llm_used = 0
    llm_errors = 0
    consecutive_llm_errors = 0
    deferred = 0
    translated_count = 0
    fallback_translated = 0
    source_lang_ru = "ru"

    for candidate in candidates:
        source = candidate["source"]
        lang = (source.get("lang") or "").lower()
        url_key = normalize_url(candidate["url"])
        digest = item_hash(candidate["title_original"], candidate["summary_original"])
        entry = cache.get(url_key)
        if entry and entry.get("hash") == digest and isinstance(entry.get("result"), dict):
            result = entry["result"]
            items.append(build_auto_item(candidate, result, translated=True, enriched=True))
            continue

        if llm_enabled:
            if llm_calls >= args.max_enrich:
                deferred += 1
                # Русскоязычные материалы можно показать сразу без контекста,
                # иноязычные отложим до следующего запуска (чтобы не показывать оригинал).
                if lang == source_lang_ru:
                    items.append(
                        build_auto_item(
                            candidate,
                            None,
                            translated=True,
                            enriched=False,
                        )
                    )
                continue
            llm_calls += 1
            result, error, fatal = call_llm(candidate, api_key, base_url, model)
            if result:
                cache[url_key] = {"hash": digest, "result": result}
                cache_dirty = True
                llm_used += 1
                consecutive_llm_errors = 0
                items.append(build_auto_item(candidate, result, translated=True, enriched=True))
                continue
            llm_errors += 1
            consecutive_llm_errors += 1
            log("  ! LLM не справился с «%s»: %s" % (candidate["title_original"][:60], error))
            if fatal or consecutive_llm_errors >= 3:
                log("  ! LLM отключён до следующего запуска (ошибок подряд: %d)" % consecutive_llm_errors)
                llm_enabled = False
                free_translate_enabled = not args.no_free_translate and env_flag(
                    "OFFGOAL_FREE_TRANSLATE", default=True
                )
            # Для этого материала используем запасной вариант ниже.

        if lang == source_lang_ru:
            items.append(build_auto_item(candidate, None, translated=True, enriched=False))
            continue

        if free_translate_enabled:
            try:
                title_tr = free_translate(candidate["title_original"])
                summary_tr = free_translate(candidate["summary_original"]) if candidate["summary_original"] else ""
                if title_tr:
                    fallback_enrichment = {
                        "title_ru": clean_text(title_tr, 200),
                        "summary_ru": clean_text(summary_tr, 320),
                        "context": None,
                        "category": candidate["category"],
                        "is_rumor": candidate["is_rumor"],
                    }
                    fallback_translated += 1
                    items.append(
                        build_auto_item(candidate, fallback_enrichment, translated=True, enriched=False)
                    )
                    continue
            except Exception as exc:  # noqa: BLE001
                log("  ! автоперевод недоступен (%s) — показываем оригинал" % type(exc).__name__)
                free_translate_enabled = False

        # Запасной вариант: оригинал с пометкой «Оригинал на языке источника».
        items.append(build_auto_item(candidate, None, translated=False, enriched=False))
        translated_count += 1

    # 4. Ручные материалы.
    manual_items = load_manual_items(
        manual_path,
        sources_by_id,
        now,
        env_int("OFFGOAL_MANUAL_MAX_AGE_DAYS", 14),
    )
    manual_urls = {normalize_url(item["url"]) for item in manual_items}
    items = [item for item in items if normalize_url(item["url"]) not in manual_urls]
    combined = [(item, parse_date(item["published_at"]) or now) for item in items]
    for manual in manual_items:
        combined.append((manual, manual.pop("_published_dt", now)))
    combined.sort(key=lambda pair: pair[1], reverse=True)
    combined = combined[: args.limit]
    final_items = [item for item, _ in combined]

    if not final_items:
        log("WARN: свежих материалов нет — оставляем прежние data/news.json и js/news-fallback.js без изменений")
        return 0

    # 5. Метаданные по источникам.
    used_by_source = {}
    for item in final_items:
        source_id = (item.get("source") or {}).get("id") or "manual"
        used_by_source[source_id] = used_by_source.get(source_id, 0) + 1
    sources_meta = []
    for source in sources:
        source_id = source["id"]
        if only_ids and source_id not in only_ids:
            continue
        stats = fetch_stats.get(source_id)
        if not stats or stats.get("disabled"):
            continue
        error = stats.get("error")
        if error and not used_by_source.get(source_id):
            sources_meta.append(
                {
                    "id": source_id,
                    "name": source.get("name", source_id),
                    "ok": False,
                    "fetched": 0,
                    "used": 0,
                    "error": error[:200],
                }
            )
            continue
        sources_meta.append(
            {
                "id": source_id,
                "name": source.get("name", source_id),
                "ok": error is None,
                "fetched": stats.get("fetched", 0),
                "used": used_by_source.get(source_id, 0),
                "error": (error[:200] if error else None),
            }
        )

    payload = {
        "version": 1,
        "generated_at": iso_z(utcnow()),
        "mode": "auto",
        "count": len(final_items),
        "sources": sources_meta,
        "items": final_items,
    }

    log(
        "Итог: материалов %d (авто %d, вручную %d); LLM-вызовов %d (успешно %d, ошибок %d), "
        "отложено %d, автоперевод %d, оригиналов %d"
        % (
            len(final_items),
            len(final_items) - sum(1 for item in final_items if item.get("manual")),
            sum(1 for item in final_items if item.get("manual")),
            llm_calls,
            llm_used,
            llm_errors,
            deferred,
            fallback_translated,
            translated_count,
        )
    )

    if args.dry_run:
        log("DRY-RUN: файлы не изменены")
        return 0

    write_outputs(news_path, fallback_path, payload)
    log("Записано: %s" % news_path)
    log("Записано: %s" % fallback_path)
    if cache_dirty:
        save_cache(cache_path, cache)
        log("Записано: %s (записей: %d)" % (cache_path, len(cache)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log("Прервано пользователем")
        sys.exit(130)
    except Exception as exc:  # noqa: BLE001
        log("FATAL: %s: %s" % (type(exc).__name__, exc))
        sys.exit(1)
