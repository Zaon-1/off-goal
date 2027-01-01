# -*- coding: utf-8 -*-
"""Архивы, 404, sitemap.xml, rss.xml и robots.txt для статического OFF GOAL."""
from __future__ import annotations

import datetime as dt
import xml.sax.saxutils as sx
from pathlib import Path

from site_articles import (
    article_canonical, article_og_rel, normalize_articles, rel_image_or_default,
    render_article_card,
)
from site_common import (
    ICON_TG, abs_link, breadcrumb_ld, breadcrumbs_html, category_label, esc,
    format_date_long, format_rfc822, page_head_html, parse_iso, site_footer,
    site_header, site_url_join,
)
from site_news import (
    news_canonical, news_og_rel, news_summary, news_title, render_news_card,
)

BUILD_DATE = dt.datetime.now(dt.timezone.utc)


def _collection_ld(site: dict, canonical: str, title: str, description: str, items, crumbs) -> dict:
    base = site.get("url") or ""
    list_items = []
    for index, entry in enumerate(items[:100], start=1):
        list_items.append({
            "@type": "ListItem",
            "position": index,
            "url": entry["url"],
            "name": entry["name"],
        })
    page = {
        "@type": "CollectionPage",
        "@id": canonical + "#page",
        "url": canonical,
        "name": title,
        "description": description,
        "inLanguage": "ru",
        "isPartOf": {"@type": "WebSite", "name": site.get("name") or "OFF GOAL", "url": base.rstrip("/") + "/"},
        "mainEntity": {
            "@type": "ItemList",
            "numberOfItems": len(list_items),
            "itemListElement": list_items,
        },
    }
    return {"@context": "https://schema.org", "@graph": [page, breadcrumb_ld(crumbs, base)]}


def _archive_page(root: Path, site: dict, *, canonical: str, title: str, description: str,
                  kicker: str, h1: str, lead: str, body_html: str, active: str,
                  ld: dict, note_html: str = "") -> str:
    prefix = "../"
    og_rel = rel_image_or_default(root, "assets/og/default.png")
    head = page_head_html(
        site, prefix, title=title, description=description, canonical=canonical,
        robots="index, follow, max-image-preview:large", og_type="website",
        image=og_rel, ld=ld, scripts=("app.js",),
    )
    base = site.get("url") or ""
    body = (
        site_header(site, prefix, active) + "\n"
        '<main id="main">\n'
        '  <section class="page-head" aria-labelledby="archive-title">\n'
        '    <div class="container">\n'
        + "      " + breadcrumbs_html([
            ("Главная", prefix + "index.html"),
            (h1, None),
        ]) + "\n"
        '      <span class="page-head__kicker archive-kicker">' + esc(kicker) + '</span>\n'
        '      <h1 id="archive-title">' + esc(h1) + '</h1>\n'
        '      <p class="page-head__lead">' + esc(lead) + '</p>\n'
        + (('      <div class="archive-note">' + note_html + '</div>\n') if note_html else "") +
        '    </div>\n'
        '  </section>\n'
        '  <section class="section section--tight" aria-label="' + esc(h1) + '">\n'
        '    <div class="container">\n'
        + body_html + "\n"
        '    </div>\n'
        '  </section>\n'
        '  <section class="article-cta" aria-labelledby="archive-cta-title"><div class="container">'
        '<div class="article-cta__inner"><div><h2 id="archive-cta-title">Главное — в Telegram</h2>'
        '<p>5 футбольных историй вечером: что случилось, почему важно и что дальше.</p></div>'
        '<a class="btn btn--dark" href="' + esc(site.get("telegram") or "https://t.me/l_Off_goal") + '" target="_blank" rel="noopener">Подписаться</a>'
        '</div></div></section>\n'
        '</main>\n'
        + site_footer(site, prefix, active) +
        '</body>\n</html>\n'
    )
    return head + body


