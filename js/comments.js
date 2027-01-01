/* OFF GOAL — обсуждения под материалами и новостями.
   Работает с API server/app.py:
     GET  /api/comments?target=article:<slug>|news:<slug>
     POST /api/comments         { target, name, text, parent_id?, website? }
     POST /api/comments/report  { comment_id, reason? }
   На статическом хостинге без API виджет показывает понятное сообщение
   и не предлагает форму. Вход через Telegram/VK/e-mail — Sprint 2. */
(function () {
  'use strict';

  var NAME_STORAGE_KEY = 'offgoal:comment-name';

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function plural(n, one, few, many) {
    var mod10 = Math.abs(n) % 10;
    var mod100 = Math.abs(n) % 100;
    if (mod10 === 1 && mod100 !== 11) return one;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few;
    return many;
  }

  function formatDate(iso) {
    var date = new Date(iso);
    if (isNaN(date.getTime())) return '';
    try {
      var now = new Date();
      var options = { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' };
      if (date.getFullYear() !== now.getFullYear()) options.year = 'numeric';
      return new Intl.DateTimeFormat('ru-RU', options).format(date).replace(',', ' в');
    } catch (err) {
      return date.toLocaleString();
    }
  }

  function initials(name) {
    var parts = String(name || '').trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return '?';
    var letters = parts.slice(0, 2).map(function (part) {
      return Array.from ? Array.from(part)[0] : part.charAt(0);
    }).join('');
    return letters.toUpperCase();
  }

  function readStorage(key) {
    try { return window.localStorage.getItem(key) || ''; } catch (err) { return ''; }
  }

  function writeStorage(key, value) {
    try { window.localStorage.setItem(key, value); } catch (err) { /* приватный режим */ }
  }

  function initWidget(root) {
    if (!root || root.getAttribute('data-comments-ready') === '1') return;
    root.setAttribute('data-comments-ready', '1');

    var target = root.getAttribute('data-comments-target') || '';
    var apiBase = String(root.getAttribute('data-comments-api') || '').replace(/\/+$/, '');
    var maxText = parseInt(root.getAttribute('data-comments-max'), 10) || 1500;
    var maxName = parseInt(root.getAttribute('data-comments-name-max'), 10) || 40;

    var state = {
      items: [],
      unavailable: false,
      loading: true,
      sending: false,
      replyTo: null
    };

    function apiUrl(path) {
      return apiBase + path;
    }

    function isStaticContext() {
      return window.location.protocol === 'file:' || typeof window.fetch !== 'function';
    }

    function setUnavailable(reason) {
      state.unavailable = true;
      state.loading = false;
      root.innerHTML =
        '<div class="comments__unavailable" role="status">' +
          '<strong>Обсуждение пока недоступно на этой версии сайта.</strong>' +
          '<p>' + escapeHtml(reason || 'Сайт открыт как статическая копия. На сервере OFF GOAL здесь появятся комментарии, ответы и жалобы — с модерацией и без спама.') + '</p>' +
          '<p class="comments__unavailable-note">Уже есть что сказать? Пришлите мысль в <a href="https://t.me/l_Off_goal" target="_blank" rel="noopener">Telegram-канал OFF GOAL</a> или на <a href="mailto:hello@offgoal.example">hello@offgoal.example</a>.</p>' +
        '</div>';
    }

    /* ---------- каркас ---------- */

    root.innerHTML =
      '<div class="comments__summary">' +
        '<span class="comments__count" data-comments-count aria-live="polite">Загружаем обсуждение…</span>' +
        '<span class="comments__policy">Первый комментарий — на проверку</span>' +
      '</div>' +
      '<div class="comments__list" data-comments-list></div>' +
      '<form class="comment-form" data-comments-form novalidate hidden>' +
        '<div class="comment-form__head">' +
          '<h3 class="comment-form__title" data-comments-form-title>Ваш комментарий</h3>' +
          '<p class="comment-form__hint">По делу, без оскорблений и спама. Ссылки — только по теме.</p>' +
        '</div>' +
        '<div class="comment-form__reply" data-comments-reply hidden>' +
          '<span>Ответ для <strong data-comments-reply-name></strong></span>' +
          '<button class="comment-form__reply-cancel" type="button" data-comments-reply-cancel>Отменить</button>' +
        '</div>' +
        '<div class="comment-form__row">' +
          '<label class="comment-form__field comment-form__field--name">' +
            '<span>Имя <small>(необязательно)</small></span>' +
            '<input type="text" name="name" data-comments-name maxlength="' + maxName + '" autocomplete="nickname" placeholder="Как вас представить?">' +
          '</label>' +
          '<label class="comment-form__field comment-form__field--text">' +
            '<span>Комментарий</span>' +
            '<textarea name="text" data-comments-text rows="4" maxlength="' + maxText + '" required placeholder="Что думаете по теме? Можно дополнить фактом или задать вопрос."></textarea>' +
          '</label>' +
        '</div>' +
        '<div class="comment-form__hp" aria-hidden="true">' +
          '<label>Не заполняйте это поле<input type="text" name="website" tabindex="-1" autocomplete="off"></label>' +
        '</div>' +
        '<div class="comment-form__footer">' +
          '<span class="comment-form__counter" data-comments-counter>0 / ' + maxText + '</span>' +
          '<button class="btn btn--primary btn--sm comment-form__submit" type="submit" data-comments-submit>Отправить</button>' +
        '</div>' +
        '<p class="comment-form__note">Гостевой режим: вход через Telegram, VK и e-mail появится позже. Имя и текст видны всем после публикации, IP-адрес хранится только в виде хеша для защиты от спама. <a href="' + (root.getAttribute('data-comments-prefix') || '../../') + 'about.html#privacy">Как мы храним данные →</a></p>' +
      '</form>' +
      '<p class="comments__notice" data-comments-notice role="status" aria-live="polite" hidden></p>';

    var listNode = root.querySelector('[data-comments-list]');
    var countNode = root.querySelector('[data-comments-count]');
    var form = root.querySelector('[data-comments-form]');
    var formTitle = root.querySelector('[data-comments-form-title]');
    var replyBar = root.querySelector('[data-comments-reply]');
    var replyName = root.querySelector('[data-comments-reply-name]');
    var replyCancel = root.querySelector('[data-comments-reply-cancel]');
    var nameInput = root.querySelector('[data-comments-name]');
    var textInput = root.querySelector('[data-comments-text]');
    var counter = root.querySelector('[data-comments-counter]');
    var submitBtn = root.querySelector('[data-comments-submit]');
    var notice = root.querySelector('[data-comments-notice]');

    if (nameInput) nameInput.value = readStorage(NAME_STORAGE_KEY);

    /* ---------- уведомления ---------- */

    function showNotice(message, isError) {
      if (!notice) return;
      notice.textContent = message || '';
      notice.hidden = !message;
      notice.classList.toggle('is-error', Boolean(isError));
      notice.classList.toggle('is-success', Boolean(message) && !isError);
    }

    function setCounter() {
      if (!counter || !textInput) return;
      counter.textContent = textInput.value.length + ' / ' + maxText;
      counter.classList.toggle('is-near', textInput.value.length > maxText * 0.9);
    }

    /* ---------- рендер комментариев ---------- */

    function commentNode(comment, byParent, depth) {
      var children = byParent[comment.id] || [];
      var childHtml = '';
      if (children.length && depth < 4) {
        childHtml = '<div class="comment__children">' + children.map(function (child) {
          return commentNode(child, byParent, depth + 1);
        }).join('') + '</div>';
      } else if (children.length) {
        /* слишком глубокая ветка — показываем ответы на этом же уровне */
        childHtml = '<div class="comment__children comment__children--flat">' + children.map(function (child) {
          return commentNode(child, byParent, depth);
        }).join('') + '</div>';
      }
      return '' +
        '<article class="comment" id="comment-' + escapeHtml(comment.id) + '" data-comment-id="' + escapeHtml(comment.id) + '">' +
          '<div class="comment__head">' +
            '<span class="comment__avatar" aria-hidden="true">' + escapeHtml(initials(comment.name)) + '</span>' +
            '<div class="comment__meta">' +
              '<strong class="comment__name">' + escapeHtml(comment.name) + '</strong>' +
              '<time class="comment__time" datetime="' + escapeHtml(comment.created_at) + '">' + escapeHtml(formatDate(comment.created_at)) + '</time>' +
            '</div>' +
          '</div>' +
          '<p class="comment__text">' + escapeHtml(comment.text) + '</p>' +
          '<div class="comment__actions">' +
            '<button class="comment__action" type="button" data-reply="' + escapeHtml(comment.id) + '" data-reply-name="' + escapeHtml(comment.name) + '">Ответить</button>' +
            '<button class="comment__action comment__action--report" type="button" data-report="' + escapeHtml(comment.id) + '">Пожаловаться</button>' +
          '</div>' +
          childHtml +
        '</article>';
    }

    function renderList() {
      var items = state.items || [];
      if (countNode) {
        countNode.textContent = items.length
          ? items.length + ' ' + plural(items.length, 'комментарий', 'комментария', 'комментариев')
          : 'Комментариев пока нет';
      }
      if (!listNode) return;
      if (!items.length) {
        listNode.innerHTML =
          '<div class="comments__empty">' +
            '<strong>Начните обсуждение первым.</strong>' +
            '<p>Коротко и по делу: что вы думаете о материале? Первый комментарий появится после быстрой проверки модератором.</p>' +
          '</div>';
        return;
      }
      var ids = {};
      var byParent = {};
      items.forEach(function (item) { ids[item.id] = true; });
      items.forEach(function (item) {
        var parentId = item.parent_id && ids[item.parent_id] ? item.parent_id : null;
        if (!byParent[parentId || 'root']) byParent[parentId || 'root'] = [];
        byParent[parentId || 'root'].push(item);
      });
      var roots = byParent.root || [];
      listNode.innerHTML = roots.map(function (item) {
        return commentNode(item, byParent, 0);
      }).join('');
    }

    /* ---------- ответ ---------- */

    function setReply(commentId, name) {
      state.replyTo = commentId ? { id: commentId, name: name || 'читателю' } : null;
      if (replyBar) replyBar.hidden = !state.replyTo;
      if (replyName && state.replyTo) replyName.textContent = state.replyTo.name;
      if (formTitle) formTitle.textContent = state.replyTo ? 'Ваш ответ' : 'Ваш комментарий';
      if (state.replyTo && textInput) {
        try { textInput.focus({ preventScroll: true }); } catch (err) { textInput.focus(); }
        if (form && form.scrollIntoView) {
          try { form.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (err) { /* older */ }
        }
      }
    }

    if (replyCancel) {
      replyCancel.addEventListener('click', function () {
        setReply(null, '');
        if (textInput) textInput.focus();
      });
    }

    /* ---------- запросы ---------- */

    function parseJsonSafe(response) {
      return response.text().then(function (raw) {
        try { return { data: JSON.parse(raw), raw: raw }; }
        catch (err) { return { data: null, raw: raw }; }
      });
    }

    function looksLikeStatic(response, body) {
      if (response.status === 404 || response.status === 405 || response.status === 501) return true;
      if (body && !body.data) return true;
      return false;
    }

    function loadComments(showSpinner) {
      if (showSpinner && listNode && !state.items.length) {
        listNode.innerHTML = '<p class="comments__loading">Загружаем обсуждение…</p>';
      }
      return window.fetch(apiUrl('/api/comments?target=' + encodeURIComponent(target)), {
        method: 'GET',
        headers: { 'Accept': 'application/json' },
        cache: 'no-store'
      }).then(function (response) {
        return parseJsonSafe(response).then(function (body) {
          if (!response.ok || !body.data || body.data.ok !== true) {
            if (looksLikeStatic(response, body)) {
              setUnavailable();
              return null;
            }
            var message = (body.data && body.data.error) || ('Не удалось загрузить обсуждение (код ' + response.status + ').');
            throw new Error(message);
          }
          return body.data;
        });
      }).then(function (data) {
        if (!data) return;
        state.loading = false;
        state.items = Array.isArray(data.items) ? data.items : [];
        if (form) form.hidden = false;
        renderList();
      }).catch(function (err) {
        if (state.unavailable) return;
        state.loading = false;
        if (countNode) countNode.textContent = 'Обсуждение не загрузилось';
        if (listNode) {
          listNode.innerHTML =
            '<div class="comments__error">' +
              '<strong>Не получилось связаться с сервером обсуждений.</strong>' +
              '<p>' + escapeHtml(err && err.message ? err.message : 'Проверьте соединение и попробуйте ещё раз.') + '</p>' +
              '<button class="btn btn--ghost btn--sm" type="button" data-comments-retry>Повторить</button>' +
            '</div>';
        }
      });
    }

    if (!isStaticContext()) {
      loadComments(true);
    } else {
      setUnavailable();
      return;
    }

    /* ---------- события ---------- */

    root.addEventListener('click', function (event) {
      var targetNode = event.target;
      if (!targetNode || !targetNode.closest) return;

      var retry = targetNode.closest('[data-comments-retry]');
      if (retry) {
        if (listNode) listNode.innerHTML = '<p class="comments__loading">Загружаем обсуждение…</p>';
        loadComments(false);
        return;
      }

      var replyBtn = targetNode.closest('[data-reply]');
      if (replyBtn) {
        setReply(replyBtn.getAttribute('data-reply'), replyBtn.getAttribute('data-reply-name'));
        return;
      }

      var reportBtn = targetNode.closest('[data-report]');
      if (reportBtn) {
        if (reportBtn.disabled) return;
        var commentId = reportBtn.getAttribute('data-report');
        reportBtn.disabled = true;
        var originalLabel = reportBtn.textContent;
        reportBtn.textContent = 'Отправляем…';
        window.fetch(apiUrl('/api/comments/report'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
          body: JSON.stringify({ comment_id: commentId, reason: 'Жалоба из виджета обсуждений' })
        }).then(function (response) {
          return parseJsonSafe(response).then(function (body) {
            if (!response.ok || !body.data || body.data.ok !== true) {
              throw new Error((body.data && body.data.error) || 'Не удалось отправить жалобу.');
            }
            reportBtn.textContent = 'Жалоба отправлена';
            showNotice(body.data.message || 'Спасибо! Жалоба отправлена модератору.', false);
          });
        }).catch(function (err) {
          reportBtn.disabled = false;
          reportBtn.textContent = originalLabel;
          showNotice(err && err.message ? err.message : 'Не удалось отправить жалобу. Попробуйте позже.', true);
        });
      }
    });

    if (textInput) {
      textInput.addEventListener('input', function () {
        setCounter();
        if (notice && notice.classList.contains('is-error')) showNotice('', false);
      });
    }
    setCounter();

    if (form) {
      form.addEventListener('submit', function (event) {
        event.preventDefault();
        if (state.sending) return;
        var name = nameInput ? nameInput.value.trim() : '';
        var text = textInput ? textInput.value.trim() : '';
        var hp = form.querySelector('input[name="website"]');

        if (name.length === 1) {
          showNotice('Имя слишком короткое — минимум 2 символа или оставьте поле пустым.', true);
          if (nameInput) nameInput.focus();
          return;
        }
        if (text.length < 2) {
          showNotice('Напишите хотя бы пару слов — пустой комментарий не отправится.', true);
          if (textInput) textInput.focus();
          return;
        }
        if (text.length > maxText) {
          showNotice('Комментарий длиннее ' + maxText + ' символов — сократите, пожалуйста.', true);
          if (textInput) textInput.focus();
          return;
        }

        state.sending = true;
        if (submitBtn) {
          submitBtn.disabled = true;
          submitBtn.textContent = 'Отправляем…';
        }
        showNotice('', false);
        writeStorage(NAME_STORAGE_KEY, name);

        var payload = {
          target: target,
          name: name,
          text: text,
          parent_id: state.replyTo ? state.replyTo.id : null,
          website: hp ? hp.value : ''
        };

        window.fetch(apiUrl('/api/comments'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
          body: JSON.stringify(payload)
        }).then(function (response) {
          return parseJsonSafe(response).then(function (body) {
            if (!response.ok || !body.data || body.data.ok !== true) {
              if (looksLikeStatic(response, body)) {
                setUnavailable();
                return null;
              }
              throw new Error((body.data && body.data.error) || ('Не удалось отправить комментарий (код ' + response.status + ').'));
            }
            return body.data;
          });
        }).then(function (data) {
          if (state.unavailable || !data) return;
          showNotice(data.message || 'Комментарий отправлен.', false);
          if (textInput) textInput.value = '';
          setCounter();
          setReply(null, '');
          if (data.status === 'approved') {
            return loadComments(false).then(function () {
              showNotice(data.message || 'Комментарий опубликован.', false);
              var node = document.getElementById('comment-' + (data.comment && data.comment.id));
              if (node && node.scrollIntoView) {
                try { node.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (err) { /* ignore */ }
              }
            });
          }
          return loadComments(false);
        }).catch(function (err) {
          showNotice(err && err.message ? err.message : 'Не удалось отправить комментарий. Проверьте соединение и попробуйте ещё раз.', true);
        }).then(function () {
          state.sending = false;
          if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = 'Отправить';
          }
        });
      });
    }

    /* Обновляем ленту, если открыта вкладка с той же страницей (по желанию — без опроса). */
    document.addEventListener('offgoal:comments-refresh', function () {
      if (!state.unavailable) loadComments(false);
    });
  }

  function start() {
    var nodes = document.querySelectorAll('[data-comments-target]');
    Array.prototype.forEach.call(nodes, initWidget);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
