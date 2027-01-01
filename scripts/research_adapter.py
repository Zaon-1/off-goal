#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vendor-neutral JSON search gateway for OFF GOAL research.

The gateway contract is intentionally small so a provider-specific adapter can
be selected later without coupling the editorial pipeline to one vendor.
Request:  POST {"query": str, "limit": int, "language": "ru"}
Response: {"results": [{"title", "url", "snippet", "published_at", "source_name"}]}
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request


class ResearchAdapterError(Exception):
    pass


def _safe_url(value: str) -> str:
    url = str(value or "").strip()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    if parts.username or parts.password:
        return ""
    host = parts.hostname.lower().rstrip(".")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast):
        return ""
    return url


class JsonSearchGateway:
    """Client for a small, provider-independent web-search HTTP contract."""

    def __init__(self, endpoint: str, api_key: str = "", timeout: int = 20):
        self.endpoint = str(endpoint or "").strip()
        self.api_key = str(api_key or "").strip()
        self.timeout = max(3, min(60, int(timeout)))
        parts = urllib.parse.urlsplit(self.endpoint)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ResearchAdapterError("OFFGOAL_SEARCH_ENDPOINT должен быть полным HTTP(S) URL.")
        if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ResearchAdapterError("Search gateway вне localhost должен использовать HTTPS.")

    def search(self, query: str, *, limit: int = 5, language: str = "ru") -> list[dict]:
        query = " ".join(str(query or "").split()).strip()
        if len(query) < 3:
            raise ResearchAdapterError("Поисковый запрос слишком короткий.")
        limit = max(1, min(10, int(limit)))
        payload = json.dumps({"query": query[:300], "limit": limit, "language": language[:12]},
                             ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(self.endpoint, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(1_000_000)
        except urllib.error.HTTPError as exc:
            raise ResearchAdapterError("Поисковый шлюз вернул HTTP %d." % exc.code)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ResearchAdapterError("Не удалось связаться с поисковым шлюзом: %s" % reason)
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            raise ResearchAdapterError("Поисковый шлюз вернул некорректный JSON.")
        raw_results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(raw_results, list):
            raise ResearchAdapterError("В ответе поискового шлюза отсутствует массив results.")

        results = []
        seen = set()
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url = _safe_url(item.get("url"))
            title = " ".join(str(item.get("title") or "").split()).strip()[:240]
            if not url or not title or url in seen:
                continue
            seen.add(url)
            host = urllib.parse.urlsplit(url).hostname or "Источник"
            results.append({
                "title": title,
                "url": url,
                "snippet": " ".join(str(item.get("snippet") or "").split()).strip()[:800],
                "published_at": str(item.get("published_at") or "")[:80],
                "source_name": " ".join(str(item.get("source_name") or host).split()).strip()[:120],
            })
            if len(results) >= limit:
                break
        return results


class SearxngSearchAdapter:
    """Use a self-hosted SearXNG instance's documented JSON search format."""

    def __init__(self, endpoint: str, timeout: int = 20):
        endpoint = str(endpoint or "").strip().rstrip("/")
        if not endpoint:
            raise ResearchAdapterError("Для SearXNG задайте OFFGOAL_SEARCH_ENDPOINT.")
        parts = urllib.parse.urlsplit(endpoint)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ResearchAdapterError("OFFGOAL_SEARCH_ENDPOINT должен быть полным HTTP(S) URL.")
        if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ResearchAdapterError("Search gateway вне localhost должен использовать HTTPS.")
        self.endpoint = endpoint if parts.path.endswith("/search") else endpoint + "/search"
        self.timeout = max(3, min(60, int(timeout)))

    def search(self, query: str, *, limit: int = 5, language: str = "ru") -> list[dict]:
        query = " ".join(str(query or "").split()).strip()
        if len(query) < 3:
            raise ResearchAdapterError("Поисковый запрос слишком короткий.")
        limit = max(1, min(10, int(limit)))
        params = urllib.parse.urlencode({
            "q": query[:300], "format": "json", "language": language[:12], "safesearch": 1,
        })
        request = urllib.request.Request(
            self.endpoint + "?" + params,
            headers={"Accept": "application/json", "User-Agent": "OFFGOAL-research/1.0"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(1_000_000)
        except urllib.error.HTTPError as exc:
            raise ResearchAdapterError("SearXNG вернул HTTP %d; проверьте доступность JSON-формата." % exc.code)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ResearchAdapterError("Не удалось связаться с SearXNG: %s" % reason)
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            raise ResearchAdapterError("SearXNG вернул некорректный JSON.")
        raw_results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(raw_results, list):
            raise ResearchAdapterError("В ответе SearXNG отсутствует массив results; включите format=json.")

        results = []
        seen = set()
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url = _safe_url(item.get("url"))
            title = " ".join(str(item.get("title") or "").split()).strip()[:240]
            if not url or not title or url in seen:
                continue
            seen.add(url)
            host = urllib.parse.urlsplit(url).hostname or "Источник"
            results.append({
                "title": title,
                "url": url,
                "snippet": " ".join(str(item.get("content") or item.get("snippet") or "").split()).strip()[:800],
                "published_at": str(item.get("publishedDate") or item.get("published_at") or "")[:80],
                "source_name": " ".join(str(item.get("engine") or host).split()).strip()[:120],
            })
            if len(results) >= limit:
                break
        return results


class GeminiGroundedSearchAdapter:
    """Use Gemini's native Google Search grounding and return cited web URLs."""

    max_queries_per_run = 1

    def __init__(self, api_key: str, model: str, timeout: int = 30):
        self.api_key = str(api_key or "").strip()
        self.model = str(model or "").strip()
        self.timeout = max(5, min(90, int(timeout)))
        if not self.api_key:
            raise ResearchAdapterError("Для Gemini Search Grounding нужен GEMINI_API_KEY/LLM_API_KEY.")
        if not self.model:
            raise ResearchAdapterError("Для Gemini Search Grounding не задан model ID.")

    def search(self, query: str, *, limit: int = 5, language: str = "ru") -> list[dict]:
        query = " ".join(str(query or "").split()).strip()
        if len(query) < 3:
            raise ResearchAdapterError("Поисковый запрос слишком короткий.")
        limit = max(1, min(10, int(limit)))
        body = json.dumps({
            "model": self.model,
            "input": (
                "Use Google Search to find reliable, relevant, recent sources for this research query. "
                "Prefer official statements and reputable football publications. Do not invent URLs. "
                "Query: " + query[:300]
            ),
            "tools": [{"type": "google_search"}],
        }, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-goog-api-key": self.api_key,
                "Api-Revision": "2026-05-20",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(2_000_000)
        except urllib.error.HTTPError as exc:
            try:
                error_body = exc.read(16_000).decode("utf-8", errors="replace")
                parsed_error = json.loads(error_body)
                detail = str((parsed_error.get("error") or {}).get("message") or "")
            except (OSError, ValueError, AttributeError):
                detail = ""
            detail = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[redacted-key]", detail)[:300]
            if exc.code in (401, 403):
                raise ResearchAdapterError("Gemini отклонил API key или доступ к Grounding (HTTP %d): %s" % (
                    exc.code, detail or "проверьте ключ и разрешение Google Search Grounding"))
            if exc.code == 429:
                raise ResearchAdapterError("Лимит/доступ Gemini Search Grounding (HTTP 429): %s" % (
                    detail or "проверьте лимиты модели и инструмента в AI Studio"))
            raise ResearchAdapterError("Gemini Search Grounding вернул HTTP %d: %s" % (exc.code, detail))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ResearchAdapterError("Не удалось связаться с Gemini Search Grounding: %s" % reason)
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            raise ResearchAdapterError("Gemini Search Grounding вернул некорректный JSON.")
        interaction = data.get("interaction") if isinstance(data, dict) else None
        if not isinstance(interaction, dict):
            interaction = data if isinstance(data, dict) else {}
        steps = interaction.get("steps") if isinstance(interaction.get("steps"), list) else []

        results = []
        seen = set()
        for step in steps:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            blocks = step.get("content") if isinstance(step.get("content"), list) else []
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                text = str(block.get("text") or "")
                annotations = block.get("annotations") if isinstance(block.get("annotations"), list) else []
                for annotation in annotations:
                    if not isinstance(annotation, dict) or annotation.get("type") != "url_citation":
                        continue
                    url = _safe_url(annotation.get("url"))
                    title = " ".join(str(annotation.get("title") or "").split()).strip()[:240]
                    if not url or url in seen:
                        continue
                    seen.add(url)
                    start = annotation.get("start_index")
                    end = annotation.get("end_index")
                    snippet = ""
                    if isinstance(start, int) and isinstance(end, int) and 0 <= start <= end <= len(text):
                        snippet = " ".join(text[start:end].split())[:800]
                    host = urllib.parse.urlsplit(url).hostname or "Источник"
                    results.append({
                        "title": title or host,
                        "url": url,
                        "snippet": snippet,
                        "published_at": "",
                        "source_name": title or host,
                        "grounding_query": query,
                    })
                    if len(results) >= limit:
                        return results
        return results


def gateway_from_environment():
    provider = os.environ.get("OFFGOAL_SEARCH_PROVIDER", "").strip().lower()
    if provider in ("gemini", "gemini_grounding"):
        key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
               or os.environ.get("LLM_API_KEY") or "").strip()
        model = (os.environ.get("OFFGOAL_RESEARCH_MODEL") or os.environ.get("OFFGOAL_EDITOR_MODEL")
                 or os.environ.get("LLM_MODEL") or "").strip()
        timeout_raw = os.environ.get("OFFGOAL_SEARCH_TIMEOUT") or "30"
        try:
            timeout = int(timeout_raw)
        except ValueError:
            timeout = 30
        return GeminiGroundedSearchAdapter(key, model, timeout)
    if provider in ("searxng", "searx"):
        try:
            timeout = int(os.environ.get("OFFGOAL_SEARCH_TIMEOUT") or "20")
        except ValueError:
            timeout = 20
        return SearxngSearchAdapter(os.environ.get("OFFGOAL_SEARCH_ENDPOINT", ""), timeout)
    if provider and provider not in ("json_gateway", "generic"):
        raise ResearchAdapterError("Неизвестный OFFGOAL_SEARCH_PROVIDER: %s" % provider)
    endpoint = os.environ.get("OFFGOAL_SEARCH_ENDPOINT", "").strip()
    if not endpoint:
        return None
    try:
        timeout = int(os.environ.get("OFFGOAL_SEARCH_TIMEOUT") or "20")
    except ValueError:
        timeout = 20
    return JsonSearchGateway(
        endpoint,
        os.environ.get("OFFGOAL_SEARCH_API_KEY", ""),
        timeout,
    )