def render_articles_archive(root: Path, site: dict, articles: list) -> str:
    prefix = "../"
    canonical = site_url_join(site.get("url") or "", "articles/")
    title = "Материалы — разборы, гиды и мнения — OFF GOAL"
    description = ("Все материалы OFF GOAL: разборы РПЛ и топ-лиг, тактика, трансферные гиды и "
                   "объяснения. Демонстрационные тексты помечены.")
    public_articles = [article for article in articles if article.get("status") != "demo"]
    cards = "\n".join(
        render_article_card(article, prefix + "articles/%s/index.html" % article["slug"])
        for article in public_articles
    )
    body_html = (
        '<div class="cards-grid cards-grid--archive">\n' + cards + "\n</div>"
        if cards else
        '<div class="archive-note"><p>Редакционные материалы готовятся. Демонстрационные примеры '
        'не показываются в публичном архиве.</p></div>'
    )
    note = (
        '<p><strong>Как читать метки.</strong> Материалы со статусом «Демо» — вымышленные примеры '
        'для презентации прототипа; они скрыты из публичного архива и закрыты от индексации. '
        'Редакционные материалы публикуются с автором, источниками и раскрытием роли ИИ; '
        'метка «Проверено редакцией» требует фактической проверки человеком.</p>'
    )
    items = [
        {"url": article_canonical(site, a["slug"]), "name": a.get("title") or ""}
        for a in public_articles
    ]
    crumbs = [
        ("Главная", site_url_join(site.get("url") or "", "")),
        ("Материалы", canonical),
    ]
    ld = _collection_ld(site, canonical, title, description, items, crumbs)
    lead = ("Полные тексты OFF GOAL: тактические разборы, трансферные гиды и объяснения без воды. "
            "В публичный архив попадают только редакционные материалы; демонстрационные примеры скрыты.")
    return _archive_page(
        root, site, canonical=canonical, title=title, description=description,
        kicker="Архив", h1="Материалы", lead=lead, body_html=body_html,
        active="articles", ld=ld, note_html=note,
    )


def render_news_archive(root: Path, site: dict, news_items: list, news_meta: dict) -> str:
    prefix = "../"
    canonical = site_url_join(site.get("url") or "", "news/")
    title = "Лента новостей — Прямо сейчас — OFF GOAL"
    description = ("Все новости ленты OFF GOAL: РПЛ, АПЛ, Ла Лига, Серия А, Бундеслига, еврокубки и "
                   "трансферы. Коротко о главном, контекст и ссылка на первоисточник.")
    cards = "\n".join(
        render_news_card(item, prefix + "news/%s/index.html" % item["slug"])
        for item in news_items
    )
    body_html = '<div class="news-grid">\n' + cards + "\n</div>"
    mode = (news_meta or {}).get("mode")
    note_text = "Стартовая подборка" if mode == "seed" else "Лента обновляется автоматически"
    updated = (news_meta or {}).get("generated_at")
    if updated:
        note_text += " · обновлено " + format_date_long(updated)
    note = (
        '<p><strong>' + esc(note_text) + '.</strong> Мы не копируем полные тексты: показываем '
        'заголовок, короткую выжимку, контекст и ведём к первоисточнику. Инсайды помечены '
        '«не подтверждено».</p>'
    )
    items = [
        {"url": news_canonical(site, item["slug"]), "name": news_title(item)}
        for item in news_items
    ]
    crumbs = [
        ("Главная", site_url_join(site.get("url") or "", "")),
        ("Лента новостей", canonical),
    ]
    ld = _collection_ld(site, canonical, title, description, items, crumbs)
    lead = ("Свежие материалы из открытых RSS/API проверенных изданий: перевод, краткая выжимка, "
            "контекст и ссылка на оригинал. Читайте на OFF GOAL и проверяйте первоисточник.")
    return _archive_page(
        root, site, canonical=canonical, title=title, description=description,
        kicker="Лента", h1="Прямо сейчас", lead=lead, body_html=body_html,
        active="news", ld=ld, note_html=note,
    )


def render_404(root: Path, site: dict) -> str:
    base = site.get("url") or ""
    head = page_head_html(
        site, "", title="Страница не найдена — OFF GOAL",
        description="Такой страницы нет. Перейдите к материалам или свежей ленте OFF GOAL.",
        canonical="", robots="noindex, follow", og_type="website",
        image=rel_image_or_default(root, "assets/og/default.png"),
        scripts=("app.js",), base_href=base.rstrip("/") + "/",
    )
    tg = site.get("telegram") or "https://t.me/l_Off_goal"
    body = (
        site_header(site, "", "404") + "\n"
        '<main id="main">\n'
        '  <section class="page-head error-page" aria-labelledby="error-title">\n'
        '    <div class="container">\n'
        '      <span class="page-head__kicker">Ошибка 404</span>\n'
        '      <h1 id="error-title">Мимо ворот</h1>\n'
        '      <p class="page-head__lead">Такой страницы нет — возможно, ссылка устарела или в адресе опечатка. '
        'Зато есть свежая лента и полные материалы.</p>\n'
        '      <div class="error-actions">\n'
        '        <a class="btn btn--primary" href="index.html">На главную</a>\n'
        '        <a class="btn btn--ghost" href="articles/index.html">Материалы</a>\n'
        '        <a class="btn btn--ghost" href="news/index.html">Лента новостей</a>\n'
        '      </div>\n'
        '    </div>\n'
        '  </section>\n'
        '</main>\n'
        + site_footer(site, "", "404") +
        '</body>\n</html>\n'
    )
    return head + body


