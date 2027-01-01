# -*- coding: utf-8 -*-
"""Рендер внутренних страниц новостей OFF GOAL и карточек ленты."""
from __future__ import annotations

from pathlib import Path

from site_common import (
    CATEGORY_LABELS, ICON_INFO, NEWS_COVER_VARIANT, abs_link, breadcrumb_ld,
    breadcrumbs_html, category_label, esc, external_attrs, format_date_long,
    format_date_short, page_head_html, publisher_ld, render_cover, share_row,
    site_footer, site_header, site_url_join, slugify, truncate,
)
from site_articles import (
    comments_section, rel_image_or_default, render_sources,
)


def normalize_news(payload) -> list:
    raw = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        return []
    result = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title_ru") or item.get("title_original") or "").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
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
        copy["category"] = item.get("category") if item.get("category") in NEWS_COVER_VARIANT else "world"
        copy["source"] = item.get("source") if isinstance(item.get("source"), dict) else {"name": "Источник"}
        copy["published_at"] = item.get("published_at") or ""
        result.append(copy)
    result.sort(key=lambda it: it.get("published_at") or "", reverse=True)
    return result


def news_og_rel(slug: str) -> str:
    return "assets/og/news/%s.png" % slug


def news_canonical(site: dict, slug: str) -> str:
    return site_url_join(site.get("url") or "", "news/%s/" % slug)


def news_title(item: dict) -> str:
    return str(item.get("title_ru") or item.get("title_original") or "Новость").strip()


def news_summary(item: dict) -> str:
    return str(item.get("summary_ru") or item.get("summary_original") or "").strip()


def news_context(item: dict) -> dict:
    ctx = item.get("context")
    if isinstance(ctx, dict):
        return {
            "what": str(ctx.get("what") or "").strip(),
            "why": str(ctx.get("why") or "").strip(),
            "next": str(ctx.get("next") or "").strip(),
        }
    return {"what": "", "why": "", "next": ""}


def origin_note(item: dict) -> str:
    ctx = news_context(item)
    has_context = bool(ctx["what"] or ctx["why"] or ctx["next"])
    source = item.get("source") or {}
    if item.get("translated") is False:
        return "Оригинал на языке источника"
    if item.get("manual"):
        return "Пересказ и контекст: OFF GOAL" if has_context else "Пересказ: OFF GOAL"
    if has_context:
        return "Контекст: OFF GOAL" if source.get("lang") == "ru" else "Перевод и контекст: OFF GOAL"
    if source.get("lang") == "ru":
        return "Источник: " + str(source.get("name") or "Источник")
    return "Перевод OFF GOAL"


def news_cover_variant(item: dict) -> str:
    return NEWS_COVER_VARIANT.get(item.get("category") or "world", "cover--world")


def news_og_spec(item: dict) -> dict:
    ctx = news_context(item)
    source_name = str((item.get("source") or {}).get("name") or "Источник")
    label = category_label(item)
    sub = "инсайд · не подтверждено" if item.get("is_rumor") else source_name
    return {
        "variant": news_cover_variant(item),
        "kind": "Новость · " + label,
        "big": label.upper(),
        "sub": sub,
        "headline": news_title(item),
        "bottom": "OFF GOAL · контекст",
        "has_context": bool(ctx["what"] or ctx["why"] or ctx["next"]),
    }


def render_context_details(item: dict) -> str:
    ctx = news_context(item)
    if not (ctx["what"] or ctx["why"] or ctx["next"]):
        return ""
    parts = []
    if ctx["what"]:
        parts.append("<div><dt>Что случилось</dt><dd>%s</dd></div>" % esc(ctx["what"]))
    if ctx["why"]:
        parts.append("<div><dt>Почему важно</dt><dd>%s</dd></div>" % esc(ctx["why"]))
    if ctx["next"]:
        parts.append("<div><dt>Что дальше</dt><dd>%s</dd></div>" % esc(ctx["next"]))
    return (
        '<details class="news-context"><summary><span>Контекст за 30 секунд</span></summary>'
        '<dl class="news-context__list">' + "".join(parts) + "</dl></details>"
    )


