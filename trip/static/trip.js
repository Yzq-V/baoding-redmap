/* trip.js —— 参观计划工作台 / 详情页的脚本增强（零依赖）
 * 1) 工作台：候选库 chips 增删、搜索添加、hidden sites 同步（无 JS 时用 details 内 checkbox 降级）
 * 2) 详情页：添加文物到候选库的搜索增强（无 JS 时可直接输入编号提交）
 * 3) 复制分享链接
 * 不写库、不改判分；失败时静默回退到无 JS 行为。
 */
(function () {
  'use strict';

  var root = document.documentElement;
  root.classList.add('trip-js');

  function $(sel, ctx) { return (ctx || document).querySelector(sel); }
  function $all(sel, ctx) { return Array.prototype.slice.call((ctx || document).querySelectorAll(sel)); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function fetchItems(url) {
    return fetch(url, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (j) {
        var data = (j && j.data) || j || {};
        return Array.isArray(data.items) ? data.items : [];
      });
  }
  function debounce(fn, ms) {
    var t = null;
    return function () {
      var args = arguments, self = this;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(self, args); }, ms);
    };
  }

  /* ============================================================
     1) 工作台候选库
     ============================================================ */
  function initPool() {
    var pool = $('#trip-pool');
    if (!pool) return;
    var chipsEl = $('#trip-chips');
    var countEl = $('#trip-pool-count');
    var emptyEl = $('#trip-pool-empty');
    var sitesEl = $('#trip-sites');
    var fallback = $('#trip-pool-fallback');
    var search = $('#trip-search');
    var input = $('#trip-search-input');
    var btn = $('#trip-search-btn');
    var msg = $('#trip-search-msg');
    var results = $('#trip-search-results');
    var form = $('#trip-form');
    if (!chipsEl || !sitesEl) return;

    var selected = [];
    try {
      selected = JSON.parse(pool.getAttribute('data-selected') || '[]') || [];
    } catch (e) { selected = []; }
    selected = selected.map(function (c) {
      return { id: Number(c.id), name: c.name || '', county: c.county || '', level_short: c.level_short || '', category: c.category || '' };
    }).filter(function (c) { return c.id; });

    var sitesUrl = pool.getAttribute('data-sites-url') || (search && search.getAttribute('data-sites-url')) || '/plan/sites.json';

    function ids() { return selected.map(function (c) { return c.id; }); }
    function has(id) {
      id = Number(id);
      return selected.some(function (c) { return c.id === id; });
    }
    function syncSites() {
      sitesEl.disabled = false;
      sitesEl.value = ids().join(',');
    }
    function syncFallback() {
      /* JS 模式下 details checkbox 只做展示，不再参与提交，避免与 sites 重复 */
      if (!fallback) return;
      fallback.hidden = true;
      $all('input[name="site"]', fallback).forEach(function (cb) {
        cb.disabled = true;
        cb.checked = has(cb.value);
      });
    }
    function render() {
      chipsEl.innerHTML = '';
      selected.forEach(function (c) {
        var li = el('li', 'trip-chip');
        li.setAttribute('data-id', c.id);
        li.appendChild(el('span', 'trip-chip__name', c.name));
        var meta = c.county || '';
        if (c.level_short) meta += (meta ? ' · ' : '') + c.level_short;
        if (meta) li.appendChild(el('span', 'trip-chip__meta', meta));
        var x = el('button', 'trip-chip__x', '×');
        x.type = 'button';
        x.setAttribute('data-remove', String(c.id));
        x.setAttribute('aria-label', '移除 ' + c.name);
        li.appendChild(x);
        chipsEl.appendChild(li);
      });
      if (countEl) countEl.textContent = String(selected.length);
      if (emptyEl) emptyEl.hidden = selected.length > 0;
      syncSites();
      syncFallback();
      if (results && !results.hidden) markAdded();
    }
    function markAdded() {
      $all('.trip-search__item', results).forEach(function (b) {
        var added = has(b.getAttribute('data-id'));
        b.classList.toggle('is-added', added);
        b.disabled = added;
        var tag = b.querySelector('span');
        if (tag) tag.textContent = added ? '已加入' : (b.getAttribute('data-meta') || '');
      });
    }
    function add(item) {
      if (!item || !item.id || has(item.id)) return false;
      selected.push({
        id: Number(item.id), name: item.name || '', county: item.county || '',
        level_short: item.level_short || '', category: item.category || ''
      });
      render();
      return true;
    }
    function remove(id) {
      id = Number(id);
      selected = selected.filter(function (c) { return c.id !== id; });
      render();
    }

    chipsEl.addEventListener('click', function (e) {
      var x = e.target.closest ? e.target.closest('[data-remove]') : null;
      if (!x) return;
      e.preventDefault();
      remove(x.getAttribute('data-remove'));
    });

    /* ---- 搜索 ---- */
    var lastQ = '';
    function runSearch(q) {
      q = (q || '').trim();
      if (!q) {
        if (results) { results.hidden = true; results.innerHTML = ''; }
        if (msg) { msg.textContent = ''; msg.classList.remove('is-err'); }
        lastQ = '';
        return;
      }
      if (msg) { msg.textContent = '正在搜索…'; msg.classList.remove('is-err'); }
      fetchItems(sitesUrl + '?q=' + encodeURIComponent(q))
        .then(function (items) {
          lastQ = q;
          if (!results) return;
          results.innerHTML = '';
          if (!items.length) {
            results.hidden = true;
            if (msg) { msg.textContent = '没有找到匹配「' + q + '」的文物，换个关键词试试。'; msg.classList.remove('is-err'); }
            return;
          }
          var shown = items.slice(0, 20);
          shown.forEach(function (it) {
            var li = el('li');
            var b = el('button', 'trip-search__item');
            b.type = 'button';
            b.setAttribute('data-id', it.id);
            b.appendChild(el('b', null, it.name));
            var meta = [it.county, it.level_short].filter(Boolean).join(' · ');
            b.setAttribute('data-meta', meta);
            b.appendChild(el('span', null, meta));
            li.appendChild(b);
            results.appendChild(li);
          });
          if (items.length > shown.length) {
            var more = el('li', 'trip-search__more', '共 ' + items.length + ' 条，只显示前 ' + shown.length + ' 条，输入更精确的关键词缩小范围。');
            results.appendChild(more);
          }
          results.hidden = false;
          markAdded();
          if (msg) {
            msg.textContent = '找到 ' + items.length + ' 处，点击加入候选库。';
            msg.classList.remove('is-err');
          }
        })
        .catch(function () {
          if (msg) { msg.textContent = '搜索失败，请稍后再试。'; msg.classList.add('is-err'); }
        });
    }
    if (results) {
      results.addEventListener('click', function (e) {
        var b = e.target.closest ? e.target.closest('.trip-search__item') : null;
        if (!b || b.disabled) return;
        var item = {
          id: Number(b.getAttribute('data-id')),
          name: (b.querySelector('b') || {}).textContent || '',
          county: (b.getAttribute('data-meta') || '').split(' · ')[0] || '',
          level_short: (b.getAttribute('data-meta') || '').split(' · ')[1] || ''
        };
        if (add(item) && msg) {
          msg.textContent = '已加入「' + item.name + '」，当前已选 ' + selected.length + ' 处。';
          msg.classList.remove('is-err');
        }
        markAdded();
      });
    }
    if (input) {
      input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') {
          e.preventDefault();
          runSearch(input.value);
        }
      });
      input.addEventListener('input', debounce(function () {
        var v = input.value.trim();
        if (v.length >= 1) runSearch(v);
        else runSearch('');
      }, 320));
    }
    if (btn) {
      btn.addEventListener('click', function () {
        if (input) runSearch(input.value);
        if (input) input.focus();
      });
    }

    if (form) {
      form.addEventListener('submit', function () {
        syncSites();
      });
    }

    render();
  }

  /* ============================================================
     2) 详情页：搜索添加文物到候选库
     ============================================================ */
  function initAdd() {
    var form = $('#trip-add-form');
    if (!form) return;
    var input = $('#trip-add-input');
    var msg = $('#trip-add-msg');
    var results = $('#trip-add-results');
    var sitesUrl = form.getAttribute('data-sites-url') || '/plan/sites.json';
    if (!input) return;

    function showMsg(text, err) {
      if (!msg) return;
      msg.textContent = text || '';
      msg.classList.toggle('is-err', !!err);
    }
    function isId(v) { return /^\d+$/.test(String(v || '').trim()); }

    function runSearch(q) {
      q = (q || '').trim();
      if (!q || isId(q)) {
        if (results) { results.hidden = true; results.innerHTML = ''; }
        if (isId(q)) showMsg('将把编号 ' + q + ' 的文物加入候选库；也可以直接输入名称搜索。', false);
        return;
      }
      showMsg('正在搜索…', false);
      fetchItems(sitesUrl + '?q=' + encodeURIComponent(q))
        .then(function (items) {
          if (!results) return;
          results.innerHTML = '';
          if (!items.length) {
            results.hidden = true;
            showMsg('没有找到匹配「' + q + '」的文物；可以直接输入数字编号提交。', true);
            return;
          }
          items.slice(0, 15).forEach(function (it) {
            var li = el('li');
            var b = el('button', 'trip-search__item');
            b.type = 'button';
            b.setAttribute('data-id', it.id);
            b.appendChild(el('b', null, it.name));
            b.appendChild(el('span', null, [it.county, it.level_short].filter(Boolean).join(' · ')));
            li.appendChild(b);
            results.appendChild(li);
          });
          results.hidden = false;
          showMsg('找到 ' + items.length + ' 处，点击一处直接加入候选库。', false);
        })
        .catch(function () { showMsg('搜索失败，请稍后再试，或直接输入编号提交。', true); });
    }

    if (results) {
      results.addEventListener('click', function (e) {
        var b = e.target.closest ? e.target.closest('.trip-search__item') : null;
        if (!b) return;
        input.value = b.getAttribute('data-id');
        if (results) { results.hidden = true; results.innerHTML = ''; }
        showMsg('正在加入「' + ((b.querySelector('b') || {}).textContent || '') + '」…', false);
        if (typeof form.requestSubmit === 'function') form.requestSubmit();
        else form.submit();
      });
    }
    input.addEventListener('input', debounce(function () {
      var v = input.value.trim();
      if (!v || isId(v)) {
        if (results) { results.hidden = true; results.innerHTML = ''; }
        if (isId(v)) showMsg('将把编号 ' + v + ' 的文物加入候选库；也可以直接输入名称搜索。', false);
        else showMsg('', false);
        return;
      }
      runSearch(v);
    }, 320));
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !isId(input.value)) {
        e.preventDefault();
        runSearch(input.value);
      }
    });
    form.addEventListener('submit', function (e) {
      var v = input.value.trim();
      if (!isId(v)) {
        e.preventDefault();
        showMsg('请先输入文物名称并从搜索结果里点选一处，或直接输入数字编号。', true);
        if (v && results) runSearch(v);
      }
    });
  }

  /* ============================================================
     3) 复制分享链接
     ============================================================ */
  function initCopy() {
    $all('[data-copy-target]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var target = document.getElementById(btn.getAttribute('data-copy-target'));
        if (!target) return;
        var text = target.value || target.textContent || '';
        var label = btn.getAttribute('data-copy-label') || '复制';
        var done = function (ok) {
          btn.textContent = ok ? '已复制' : '复制失败，请手动选择';
          clearTimeout(btn.__copyTimer);
          btn.__copyTimer = setTimeout(function () { btn.textContent = label; }, 2000);
        };
        var fallback = function () {
          try {
            target.focus();
            target.select();
            if (target.setSelectionRange) target.setSelectionRange(0, text.length);
            var ok = document.execCommand && document.execCommand('copy');
            done(!!ok);
          } catch (e) { done(false); }
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
        } else {
          fallback();
        }
      });
    });
  }

  function init() {
    initPool();
    initAdd();
    initCopy();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