def _w3c_date(value) -> str:
    parsed = parse_iso(value)
    if not parsed:
        return BUILD_DATE.date().isoformat()
    return parsed.astimezone(dt.timezone.utc).date().isoformat()


def build_sitemap(site: dict, articles: list, news_items: list, generated_at: str = "") -> str:
    base = (site.get("url") or "").rstrip("/")
    entries = [
        (site_url_join(base, ""), _w3c_date(generated_at), "hourly", "1.0"),
        (site_url_join(base, "articles/"), _w3c_date(generated_at), "weekly", "0.8"),
        (site_url_join(base, "news/"), _w3c_date(generated_at), "hourly", "0.8"),
        (site_url_join(base, "about.html"), _w3c_date(generated_at), "monthly", "0.5"),
        (site_url_join(base, "live.html"), _w3c_date(generated_at), "daily", "0.6"),
    ]
    for article in articles:
        if article.get("status") == "demo":
            continue
        entries.append((
            article_canonical(site, article["slug"]),
            _w3c_date(article.get("updated_at") or article.get("published_at")),
            "monthly",
            "0.8",
        ))
    for item in news_items:
        entries.append((
            news_canonical(site, item["slug"]),
            _w3c_date(item.get("published_at")),
            "daily",
            "0.7",
        ))
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lastmod, changefreq, priority in entries:
        parts.append(
            "  <url><loc>%s</loc><lastmod>%s</lastmod><changefreq>%s</changefreq><priority>%s</priority></url>"
            % (sx.escape(loc), sx.escape(lastmod), changefreq, priority)
        )
    parts.append("</urlset>")
    return "\n".join(parts) + "\n"


def build_rss(site: dict, articles: list, news_items: list, generated_at: str = "") -> str:
    base = (site.get("url") or "").rstrip("/")
    tg = site.get("telegram") or "https://t.me/l_Off_goal"
    feed_entries = []
    for article in articles:
        if article.get("status") == "demo":
            continue
        stamp = article.get("published_at") or generated_at
        feed_entries.append({
            "sort": _w3c_date(stamp) + stamp,
            "title": article.get("title") or "",
            "link": article_canonical(site, article["slug"]),
            "guid": article_canonical(site, article["slug"]),
            "pubDate": format_rfc822(stamp),
            "description": article.get("excerpt") or "",
            "category": article.get("rubric") or "Футбол",
        })
    for item in news_items:
        stamp = item.get("published_at") or generated_at
        feed_entries.append({
            "sort": _w3c_date(stamp) + stamp,
            "title": news_title(item),
            "link": news_canonical(site, item["slug"]),
            "guid": news_canonical(site, item["slug"]),
            "pubDate": format_rfc822(stamp),
            "description": news_summary(item) or news_title(item),
            "category": category_label(item),
        })
    feed_entries.sort(key=lambda entry: entry["sort"], reverse=True)
    feed_entries = feed_entries[:80]
    latest = generated_at or dt.datetime.now(dt.timezone.utc).isoformat()
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "<channel>",
        "  <title>OFF GOAL — футбол без воды</title>",
        "  <link>%s/</link>" % sx.escape(base),
        "  <description>%s</description>" % sx.escape(
            site.get("description") or "Футбольное медиа без воды: новости, контекст и разборы."
        ),
        "  <language>ru</language>",
        '  <atom:link href="%s/rss.xml" rel="self" type="application/rss+xml"/>' % sx.escape(base),
        "  <lastBuildDate>%s</lastBuildDate>" % sx.escape(format_rfc822(latest)),
        "  <image><url>%s</url><title>OFF GOAL</title><link>%s/</link></image>"
        % (sx.escape(base + "/assets/og/default.png"), sx.escape(base)),
    ]
    for entry in feed_entries:
        parts.extend([
            "  <item>",
            "    <title>%s</title>" % sx.escape(entry["title"]),
            "    <link>%s</link>" % sx.escape(entry["link"]),
            '    <guid isPermaLink="true">%s</guid>' % sx.escape(entry["guid"]),
            "    <pubDate>%s</pubDate>" % sx.escape(entry["pubDate"]),
            "    <category>%s</category>" % sx.escape(entry["category"]),
            "    <description>%s</description>" % sx.escape(entry["description"]),
            "  </item>",
        ])
    parts.extend(["</channel>", "</rss>"])
    return "\n".join(parts) + "\n"


def build_robots(site: dict) -> str:
    base = (site.get("url") or "").rstrip("/")
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "Disallow: /server/\n"
        "Disallow: /scripts/\n"
        "Disallow: /data/\n"
        "Clean-param: utm_source&utm_medium&utm_campaign&utm_content&utm_term\n"
        "\n"
        "Sitemap: " + base + "/sitemap.xml\n"
    )
