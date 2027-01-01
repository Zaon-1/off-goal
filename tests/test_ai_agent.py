"""Deterministic tests for AI-source handling (no external network or LLM)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ai_agent  # noqa: E402
import fetch_news  # noqa: E402


def article_response() -> dict:
    paragraph = " ".join(
        [
            "Клуб подтвердил переговоры о переходе игрока и назвал позицию, которую планирует усилить.",
            "Официальное решение пока не принято, поэтому условия сделки нельзя считать согласованными.",
            "Для тактического разбора важно отличать подтверждённые слова клуба от интерпретации источников.",
        ] * 12
    )
    return {
        "slug": "evidence-backed-match-report",
        "title": "Что известно о решении клуба и почему оно важно",
        "excerpt": "Клуб подтвердил переговоры, но окончательное решение ещё не принято. Разбираем подтверждённые детали и то, что пока остаётся неизвестным.",
        "type": "Разбор",
        "rubricKey": "rpl",
        "short": ["Переговоры подтверждены клубом.", "Условия сделки пока не объявлены.", "Оценки источников отделены от фактов.", "Следующий шаг — дождаться официального решения."],
        "body": [
            {"p": paragraph},
            {"h2": "Что подтверждено"},
            {"p": paragraph},
            {"p": paragraph},
            {"h2": "Почему это важно"},
            {"p": paragraph},
            {"p": paragraph},
        ],
        "context": "Что дальше: следить за официальным заявлением клуба и сверять новые сведения с источниками.",
        "cover": {"big": "РЕШЕНИЕ КЛУБА", "sub": "что известно", "bottom": "факты и контекст"},
        "clubs": ["cska"],
        "seo": {"title": "Что известно о решении клуба", "description": "Подтверждённые сведения и контекст решения клуба.", "keywords": ["РПЛ", "клуб"]},
        "sources": [{"label": "Непроверенный URL из ответа модели", "url": "https://invented.example/facts"}],
        "fact_check": ["Сверить точную формулировку заявления клуба."],
        "evidence": [
            {
                "claim": "Клуб подтвердил переговоры.",
                "source_url": "https://source.example/story",
                "quote": "Клуб подтвердил переговоры о переходе игрока.",
            },
            {
                "claim": "Решение ещё не принято.",
                "source_url": "https://source.example/story",
                "quote": "Официальное решение пока не принято.",
            },
            {
                "claim": "Официальная организация подтверждает сведения.",
                "source_url": "https://official.example/statement",
                "quote": "Официальное заявление организации подтверждает ключевые сведения.",
            },
        ],
        "source_assessment": {
            "recommendation": "ready",
            "reason": "Основные тезисы подтверждены переданными источниками.",
            "missing_facts": [],
        },
        "summary": "Подтверждённые сведения о решении клуба и его контекст.",
    }


def passing_claim_check(article, source, cfg, evidence, word_count):
    urls = [source.get("url") or "https://official.example/statement"]
    urls.extend(ref.get("url") for ref in source.get("references") or [] if ref.get("url"))
    urls = list(dict.fromkeys(url for url in urls if url))
    return {
        "status": "passed",
        "claims": [
            {"claim": "Тестовое подтверждённое утверждение %d." % number,
             "verdict": "supported", "source_urls": urls[:1], "reason": "Поддерживается источником."}
            for number in range(3)
        ],
        "gaps": [],
        "model": "mock-checker",
        "checked_at": "2026-12-21T00:00:00Z",
    }


class AgentSourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="offgoal-agent-test-")
        self.root = Path(self.tmp.name)
        self.news_path = self.root / "news.json"
        self.news_id = "test-news"
        self.primary_url = "https://source.example/story"
        self.reference_url = "https://official.example/statement"
        self.news_path.write_text(
            json.dumps({
                "items": [{
                    "id": self.news_id,
                    "title_ru": "Клуб подтвердил переговоры",
                    "summary_ru": "Короткая карточка из новостной ленты, не полный исходный материал.",
                    "source": {"name": "Тестовое издание"},
                    "url": self.primary_url,
                    "published_at": "2026-12-20T12:00:00Z",
                }]
            }, ensure_ascii=False),
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def make_args(self, *extra):
        return ai_agent.build_parser().parse_args([
            "draft", "--news-id", self.news_id,
            "--news-path", str(self.news_path),
            "--drafts-dir", str(self.root / "drafts"),
            "--articles", str(self.root / "articles.json"),
            *extra,
        ])

    def test_news_feed_card_is_identified_as_summary_only(self):
        payload = json.loads(self.news_path.read_text(encoding="utf-8"))
        source = ai_agent.source_from_news_item(payload["items"][0])
        self.assertEqual(source["source_completeness"], "feed_summary_only")
        self.assertIn("Краткая выжимка", source["text"])

    def test_hold_response_can_be_saved_without_padding_to_full_article_length(self):
        raw = article_response()
        raw["body"] = [
            {"p": "Исходник подтверждает только открытое занятие команды. Других фактов нет."},
        ]
        raw["source_assessment"] = {
            "recommendation": "hold", "reason": "Недостаточно подтверждённых данных.",
            "missing_facts": ["Дата следующего матча"],
        }
        article, extras = ai_agent.normalize_article(raw, {"url": "https://source.example/story"})
        self.assertEqual(extras["source_assessment"]["recommendation"], "hold")
        self.assertLess(extras["word_count"], 500)

    def test_claim_checker_requires_supported_claims_and_known_urls(self):
        article = {"title": "Материал", "sources": [{"url": self.primary_url}]}
        source = {"url": self.primary_url, "text": "Клуб подтвердил сделку. Команда назвала дату."}
        supported = {
            "status": "pass",
            "claims": [
                {"claim": "Клуб подтвердил сделку.", "verdict": "supported", "source_urls": [self.primary_url]},
                {"claim": "Команда назвала дату.", "verdict": "supported", "source_urls": [self.primary_url]},
                {"claim": "В тексте опубликована цитата.", "verdict": "supported", "source_urls": [self.primary_url]},
            ],
            "gaps": [],
        }
        with patch.object(ai_agent, "load_fact_checker_prompt", return_value="checker prompt"), \
             patch.object(ai_agent, "call_llm_article", return_value=(supported, "checker-model")):
            result = ai_agent.verify_article_claims(article, source, ("key", "base", "model"), [], 650)
        self.assertEqual(result["status"], "passed")

        unsupported = dict(supported)
        unsupported["claims"] = list(supported["claims"])
        unsupported["claims"][1] = {
            "claim": "Утверждение без разрешённого источника.",
            "verdict": "supported",
            "source_urls": ["https://invented.example/facts"],
        }
        with patch.object(ai_agent, "load_fact_checker_prompt", return_value="checker prompt"), \
             patch.object(ai_agent, "call_llm_article", return_value=(unsupported, "checker-model")):
            result = ai_agent.verify_article_claims(article, source, ("key", "base", "model"), [], 650)
        self.assertEqual(result["status"], "hold")

    def test_source_fetch_rejects_local_targets_before_network(self):
        with patch.object(ai_agent.urllib.request, "urlopen") as urlopen:
            with self.assertRaisesRegex(ai_agent.AgentError, "Непубличный IP"):
                ai_agent.fetch_url_source("http://127.0.0.1/admin")
            urlopen.assert_not_called()

    def test_dotenv_load_is_local_and_process_environment_wins(self):
        env_path = self.root / ".env"
        env_path.write_text(
            "LLM_API_KEY='local-test-key'\nLLM_MODEL=gemini-test # comment\n# ignored\nBAD LINE\n",
            encoding="utf-8",
        )
        with patch.dict("os.environ", {"LLM_MODEL": "explicit-model"}, clear=True):
            fetch_news.load_local_env(env_path)
            self.assertEqual(__import__("os").environ["LLM_API_KEY"], "local-test-key")
            self.assertEqual(__import__("os").environ["LLM_MODEL"], "explicit-model")

    def test_doctor_checks_provider_without_source_content(self):
        messages = []
        with patch.object(ai_agent, "require_llm_config", return_value=(
                "secret-test-key", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-test")), \
             patch.object(ai_agent, "call_llm_article", return_value=({"ok": True}, "gemini-test")) as call, \
             patch.object(ai_agent, "log", side_effect=messages.append):
            self.assertEqual(ai_agent.cmd_doctor(None), 0)
        prompt = call.call_args.args[1]
        self.assertIn("Проверка соединения", prompt)
        self.assertNotIn("secret-test-key", "\n".join(messages))
        self.assertTrue(any("configured (not displayed)" in line for line in messages))

    def test_codex_payload_omits_unsupported_temperature_and_json_mode(self):
        response = {"choices": [{"message": {"content": '{"ok":true}'}}]}
        with patch.object(ai_agent, "post_json", return_value=response) as post:
            parsed, model = ai_agent.call_llm_article("system", "user", (
                "secret-test-key", "https://api.guardrelay.ai/v1", "gpt-6-luna"
            ))
        payload = post.call_args.args[1]
        self.assertEqual(model, "gpt-6-luna")
        self.assertEqual(parsed, {"ok": True})
        self.assertEqual(payload["max_completion_tokens"], ai_agent._llm_max_tokens())
        self.assertNotIn("temperature", payload)
        self.assertNotIn("response_format", payload)
        self.assertNotIn("reasoning", payload)

    def test_writer_model_can_override_feed_model(self):
        with patch.object(ai_agent, "llm_config", return_value=("key", "https://provider.example/v1", "feed-model")), \
             patch.dict("os.environ", {"OFFGOAL_EDITOR_MODEL": "writer-model"}):
            self.assertEqual(ai_agent.require_llm_config(), (
                "key", "https://provider.example/v1", "writer-model"
            ))

    def test_google_documented_api_key_names_are_accepted(self):
        # Do not let the developer's local .env leak into test assertions/output.
        with patch.object(fetch_news, "load_local_env"), \
             patch.dict("os.environ", {"GEMINI_API_KEY": "test-gemini-key"}, clear=True):
            key, base, model = fetch_news.llm_config()
            self.assertEqual(key, "test-gemini-key")
            self.assertEqual(base, "https://api.openai.com/v1")
            self.assertTrue(model)

    def test_news_id_without_full_text_or_references_is_blocked(self):
        args = self.make_args()
        with patch.object(ai_agent, "require_llm_config", return_value=("key", "https://llm.example/v1", "model")), \
             patch.object(ai_agent, "fetch_url_source", side_effect=ai_agent.AgentError("HTTP 403")), \
             patch.object(ai_agent, "call_llm_article") as call_llm:
            with self.assertRaisesRegex(ai_agent.AgentError, "полный текст первоисточника"):
                ai_agent.cmd_draft(args)
        call_llm.assert_not_called()
        self.assertFalse((self.root / "drafts").exists())

    def test_full_source_and_reference_are_saved_and_used(self):
        args = self.make_args("--reference-url", self.reference_url, "--auto-publish", "--no-build")
        primary_text = "Клуб подтвердил переговоры о переходе игрока. Официальное решение пока не принято. " + "Полный текст исходной публикации. " * 80
        reference_text = "Официальное заявление организации подтверждает ключевые сведения. " * 30

        def fake_fetch(url, timeout=25):
            if url == self.primary_url:
                return {
                    "kind": "url", "url": url, "title": "Исходная статья",
                    "source_name": "Тестовое издание", "published_at": "2026-12-20T12:00:00Z",
                    "text": primary_text, "source_completeness": "extracted_page_text",
                }
            if url == self.reference_url:
                return {
                    "kind": "url", "url": url, "title": "Заявление",
                    "source_name": "Официальный источник", "published_at": "2026-12-20T12:05:00Z",
                    "text": reference_text, "source_completeness": "extracted_page_text",
                }
            raise AssertionError("unexpected URL: " + url)

        captured = {}

        def fake_llm(system, prompt, cfg, temperature=0.35):
            captured["prompt"] = prompt
            return article_response(), "mock-model"

        with patch.object(ai_agent, "require_llm_config", return_value=("key", "https://llm.example/v1", "model")), \
             patch.object(ai_agent, "fetch_url_source", side_effect=fake_fetch), \
             patch.object(ai_agent, "verify_article_claims", side_effect=passing_claim_check), \
             patch.object(ai_agent, "call_llm_article", side_effect=fake_llm):
            self.assertEqual(ai_agent.cmd_draft(args), 0)

        files = list((self.root / "drafts").glob("*.json"))
        self.assertEqual(len(files), 1)
        draft = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(draft["source"]["source_completeness"], "extracted_page_text")
        self.assertEqual(len(draft["source"]["references"]), 1)
        self.assertGreaterEqual(draft["word_count"], 500)
        self.assertEqual(draft["source_assessment"]["recommendation"], "ready")
        self.assertEqual(draft["status"], "published")
        self.assertEqual(draft["review"]["publication_mode"], "automatic")
        self.assertIn(primary_text[:100], captured["prompt"])
        self.assertIn(reference_text[:100], captured["prompt"])
        source_urls = {item["url"] for item in draft["article"]["sources"]}
        self.assertEqual(source_urls, {self.primary_url, self.reference_url})
        self.assertNotIn("https://invented.example/facts", source_urls)
        published = json.loads((self.root / "articles.json").read_text(encoding="utf-8"))["items"][0]
        self.assertNotIn("publication_mode", published)
        self.assertNotIn("human_reviewed", published)
        self.assertNotIn("editor", published)
        self.assertNotIn("ai_disclosure", published)

    def test_reference_limit_is_enforced(self):
        urls = ["https://ref-%d.example/story" % number for number in range(ai_agent.MAX_REFERENCE_URLS + 1)]
        with patch.object(ai_agent, "fetch_url_source", return_value={"text": "Evidence. " * 50}):
            with self.assertRaisesRegex(ai_agent.AgentError, "не больше"):
                ai_agent.fetch_reference_sources(urls)

    def test_research_flag_uses_gateway_and_saves_research_metadata(self):
        class FakeGateway:
            def __init__(self):
                self.queries = []

            def search(self, query, *, limit, language):
                self.queries.append(query)
                return [{
                    "title": "Official statement",
                    "url": self_reference_url,
                    "snippet": "A short discovery snippet.",
                    "source_name": "Official source",
                }]

        self_reference_url = "https://official.example/statement"
        gateway = FakeGateway()
        args = ai_agent.build_parser().parse_args([
            "draft", "--text", "Клуб подтвердил переговоры. " * 20,
            "--research", "--drafts-dir", str(self.root / "drafts"),
            "--articles", str(self.root / "articles.json"),
        ])
        reference_text = "Официальное заявление организации подтверждает ключевые сведения. " * 30

        def fake_fetch(url, timeout=25):
            return {
                "kind": "url", "url": url, "title": "Official statement",
                "source_name": "Official source", "published_at": "2026-12-21T00:00:00Z",
                "text": reference_text, "source_completeness": "extracted_page_text",
            }

        with patch.object(ai_agent, "require_llm_config", return_value=("key", "https://llm.example/v1", "model")), \
             patch.object(ai_agent, "gateway_from_environment", return_value=gateway), \
             patch.object(ai_agent, "fetch_url_source", side_effect=fake_fetch), \
             patch.object(ai_agent, "verify_article_claims", side_effect=passing_claim_check), \
             patch.object(ai_agent, "call_llm_article", return_value=(article_response(), "mock-model")):
            self.assertEqual(ai_agent.cmd_draft(args), 0)

        self.assertEqual(len(gateway.queries), 3)
        draft_path = next((self.root / "drafts").glob("*.json"))
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
        self.assertEqual(draft["source"]["research"]["status"], "searched")
        self.assertEqual(draft["source"]["research"]["references"][0]["url"], self_reference_url)
        self.assertEqual(draft["source"]["references"][0]["source_name"], "Official source")

    def test_hold_requires_explicit_audited_override(self):
        drafts_dir = self.root / "drafts"
        drafts_dir.mkdir()
        articles_path = self.root / "articles.json"
        articles_path.write_text(json.dumps({"version": 2, "items": []}), encoding="utf-8")
        source = {"url": self.primary_url, "source_name": "Тестовое издание", "text": "Evidence " * 300}
        article, extras = ai_agent.normalize_article(article_response(), source)
        extras["source_assessment"] = {
            "recommendation": "hold", "reason": "Не подтверждена ключевая дата.",
            "missing_facts": ["Дата официального решения"],
        }
        draft = {
            "id": "draft-hold", "status": "draft", "created_at": "2026-12-20T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z", "source": source, "article": article,
            "fact_check": extras["fact_check"], "source_assessment": extras["source_assessment"],
            "word_count": extras["word_count"], "summary": extras["summary"],
            "ai": {"model": "mock", "revisions": 0}, "history": [], "previous_versions": [],
        }
        self.assertFalse(ai_agent.evaluate_auto_publish_gate(draft)["allowed"])
        ai_agent.save_draft(drafts_dir, draft)

        args = ai_agent.build_parser().parse_args([
            "approve", "draft-hold", "--editor", "Редактор",
            "--no-build", "--drafts-dir", str(drafts_dir), "--articles", str(articles_path),
        ])
        with self.assertRaisesRegex(ai_agent.AgentError, "помечен как hold"):
            ai_agent.cmd_approve(args)
        auto_args = ai_agent.build_parser().parse_args([
            "auto-publish", "draft-hold", "--no-build",
            "--drafts-dir", str(drafts_dir), "--articles", str(articles_path),
        ])
        self.assertEqual(ai_agent.cmd_approve(auto_args), 3)
        self.assertEqual(json.loads(articles_path.read_text(encoding="utf-8"))["items"], [])

        args = ai_agent.build_parser().parse_args([
            "approve", "draft-hold", "--editor", "Редактор", "--no-build",
            "--override-hold", "--override-reason", "Дата перепроверена по заявлению клуба.",
            "--drafts-dir", str(drafts_dir), "--articles", str(articles_path),
        ])
        self.assertEqual(ai_agent.cmd_approve(args), 0)
        saved = json.loads((drafts_dir / "draft-hold.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["review"]["override_hold"])
        self.assertIn("перепроверена", saved["review"]["override_reason"])

    def test_draft_auto_publish_keeps_held_text_out_of_articles_json(self):
        drafts_dir = self.root / "drafts-auto"
        articles_path = self.root / "articles-auto.json"
        articles_path.write_text(json.dumps({"version": 2, "items": []}), encoding="utf-8")
        args = ai_agent.build_parser().parse_args([
            "draft", "--text", "Синтетический исходник для теста gate. " * 20,
            "--auto-publish", "--no-build", "--drafts-dir", str(drafts_dir),
            "--articles", str(articles_path),
        ])
        with patch.object(ai_agent, "require_llm_config", return_value=("key", "https://llm.example/v1", "model")), \
             patch.object(ai_agent, "gateway_from_environment", return_value=None), \
             patch.object(ai_agent, "call_llm_article", return_value=(article_response(), "mock-model")):
            self.assertEqual(ai_agent.cmd_draft(args), 3)
        self.assertEqual(json.loads(articles_path.read_text(encoding="utf-8"))["items"], [])
        drafts = list(drafts_dir.glob("*.json"))
        self.assertEqual(len(drafts), 1)
        draft = json.loads(drafts[0].read_text(encoding="utf-8"))
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["source_assessment"]["recommendation"], "hold")


if __name__ == "__main__":
    unittest.main()