def render_news_card(item: dict, href: str) -> str:
    title = news_title(item)
    summary = news_summary(item)
    source = item.get("source") or {}
    source_name = source.get("name") or "Источник"
    category = item.get("category") or "world"
    tag_class = {
        "rpl": "tag--rpl", "transfers": "tag--transfers",
    }.get(category, "tag--top")
    if category == "world":
        tag_class = "tag--news"
    published = format_date_short(item.get("published_at"))
    slug = item.get("slug") or slugify(item.get("id") or "")
    card = (
        '<article class="news-card" data-cat="%s" data-news-slug="%s">'
        '<div class="news-card__top"><span class="news-source">%s</span>%s</div>'
        '<div class="news-card__tags"><span class="tag %s">%s</span>%s</div>'
        '<h3 class="news-card__title"><a class="news-card__link" href="%s">%s</a></h3>'
        '%s%s'
        '<div class="news-card__footer">'
        '<span class="news-card__origin">%s</span>'
        '<span class="news-card__actions">'
        '<a class="news-card__read-link" href="%s">Читать в OFF GOAL →</a>'
        '<a class="news-card__origin-link" href="%s"%s>Первоисточник ↗</a>'
        '</span></div></article>'
        % (
            esc(category), esc(slug), esc(source_name),
            ('<span class="news-time">%s</span>' % esc(published)) if published else "",
            esc(tag_class), esc(category_label(item)),
            '<span class="tag tag--rumor">Инсайд · не подтверждено</span>' if item.get("is_rumor") else "",
            esc(href), esc(title),
            ('<p class="news-card__summary">%s</p>' % esc(summary)) if summary else "",
            render_context_details(item),
            esc(origin_note(item)),
            esc(href),
            esc(item.get("url") or "#"), external_attrs(item.get("url") or ""),
        )
    )
    return card


def news_ld(site: dict, item: dict, canonical: str, image_abs: str, generated_at: str) -> dict:
    ctx = news_context(item)
    source = item.get("source") or {}
    summary = news_summary(item) or news_title(item)
    article = {
        "@type": "NewsArticle",
        "@id": canonical + "#article",
        "headline": news_title(item),
        "description": truncate(summary, 300),
        "url": canonical,
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
        "datePublished": item.get("published_at") or "",
        "dateModified": generated_at or item.get("published_at") or "",
        "inLanguage": "ru",
        "articleSection": category_label(item),
        "isAccessibleForFree": True,
        "author": {"@type": "Organization", "name": "Редакция OFF GOAL"},
        "publisher": publisher_ld(site),
        "isBasedOn": item.get("url") or "",
        "citation": item.get("url") or "",
        "keywords": ", ".join(filter(None, [
            category_label(item), "футбол", "новости футбола",
            "трансферы" if item.get("category") == "transfers" else "",
            "инсайд" if item.get("is_rumor") else "",
        ])),
    }
    if image_abs:
        article["image"] = [image_abs]
    crumbs = [
        ("Главная", site_url_join(site.get("url") or "", "")),
        ("Лента новостей", site_url_join(site.get("url") or "", "news/")),
        (news_title(item), canonical),
    ]
    return {
        "@context": "https://schema.org",
        "@graph": [article, breadcrumb_ld(crumbs, site.get("url") or "")],
    }


def trust_box_news(item: dict, site: dict, prefix: str) -> str:
    notes = []
    if item.get("manual"):
        notes.append("Материал добавлен в редакционную ленту вручную.")
    if item.get("translated") is False:
        notes.append("Заголовок и анонс приведены на языке первоисточника.")
    if item.get("is_rumor"):
        notes.append("Это неподтверждённая информация: ждём официального подтверждения клуба, лиги или авторитетного источника.")
    notes.append("Это краткий пересказ публикации, а не её полный текст. Первоисточник доступен по ссылке выше.")
    contact = ((site.get("emails") or {}).get("corrections") or "corrections@offgoal.example")
    return (
        '<div class="trust-box">'
        '<div class="trust-box__head">' + ICON_INFO + ' Как мы готовили материал</div>'
        '<p>' + " ".join(esc(note) for note in notes) + '</p>'
        '<p><a href="' + esc(prefix) + 'about.html#ai">Редакционная политика →</a> · '
        '<a href="' + esc(prefix) + 'about.html#sources">Источники и авторские права →</a> · '
        '<a href="mailto:' + esc(contact) + '">Сообщить об ошибке</a></p>'
        '</div>'
    )


