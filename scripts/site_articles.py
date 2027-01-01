# -*- coding: utf-8 -*-
"""Рендер страниц собственных материалов OFF GOAL."""
from __future__ import annotations

from pathlib import Path

from site_common import (
    ICON_CHECK, ICON_INFO, abs_link, article_word_count_for_meta, breadcrumb_ld,
    breadcrumbs_html, esc, external_attrs, format_date_long, format_date_short,
    is_external, publisher_ld, render_cover, resolve_href, rubric_tag_class,
    share_row, site_footer, site_header, site_url_join, slugify, status_meta,
    truncate, type_tag_class, page_head_html,
)


def normalize_articles(payload) -> list:
    raw = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        return []
    result = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        slug = slugify(item.get("slug") or item.get("id") or "", "")
        if not slug:
            continue
        base = slug
        counter = 2
        while slug in seen:
            slug = "%s-%d" % (base, counter)
            counter += 1
        seen.add(slug)
        copy = dict(item)
        copy["slug"] = slug
        copy["id"] = item.get("id") or slug
        copy["status"] = str(item.get("status") or "demo").lower()
        copy.setdefault("rubricKey", "rpl")
        copy.setdefault("rubric", "РПЛ")
        copy.setdefault("type", "Разбор")
        copy.setdefault("readTime", "4 мин")
        copy.setdefault("author", "Редакция OFF GOAL")
        copy.setdefault("role", "редакция")
        copy.setdefault("initials", "OG")
        copy.setdefault("cover", {})
        copy.setdefault("clubs", [])
        copy.setdefault("short", [])
        copy.setdefault("body", [])
        copy.setdefault("sources", [])
        copy["published_at"] = item.get("published_at") or item.get("updated_at") or ""
        copy["updated_at"] = item.get("updated_at") or copy["published_at"]
        result.append(copy)
    result.sort(key=lambda it: it.get("published_at") or "", reverse=True)
    return result


def article_canonical(site: dict, slug: str) -> str:
    return site_url_join(site.get("url") or "", "articles/%s/" % slug)


def article_og_rel(slug: str) -> str:
    return "assets/og/articles/%s.png" % slug


def image_url_if_exists(root: Path, site: dict, rel: str):
    if rel and (root / rel).exists():
        return abs_link(site.get("url") or "", rel)
    default_rel = "assets/og/default.png"
    if (root / default_rel).exists():
        return abs_link(site.get("url") or "", default_rel)
    return ""


def rel_image_or_default(root: Path, rel: str) -> str:
    if rel and (root / rel).exists():
        return rel
    default_rel = "assets/og/default.png"
    if (root / default_rel).exists():
        return default_rel
    return ""


def render_blocks(blocks, author: str, prefix: str = "") -> str:
    out = []
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        if block.get("h2"):
            out.append("<h2>%s</h2>" % esc(block["h2"]))
        if block.get("h3"):
            out.append("<h3>%s</h3>" % esc(block["h3"]))
        if block.get("p"):
            out.append("<p>%s</p>" % esc(block["p"]))
        if isinstance(block.get("list"), list) and block["list"]:
            items = "".join("<li>%s</li>" % esc(str(entry)) for entry in block["list"])
            out.append("<ul>%s</ul>" % items)
        if block.get("quote"):
            if block.get("cite"):
                cite = str(block["cite"])
            elif author:
                low_author = author.lower()
                if "off goal" in low_author or low_author.startswith("редакц"):
                    cite = author
                else:
                    cite = author + ", «OFF GOAL»"
            else:
                cite = "«OFF GOAL»"
            out.append(
                "<blockquote><p>%s</p><cite>%s</cite></blockquote>"
                % (esc(block["quote"]), esc(cite))
            )
    return "\n".join(out)


