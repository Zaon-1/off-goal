# OFF GOAL — футбол без воды

OFF GOAL — русскоязычный футбольный сайт о РПЛ и топ-лигах. Проект сочетает собственные редакционные материалы, краткие новости с атрибуцией первоисточника, SEO-страницы и локальный прототип обсуждений.

> **Состояние:** закрытый прототип, не готов к публичному запуску. Домен `offgoal.example` и адреса `@offgoal.example` — заглушки. В данных есть демонстрационные материалы и вымышленные матчи; они должны быть заменены или скрыты до показа как редакционный контент. Не ставьте «Проверено редакцией» без фактической проверки человеком.

## Стек и архитектура

- HTML, CSS и vanilla JS без сборщика и сторонних JS-зависимостей.
- Python 3.10+ и стандартная библиотека для сбора ленты, генерации страниц, ИИ-агента и локального HTTP API.
- SQLite для комментариев локального MVP. База создаётся при запуске и не должна публиковаться или попадать в git.
- GitHub Actions для периодического обновления ленты и сборки статических страниц. Фактический CI пока не подтверждён: проекта нет в git-репозитории.
- Статика совместима с GitHub Pages; API комментариев требует отдельного работающего Python-сервера и не предоставляется GitHub Pages.

## Быстрый старт

Требуется Python 3.10+. В Windows используйте `py -3`, если Python Launcher установлен; иначе замените `python` на путь к вашему Python.

```bash
# Из корня проекта
python -m http.server 8000
# Открыть http://127.0.0.1:8000

# Пересобрать статьи, новости и SEO-файлы
python scripts/build_site.py

# Проверить сборщик ленты без записи
python scripts/fetch_news.py --dry-run
```

Для генерации OG-обложек нужен Chrome/Chromium; без него используется fallback. `python scripts/build_site.py --no-og` пропускает рендер обложек. Текущий URL сайта берётся из `--site-url`, затем `OFFGOAL_SITE_URL`, затем `data/site.json`. Перед реальным запуском замените демонстрационный адрес.

## Структура

```text
index.html, about.html, live.html, article.html  ручные страницы и legacy-редирект
articles/<slug>/index.html                      сгенерированные полные страницы материалов
news/<slug>/index.html                          сгенерированные страницы новостей-пересказов
articles/index.html, news/index.html            архивы
css/styles.css                                  дизайн-система и адаптивные стили
js/app.js, js/news.js, js/comments.js            интерфейс, новости и обсуждения
js/news-fallback.js                             fallback данных ленты для file://
data/articles.json                               исходные данные статей и их статусов
data/news.json, manual.json, sources.json        автолента, ручные новости, источники
data/site.json                                   бренд, домен, лимиты и метки
data/enrich-cache.json, og-cache.json             кэши обработки и OG-обложек
scripts/fetch_news.py                            RSS/JSON → фильтрация/обогащение → данные
scripts/build_site.py, site_*.py                 генерация страниц и SEO
scripts/ai_agent.py                              черновики, ревизия и ручное одобрение
scripts/prompts/offgoal_editor.md                редакционный промпт агента
server/app.py                                    локальный сервер статики и API комментариев
.github/workflows/update-news.yml                планировщик и сборка для GitHub Actions
sitemap.xml, rss.xml, robots.txt, 404.html        генерируемые SEO/служебные файлы
assets/fonts/, assets/og/, assets/favicon.svg     локальные шрифты и обложки
ТЗ.md                                             спецификация v1.2
```

## Новости и редакционная политика

`scripts/fetch_news.py` получает данные из настроенных RSS/Atom и JSON-источников, фильтрует и дедуплицирует их, затем может перевести и подготовить краткий пересказ/контекст через OpenAI-совместимый API. Результат — `data/news.json` и `js/news-fallback.js`; ошибки отдельного источника не должны останавливать весь сбор.

Новости OFF GOAL — собственные короткие пересказы с атрибуцией, а не копии статей источника. Страница новости содержит контекст и ссылку на исходную публикацию. Перевод/контекст модели могут ошибаться и не считаются редакционной проверкой. Слухи должны быть явно помечены. Проверяйте доступность, актуальность и смысл источника перед показом новости читателю.

`data/articles.json` — источник собственных статей. `demo` остаётся во внутренних данных, но не генерируется публично; `editorial` — редакционный материал; `published` — публичный выпуск после процесса публикации. Метка «Проверено редакцией» показывается только при фактической проверке человеком. До получения live-провайдера матч-центр показывает статус сервиса, а не симулируемый счёт.

## Сбор ленты и LLM

Без ключа сборщик использует кэш, доступный запасной перевод либо оригинал с соответствующей пометкой. Ключи задавайте через окружение или Secrets в GitHub Actions, не записывайте их в файлы проекта.

```powershell
$env:LLM_API_KEY = "..."
$env:LLM_BASE_URL = "https://api.openai.com/v1"
$env:LLM_MODEL = "gpt-4o-mini"
python scripts/fetch_news.py --dry-run
```

