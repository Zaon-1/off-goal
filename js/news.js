/* OFF GOAL — лента «Прямо сейчас».
   Загружает data/news.json (сгенерирован скриптом scripts/fetch_news.py).
   Каждая карточка ведёт на собственную страницу news/<slug>/index.html;
   ссылка на первоисточник остаётся вторичной кнопкой.
   Если fetch недоступен (например, index.html открыт через file://),
   берёт офлайн-копию из js/news-fallback.js (window.OFFGOAL_NEWS). */
(function () {
  'use strict';

  var CATEGORY_ORDER = ['rpl', 'epl', 'laliga', 'seriea', 'bundesliga', 'ucl', 'transfers', 'world'];
  var CATEGORY_LABELS = {
    rpl: 'РПЛ',
    epl: 'АПЛ',
    laliga: 'Ла Лига',
    seriea: 'Серия А',
    bundesliga: 'Бундеслига',
    ucl: 'Еврокубки',
    transfers: 'Трансферы',
    world: 'Мир'
  };
  var CATEGORY_TAGS = {
    rpl: 'tag--rpl',
    epl: 'tag--top',
    laliga: 'tag--top',
    seriea: 'tag--top',
    bundesliga: 'tag--top',
    ucl: 'tag--top',
    transfers: 'tag--transfers',
    world: 'tag--news'
  };

  var INITIAL_BATCH = 6;
  var BATCH_SIZE = 6;

  function $(selector, root) {
    return (root || document).querySelector(selector);
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function plural(n, one, few, many) {
    var mod10 = n % 10;
    var mod100 = n % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  }

  function formatDate(date) {
    try {
      var now = new Date();
      var options = { day: 'numeric', month: 'long' };
      if (date.getFullYear() !== now.getFullYear()) options.year = 'numeric';
      return new Intl.DateTimeFormat('ru-RU', options).format(date);
    } catch (err) {
      return date.toLocaleDateString();
    }
  }

  function timeAgo(iso) {
    if (!iso) return '';
    var date = new Date(iso);
    if (isNaN(date.getTime())) return '';
    var diff = Math.floor((Date.now() - date.getTime()) / 1000);
    if (diff < 0) diff = 0;
    if (diff < 60) return 'только что';
    if (diff < 3600) {
      var minutes = Math.floor(diff / 60);
      return minutes + ' ' + plural(minutes, 'минуту', 'минуты', 'минут') + ' назад';
    }
    if (diff < 86400) {
      var hours = Math.floor(diff / 3600);
      return hours + ' ' + plural(hours, 'час', 'часа', 'часов') + ' назад';
    }
    if (diff < 172800) return 'вчера';
    if (diff < 7 * 86400) {
      var days = Math.floor(diff / 86400);
      return days + ' ' + plural(days, 'день', 'дня', 'дней') + ' назад';
    }
    return formatDate(date);
  }

  function updatedLabel(iso) {
    var ago = timeAgo(iso);
    return ago ? 'Обновлено ' + ago : 'Обновлено недавно';
  }

  function normalizeItems(data) {
    var raw = data && Array.isArray(data.items) ? data.items : [];
    return raw.filter(function (item) {
      if (!item) return false;
      var hasTitle = Boolean(item.title_ru || item.title_original);
      return hasTitle && /^https?:\/\//i.test(String(item.url || ''));
    }).map(function (item) {
      return item;
    }).sort(function (a, b) {
      var ta = Date.parse(a.published_at || '') || 0;
      var tb = Date.parse(b.published_at || '') || 0;
      return tb - ta;
    });
  }

  function categoryLabel(item) {
    if (item.category_label) return item.category_label;
    return CATEGORY_LABELS[item.category] || 'Футбол';
  }

  function slugify(value) {
    return String(value == null ? '' : value)
      .toLowerCase()
      .replace(/[^a-z0-9-]+/g, '-')
      .replace(/-{2,}/g, '-')
      .replace(/^-+|-+$/g, '');
  }

  function cardHtml(item) {
    var source = item.source || {};
    var sourceName = source.name || 'Источник';
    var category = item.category || 'world';
    var tagClass = CATEGORY_TAGS[category] || 'tag--news';
    var title = item.title_ru || item.title_original || 'Без заголовка';
    var summary = item.summary_ru || item.summary_original || '';
    var url = String(item.url || '#');
    var ctx = item.context || null;
    var hasContext = Boolean(ctx && (ctx.what || ctx.why || ctx.next));
    var contextHtml = '';

    if (hasContext) {
      contextHtml = '' +
        '<details class="news-context">' +
          '<summary><span>Контекст за 30 секунд</span></summary>' +
          '<dl class="news-context__list">' +
            (ctx.what ? '<div><dt>Что случилось</dt><dd>' + escapeHtml(ctx.what) + '</dd></div>' : '') +
            (ctx.why ? '<div><dt>Почему важно</dt><dd>' + escapeHtml(ctx.why) + '</dd></div>' : '') +
            (ctx.next ? '<div><dt>Что дальше</dt><dd>' + escapeHtml(ctx.next) + '</dd></div>' : '') +
          '</dl>' +
        '</details>';
    }

    var originNote;
    if (item.translated === false) originNote = 'Оригинал на языке источника';
    else if (item.manual) originNote = hasContext ? 'Пересказ и контекст: OFF GOAL' : 'Пересказ: OFF GOAL';
    else if (hasContext) originNote = source.lang === 'ru' ? 'Контекст: OFF GOAL' : 'Перевод и контекст: OFF GOAL';
    else if (source.lang === 'ru') originNote = 'Источник: ' + sourceName;
    else originNote = 'Автоперевод';

    var time = timeAgo(item.published_at);
    var slug = slugify(item.slug || item.id) || 'item';
    var internalHref = 'news/' + slug + '/index.html';

    return '' +
      '<article class="news-card" data-cat="' + escapeHtml(category) + '" data-news-slug="' + escapeHtml(slug) + '">' +
        '<div class="news-card__top">' +
          '<span class="news-source">' + escapeHtml(sourceName) + '</span>' +
          (time ? '<span class="news-time">' + escapeHtml(time) + '</span>' : '') +
        '</div>' +
        '<div class="news-card__tags">' +
          '<span class="tag ' + tagClass + '">' + escapeHtml(categoryLabel(item)) + '</span>' +
          (item.is_rumor ? '<span class="tag tag--rumor">Инсайд · не подтверждено</span>' : '') +
        '</div>' +
        '<h3 class="news-card__title">' +
          '<a class="news-card__link" href="' + escapeHtml(internalHref) + '">' +
            escapeHtml(title) +
          '</a>' +
        '</h3>' +
        (summary ? '<p class="news-card__summary">' + escapeHtml(summary) + '</p>' : '') +
        contextHtml +
        '<div class="news-card__footer">' +
          '<span class="news-card__origin">' + escapeHtml(originNote) + '</span>' +
          '<span class="news-card__actions">' +
            '<a class="news-card__read-link" href="' + escapeHtml(internalHref) + '">Читать в OFF GOAL →</a>' +
            '<a class="news-card__origin-link" href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">Первоисточник ↗</a>' +
          '</span>' +
        '</div>' +
      '</article>';
  }

  function initNewsFeed() {
    var grid = $('#news-grid');
    if (!grid) return;

    var statusNode = $('#news-status');
    var badgeNode = $('#news-demo-badge');
    var filtersNode = $('#news-filters');
    var emptyNode = $('#news-empty');
    var moreButton = $('#news-more');
    var loadingNode = $('#news-loading');

    var items = [];
    var activeCat = 'all';
    var shown = INITIAL_BATCH;
    var generatedAt = '';
    var labels = {};

    function removeLoading() {
      if (loadingNode && loadingNode.parentNode) loadingNode.parentNode.removeChild(loadingNode);
      loadingNode = null;
    }

    function setStatus(text) {
      if (statusNode) statusNode.textContent = text;
    }

    function buildFilters() {
      if (!filtersNode) return;
      var present = [];
      CATEGORY_ORDER.forEach(function (cat) {
        var count = 0;
        items.forEach(function (item) {
          if ((item.category || 'world') === cat) count += 1;
        });
        if (count > 0) present.push({ key: cat, count: count });
      });
      items.forEach(function (item) {
        var cat = item.category || 'world';
        var exists = present.some(function (entry) { return entry.key === cat; });
        if (!exists) present.push({ key: cat, count: 1 });
      });

      if (present.length < 2) {
        filtersNode.hidden = true;
        filtersNode.innerHTML = '';
        activeCat = 'all';
        return;
      }

      var html = '<button class="feed-tab news-tab" type="button" data-news-cat="all" aria-pressed="' +
        (activeCat === 'all' ? 'true' : 'false') + '">Все</button>';
      present.forEach(function (entry) {
        var label = labels[entry.key] || CATEGORY_LABELS[entry.key] || 'Футбол';
        html += '<button class="feed-tab news-tab" type="button" data-news-cat="' + escapeHtml(entry.key) +
          '" aria-pressed="' + (activeCat === entry.key ? 'true' : 'false') + '">' +
          escapeHtml(label) + ' · ' + entry.count + '</button>';
      });
      filtersNode.innerHTML = html;
      filtersNode.hidden = false;
    }

    function apply() {
      var matched = activeCat === 'all' ? items : items.filter(function (item) {
        return (item.category || 'world') === activeCat;
      });
      var visible = matched.slice(0, shown);

      grid.innerHTML = visible.map(cardHtml).join('');
      if (emptyNode) emptyNode.hidden = matched.length !== 0;

      if (moreButton) {
        var remaining = matched.length - visible.length;
        moreButton.hidden = remaining <= 0;
        if (remaining > 0) moreButton.textContent = 'Показать ещё ' + Math.min(BATCH_SIZE, remaining);
      }

      if (filtersNode) {
        Array.prototype.forEach.call(filtersNode.querySelectorAll('.news-tab'), function (tab) {
          tab.setAttribute('aria-pressed', String(tab.getAttribute('data-news-cat') === activeCat));
        });
      }

      if (!items.length) {
        setStatus('Лента временно пуста — загляните чуть позже.');
        return;
      }

      var updated = updatedLabel(generatedAt);
      if (activeCat === 'all') {
        setStatus(updated + ' · показано ' + visible.length + ' из ' + items.length);
      } else {
        var label = labels[activeCat] || CATEGORY_LABELS[activeCat] || 'Рубрика';
        setStatus(updated + ' · ' + label + ': показано ' + visible.length + ' из ' + matched.length);
      }
    }

    function renderData(data, isFallback) {
      removeLoading();
      items = normalizeItems(data);
      generatedAt = (data && data.generated_at) || '';
      activeCat = 'all';
      shown = INITIAL_BATCH;
      labels = {};

      items.forEach(function (item) {
        var cat = item.category || 'world';
        if (!labels[cat]) labels[cat] = categoryLabel(item);
      });

      if (badgeNode) {
        var badgeText = '';
        if (data && data.mode === 'seed') badgeText = 'Стартовая подборка';
        else if (isFallback) badgeText = 'Офлайн-копия';
        badgeNode.textContent = badgeText;
        badgeNode.hidden = !badgeText;
      }

      buildFilters();
      apply();
    }

    function showError() {
      removeLoading();
      setStatus('Не удалось загрузить ленту новостей.');
      grid.innerHTML = '<p class="news-loading">Проверьте соединение с интернетом и обновите страницу.</p>';
      if (moreButton) moreButton.hidden = true;
      if (filtersNode) filtersNode.hidden = true;
      if (emptyNode) emptyNode.hidden = true;
    }

    function useFallback() {
      if (window.OFFGOAL_NEWS) {
        renderData(window.OFFGOAL_NEWS, true);
      } else {
        showError();
      }
    }

    if (filtersNode) {
      filtersNode.addEventListener('click', function (event) {
        var tab = event.target.closest ? event.target.closest('.news-tab') : null;
        if (!tab) return;
        activeCat = tab.getAttribute('data-news-cat') || 'all';
        shown = INITIAL_BATCH;
        apply();
      });
    }

    if (moreButton) {
      moreButton.addEventListener('click', function () {
        shown += BATCH_SIZE;
        apply();
      });
    }

    if (window.location.protocol === 'file:' || typeof window.fetch !== 'function') {
      useFallback();
      return;
    }

    window.fetch('data/news.json', { cache: 'no-store' }).then(function (response) {
      if (!response.ok) throw new Error('HTTP ' + response.status);
      return response.json();
    }).then(function (data) {
      if (!data || !Array.isArray(data.items)) throw new Error('bad data');
      renderData(data, false);
    }).catch(function () {
      useFallback();
    });
  }

  function start() {
    initNewsFeed();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