def render_article_card(article: dict, href: str) -> str:
    cover = article.get("cover") or {}
    cover_html = render_cover(
        cover.get("variant") or "cover--free",
        article.get("type") or "Разбор",
        article.get("rubric") or "Футбол",
        cover.get("big") or "",
        cover.get("sub") or "",
        cover.get("bottom") or "",
    )
    demo_tag = ""
    if article.get("status") == "demo":
        demo_tag = ' <span class="tag tag--demo">Демо</span>'
    elif article.get("status") == "editorial":
        demo_tag = ' <span class="tag tag--news">Редакция</span>'
    date_label = format_date_short(article.get("published_at")) or esc(article.get("time") or "")
    return (
        '<article class="card" data-cat="%s" data-clubs="%s">'
        '%s'
        '<div class="card__body">'
        '<div class="card__meta"><span class="tag %s">%s</span><span>%s</span>%s</div>'
        '<h3 class="card__title"><a class="card__link" href="%s">%s</a></h3>'
        '<p class="card__excerpt">%s</p>'
        '<div class="card__footer"><span>%s чтения</span><span class="card__author">%s</span></div>'
        '</div></article>'
        % (
            esc(article.get("rubricKey") or "all"),
            esc(" ".join(article.get("clubs") or [])),
            cover_html,
            esc(rubric_tag_class(article.get("rubricKey") or "")),
            esc(article.get("rubric") or "Футбол"),
            esc(date_label),
            demo_tag,
            esc(href),
            esc(article.get("title") or ""),
            esc(article.get("excerpt") or ""),
            esc(str(article.get("readTime") or "4").replace(" мин", "")),
            esc(article.get("author") or "OFF GOAL"),
        )
    )


def render_sources(sources, prefix: str) -> str:
    items = []
    for source in sources or []:
        if not isinstance(source, dict) or not source.get("url"):
            continue
        url = resolve_href(source["url"], prefix)
        items.append(
            '<li><a href="%s"%s>%s</a></li>'
            % (esc(url), external_attrs(source["url"]), esc(source.get("label") or source["url"]))
        )
    if not items:
        return ""
    return (
        '<div class="sources"><h2>Источники</h2><ul>%s</ul></div>'
        % "".join(items)
    )


def comments_section(target: str, site: dict) -> str:
    settings = site.get("comments") or {}
    api_base = (settings.get("apiBase") or "").strip()
    max_text = int(settings.get("maxLength") or 1500)
    max_name = int(settings.get("nameMaxLength") or 40)
    return (
        '<section class="comments" id="comments" aria-labelledby="comments-title">\n'
        '  <div class="comments__head">\n'
        '    <span class="section__eyebrow">Мнение читателей</span>\n'
        '    <h2 id="comments-title">Обсуждение</h2>\n'
        '    <p class="comments__hint">Правила простые: по делу, без оскорблений и спама. '
        'Первый комментарий автора и сообщения со ссылками могут попасть на проверку.</p>\n'
        '  </div>\n'
        '  <div class="comments__root" data-comments-target="' + esc(target) + '" data-comments-api="'
        + esc(api_base) + '" data-comments-max="' + str(max_text) + '" data-comments-name-max="'
        + str(max_name) + '" data-comments-prefix="../../">\n'
        '    <p class="comments__loading">Загружаем обсуждение…</p>\n'
        '  </div>\n'
        '</section>'
    )


def trust_box(article: dict, site: dict, prefix: str) -> str:
    status = article.get("status")
    contact = ((site.get("emails") or {}).get("corrections") or "corrections@offgoal.example")
    if status == "demo":
        title = "Как мы готовили материал"
        body = (
            "<p>Это демонстрационный материал: события, цифры, авторы и цитаты вымышлены "
            "для презентации прототипа. В рабочей версии здесь будут ссылки на первоисточники, "
            "время проверки и имя редактора.</p>"
        )
        icon = ICON_INFO
    else:
        title = "Как мы готовили материал"
        parts = []
        if article.get("editor"):
            parts.append("<p>Редактор выпуска: <strong>%s</strong>.</p>" % esc(article["editor"]))
        parts.append(
            '<p>Нашли неточность? Напишите на <a href="mailto:%s">%s</a> — исправим и '
            'зафиксируем правку.</p>' % (esc(contact), esc(contact))
        )
        body = "".join(parts)
        icon = ICON_CHECK
    return (
        '<div class="trust-box">'
        '<div class="trust-box__head">%s %s</div>%s'
        '<p><a href="%sabout.html#ai">Редакционная политика →</a> · '
        '<a href="%sabout.html#sources">Источники и авторские права →</a></p>'
        '</div>'
        % (icon, esc(title), body, esc(prefix), esc(prefix))
    )


def choose_related(article: dict, all_articles: list, limit: int = 3) -> list:
    slug = article.get("slug")
    rubric = article.get("rubricKey")
    others = [
        it for it in all_articles
        if it.get("slug") != slug and it.get("status") != "demo"
    ]
    others.sort(key=lambda it: it.get("published_at") or "", reverse=True)
    same = [it for it in others if it.get("rubricKey") == rubric]
    rest = [it for it in others if it.get("rubricKey") != rubric]
    return (same + rest)[:limit]


