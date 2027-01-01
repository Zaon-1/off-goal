# -*- coding: utf-8 -*-
"""Общие помощники и HTML-каркас для генератора статического сайта OFF GOAL."""
from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import re

MSK = dt.timezone(dt.timedelta(hours=3))
MONTHS_GEN = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]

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
CATEGORY_TAGS = {
    "rpl": "tag--rpl",
    "epl": "tag--top",
    "laliga": "tag--top",
    "seriea": "tag--top",
    "bundesliga": "tag--top",
    "ucl": "tag--top",
    "transfers": "tag--transfers",
    "world": "tag--news",
}
NEWS_COVER_VARIANT = {
    "rpl": "cover--rpl",
    "epl": "cover--epl",
    "laliga": "cover--laliga",
    "seriea": "cover--seriea",
    "bundesliga": "cover--bundesliga",
    "ucl": "cover--ucl",
    "transfers": "cover--transfers",
    "world": "cover--world",
}
RUBRIC_TAGS = {
    "rpl": "tag--rpl",
    "top": "tag--top",
    "transfers": "tag--transfers",
    "media": "tag--news",
}

ICON_CHECK = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M20 6 9 17l-5-5"/></svg>'
)
ICON_INFO = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
    'stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
    '<path d="M12 8v5M12 16.5h.01"/></svg>'
)
ICON_TG = (
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M21.4 3.7c.3-.1.6.2.5.5l-3 14.2c-.1.4-.5.5-.8.3l-4.4-3.2-2.3 2.2'
    'c-.3.3-.8.1-.8-.3v-3.2l8.2-6.1c.4-.3-.1-.5-.5-.2l-9.7 5.1-3.4-1.1c-.5-.2-.5-.9.1-1.1'
    'L21.4 3.7Z"/></svg>'
)
ICON_SHARE = ICON_TG
ICON_COPY = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="9" y="9" width="11" height="11" rx="1"/><path d="M5 15V4h11"/></svg>'
)


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def normalize_space(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def truncate(value, limit: int) -> str:
    text = normalize_space(value)
    if len(text) <= limit:
        return text
    cut = text[: max(1, limit - 1)]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:.-—–(") + "…"


def slugify(value, fallback="item") -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9-]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return text or fallback


def parse_iso(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


def format_date_long(value, with_year=True) -> str:
    parsed = parse_iso(value)
    if not parsed:
        return ""
    local = parsed.astimezone(MSK)
    base = "%d %s" % (local.day, MONTHS_GEN[local.month - 1])
    if with_year:
        base += " %d" % local.year
    return base + ", %02d:%02d" % (local.hour, local.minute)


def format_date_card(value) -> str:
    parsed = parse_iso(value)
    if not parsed:
        return ""
    local = parsed.astimezone(MSK)
    return "%02d.%02d.%d, %02d:%02d" % (local.day, local.month, local.year, local.hour, local.minute)


def format_date_short(value) -> str:
    parsed = parse_iso(value)
    if not parsed:
        return ""
    local = parsed.astimezone(MSK)
    return "%d %s, %02d:%02d" % (local.day, MONTHS_GEN[local.month - 1], local.hour, local.minute)


def format_rfc822(value) -> str:
    parsed = parse_iso(value)
    if not parsed:
        parsed = dt.datetime.now(dt.timezone.utc)
    return email.utils.format_datetime(parsed.astimezone(dt.timezone.utc))


def iso_plain(value) -> str:
    parsed = parse_iso(value)
    if not parsed:
        return ""
    return parsed.astimezone(MSK).isoformat()


def site_url_join(base: str, path: str = "") -> str:
    base = (base or "").rstrip("/")
    path = (path or "").lstrip("/")
    return base + "/" + path if path else base + "/"


def abs_link(site_url: str, ref: str) -> str:
    ref = str(ref or "").strip()
    if re.match(r"^[a-z][a-z0-9+.-]*:", ref, re.I):
        return ref
    if ref.startswith("/"):
        return site_url.rstrip("/") + ref
    return site_url_join(site_url, ref)


def resolve_href(url: str, prefix: str) -> str:
    url = str(url or "").strip()
    if not url:
        return "#"
    if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I) or url.startswith("#"):
        return url
    if url.startswith("/"):
        return prefix + url.lstrip("/")
    return url


def is_external(url: str) -> bool:
    return bool(re.match(r"^https?://", str(url or "").strip(), re.I))


def external_attrs(url: str) -> str:
    if is_external(url):
        return ' target="_blank" rel="noopener noreferrer"'
    return ""


def type_tag_class(article_type: str) -> str:
    value = str(article_type or "").lower()
    if "live" in value:
        return "tag--live"
    if "мнен" in value:
        return "tag--opinion"
    if "гид" in value:
        return "tag--transfers"
    if "аналит" in value or "редакц" in value or "статья" in value:
        return "tag--top"
    if "разбор" in value:
        return "tag--rpl"
    return "tag--news"


def rubric_tag_class(rubric_key: str) -> str:
    return RUBRIC_TAGS.get(rubric_key, "tag--news")


def category_label(item: dict) -> str:
    label = item.get("category_label")
    if label:
        return str(label)
    return CATEGORY_LABELS.get(item.get("category") or "world", "Футбол")


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def json_ld_script(data) -> str:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    raw = raw.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return '<script type="application/ld+json">' + raw + "</script>"


def word_count_article(article: dict) -> int:
    parts = [article.get("title", ""), article.get("excerpt", ""), article.get("context", "")]
    parts.extend(str(x) for x in (article.get("short") or []))
    for block in article.get("body") or []:
        if not isinstance(block, dict):
            continue
        for key in ("h2", "h3", "p", "quote"):
            if block.get(key):
                parts.append(str(block[key]))
        if isinstance(block.get("list"), list):
            parts.extend(str(x) for x in block["list"])
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+(?:[-’'][A-Za-zА-Яа-яЁё0-9]+)*", " ".join(parts))
    return max(1, len(words))


def status_meta(site: dict, article: dict) -> dict:
    status = str(article.get("status") or "demo").lower()
    labels = site.get("labels") or {}
    if status == "published":
        human_reviewed = bool(article.get("human_reviewed")) or bool(article.get("editor"))
        if human_reviewed:
            return {
                "key": "published",
                "label": labels.get("published") or "Проверено редакцией",
                "icon": ICON_CHECK,
                "class": "verified",
                "index": True,
            }
        return {
            "key": "published",
            "label": labels.get("autoPublished") or "Опубликовано OFF GOAL",
            "icon": ICON_INFO,
            "class": "article-status article-status--auto",
            "index": True,
        }
    if status == "editorial":
        return {
            "key": "editorial",
            "label": labels.get("editorial") or "Редакционный материал",
            "icon": ICON_CHECK,
            "class": "verified verified--editorial",
            "index": True,
        }
    return {
        "key": "demo",
        "label": labels.get("demo") or "Демо-материал",
        "icon": ICON_INFO,
        "class": "verified verified--demo",
        "index": False,
    }


def render_cover(variant, tag, league, big, sub, bottom, extra_class="") -> str:
    classes = "cover " + esc(variant or "cover--free")
    if extra_class:
        classes += " " + extra_class
    return (
        '<div class="' + classes + '" aria-hidden="true">'
        '<div class="cover__top"><span class="cover__tag">' + esc(tag) + '</span>'
        '<span class="cover__league">' + esc(league) + "</span></div>"
        '<div class="cover__center"><span class="cover__big">' + esc(big) + "</span>"
        '<span class="cover__sub">' + esc(sub) + "</span></div>"
        '<div class="cover__bottom">' + esc(bottom) + "</div></div>"
    )


def page_head_html(site: dict, prefix: str, *, title: str, description: str, canonical: str,
                   robots: str = "index, follow, max-image-preview:large",
                   og_type: str = "website", image: str = "", ld=None,
                   scripts=("app.js",), extra_head: str = "", body_class: str = "",
                   base_href: str = "") -> str:
    site_name = site.get("name") or "OFF GOAL"
    locale = site.get("locale") or "ru_RU"
    image_abs = abs_link(site.get("url") or "", image) if image else ""
    tags = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
    ]
    if base_href:
        tags.append('<base href="' + esc(base_href.rstrip("/") + "/") + '">')
    tags.extend([
        "<title>" + esc(title) + "</title>",
        '<meta name="description" content="' + esc(description) + '">',
        '<meta name="theme-color" content="#ffdd00">',
    ])
    if robots:
        tags.append('<meta name="robots" content="' + esc(robots) + '">')
    if canonical:
        tags.append('<link rel="canonical" href="' + esc(canonical) + '">')
    tags.extend([
        '<meta property="og:type" content="' + esc(og_type) + '">',
        '<meta property="og:locale" content="' + esc(locale) + '">',
        '<meta property="og:site_name" content="' + esc(site_name) + '">',
        '<meta property="og:title" content="' + esc(title) + '">',
        '<meta property="og:description" content="' + esc(description) + '">',
    ])
    if canonical:
        tags.append('<meta property="og:url" content="' + esc(canonical) + '">')
    if image_abs:
        tags.extend([
            '<meta property="og:image" content="' + esc(image_abs) + '">',
            '<meta property="og:image:width" content="1200">',
            '<meta property="og:image:height" content="630">',
            '<meta property="og:image:alt" content="' + esc(title) + '">',
            '<meta name="twitter:card" content="summary_large_image">',
            '<meta name="twitter:image" content="' + esc(image_abs) + '">',
        ])
    else:
        tags.append('<meta name="twitter:card" content="summary">')
    tags.extend([
        '<meta name="twitter:title" content="' + esc(title) + '">',
        '<meta name="twitter:description" content="' + esc(description) + '">',
        '<link rel="icon" href="' + esc(prefix) + 'assets/favicon.svg" type="image/svg+xml">',
        '<link rel="alternate" type="application/rss+xml" title="' + esc(site_name) + ' — RSS" href="'
        + esc(prefix) + 'rss.xml">',
        '<link rel="stylesheet" href="' + esc(prefix) + 'css/styles.css">',
        "<script>document.documentElement.classList.add('js');</script>",
    ])
    for script in scripts:
        tags.append('<script src="' + esc(prefix) + 'js/' + esc(script) + '" defer></script>')
    if extra_head:
        tags.append(extra_head)
    if ld is not None:
        tags.append(json_ld_script(ld))
    body_attr = ' class="' + esc(body_class) + '"' if body_class else ""
    return (
        "<!DOCTYPE html>\n<html lang=\"" + esc(site.get("lang") or "ru") + "\">\n<head>\n  "
        + "\n  ".join(tags) + "\n</head>\n<body" + body_attr + ">\n"
    )


def nav_link(href: str, label: str, active_key: str, key: str, current: str = "page") -> str:
    if active_key == key:
        return '<a href="' + esc(href) + '" aria-current="' + current + '">' + esc(label) + "</a>"
    return '<a href="' + esc(href) + '">' + esc(label) + "</a>"


def site_header(site: dict, prefix: str, active: str = "") -> str:
    tg = site.get("telegram") or "https://t.me/l_Off_goal"
    home = prefix + "index.html"
    articles_href = prefix + "articles/index.html"
    nav = "\n          ".join([
        nav_link(home, "Главное", active, "home"),
        nav_link(articles_href, "Материалы", active, "articles"),
        nav_link(prefix + "index.html?cat=rpl#feed", "РПЛ", active, "rpl"),
        nav_link(prefix + "index.html?cat=top#feed", "Топ-лиги", active, "top"),
        nav_link(prefix + "index.html?cat=transfers#feed", "Трансферы", active, "transfers"),
        nav_link(prefix + "live.html", "Счёт", active, "live"),
        nav_link(prefix + "about.html", "О нас", active, "about"),
    ])
    mobile_nav = "\n          ".join([
        '<a href="' + esc(home) + '">Главное</a>',
        '<a href="' + esc(articles_href) + '">Материалы</a>',
        '<a href="' + esc(prefix) + 'index.html#news">Прямо сейчас</a>',
        '<a href="' + esc(prefix) + 'news/index.html">Лента новостей</a>',
        '<a href="' + esc(prefix) + 'index.html?cat=rpl#feed">РПЛ</a>',
        '<a href="' + esc(prefix) + 'index.html?cat=top#feed">Топ-лиги</a>',
        '<a href="' + esc(prefix) + 'index.html?cat=transfers#feed">Трансферы</a>',
        '<a href="' + esc(prefix) + 'live.html">Матч-центр</a>',
        '<a href="' + esc(prefix) + 'index.html#my-sport">Мой спорт</a>',
        '<a href="' + esc(prefix) + 'about.html">Как мы работаем</a>',
        '<a href="' + esc(home) + '#subscribe">Дайджест</a>',
    ])
    return (
        '<a class="skip-link" href="#main">Перейти к содержанию</a>\n\n'
        '<div class="topbar">\n'
        '  <div class="container topbar__inner">\n'
        '    <div class="topbar__group">\n'
        '      <span class="topbar__date" id="today">Сегодня</span>\n'
        '      <span class="topbar__demo">Прототип</span>\n'
        '    </div>\n'
        '    <div class="topbar__group">\n'
        '      <span>Футбол · РПЛ · Топ-лиги</span>\n'
        '      <a href="' + esc(tg) + '" target="_blank" rel="noopener">Telegram →</a>\n'
        '    </div>\n'
        '  </div>\n'
        '</div>\n\n'
        '<header class="site-header">\n'
        '  <div class="container site-header__inner">\n'
        '    <a class="logo" href="' + esc(home) + '" aria-label="OFF GOAL — на главную">\n'
        '      <span class="logo__mark" aria-hidden="true">OFF GOAL</span>\n'
        '      <span class="logo__tagline">футбол без воды</span>\n'
        '    </a>\n'
        '    <nav class="nav" aria-label="Основная навигация">\n          ' + nav + '\n    </nav>\n'
        '    <div class="header-actions">\n'
        '      <a class="btn btn--telegram btn--sm" href="' + esc(tg) + '" target="_blank" rel="noopener">Telegram</a>\n'
        '    </div>\n'
        '    <button class="burger" id="menu-toggle" type="button" aria-label="Открыть меню" '
        'aria-expanded="false" aria-controls="mobile-menu">\n'
        '      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
        'stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>\n'
        '    </button>\n'
        '  </div>\n'
        '  <div class="mobile-menu" id="mobile-menu" hidden>\n'
        '    <div class="container">\n'
        '      <nav class="mobile-menu__nav" aria-label="Мобильное меню">\n          ' + mobile_nav + '\n      </nav>\n'
        '      <div class="mobile-menu__cta">\n'
        '        <a class="btn btn--primary" href="' + esc(tg) + '" target="_blank" rel="noopener">Telegram-канал</a>\n'
        '        <a class="btn btn--ghost" href="' + esc(home) + '#subscribe">Дайджест</a>\n'
        '      </div>\n'
        '    </div>\n'
        '  </div>\n'
        '</header>\n'
    )


def site_footer(site: dict, prefix: str, active: str = "") -> str:
    tg = site.get("telegram") or "https://t.me/l_Off_goal"
    home = prefix + "index.html"
    year = dt.datetime.now().year
    mobile_home = ' aria-current="page"' if active == "home" else ""
    mobile_live = ' aria-current="page"' if active == "live" else ""
    return (
        '<footer class="footer">\n'
        '  <div class="container">\n'
        '    <div class="footer__grid">\n'
        '      <div class="footer__brand">\n'
        '        <a class="logo" href="' + esc(home) + '" aria-label="OFF GOAL — на главную">\n'
        '          <span class="logo__mark" aria-hidden="true">OFF GOAL</span>\n'
        '          <span class="logo__tagline">футбол без воды</span>\n'
        '        </a>\n'
        '        <p>Футбольное медиа без воды: главное из РПЛ и топ-лиг, контекст, собственные разборы и обсуждения.</p>\n'
        '        <a class="footer__tg" href="' + esc(tg) + '" target="_blank" rel="noopener">Telegram-канал →</a>\n'
        '      </div>\n'
        '      <div class="footer__col">\n        <h3>Разделы</h3>\n        <ul>\n'
        '          <li><a href="' + esc(home) + '">Главное</a></li>\n'
        '          <li><a href="' + esc(prefix) + 'articles/index.html">Материалы</a></li>\n'
        '          <li><a href="' + esc(home) + '#news">Прямо сейчас</a></li>\n'
        '          <li><a href="' + esc(prefix) + 'news/index.html">Лента новостей</a></li>\n'
        '          <li><a href="' + esc(prefix) + 'index.html?cat=rpl#feed">РПЛ</a></li>\n'
        '        </ul>\n      </div>\n'
        '      <div class="footer__col">\n        <h3>Сервисы</h3>\n        <ul>\n'
        '          <li><a href="' + esc(prefix) + 'live.html">Матч-центр</a></li>\n'
        '          <li><a href="' + esc(home) + '#my-sport">Мой спорт</a></li>\n'
        '          <li><a href="' + esc(home) + '#subscribe">Дайджест</a></li>\n'
         '          <li><a href="' + esc(prefix) + 'about.html#ai">Редакционная политика</a></li>\n'
        '        </ul>\n      </div>\n'
        '      <div class="footer__col">\n        <h3>Проект</h3>\n        <ul>\n'
        '          <li><a href="' + esc(prefix) + 'about.html">Как мы работаем</a></li>\n'
        '          <li><a href="' + esc(prefix) + 'about.html#sources">Источники и авторские права</a></li>\n'
        '          <li><a href="' + esc(prefix) + 'about.html#labels">Маркировка контента</a></li>\n'
        '          <li><a href="' + esc(prefix) + 'about.html#privacy">Данные и приватность</a></li>\n'
        '          <li><a href="' + esc(tg) + '" target="_blank" rel="noopener">Связаться</a></li>\n'
        '        </ul>\n      </div>\n'
        '    </div>\n'
        '    <div class="footer__bottom">\n'
         '      <p class="footer__disclaimer">«OFF GOAL» — прототип футбольного медиа. Лента основана на открытых RSS/API '
         'и содержит ссылки на первоисточники. Демонстрационные материалы помечены; e-mail-подписка пока не подключена.</p>\n'
        '      <span class="footer__copy">© <span data-year>' + str(year) + '</span> OFF GOAL</span>\n'
        '    </div>\n'
        '  </div>\n'
        '</footer>\n\n'
        '<nav class="mobile-nav" aria-label="Быстрая навигация">\n'
        '  <ul class="mobile-nav__list">\n'
        '    <li><a class="mobile-nav__link' + (' is-active' if active == "home" else "") + '" href="' + esc(home) + '"' + mobile_home + '>'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z"/></svg><span>Главное</span></a></li>\n'
        '    <li><a class="mobile-nav__link" href="' + esc(prefix) + 'articles/index.html">'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M5 4h14v16H5zM9 8h6M9 12h6M9 16h4"/></svg><span>Материалы</span></a></li>\n'
        '    <li><a class="mobile-nav__link' + (' is-active' if active == "live" else "") + '" href="' + esc(prefix) + 'live.html"' + mobile_live + '>'
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<rect x="3" y="5" width="18" height="14" rx="1"/><path d="M12 5v14"/><circle cx="12" cy="12" r="2.5"/></svg><span>Счёт</span></a></li>\n'
        '    <li><a class="mobile-nav__link mobile-nav__link--tg" href="' + esc(tg) + '" target="_blank" rel="noopener">' + ICON_TG + '<span>Telegram</span></a></li>\n'
        '  </ul>\n'
        '</nav>\n\n'
        '<div class="toast" id="toast" role="status" aria-live="polite"></div>\n'
    )


def share_row() -> str:
    return (
        '<div class="article-share">\n'
        '  <a class="share-btn" data-share-telegram href="https://t.me/share/url?url=&amp;text=" target="_blank" rel="noopener">'
        + ICON_SHARE + ' Поделиться в Telegram</a>\n'
        '  <button class="share-btn" type="button" data-copy-link>' + ICON_COPY + ' Скопировать ссылку</button>\n'
        '</div>\n'
    )


def breadcrumbs_html(items, prefix: str = "") -> str:
    parts = ['<nav class="breadcrumbs" aria-label="Хлебные крошки">']
    last = len(items) - 1
    for index, item in enumerate(items):
        label, href = item
        if index > 0:
            parts.append('<span aria-hidden="true">/</span>')
        if index == last or not href:
            parts.append('<span aria-current="page">' + esc(label) + "</span>")
        else:
            parts.append('<a href="' + esc(href) + '">' + esc(label) + "</a>")
    parts.append("</nav>")
    return "".join(parts)


def breadcrumb_ld(items, site_url: str) -> dict:
    elements = []
    for index, (name, url) in enumerate(items, start=1):
        elements.append({
            "@type": "ListItem",
            "position": index,
            "name": name,
            "item": abs_link(site_url, url) if url else None,
        })
    for element in elements:
        if element["item"] is None:
            element.pop("item", None)
    return {"@type": "BreadcrumbList", "itemListElement": elements}


def publisher_ld(site: dict) -> dict:
    base = (site.get("url") or "").rstrip("/")
    return {
        "@type": "Organization",
        "name": site.get("name") or "OFF GOAL",
        "@id": base + "/#organization",
        "url": base + "/",
        "logo": {
            "@type": "ImageObject",
            "url": base + "/assets/favicon.svg",
        },
        "sameAs": [site.get("telegram") or "https://t.me/l_Off_goal"],
    }


def article_word_count_for_meta(article: dict) -> int:
    return word_count_article(article)
