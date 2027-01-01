#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OFF GOAL — генератор статического сайта (только стандартная библиотека Python).

Что делает скрипт:
  1. Читает data/site.json, data/articles.json (свои материалы) и data/news.json (лента).
  2. Собирает отдельные страницы с чистыми URL:
       articles/<slug>/index.html   — полные материалы OFF GOAL
       news/<slug>/index.html       — внутренние страницы новостей ленты
       articles/index.html          — архив материалов
       news/index.html              — архив новостей
  3. Генерирует SEO-каркас: sitemap.xml, rss.xml, robots.txt, 404.html,
     canonical, Open Graph, Twitter Card, JSON-LD (NewsArticle / Article / BreadcrumbList),
     а также OG-обложки 1200x630 через headless Chrome/Chromium (если он доступен).
  4. Не трогает ручные страницы index.html, about.html, live.html.

Запуск:
  python scripts/build_site.py
  python scripts/build_site.py --no-og
  python scripts/build_site.py --site-url https://example.ru
  python scripts/build_site.py --force-og

Адрес сайта берётся из data/site.json, переменной окружения OFFGOAL_SITE_URL
или аргумента --site-url (в этом порядке по убыванию приоритета: аргумент,
переменная окружения, файл).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from site_archives import (  # noqa: E402
    build_rss, build_robots, build_sitemap, render_404, render_articles_archive,
    render_news_archive,
)
from site_articles import (  # noqa: E402
    article_og_rel, normalize_articles, render_article_page,
)
from site_common import (  # noqa: E402
    format_date_long, load_json, parse_iso, truncate,
)
from site_news import (  # noqa: E402
    news_og_rel, news_og_spec, news_title, normalize_news, render_news_page,
)
from site_og import ensure_og_images, find_chrome  # noqa: E402

SITE_PATH = ROOT / "data" / "site.json"
ARTICLES_PATH = ROOT / "data" / "articles.json"
NEWS_PATH = ROOT / "data" / "news.json"
OG_CACHE_PATH = ROOT / "data" / "og-cache.json"


def log(message: str = "") -> None:
    print(message, flush=True)


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def normalize_site_url(value: str) -> str:
    url = str(value or "").strip().rstrip("/")
    if url and not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    return url


def resolve_site_url(args, site_raw: dict) -> str:
    if args.site_url:
        return normalize_site_url(args.site_url)
    env_url = os.environ.get("OFFGOAL_SITE_URL", "").strip()
    if env_url:
        return normalize_site_url(env_url)
    return normalize_site_url(site_raw.get("url") or "https://offgoal.example")


def rewrite_home_site_urls(html: str, site_url: str) -> str:
    """Keep the hand-authored homepage metadata aligned with the configured host."""
    return str(html or "").replace("https://offgoal.example", normalize_site_url(site_url))


def default_og_spec(site: dict) -> dict:
    return {
        "variant": "cover--rpl",
        "kind": "Футбол без воды",
        "big": "OFF GOAL",
        "sub": "футбол без воды",
        "headline": "Главное из РПЛ и топ-лиг: контекст, разборы и обсуждения",
        "bottom": "новости · разборы · обсуждения",
    }


def article_og_spec(article: dict) -> dict:
    cover = article.get("cover") or {}
    status = article.get("status")
    if status == "demo":
        bottom = "Демо · OFF GOAL"
    elif status == "editorial":
        bottom = "Редакция · OFF GOAL"
    else:
        bottom = "OFF GOAL · проверено редакцией"
    big = str(cover.get("big") or "").strip() or truncate(article.get("title") or "OFF GOAL", 16)
    sub = str(cover.get("sub") or "").strip() or str(article.get("rubric") or "Футбол")
    return {
        "variant": cover.get("variant") or "cover--free",
        "kind": article.get("type") or "Материал",
        "big": big,
        "sub": sub,
        "headline": article.get("title") or "",
        "bottom": bottom,
    }