Gemini API можно подключить через OpenAI-compatible endpoint Google AI Studio. Для этого нужен **Gemini API key**, а не просто вход/подписка в приложении Gemini; доступный тариф и лимиты проверяются в AI Studio для конкретного проекта. Официальная страница pricing указывает, что данные Free tier могут использоваться для улучшения продуктов Google; владелец проекта подтвердил, что принимает это условие для данного прототипа. API key всё равно должен храниться локально/в Secret, не в коде и не в переписке.

```powershell
# Alternative: copy the template and add your key locally; .env is git-ignored.
Copy-Item .env.example .env
$env:LLM_API_KEY = "ключ из Google AI Studio"
$env:LLM_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
$env:LLM_MODEL = "gemini-3.5-flash-lite"
# Optional separate writer model; otherwise the same model is used.
$env:OFFGOAL_EDITOR_MODEL = "gemini-3.8-flash"
python scripts/ai_agent.py doctor
python scripts/ai_agent.py draft --text "Исходный текст..."
```

Агент автоматически подхватывает локальный `.env`: скопируйте `.env.example` в `.env` и добавьте key только локально. Принимаются имена `LLM_API_KEY`, `GEMINI_API_KEY` или `GOOGLE_API_KEY`. Перед запуском сверьте точный model ID в разделе Models вашего AI Studio-проекта: отображаемое название в picker не всегда совпадает с API ID. Официально: [OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai), [API keys](https://ai.google.dev/gemini-api/docs/api-key), [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [pricing/data use](https://ai.google.dev/gemini-api/docs/pricing). API key не отправлять в чат и не коммитить; для CI использовать GitHub Secret.

Полезные параметры `fetch_news.py`: `--dry-run`, `--source <id>`, `--no-llm`, `--no-free-translate`, `--max-enrich`, `--limit`. Переменные, используемые сборщиком: `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_MAX_PER_RUN`, `OFFGOAL_MAX_ITEMS`, `OFFGOAL_FREE_TRANSLATE`, `OFFGOAL_MANUAL_MAX_AGE_DAYS`, `OFFGOAL_LLM`.

## Генератор и SEO

```bash
python scripts/build_site.py
python scripts/build_site.py --site-url https://ваш-домен.example
python scripts/build_site.py --no-og
python scripts/build_site.py --force-og
```

Генератор формирует URL статей и новостей, архивы, `sitemap.xml`, `rss.xml`, `robots.txt`, `404.html`, canonical/OG/Twitter метаданные, JSON-LD и PNG-обложки. Статьи со статусом `demo` остаются в исходном JSON, но не генерируются в публичные страницы и не включаются в архив, sitemap или RSS; legacy-ссылки на них ведут в архив. Это техническая основа, а не гарантия позиций в поиске. Пока домен — placeholder, canonical и абсолютные ссылки не пригодны для продакшена.

## ИИ-агент материалов

Агент создаёт черновики в `data/drafts/` и поддерживает ревизии/статусы. Ручной `approve` остаётся доступен; `auto-publish` и `draft --auto-publish` пытаются выпустить материал только после полного quality gate. Периодического production-worker/планировщика автопубликации пока нет.

Для `--news-id` агент пытается извлечь полный текст первоисточника. Если это невозможно, длинный материал блокируется, пока не переданы дополнительные `--reference-url` (до трёх). Черновик хранит тексты/ссылки, evidence ledger и результат второго claim-check prompt. Второй проход модели — не гарантия фактов; `quality-check` учитывает его статус и fail-closed блокирует автопубликацию при проблемах.

Дополнительные URL можно указать вручную. Для автоматического поиска поддерживаются vendor-neutral JSON gateway, нативный Google Search Grounding Gemini и SearXNG. Google Grounding использует тот же Gemini API key; provider выбирается в `.env`.

```powershell
$env:OFFGOAL_SEARCH_ENDPOINT = "https://your-search-gateway.example/search"
$env:OFFGOAL_SEARCH_API_KEY = "..."
$env:OFFGOAL_SEARCH_TIMEOUT = "20"
# Для Google AI Studio вместо generic endpoint:
$env:OFFGOAL_SEARCH_PROVIDER = "gemini_grounding"
$env:OFFGOAL_RESEARCH_MODEL = "gemini-3.5-flash-lite"
# Самостоятельно размещённый SearXNG (рекомендуемая альтернатива Grounding 429):
$env:OFFGOAL_SEARCH_PROVIDER = "searxng"
$env:OFFGOAL_SEARCH_ENDPOINT = "https://search.your-domain.example"
python scripts/ai_agent.py draft --url "https://example.org/source" --research
```

Generic gateway contract: POST JSON `{"query":"...","limit":5,"language":"ru"}` → JSON `{"results":[{"title":"...","url":"https://...","snippet":"...","published_at":"...","source_name":"..."}]}`. SearXNG использует штатный `GET /search?q=...&format=json` API. Для обоих вариантов endpoint вне localhost должен быть HTTPS; для приватности и стабильности предпочтителен собственный SearXNG, а не случайный публичный инстанс. Код SearXNG не копируется в проект: официальный репозиторий и инструкции развёртывания — https://github.com/searxng/searxng. Gemini Grounding может выполнять несколько внутренних поисковых queries за один внешний вызов; 429 не ретраится вслепую — сначала нужно проверить model/tool quota и Google AI Studio usage. Агент загружает до трёх найденных страниц и сохраняет тексты/ссылки в приватном черновике. Search snippets — только подсказки, не evidence: агент загружает найденные страницы. Evidence ledger хранит фрагменты, буквально найденные в источниках; отдельный claim-check оценивает их смысл. `auto-publish`/`draft --auto-publish` не публикуют при hold, непрошедшем claim-check или неполном evidence. Повторный LLM-pass не является абсолютной гарантией истинности; это ограниченный gate.

Для тестовой ленты можно задать `--news-path`; обычный путь — `data/news.json`.

```powershell
$env:LLM_API_KEY = "..."
python scripts/ai_agent.py draft --text "Исходный материал..."
python scripts/ai_agent.py draft --url "https://example.org/source"
python scripts/ai_agent.py draft --file .\source.txt --notes "Проверить даты и цитаты"
python scripts/ai_agent.py draft --news-id "news-id" --reference-url "https://official.example/statement"
python scripts/ai_agent.py draft --url "https://example.org/source" --research --auto-publish
python scripts/ai_agent.py list --status draft
python scripts/ai_agent.py quality-check DRAFT_ID
python scripts/ai_agent.py auto-publish DRAFT_ID
python scripts/ai_agent.py quality-check DRAFT_ID
python scripts/ai_agent.py revise DRAFT_ID --notes "Сократить лид, проверить цифры"
python scripts/ai_agent.py approve DRAFT_ID --editor "Имя редактора"
python scripts/ai_agent.py reject DRAFT_ID --reason "Не хватает подтверждений"
```

`approve` меняет `data/articles.json` и по умолчанию запускает сборку; для проверки без сборки есть `--no-build`. Если модель поставила `hold`, публикация блокируется; ручной override требует `--override-hold` и обоснования `--override-reason`. Это не заменяет проверку фактов человеком. Секреты LLM передаются только через переменные окружения.

## Локальный API обсуждений

Для проверки API и виджета запускайте сервер из корня проекта:

```powershell
$env:OFFGOAL_ADMIN_TOKEN = "локальный-длинный-токен"
python server/app.py
```

По умолчанию слушает `127.0.0.1:8000`; сайт доступен на том же origin. База SQLite создаётся в `data/comments.sqlite3`. API включает чтение/отправку комментариев, ответы, жалобы, административный просмотр/модерацию и `/api/health`. Первый комментарий автора и сообщения со ссылками могут попасть на премодерацию; настроены ограничения длины, honeypot и rate limit.

Основные переменные: `OFFGOAL_HOST`, `OFFGOAL_PORT`, `OFFGOAL_DB`, `OFFGOAL_ADMIN_TOKEN`, `OFFGOAL_COMMENTS_SALT`, `OFFGOAL_TRUST_PROXY`. Не включайте `OFFGOAL_TRUST_PROXY=1`, если сервер не находится за доверенным reverse proxy. До любого внешнего доступа необходимы HTTPS, сильные секреты, резервное копирование, мониторинг и отдельная проверка безопасности. SQLite-файл и токен не публиковать.

## GitHub Actions

`.github/workflows/update-news.yml` настроен на расписание, ручной запуск и пересборку при изменениях определённых исходников. Предусмотрены `LLM_API_KEY` как Secret и `LLM_BASE_URL`, `LLM_MODEL`, `OFFGOAL_SITE_URL` как Variables. Workflow имеет `contents: write` и коммитит сгенерированные данные и страницы. Поскольку текущая рабочая папка не является git-репозиторием, workflow ещё не проверен в реальном CI.

## Проверки и перед запуском

- Пересобрать сайт и проверить JSON/XML/HTML, локальные ссылки, canonical, robots, sitemap и JSON-LD.
- Запустить unit-тесты агента: `python -m unittest discover -s tests -v`.
- Запустить интеграционные тесты комментариев и mock-тесты ИИ-агента; проверить ответы API, ошибки и отсутствие секретов.
- В браузере проверить 320–1440 px, консоль, запросы, клавиатуру, видимый фокус, формы и сценарий комментариев.
- До публичного запуска заменить placeholder-домен и контакты, проверить источники и актуальность новостей, убрать/заменить вымышленные материалы и матчевые данные, настроить продакшен-сервер и резервное копирование.

## Контакты

- Telegram: [t.me/l_Off_goal](https://t.me/l_Off_goal)
- `hello@offgoal.example` и `corrections@offgoal.example` — демонстрационные адреса.