def render_news_page(root: Path, site: dict, item: dict, all_news: list, generated_at: str) -> str:
    prefix = "../../"
    slug = item["slug"]
    canonical = news_canonical(site, slug)
    og_rel = rel_image_or_default(root, news_og_rel(slug))
    image_abs = abs_link(site.get("url") or "", og_rel) if og_rel else ""
    title = news_title(item)
    summary = news_summary(item)
    ctx = news_context(item)
    source = item.get("source") or {}
    source_name = source.get("name") or "Источник"
    category = item.get("category") or "world"
    label = category_label(item)
    desc_source = summary or title
    if len(desc_source.strip()) < 80:
        desc_source = "%s. Краткий пересказ и контекст — OFF GOAL." % desc_source.strip()
    desc = truncate(desc_source, 280)
    ld = news_ld(site, item, canonical, image_abs, generated_at)
    head = page_head_html(
        site, prefix, title="%s — OFF GOAL" % title, description=desc,
        canonical=canonical, robots="index, follow, max-image-preview:large",
        og_type="article", image=og_rel, ld=ld, scripts=("app.js", "comments.js"),
    )
    cover_html = render_cover(
        news_cover_variant(item), "Новость", label,
        label.upper(),
        ("инсайд · не подтверждено" if item.get("is_rumor") else source_name),
        "что случилось · почему важно · что дальше",
        extra_class="article-cover",
    )
    tag_class = {"rpl": "tag--rpl", "transfers": "tag--transfers", "world": "tag--news"}.get(category, "tag--top")
    rumor_tag = '<span class="tag tag--rumor">Инсайд · не подтверждено</span>' if item.get("is_rumor") else ""
    published_long = format_date_long(item.get("published_at"))
    published_iso = item.get("published_at") or ""

    body_parts = []
    if ctx["what"]:
        body_parts.append("<h2>Что случилось</h2>")
        body_parts.append("<p>%s</p>" % esc(ctx["what"]))
        if summary and summary != ctx["what"] and summary not in ctx["what"]:
            body_parts.append("<p>%s</p>" % esc(summary))
    else:
        body_parts.append("<h2>Коротко</h2>")
        body_parts.append("<p>%s</p>" % esc(summary or title))
        if not summary:
            body_parts.append("<p>Краткая выжимка к этой новости ещё готовится. Откройте первоисточник, чтобы прочитать сообщение целиком.</p>")
    if ctx["why"]:
        body_parts.append("<h2>Почему это важно</h2>")
        body_parts.append("<p>%s</p>" % esc(ctx["why"]))
    if ctx["next"]:
        body_parts.append("<h2>Что дальше</h2>")
        body_parts.append("<p>%s</p>" % esc(ctx["next"]))
    if not (ctx["what"] or ctx["why"] or ctx["next"]):
        body_parts.append(
            '<p class="news-body__note">Контекст «почему это важно» и «что дальше» появится после '
            'редакционной обработки. Пока доступны краткая выжимка и ссылка на первоисточник.</p>'
        )
    original_title = str(item.get("title_original") or "").strip()
    original_summary = str(item.get("summary_original") or "").strip()
    original_details = ""
    if (original_title and original_title != title) or (original_summary and original_summary != summary):
        inner = ""
        if original_title and original_title != title:
            inner += "<p><strong>%s</strong></p>" % esc(original_title)
        if original_summary and original_summary != summary:
            inner += "<p>%s</p>" % esc(original_summary)
        original_details = (
            '<details class="original-note"><summary>Заголовок и анонс в оригинале</summary>'
            + inner + "</details>"
        )
    origin_href = item.get("url") or "#"
    callout = (
        '<div class="source-callout">'
        '<div><span class="source-callout__label">Первоисточник</span>'
        '<strong>' + esc(source_name) + '</strong>'
        '<p>Заголовок и факты — из открытой публикации. Полный текст доступен на сайте издания.</p></div>'
        '<a class="btn btn--dark" href="' + esc(origin_href) + '" target="_blank" rel="noopener noreferrer">Открыть оригинал ↗</a>'
        '</div>' + original_details
    )
    body_parts.append(callout)
    body_html = "\n".join(body_parts)

    short_points = []
    if ctx["what"]:
        short_points.append(ctx["what"])
    if ctx["why"]:
        short_points.append(ctx["why"])
    if ctx["next"]:
        short_points.append(ctx["next"])
    if not short_points:
        short_points = [summary or title]
    short_html = "".join("<li>%s</li>" % esc(point) for point in short_points)

    sources_items = [
        '<li><a href="%s"%s>%s — первоисточник публикации</a></li>'
        % (esc(origin_href), external_attrs(origin_href), esc(source_name))
    ]
    homepage = str(source.get("homepage") or "").strip()
    if homepage and homepage != origin_href and homepage.startswith(("http://", "https://")):
        sources_items.append(
            '<li><a href="%s" target="_blank" rel="noopener noreferrer">%s — официальный сайт</a></li>'
            % (esc(homepage), esc(source_name))
        )
    sources_html = (
        '<div class="sources"><h2>Источники</h2><ul>' + "".join(sources_items) + "</ul></div>"
    )

    related = [it for it in all_news if it.get("slug") != slug][:3]
    related_cards = "".join(
        render_news_card(other, prefix + "news/%s/index.html" % other["slug"])
        for other in related
    )
    related_section = ""
    if related_cards:
        related_section = (
            '<section class="related" aria-labelledby="related-title">\n'
            '  <div class="container">\n'
            '    <div class="section__head"><div><span class="section__eyebrow">Лента</span>'
            '<h2 class="section__title" id="related-title">Другие новости</h2></div>'
            '<a class="section__link" href="' + esc(prefix) + 'news/index.html">Все новости →</a></div>\n'
            '    <div class="news-grid">' + related_cards + '</div>\n'
            '  </div>\n'
            '</section>\n'
        )
    tg = site.get("telegram") or "https://t.me/l_Off_goal"
    body = (
        '<div class="reading-progress" aria-hidden="true"><span id="reading-progress-bar"></span></div>\n'
        + site_header(site, prefix, "news") + "\n"
        '<main id="main">\n'
        '  <article class="article news-page">\n'
        '    <div class="container">\n'
        + "      " + breadcrumbs_html([
            ("Главная", prefix + "index.html"),
            ("Новости", prefix + "news/index.html"),
            (title, None),
        ]) + "\n"
        '      <header class="article-head">\n'
        '        <div class="article-badges">\n'
        '          <span class="tag tag--news">Новость</span>\n'
        '          <a class="tag ' + esc(tag_class) + '" href="' + esc(prefix) + 'news/index.html">' + esc(label) + '</a>\n'
        '          ' + rumor_tag + '\n'
        '        </div>\n'
        '        <h1 class="article-title">' + esc(title) + '</h1>\n'
        '        ' + (('<p class="article-lead">' + esc(summary) + '</p>') if summary else '') + '\n'
        '        <div class="article-meta">\n'
        '          <div class="author-mini"><span class="author-mini__avatar" aria-hidden="true">OG</span>'
        '<div><strong>Редакция OFF GOAL</strong><span>пересказ и контекст</span></div></div>\n'
        '          <span class="article-meta__sep" aria-hidden="true"></span>\n'
        '          <time datetime="' + esc(published_iso) + '">' + esc(published_long) + '</time>\n'
        '          <span class="news-origin-pill">Источник: ' + esc(source_name) + '</span>\n'
        '        </div>\n'
        '        ' + share_row() + '\n'
        '      </header>\n'
        '      ' + cover_html + '\n'
        '      <div class="article-layout">\n'
        '        <aside class="article-aside" aria-label="Коротко о новости и подписка">\n'
        '          <div class="short-box"><div class="short-box__head"><h2>Коротко</h2><span class="short-box__time">за 30 секунд</span></div>'
        '<ul>' + short_html + '</ul></div>\n'
        '          <div class="aside-cta"><p class="aside-cta__label">Telegram</p><h2>Главное — в одном канале</h2>'
        '<p>5 историй вечером, без спама и кликбейта.</p>'
        '<a class="btn btn--primary btn--block" href="' + esc(tg) + '" target="_blank" rel="noopener">Подписаться</a></div>\n'
        '        </aside>\n'
        '        <div>\n'
        '          <div class="article-body" id="article-body">\n' + body_html + '\n          </div>\n'
        '          <p class="news-translation-note"><strong>Пометка:</strong> ' + esc(origin_note(item)) + '. '
        'Материал представляет собой краткий пересказ с контекстом, а не полный текст первоисточника.</p>\n'
        + sources_html + '\n'
        + trust_box_news(item, site, prefix) + '\n'
        + comments_section("news:" + slug, site) + '\n'
        '        </div>\n'
        '      </div>\n'
        '    </div>\n'
        '  </article>\n'
        '  <section class="article-cta" aria-labelledby="news-cta-title"><div class="container">'
        '<div class="article-cta__inner"><div><h2 id="news-cta-title">Не пропускайте главное</h2>'
        '<p>5 футбольных историй вечером в Telegram: что случилось, почему важно и что дальше.</p></div>'
        '<a class="btn btn--dark" href="' + esc(tg) + '" target="_blank" rel="noopener">Подписаться на Telegram</a></div></div></section>\n'
        + related_section +
        '</main>\n'
        + site_footer(site, prefix, "news") +
        '</body>\n</html>\n'
    )
    return head + body