def collect_og_specs(site: dict, articles: list, news_items: list) -> list:
    specs = [{
        "rel_path": "assets/og/default.png",
        "spec": default_og_spec(site),
    }]
    for article in articles:
        specs.append({
            "rel_path": article_og_rel(article["slug"]),
            "spec": article_og_spec(article),
        })
    for item in news_items:
        specs.append({
            "rel_path": news_og_rel(item["slug"]),
            "spec": news_og_spec(item),
        })
    return specs


def prune_stale_pages(root: Path, folder: str, keep_slugs: set, label: str) -> int:
    """Удаляет папки сгенерированных страниц, которых больше нет в данных.

    Трогает только каталоги, внутри которых лежит один сгенерированный index.html;
    любые пользовательские файлы остаются на месте.
    """
    base = root / folder
    if not base.is_dir():
        return 0
    removed = 0
    for child in sorted(base.iterdir()):
        if not child.is_dir() or child.is_symlink() or child.name in keep_slugs:
            continue
        index = child / "index.html"
        if not index.is_file():
            continue
        try:
            siblings = [item for item in child.iterdir() if item.name != "index.html"]
        except OSError:
            continue
        if siblings:
            continue
        try:
            index.unlink()
            child.rmdir()
            removed += 1
        except OSError:
            continue
    if removed:
        log("  Очистка %s: удалено устаревших страниц — %d" % (label, removed))
    return removed


