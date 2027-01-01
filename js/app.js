/* OFF GOAL — интерактивность прототипа. Без библиотек и сборки. */
(function () {
  'use strict';

  var STORAGE_KEY = 'offgoal-my-clubs';
  var CLUBS = [
    'zenit', 'spartak', 'cska', 'krasnodar', 'dynamo', 'lokomotiv',
    'real', 'barca', 'liverpool', 'arsenal', 'inter', 'bayern'
  ];

  var RUBRIC_META = {
    rpl: { label: 'РПЛ', tagClass: 'tag--rpl', href: 'index.html?cat=rpl#feed' },
    top: { label: 'Топ-лиги', tagClass: 'tag--top', href: 'index.html?cat=top#feed' },
    transfers: { label: 'Трансферы', tagClass: 'tag--transfers', href: 'index.html?cat=transfers#feed' }
  };

  /* ---------- Утилиты ---------- */

  function $(selector, root) {
    return (root || document).querySelector(selector);
  }

  function $all(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function readStorage(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (err) {
      return fallback;
    }
  }

  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch (err) {
      /* localStorage может быть недоступен — молча продолжаем */
    }
  }

  function showToast(message) {
    var toast = $('#toast');
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add('is-visible');
    window.clearTimeout(showToast._timer);
    showToast._timer = window.setTimeout(function () {
      toast.classList.remove('is-visible');
    }, 2800);
  }

  function typeTagClass(type) {
    switch (type) {
      case 'Live-разбор': return 'tag--live';
      case 'Мнение': return 'tag--opinion';
      case 'Гид': return 'tag--transfers';
      case 'Аналитика': return 'tag--top';
      default: return 'tag--rpl';
    }
  }

  /* ---------- Дата и год ---------- */

  function initDates() {
    var today = $('#today');
    if (today && window.Intl) {
      try {
        var formatted = new Intl.DateTimeFormat('ru-RU', {
          weekday: 'long', day: 'numeric', month: 'long'
        }).format(new Date());
        today.textContent = formatted.charAt(0).toUpperCase() + formatted.slice(1);
      } catch (err) {
        today.textContent = 'Сегодня';
      }
    }
    $all('[data-year]').forEach(function (node) {
      node.textContent = String(new Date().getFullYear());
    });
  }

  /* ---------- Мобильное меню ---------- */

  function initMobileMenu() {
    var toggle = $('#menu-toggle');
    var menu = $('#mobile-menu');
    if (!toggle || !menu) return;

    function setOpen(open) {
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
      var iconPath = $('svg path', toggle);
      if (iconPath) {
        iconPath.setAttribute('d', open ? 'M6 6l12 12M18 6L6 18' : 'M4 7h16M4 12h16M4 17h16');
      }
      menu.hidden = !open;
      document.body.classList.toggle('is-menu-open', open);
    }

    toggle.addEventListener('click', function () {
      setOpen(menu.hidden);
    });

    menu.addEventListener('click', function (event) {
      if (event.target.closest('a')) setOpen(false);
    });

    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !menu.hidden) {
        setOpen(false);
        toggle.focus();
      }
    });

    document.addEventListener('click', function (event) {
      if (!menu.hidden && !menu.contains(event.target) && !toggle.contains(event.target)) {
        setOpen(false);
      }
    });

    window.addEventListener('resize', function () {
      if (window.innerWidth > 1120 && !menu.hidden) setOpen(false);
    });
  }

  /* ---------- «Мой спорт» и лента на главной ---------- */

  function initFeed() {
    var grid = $('#feed-grid');
    if (!grid) return;

    var cards = $all('.card', grid);
    var tabs = $all('.feed-tab', $('#feed'));
    var chips = $all('.club-chip', $('#club-picker'));
    var countNode = $('#feed-count');
    var moreButton = $('#load-more');
    var emptyNode = $('#feed-empty');
    var resetAllButton = $('#feed-reset');
    var statusNode = $('#my-sport-status');
    var resetClubsButton = $('#my-sport-reset');

    var initialBatch = 6;
    var batchSize = 4;
    var allowedCats = ['all', 'rpl', 'top', 'transfers'];

    var activeCat = 'all';
    var selectedClubs = readStorage(STORAGE_KEY, []);
    if (!Array.isArray(selectedClubs)) selectedClubs = [];
    selectedClubs = selectedClubs.filter(function (slug) {
      return CLUBS.indexOf(slug) !== -1;
    });

    var shown = initialBatch;
    var params = new URLSearchParams(window.location.search);
    var urlCat = params.get('cat');
    if (urlCat && allowedCats.indexOf(urlCat) !== -1) activeCat = urlCat;

    function clubName(slug) {
      var chip = chips.filter(function (item) {
        return item.getAttribute('data-club') === slug;
      })[0];
      return chip ? chip.textContent.trim() : slug;
    }

    function syncChips() {
      chips.forEach(function (chip) {
        var isSelected = selectedClubs.indexOf(chip.getAttribute('data-club')) !== -1;
        chip.setAttribute('aria-pressed', String(isSelected));
      });
    }

    function syncTabs() {
      tabs.forEach(function (tab) {
        tab.setAttribute('aria-pressed', String(tab.getAttribute('data-cat') === activeCat));
      });
    }

    function syncUrl() {
      try {
        var url = new URL(window.location.href);
        if (activeCat === 'all') url.searchParams.delete('cat');
        else url.searchParams.set('cat', activeCat);
        window.history.replaceState(null, '', url.pathname + url.search + url.hash);
      } catch (err) {
        /* history API может быть ограничен — не критично */
      }
    }

    function filtersActive() {
      return activeCat !== 'all' || selectedClubs.length > 0;
    }

    function applyFilters() {
      var filtered = filtersActive();
      var matches = 0;
      var visible = 0;

      cards.forEach(function (card, index) {
        var cardCat = card.getAttribute('data-cat');
        var cardClubs = (card.getAttribute('data-clubs') || '').split(' ').filter(Boolean);
        var catMatch = activeCat === 'all' || cardCat === activeCat;
        var clubMatch = selectedClubs.length === 0 || cardClubs.some(function (slug) {
          return selectedClubs.indexOf(slug) !== -1;
        });
        var isMatch = catMatch && clubMatch;
        var batched = !filtered && index >= shown;

        card.classList.toggle('is-filtered-out', !isMatch);
        card.classList.toggle('is-batched', batched);

        if (isMatch) matches += 1;
        if (isMatch && !batched) visible += 1;
      });

      if (countNode) {
        if (matches === 0) {
          countNode.textContent = 'Ничего не найдено';
        } else if (filtered) {
          countNode.textContent = 'Найдено материалов: ' + matches;
        } else {
          countNode.textContent = 'Показано ' + visible + ' из ' + matches;
        }
      }

      if (emptyNode) emptyNode.hidden = matches !== 0;

      if (moreButton) {
        if (filtered || matches === 0) {
          moreButton.hidden = true;
        } else {
          var remaining = matches - shown;
          moreButton.hidden = remaining <= 0;
          if (remaining > 0) moreButton.textContent = 'Показать ещё ' + Math.min(batchSize, remaining);
        }
      }

      if (statusNode) {
        if (selectedClubs.length === 0) {
          statusNode.innerHTML = 'Клубы не выбраны — показываем всё.';
        } else {
          var names = selectedClubs.map(clubName).join(', ');
          statusNode.innerHTML = 'Выбрано: <strong>' + escapeHtml(names) + '</strong> · показано материалов: ' +
            visible + ' из ' + matches;
        }
      }

      if (resetClubsButton) resetClubsButton.hidden = selectedClubs.length === 0;
    }

    function toggleClub(slug) {
      var index = selectedClubs.indexOf(slug);
      if (index === -1) selectedClubs.push(slug);
      else selectedClubs.splice(index, 1);
      writeStorage(STORAGE_KEY, selectedClubs);
      syncChips();
      applyFilters();
    }

    function clearClubs() {
      selectedClubs = [];
      writeStorage(STORAGE_KEY, selectedClubs);
      syncChips();
      applyFilters();
    }

    chips.forEach(function (chip) {
      chip.addEventListener('click', function () {
        toggleClub(chip.getAttribute('data-club'));
      });
    });

    tabs.forEach(function (tab) {
      tab.addEventListener('click', function () {
        activeCat = tab.getAttribute('data-cat');
        syncTabs();
        syncUrl();
        applyFilters();
      });
    });

    if (moreButton) {
      moreButton.addEventListener('click', function () {
        shown += batchSize;
        applyFilters();
      });
    }

    if (resetClubsButton) {
      resetClubsButton.addEventListener('click', clearClubs);
    }

    if (resetAllButton) {
      resetAllButton.addEventListener('click', function () {
        activeCat = 'all';
        selectedClubs = [];
        shown = initialBatch;
        writeStorage(STORAGE_KEY, selectedClubs);
        syncChips();
        syncTabs();
        syncUrl();
        applyFilters();
      });
    }

    syncChips();
    syncTabs();
    applyFilters();
  }

  /* ---------- Форма дайджеста (демо) ---------- */

  function initDigestForms() {
    var forms = $all('form[data-digest-form]');
    if (!forms.length) return;

    forms.forEach(function (form) {
      var input = form.querySelector('input[type="email"]');
      var message = form.querySelector('.form-message');
      if (!input || !message) return;

      function setMessage(text, isError) {
        message.textContent = text;
        message.classList.add('is-visible');
        message.classList.toggle('is-error', Boolean(isError));
      }

      input.addEventListener('input', function () {
        input.removeAttribute('aria-invalid');
        message.classList.remove('is-visible', 'is-error');
      });

      form.addEventListener('submit', function (event) {
        event.preventDefault();
        var value = input.value.trim();
        var valid = value !== '' && input.checkValidity();

        if (!valid) {
          input.setAttribute('aria-invalid', 'true');
          setMessage('Проверьте e-mail — кажется, в адресе опечатка.', true);
          input.focus();
          return;
        }

        input.removeAttribute('aria-invalid');
        setMessage('Готово! Это демо-режим: в рабочей версии сюда придёт письмо для подтверждения подписки.', false);
        form.reset();
      });
    });
  }

  /* ---------- Копирование, шеринг, тост ---------- */

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise(function (resolve, reject) {
      var area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.top = '-9999px';
      document.body.appendChild(area);
      area.select();
      try {
        if (document.execCommand('copy')) resolve();
        else reject(new Error('copy failed'));
      } catch (err) {
        reject(err);
      } finally {
        area.remove();
      }
    });
  }

  function setShareLinks() {
    var url = window.location.href;
    var title = document.title;
    $all('[data-share-telegram]').forEach(function (link) {
      link.setAttribute(
        'href',
        'https://t.me/share/url?url=' + encodeURIComponent(url) + '&text=' + encodeURIComponent(title)
      );
    });
  }

  function initShare() {
    document.addEventListener('click', function (event) {
      var button = event.target.closest('[data-copy-link]');
      if (!button) return;
      copyText(window.location.href).then(function () {
        showToast('Ссылка скопирована');
      }).catch(function () {
        showToast('Не удалось скопировать — скопируйте адрес из строки браузера');
      });
    });
  }

  /* ---------- Прогресс чтения ---------- */

  function initReadingProgress() {
    var body = $('#article-body');
    var bar = $('#reading-progress-bar');
    if (!body || !bar) return;

    function update() {
      var rect = body.getBoundingClientRect();
      var start = window.scrollY + rect.top;
      var total = Math.max(body.offsetHeight, 1);
      var current = window.scrollY + window.innerHeight * 0.5 - start;
      var progress = Math.max(0, Math.min(1, current / total));
      bar.style.width = (progress * 100).toFixed(1) + '%';
    }

    window.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update);
    update();
    document.addEventListener('offgoal:article-rendered', update);
  }

  /* ---------- Доступные табы в матч-центре ---------- */

  function initTabs() {
    var lists = $all('[role="tablist"]');
    if (!lists.length) return;

    lists.forEach(function (list) {
      var tabs = $all('[role="tab"]', list);

      function activate(tab, focus) {
        tabs.forEach(function (item) {
          var selected = item === tab;
          item.setAttribute('aria-selected', String(selected));
          item.setAttribute('tabindex', selected ? '0' : '-1');
          var panelId = item.getAttribute('aria-controls');
          var panel = panelId ? document.getElementById(panelId) : null;
          if (panel) panel.hidden = !selected;
        });
        if (focus) tab.focus();
      }

      tabs.forEach(function (tab, index) {
        tab.addEventListener('click', function () {
          activate(tab, false);
        });

        tab.addEventListener('keydown', function (event) {
          var nextIndex = null;
          if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length;
          else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length;
          else if (event.key === 'Home') nextIndex = 0;
          else if (event.key === 'End') nextIndex = tabs.length - 1;
          else if (event.key === ' ' || event.key === 'Enter') {
            event.preventDefault();
            activate(tab, true);
            return;
          }
          if (nextIndex === null) return;
          event.preventDefault();
          activate(tabs[nextIndex], true);
        });
      });
    });
  }

  /* ---------- Значения по умолчанию для табов (на случай отсутствия selected) ---------- */

  function initDefaultTabs() {
    $all('[role="tablist"]').forEach(function (list) {
      var tabs = $all('[role="tab"]', list);
      if (!tabs.length) return;
      var hasSelected = tabs.some(function (tab) {
        return tab.getAttribute('aria-selected') === 'true';
      });
      if (!hasSelected) {
        tabs[0].setAttribute('aria-selected', 'true');
        tabs[0].setAttribute('tabindex', '0');
      }
    });
  }

  /* ---------- Старт ---------- */

  function init() {
    initDates();
    initMobileMenu();
    initFeed();
    initDigestForms();
    initShare();
    initReadingProgress();
    initDefaultTabs();
    initTabs();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