def article_ld(site: dict, article: dict, all_articles: list, canonical: str, image_abs: str) -> dict:
    meta = status_meta(site, article)
    author_name = article.get("author") or "Редакция OFF GOAL"
    if author_name.lower().startswith("редакция"):
        author = {"@type": "Organization", "name": author_name}
    else:
        author = {"@type": "Person", "name": author_name}
        if article.get("role"):
            author["jobTitle"] = article["role"]
    ld_type = "Article" if article.get("status") == "editorial" else "NewsArticle"
    article_node = {
        "@type": ld_type,
        "@id": canonical + "#article",
        "headline": article.get("title") or "",
        "name": article.get("title") or "",
        "description": article.get("excerpt") or "",
        "url": canonical,
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
        "datePublished": article.get("published_at") or "",
        "dateModified": article.get("updated_at") or article.get("published_at") or "",
        "inLanguage": "ru",
        "articleSection": article.get("rubric") or "",
        "isAccessibleForFree": True,
        "wordCount": article_word_count_for_meta(article),
        "author": author,
        "publisher": publisher_ld(site),
        "keywords": ", ".join(article.get("seo", {}).get("keywords") or [
            article.get("rubric") or "футбол",
            article.get("type") or "разбор",
            "РПЛ" if article.get("rubricKey") == "rpl" else "футбол",
        ]),
    }
    if image_abs:
        article_node["image"] = [image_abs]
    crumbs = [
        ("Главная", ""),
        ("Материалы", "articles/"),
        (article.get("title") or "Материал", None),
    ]
    crumbs[2] = (article.get("title") or "Материал", None)
    crumb_items = [
        ("Главная", site_url_join(site.get("url") or "", "")),
        ("Материалы", site_url_join(site.get("url") or "", "articles/")),
        (article.get("title") or "Материал", canonical),
    ]
    breadcrumb = breadcrumb_ld(crumb_items, site.get("url") or "")
    return {
        "@context": "https://schema.org",
        "@graph": [article_node, breadcrumb],
    }