def prune_stale_og(root: Path, keep_rels: set) -> None:
    """Удаляет PNG-обложки, для которых больше нет материалов."""
    for sub in ("articles", "news"):
        folder = root / "assets" / "og" / sub
        if not folder.is_dir():
            continue
        for png in folder.glob("*.png"):
            rel = "assets/og/%s/%s" % (sub, png.name)
            if rel not in keep_rels:
                try:
                    png.unlink()
                except OSError:
                    pass


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    parser = argparse.ArgumentParser(description="Сборка статических страниц и SEO-каркаса OFF GOAL")
    parser.add_argument("--site-url", default="", help="Адрес сайта (переопределяет data/site.json и OFFGOAL_SITE_URL)")
    parser.add_argument("--no-og", action="store_true", help="Не запускать Chrome и не рендерить OG-обложки")
    parser.add_argument("--force-og", action="store_true", help="Перерисовать все OG-обложки заново")
    parser.add_argument("--quiet", action="store_true", help="Краткий вывод")
    args = parser.parse_args(argv)

    started = time.time()
    site_raw = load_json(SITE_PATH, None)
    if not isinstance(site_raw, dict):
        log("Ошибка: не удалось прочитать data/site.json")
        return 2
    site = dict(site_raw)
    site["url"] = resolve_site_url(args, site_raw)
    for static_page in ("index.html", "about.html", "live.html"):
        page_path = ROOT / static_page
        try:
            page_html = page_path.read_text(encoding="utf-8")
        except OSError as exc:
            log("Ошибка: не удалось прочитать %s: %s" % (static_page, exc))
            return 2
        updated_page = rewrite_home_site_urls(page_html, site["url"])
        if updated_page != page_html:
            write_text(page_path, updated_page)

    articles_payload = load_json(ARTICLES_PATH, None)
    if not isinstance(articles_payload, dict):
        log("Ошибка: не удалось прочитать data/articles.json")
        return 2
    news_payload = load_json(NEWS_PATH, {"items": []})
    if not isinstance(news_payload, dict):
        news_payload = {"items": []}

    articles = normalize_articles(articles_payload)
    # Demo examples remain in the editorial source JSON for later reference,
    # but must not be emitted as crawlable or directly accessible pages.
    public_articles = [a for a in articles if a.get("status") != "demo"]
    news_items = normalize_news(news_payload)
    generated_at = str(news_payload.get("generated_at") or "").strip()
    if not parse_iso(generated_at):
        generated_at = dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).replace(microsecond=0).isoformat()
    build_date = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    if not args.quiet:
        log("OFF GOAL — сборка сайта")
        log("  Адрес:    %s" % site["url"])
        log("  Материалов: %d (публичных: %d; демо скрыто: %d)" % (
            len(articles), len(public_articles), len(articles) - len(public_articles)))
        log("  Новостей:   %d" % len(news_items))
        if site["url"].endswith(".example"):
            log("  ! Адрес пока демонстрационный (offgoal.example): canonical/sitemap/RSS используют его.")
            log("    Задайте реальный домен в data/site.json или через --site-url / OFFGOAL_SITE_URL.")

    # --- OG-обложки (до рендера страниц, чтобы meta og:image знала о существующих PNG) ---
    specs = collect_og_specs(site, public_articles, news_items)
    prune_stale_og(ROOT, {entry["rel_path"] for entry in specs})
    if args.force_og:
        for entry in specs:
            target = ROOT / entry["rel_path"]
            if target.exists():
                try:
                    target.unlink()
                except OSError:
                    pass
    og_stats = {"rendered": 0, "failed": 0, "skipped": 0, "chrome": False}
    if args.no_og:
        if not args.quiet:
            log("OG-обложки: рендер отключён (--no-og) — используются уже созданные PNG.")
    else:
        if not args.quiet:
            log("OG-обложки: %s" % ("Chrome найден" if find_chrome() else "Chrome/Chromium не найден — пропускаем рендер"))
        try:
            _, og_stats = ensure_og_images(
                ROOT, OG_CACHE_PATH, specs, force=args.force_og, enabled=True,
                log=(lambda *_a, **_k: None) if args.quiet else log,
            )
        except Exception as exc:  # noqa: BLE001
            log("  ! OG-обложки: не удалось выполнить рендер: %s: %s" % (type(exc).__name__, exc))

    written = []
    # --- Страницы материалов ---
    for article in public_articles:
        rel = "articles/%s/index.html" % article["slug"]
        write_text(ROOT / rel, render_article_page(ROOT, site, article, articles))
        written.append(rel)

    # --- Страницы новостей ---
    for item in news_items:
        rel = "news/%s/index.html" % item["slug"]
        write_text(ROOT / rel, render_news_page(ROOT, site, item, news_items, generated_at))
        written.append(rel)

    # --- Архивы и служебные страницы ---
    write_text(ROOT / "articles" / "index.html", render_articles_archive(ROOT, site, public_articles))
    write_text(ROOT / "news" / "index.html", render_news_archive(ROOT, site, news_items, news_payload))
    write_text(ROOT / "404.html", render_404(ROOT, site))
    written.extend(["articles/index.html", "news/index.html", "404.html"])

    # --- SEO-файлы ---
    write_text(ROOT / "sitemap.xml", build_sitemap(site, public_articles, news_items, generated_at))
    write_text(ROOT / "rss.xml", build_rss(site, public_articles, news_items, generated_at))
    write_text(ROOT / "robots.txt", build_robots(site))
    written.extend(["sitemap.xml", "rss.xml", "robots.txt"])

    # --- Очистка устаревших страниц ---
    prune_stale_pages(ROOT, "articles", {a["slug"] for a in public_articles}, "материалов")
    prune_stale_pages(ROOT, "news", {n["slug"] for n in news_items}, "новостей")

    sitemap_urls = len(public_articles) + len(news_items) + 5
    if not args.quiet:
        log("  Записано файлов: %d (страницы, архивы, 404, sitemap, rss, robots)" % len(written))
        log("  Sitemap URL: %d · RSS последние: %s" % (sitemap_urls, generated_at))
        log("  OG-обложки: создано %d, пропущено (без изменений/без Chrome) %d, ошибок %d" % (
            og_stats.get("rendered", 0), og_stats.get("skipped", 0), og_stats.get("failed", 0)))
        log("  Готово за %.1f с" % (time.time() - started))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
