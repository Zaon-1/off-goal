"""Tests for the provider-neutral JSON search gateway."""
from __future__ import annotations

import json
import io
import sys
import unittest
import urllib.error
import urllib.parse
from unittest.mock import patch

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ai_agent  # noqa: E402
import research_adapter  # noqa: E402


class FakeResponse:
    def __init__(self, value):
        self.payload = json.dumps(value).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit):
        return self.payload


class SearchGatewayTests(unittest.TestCase):
    def test_gateway_sends_standard_contract_and_filters_unsafe_results(self):
        response = {
            "results": [
                {"title": "Official statement", "url": "https://club.example/news/1", "snippet": "Confirmed."},
                {"title": "duplicate", "url": "https://club.example/news/1"},
                {"title": "local address", "url": "http://127.0.0.1/admin"},
                {"title": "bad scheme", "url": "javascript:alert(1)"},
            ]
        }
        gateway = research_adapter.JsonSearchGateway("https://search-gateway.example/search", "test-key")

        with patch.object(research_adapter.urllib.request, "urlopen", return_value=FakeResponse(response)) as mocked:
            results = gateway.search("team statement", limit=6)

        request = mocked.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload, {"query": "team statement", "limit": 6, "language": "ru"})
        self.assertEqual(request.headers.get("Authorization"), "Bearer test-key")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://club.example/news/1")

    def test_searxng_adapter_uses_json_search_and_normalizes_results(self):
        response = {"results": [
            {"title": "Official statement", "url": "https://club.example/news/1",
             "content": "Confirmed.", "publishedDate": "2026-12-21", "engine": "brave"},
            {"title": "Unsafe", "url": "http://127.0.0.1/admin"},
        ]}
        gateway = research_adapter.SearxngSearchAdapter("https://search.example")
        with patch.object(research_adapter.urllib.request, "urlopen", return_value=FakeResponse(response)) as mocked:
            results = gateway.search("team statement", limit=4)
        request = mocked.call_args.args[0]
        params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.full_url).query))
        self.assertEqual(urllib.parse.urlsplit(request.full_url).path, "/search")
        self.assertEqual(params, {"q": "team statement", "format": "json", "language": "ru", "safesearch": "1"})
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["snippet"], "Confirmed.")
        self.assertEqual(results[0]["source_name"], "brave")

    def test_searxng_adapter_requires_https_outside_localhost(self):
        with self.assertRaisesRegex(research_adapter.ResearchAdapterError, "HTTPS"):
            research_adapter.SearxngSearchAdapter("http://search.example")

    def test_gateway_requires_https_outside_localhost_and_bounded_queries(self):
        with self.assertRaisesRegex(research_adapter.ResearchAdapterError, "HTTPS"):
            research_adapter.JsonSearchGateway("http://search.example/search")
        gateway = research_adapter.JsonSearchGateway("http://127.0.0.1:8000/search")
        with self.assertRaisesRegex(research_adapter.ResearchAdapterError, "короткий"):
            gateway.search("x")

    def test_research_fetches_text_not_only_search_snippets(self):
        class FakeGateway:
            def __init__(self):
                self.queries = []

            def search(self, query, *, limit, language):
                self.queries.append((query, limit, language))
                return [{
                    "title": "Official statement",
                    "url": "https://club.example/statement",
                    "snippet": "Search snippets are discovery hints only.",
                    "source_name": "Club",
                }]

        gateway = FakeGateway()
        source = {"title": "Club transfer update", "url": "https://news.example/story", "text": "Source body"}
        fetched_text = "Официальная публикация с подтверждёнными сведениями. " * 20
        with patch.object(ai_agent, "fetch_url_source", return_value={
            "url": "https://club.example/statement",
            "title": "Official statement",
            "source_name": "Club",
            "published_at": "2026-12-21T00:00:00Z",
            "text": fetched_text,
            "source_completeness": "extracted_page_text",
        }):
            research = ai_agent.run_web_research(source, gateway)

        self.assertEqual(len(gateway.queries), 3)
        self.assertEqual(research["status"], "searched")
        self.assertEqual(research["references"][0]["url"], "https://club.example/statement")
        evidence = research["fetched_references"][0]
        self.assertIn(fetched_text[:80], evidence["text"])
        self.assertNotEqual(evidence["text"], research["hits"][0]["snippet"])

    def test_gemini_grounding_returns_citations_without_exposing_key(self):
        text = "Клуб подтвердил сделку, сообщила федерация."
        start = text.index("Клуб")
        end = len(text)
        response = {
            "interaction": {
                "steps": [{
                    "type": "model_output",
                    "content": [{
                        "type": "text",
                        "text": text,
                        "annotations": [{
                            "type": "url_citation",
                            "url": "https://federation.example/statement",
                            "title": "Федерация",
                            "start_index": start,
                            "end_index": end,
                        }],
                    }],
                }]
            }
        }
        gateway = research_adapter.GeminiGroundedSearchAdapter("secret-test-key", "gemini-3.5-flash-lite")
        with patch.object(research_adapter.urllib.request, "urlopen", return_value=FakeResponse(response)) as mocked:
            results = gateway.search("Клуб подписал игрока")
        request = mocked.call_args.args[0]
        self.assertIn("generativelanguage.googleapis.com/v1beta/interactions", request.full_url)
        self.assertEqual(request.headers.get("X-goog-api-key"), "secret-test-key")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["url"], "https://federation.example/statement")
        self.assertEqual(results[0]["snippet"], text)

    def test_gemini_429_exposes_safe_quota_diagnostic_not_key(self):
        gateway = research_adapter.GeminiGroundedSearchAdapter("secret-test-key", "gemini-3.5-flash-lite")
        error = urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            429, "quota", {},
            io.BytesIO(b'{"error":{"message":"Quota exhausted. key=AIza123456789012345678901234567890"}}'),
        )
        with patch.object(research_adapter.urllib.request, "urlopen", side_effect=error):
            with self.assertRaisesRegex(research_adapter.ResearchAdapterError, "Quota exhausted") as caught:
                gateway.search("public test query")
        self.assertNotIn("AIza", str(caught.exception))

    def test_environment_selects_searxng_adapter(self):
        with patch.dict(research_adapter.os.environ, {
            "OFFGOAL_SEARCH_PROVIDER": "searxng",
            "OFFGOAL_SEARCH_ENDPOINT": "https://search.example",
        }, clear=False):
            gateway = research_adapter.gateway_from_environment()
        self.assertIsInstance(gateway, research_adapter.SearxngSearchAdapter)


if __name__ == "__main__":
    unittest.main()