def render_article_page(root: Path, site: dict, article: dict, all_articles: list) -> str:
    prefix = "../../"
    slug = article["slug"]
    canonical = article_canonical(site, slug)
    og_rel = rel_image_or_default(root, article_og_rel(slug))
    image_abs = abs_link(site.get("url") or "", og_rel) if og_rel else ""
    meta = status_meta(site, article)
    cover = article.get("cover") or {}
    seo = article.get("seo") or {}
    title_tag = seo.get("title") or "%s — OFF GOAL" % (article.get("title") or "Материал")
    desc = seo.get("description") or article.get("excerpt") or ""
    robots = "index, follow, max-image-preview:large" if meta["index"] else "noindex, follow"
    ld = article_ld(site, article, all_articles, canonical, image_abs)
    head = page_head_html(
        site, prefix, title=title_tag, description=desc, canonical=canonical,
        robots=robots, og_type="article", image=og_rel, ld=ld,
        scripts=("app.js", "comments.js"),
    )
    rubric = article.get("rubric") or "Футбол"
    rubric_link = prefix + ("articles/index.html" if article.get("rubricKey") == "media"
                            else "index.html?cat=%s#feed" % article.get("rubricKey", "rpl"))
    demo = '<span class="tag tag--demo">Демо</span>' if article.get("status") == "demo" else ""
    if article.get("status") == "editorial":
        demo = '<span class="tag tag--news">Редакция</span>'
    cover_html = render_cover(
        cover.get("variant") or "cover--free", article.get("type") or "Разбор", rubric,
        cover.get("big") or "", cover.get("sub") or "", cover.get("bottom") or "",
        extra_class="article-cover",
    )
    short_items = "".join("<li>%s</li>" % esc(str(item)) for item in (article.get("short") or []))
    body_html = render_blocks(article.get("body") or [], article.get("author") or "", prefix)
    context_text = str(article.get("context") or "").strip()
    context_display = context_text
    if context_text.lower().startswith("что дальше:"):
        context_display = context_text.split(":", 1)[1].strip()
    context_html = ""
    if context_text:
        context_html = (
            '<div class="context-box"><h2>Что дальше</h2><p>%s</p></div>'
            % esc(context_display)
        )
    sources_html = render_sources(article.get("sources") or [], prefix)
    related = choose_related(article, all_articles)
    related_cards = "".join(
        render_article_card(rel, prefix + "articles/%s/index.html" % rel["slug"])
        for rel in related
    )
    related_section = ""
    if related_cards:
        related_section = (
            '<section class="related" aria-labelledby="related-title">\n'
            '  <div class="container">\n'
            '    <div class="section__head"><div><span class="section__eyebrow">Читайте также</span>'
            '<h2 class="section__title" id="related-title">Ещё по теме</h2></div>'
            '<a class="section__link" href="' + esc(prefix) + 'articles/index.html">Все материалы →</a></div>\n'
            '    <div class="cards-grid">' + related_cards + '</div>\n'
            '  </div>\n'
            '</section>\n'
        )
    tg = site.get("telegram") or "https://t.me/l_Off_goal"
    noindex_note = ""
    if article.get("status") == "demo":
        noindex_note = ""
    body = (
        '<div class="reading-progress" aria-hidden="true"><span id="reading-progress-bar"></span></div>\n'
        + site_header(site, prefix, "articles") + "\n"
        '<main id="main">\n'
        '  <article class="article">\n'
        '    <div class="container">\n'
        + "      " + breadcrumbs_html([
            ("Главная", prefix + "index.html"),
            ("Материалы", prefix + "articles/index.html"),
            (article.get("title") or "Материал", None),
        ]) + "\n"
        '      <header class="article-head">\n'
        '        <div class="article-badges">\n'
        '          <span class="tag ' + esc(type_tag_class(article.get("type"))) + '">' + esc(article.get("type") or "Разбор") + '</span>\n'
        '          <a class="tag ' + esc(rubric_tag_class(article.get("rubricKey"))) + '" href="' + esc(rubric_link) + '">' + esc(rubric) + '</a>\n'
        '          ' + demo + '\n'
        '        </div>\n'
        '        <h1 class="article-title">' + esc(article.get("title") or "") + '</h1>\n'
        '        <p class="article-lead">' + esc(article.get("excerpt") or "") + '</p>\n'
        '        <div class="article-meta">\n'
        '          <div class="author-mini"><span class="author-mini__avatar" aria-hidden="true">' + esc(article.get("initials") or "OG") + '</span>'
        '<div><strong>' + esc(article.get("author") or "OFF GOAL") + '</strong><span>' + esc(article.get("role") or "") + '</span></div></div>\n'
        '          <span class="article-meta__sep" aria-hidden="true"></span>\n'
        '          <time datetime="' + esc(article.get("published_at") or "") + '">' + esc(format_date_long(article.get("published_at")) or article.get("time") or "") + '</time>\n'
        '          <span>' + esc(article.get("readTime") or "4 мин") + ' чтения</span>\n'
        '          <span class="' + esc(meta["class"]) + '">' + meta["icon"] + ' ' + esc(meta["label"]) + '</span>\n'
        '        </div>\n'
        '        ' + share_row() + '\n'
        '      </header>\n'
        '      ' + cover_html + '\n'
        '      <div class="article-layout">\n'
        '        <aside class="article-aside" aria-label="Коротко о материале и подписка">\n'
        '          <div class="short-box"><div class="short-box__head"><h2>Коротко</h2><span class="short-box__time">за 30 секунд</span></div>'
        '<ul>' + short_items + '</ul></div>\n'
        '          <div class="aside-cta"><p class="aside-cta__label">Telegram</p><h2>Главное — в одном канале</h2>'
        '<p>5 историй вечером, без спама и кликбейта.</p>'
        '<a class="btn btn--primary btn--block" href="' + esc(tg) + '" target="_blank" rel="noopener">Подписаться</a></div>\n'
        '        </aside>\n'
        '        <div>\n'
        '          <div class="article-body" id="article-body">\n' + body_html + '\n          </div>\n'
        + context_html + '\n'
        + sources_html + '\n'
        + trust_box(article, site, prefix) + '\n'
        + comments_section("article:" + slug, site) + '\n'
        '        </div>\n'
        '      </div>\n'
        '    </div>\n'
        '  </article>\n'
        '  <section class="article-cta" aria-labelledby="article-cta-title"><div class="container">'
        '<div class="article-cta__inner"><div><h2 id="article-cta-title">Главное — в Telegram</h2>'
        '<p>5 футбольных историй вечером: что случилось, почему важно и что дальше. Без спама и кликбейта.</p></div>'
        '<a class="btn btn--dark" href="' + esc(tg) + '" target="_blank" rel="noopener">Подписаться на Telegram</a></div></div></section>\n'
        + related_section +
        '</main>\n'
        + site_footer(site, prefix, "articles") +
        '</body>\n</html>\n'
    )
    return head + body
