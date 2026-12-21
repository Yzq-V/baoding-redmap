/* 薪火星图（/atlas/）· 交互脚本
   - 星点、线路、县区、名录全部由服务端渲染；本脚本只做增强：
     统计数字滚动、筛选、详情面板、悬停提示、线路/轨迹开关、移动端缩放、键盘与焦点。
   - 无依赖；脚本失败时筛选条与线路开关保持 hidden，页面退化为完整可读列表。 */
(function () {
  'use strict';

  var dataEl = document.getElementById('atlas-data');
  if (!dataEl) return;
  var data;
  try {
    data = JSON.parse(dataEl.textContent);
  } catch (e) {
    return;
  }
  if (!data || !data.sites) return;

  var reduceMotion = false;
  try {
    reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch (e) {}

  var sites = data.sites;
  var siteById = {};
  sites.forEach(function (s) {
    siteById[s.id] = s;
    s._hay = [s.name, s.county, s.category, s.level, s.level_short]
      .join(' ')
      .toLowerCase();
  });

  var lineByKey = {};
  (data.lines || []).forEach(function (ln) {
    lineByKey[ln.key] = ln;
  });

  function $(id) {
    return document.getElementById(id);
  }
  function $all(sel) {
    return Array.prototype.slice.call(document.querySelectorAll(sel));
  }

  var mapCanvas = document.querySelector('.atlas-map__canvas');
  var svg = $('atlas-svg');
  var linesGroup = document.querySelector('.atlas-lines');
  var trailPath = $('atlas-trail');
  var detail = $('atlas-detail');
  var tip = $('atlas-tip');

  var starEls = $all('.atlas-star');
  var labelEls = $all('.atlas-label');
  var hullEls = $all('.atlas-hull');
  var lineEls = $all('.atlas-line');
  var itemEls = $all('.atlas-item');
  var groupEls = $all('.atlas-group');
  var lineChipEls = $all('[data-line-toggle]');

  var tools = $('atlas-tools');
  var lineChips = $('atlas-linechips');
  var qInput = $('atlas-q');
  var countySel = $('atlas-county');
  var levelInputs = $all('input[name="atlas-level"]');
  var litInputs = $all('input[name="atlas-lit"]');
  var mineInput = $('atlas-mine');
  var resetBtn = $('atlas-reset');
  var emptyResetBtn = $('atlas-empty-reset');
  var countEl = $('atlas-count');
  var emptyEl = $('atlas-empty');
  var listEmptyEl = $('atlas-list-empty');

  // 只有脚本成功执行后才显示筛选控件，避免无 JS 时出现无效控件
  if (tools) tools.hidden = false;
  if (lineChips) lineChips.hidden = false;

  // ---------- 统计数字滚动 ----------
  function animateCounts() {
    if (reduceMotion) return;
    $all('[data-count]').forEach(function (el) {
      var target = parseInt(el.getAttribute('data-count'), 10);
      if (isNaN(target) || target <= 0) return;
      var start = null;
      var dur = 900;
      function step(ts) {
        if (start === null) start = ts;
        var p = Math.min(1, (ts - start) / dur);
        var eased = 1 - Math.pow(1 - p, 3);
        el.textContent = String(Math.round(target * eased));
        if (p < 1) {
          window.requestAnimationFrame(step);
        } else {
          el.textContent = String(target);
        }
      }
      el.textContent = '0';
      window.requestAnimationFrame(step);
    });
  }

  // ---------- 筛选状态 ----------
  var state = {
    q: [],
    county: '',
    levels: { gj: true, sj: true, shi: true, xian: true },
    lit: 'all',
    mine: false,
  };

  function syncChips() {
    $all('.atlas-chip').forEach(function (chip) {
      var inp = chip.querySelector('input');
      if (inp) chip.classList.toggle('is-on', inp.checked);
    });
  }

  function matches(s) {
    if (state.county && s.county !== state.county) return false;
    if (!state.levels[s.level_key]) return false;
    if (state.lit === 'lit' && !s.lit) return false;
    if (state.lit === 'unlit' && s.lit) return false;
    if (state.mine && !s.mine) return false;
    if (state.q.length) {
      for (var i = 0; i < state.q.length; i++) {
        if (s._hay.indexOf(state.q[i]) === -1) return false;
      }
    }
    return true;
  }

  function applyFilters() {
    var matched = {};
    var count = 0;
    sites.forEach(function (s) {
      if (matches(s)) {
        matched[s.id] = true;
        count++;
      }
    });

    // 星点：不匹配的淡出且移出 Tab 序
    starEls.forEach(function (el) {
      var id = parseInt(el.getAttribute('data-id'), 10);
      var on = !!matched[id];
      el.classList.toggle('is-dim', !on);
      el.setAttribute('tabindex', on ? '0' : '-1');
      if (on) el.removeAttribute('aria-hidden');
      else el.setAttribute('aria-hidden', 'true');
    });

    // 县区标签 / 星域：只要还有命中星点就保留
    var countyOn = {};
    sites.forEach(function (s) {
      if (matched[s.id]) countyOn[s.county] = true;
    });
    labelEls.forEach(function (el) {
      el.classList.toggle('is-dim', !countyOn[el.getAttribute('data-county')]);
    });
    hullEls.forEach(function (el) {
      el.classList.toggle('is-dim', !countyOn[el.getAttribute('data-county')]);
    });

    // 线路：只要有一个站点命中就保留
    lineEls.forEach(function (el) {
      var key = el.getAttribute('data-line-key');
      var ln = lineByKey[key];
      var any = false;
      if (ln) {
        for (var i = 0; i < ln.stations.length; i++) {
          if (matched[ln.stations[i].site_id]) {
            any = true;
            break;
          }
        }
      }
      el.classList.toggle('is-dim', !any);
    });

    // 点亮轨迹：命中的已打卡站点不足 2 个就淡出
    if (trailPath) {
      var trailOn = 0;
      (data.trail || []).forEach(function (t) {
        if (matched[t.site_id]) trailOn++;
      });
      trailPath.classList.toggle('is-dim', trailOn < 2);
    }

    // 名录
    var visibleItems = 0;
    itemEls.forEach(function (el) {
      var id = parseInt(el.getAttribute('data-id'), 10);
      var on = !!matched[id];
      el.hidden = !on;
      if (on) visibleItems++;
    });
    groupEls.forEach(function (g) {
      var items = g.querySelectorAll('.atlas-item');
      var any = false;
      for (var i = 0; i < items.length; i++) {
        if (!items[i].hidden) {
          any = true;
          break;
        }
      }
      g.hidden = !any;
    });
    if (listEmptyEl) listEmptyEl.hidden = visibleItems > 0;
    if (countEl) countEl.textContent = '显示 ' + count + ' / ' + sites.length + ' 处';
    if (emptyEl) emptyEl.hidden = count > 0;

    // 当前详情若被筛掉则关闭
    if (activeId !== null && !matched[activeId]) {
      closeDetail(false);
    }
  }

  function resetFilters() {
    state = {
      q: [],
      county: '',
      levels: { gj: true, sj: true, shi: true, xian: true },
      lit: 'all',
      mine: false,
    };
    if (qInput) qInput.value = '';
    if (countySel) countySel.value = '';
    levelInputs.forEach(function (inp) {
      inp.checked = true;
    });
    litInputs.forEach(function (inp) {
      inp.checked = inp.value === 'all';
    });
    if (mineInput) mineInput.checked = false;
    syncChips();
    applyFilters();
  }

  // ---------- 详情面板 ----------
  var activeStar = null;
  var activeId = null;

  var dLevel = $('atlas-d-level');
  var dName = $('atlas-d-name');
  var dMeta = $('atlas-d-meta');
  var dStatus = $('atlas-d-status');
  var dSummary = $('atlas-d-summary');
  var dLines = $('atlas-d-lines');
  var dLink = $('atlas-d-link');
  var dPlan = $('atlas-d-plan');
  var dCheckin = $('atlas-d-checkin');
  var dClose = $('atlas-detail-close');

  function setPill(text, cls) {
    var span = document.createElement('span');
    span.className = 'atlas-detail__pill ' + cls;
    span.textContent = text;
    dStatus.appendChild(span);
  }

  function openSite(id, opts) {
    var s = siteById[id];
    if (!s) return;
    opts = opts || {};
    hideTip();

    if (activeStar) {
      activeStar.classList.remove('is-active');
      activeStar.setAttribute('aria-expanded', 'false');
    }
    activeId = id;
    activeStar = null;
    for (var i = 0; i < starEls.length; i++) {
      if (parseInt(starEls[i].getAttribute('data-id'), 10) === id) {
        activeStar = starEls[i];
        break;
      }
    }
    if (activeStar) {
      activeStar.classList.add('is-active');
      activeStar.setAttribute('aria-expanded', 'true');
    }

    dLevel.className = 'atlas-detail__level atlas-detail__level--' + s.level_key;
    dLevel.textContent = s.level_short + '文物保护单位';
    dName.textContent = s.name;
    dMeta.textContent = [s.county, s.category, '第 ' + s.batch + ' 批'].join(' · ');

    dStatus.textContent = '';
    if (s.lit) {
      setPill('已点亮 · 全站打卡 ' + s.checkins + ' 次 / ' + s.users + ' 人', 'atlas-detail__pill--lit');
    } else {
      setPill('尚未点亮 · 来做第一个打卡的人', 'atlas-detail__pill--unlit');
    }
    if (s.mine) {
      setPill('我去过' + (s.visit_date ? ' · ' + s.visit_date : ''), 'atlas-detail__pill--mine');
    }

    dSummary.textContent = s.summary || '暂无可核来源的简介，详情页如实标注。';
    dSummary.classList.toggle('atlas-detail__summary--none', !s.summary);

    dLines.textContent = '';
    (s.line_keys || []).forEach(function (key) {
      var ln = lineByKey[key];
      if (!ln) return;
      var chip = document.createElement('span');
      chip.className = 'atlas-detail__linechip';
      var dot = document.createElement('i');
      dot.style.background = ln.color;
      chip.appendChild(dot);
      chip.appendChild(document.createTextNode(ln.no + ' ' + ln.title));
      dLines.appendChild(chip);
    });

    dLink.href = s.url;
    dPlan.href = s.plan_url;
    dCheckin.href = s.checkin_url;
    dCheckin.textContent = s.mine ? '再打卡一次' : '去打卡';

    detail.hidden = false;
    if (opts.scroll && window.matchMedia && window.matchMedia('(max-width: 760px)').matches) {
      try {
        detail.scrollIntoView({ block: 'nearest', behavior: reduceMotion ? 'auto' : 'smooth' });
      } catch (e) {}
    }
  }

  function closeDetail(restoreFocus) {
    if (!detail || detail.hidden) return;
    detail.hidden = true;
    if (activeStar) {
      activeStar.classList.remove('is-active');
      activeStar.setAttribute('aria-expanded', 'false');
      if (restoreFocus) {
        try {
          activeStar.focus({ preventScroll: true });
        } catch (e) {
          activeStar.focus();
        }
      }
    }
    activeStar = null;
    activeId = null;
  }

  // ---------- 悬停提示 ----------
  function showTip(el, id) {
    var s = siteById[id];
    if (!s || !tip || !mapCanvas) return;
    tip.textContent = '';
    var b = document.createElement('b');
    b.textContent = s.name;
    var sp = document.createElement('span');
    sp.textContent = s.county + ' · ' + s.level_short + ' · ' + s.category;
    var em = document.createElement('em');
    em.textContent = s.lit ? '已点亮 · 全站打卡 ' + s.checkins + ' 次' : '尚未点亮';
    if (!s.lit) em.className = 'is-unlit';
    tip.appendChild(b);
    tip.appendChild(sp);
    tip.appendChild(em);
    tip.hidden = false;

    var sr = el.getBoundingClientRect();
    var cr = mapCanvas.getBoundingClientRect();
    var tw = tip.offsetWidth;
    var th = tip.offsetHeight;
    var cx = sr.left + sr.width / 2 - cr.left;
    var topY = sr.top - cr.top - th - 10;
    var left = Math.max(8, Math.min(cx - tw / 2, cr.width - tw - 8));
    if (topY < 8) topY = sr.bottom - cr.top + 10;
    if (topY + th > cr.height - 8) topY = Math.max(8, sr.top - cr.top - th - 10);
    tip.style.left = Math.round(left) + 'px';
    tip.style.top = Math.round(topY) + 'px';
  }

  function hideTip() {
    if (tip) tip.hidden = true;
  }

  // ---------- 事件绑定 ----------
  starEls.forEach(function (el) {
    var id = parseInt(el.getAttribute('data-id'), 10);
    el.addEventListener('click', function () {
      openSite(id, { scroll: true });
    });
    el.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ' || ev.key === 'Spacebar') {
        ev.preventDefault();
        openSite(id, { scroll: true });
      }
    });
    el.addEventListener('mouseenter', function () {
      showTip(el, id);
    });
    el.addEventListener('mouseleave', hideTip);
    el.addEventListener('focus', function () {
      showTip(el, id);
    });
    el.addEventListener('blur', hideTip);
  });

  if (dClose) {
    dClose.addEventListener('click', function () {
      closeDetail(true);
    });
  }

  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && detail && !detail.hidden) {
      closeDetail(true);
    }
  });

  if (qInput) {
    qInput.addEventListener('input', function () {
      state.q = qInput.value.toLowerCase().split(/\s+/).filter(Boolean);
      applyFilters();
    });
  }
  if (countySel) {
    countySel.addEventListener('change', function () {
      state.county = countySel.value;
      applyFilters();
    });
  }
  levelInputs.forEach(function (inp) {
    inp.addEventListener('change', function () {
      state.levels[inp.value] = inp.checked;
      syncChips();
      applyFilters();
    });
  });
  litInputs.forEach(function (inp) {
    inp.addEventListener('change', function () {
      if (inp.checked) {
        state.lit = inp.value;
        syncChips();
        applyFilters();
      }
    });
  });
  if (mineInput) {
    mineInput.addEventListener('change', function () {
      state.mine = mineInput.checked;
      syncChips();
      applyFilters();
    });
  }
  if (resetBtn) resetBtn.addEventListener('click', resetFilters);
  if (emptyResetBtn) emptyResetBtn.addEventListener('click', resetFilters);

  // ---------- 线路开关与悬停高亮 ----------
  lineChipEls.forEach(function (chip) {
    var key = chip.getAttribute('data-line-toggle');
    var lineEl = null;
    if (linesGroup) {
      var cands = linesGroup.querySelectorAll('.atlas-line');
      for (var i = 0; i < cands.length; i++) {
        if (cands[i].getAttribute('data-line-key') === key) {
          lineEl = cands[i];
          break;
        }
      }
    }
    function setPressed(on) {
      chip.setAttribute('aria-pressed', on ? 'true' : 'false');
      if (lineEl) lineEl.classList.toggle('is-off', !on);
    }
    function hot(on) {
      if (!linesGroup || !lineEl) return;
      if (on && lineEl.classList.contains('is-off')) return;
      linesGroup.classList.toggle('has-hot', on);
      lineEl.classList.toggle('is-hot', on);
    }
    chip.addEventListener('click', function () {
      setPressed(chip.getAttribute('aria-pressed') !== 'true');
      if (chip.getAttribute('aria-pressed') === 'false') hot(false);
    });
    chip.addEventListener('mouseenter', function () {
      hot(true);
    });
    chip.addEventListener('mouseleave', function () {
      hot(false);
    });
    chip.addEventListener('focus', function () {
      hot(true);
    });
    chip.addEventListener('blur', function () {
      hot(false);
    });
  });

  // 点亮轨迹开关
  var trailChip = document.querySelector('[data-trail-toggle]');
  if (trailChip && trailPath) {
    trailChip.addEventListener('click', function () {
      var on = trailChip.getAttribute('aria-pressed') !== 'true';
      trailChip.setAttribute('aria-pressed', on ? 'true' : 'false');
      trailPath.classList.toggle('is-off', !on);
    });
  }

  // ---------- 移动端缩放 ----------
  var zoomWrap = $('atlas-zoom');
  if (zoomWrap && svg) {
    var zoomSteps = [820, 1080, 1400];
    var zoomIdx = 0;
    var zoomBtns = zoomWrap.querySelectorAll('button[data-zoom]');
    function applyZoom() {
      if (zoomIdx === 0) {
        svg.style.width = '';
        svg.style.minWidth = '';
      } else {
        svg.style.width = zoomSteps[zoomIdx] + 'px';
        svg.style.minWidth = zoomSteps[zoomIdx] + 'px';
      }
      zoomBtns.forEach(function (b) {
        var act = b.getAttribute('data-zoom');
        if (act === 'in') b.disabled = zoomIdx >= zoomSteps.length - 1;
        if (act === 'out') b.disabled = zoomIdx <= 0;
      });
    }
    zoomWrap.addEventListener('click', function (ev) {
      var btn = ev.target && ev.target.closest ? ev.target.closest('button[data-zoom]') : null;
      if (!btn) return;
      var act = btn.getAttribute('data-zoom');
      var sc = $('atlas-map-scroll');
      var ratio = sc && sc.scrollWidth > 0 ? (sc.scrollLeft + sc.clientWidth / 2) / sc.scrollWidth : 0.5;
      if (act === 'in') zoomIdx = Math.min(zoomSteps.length - 1, zoomIdx + 1);
      else if (act === 'out') zoomIdx = Math.max(0, zoomIdx - 1);
      else zoomIdx = 0;
      applyZoom();
      if (sc) sc.scrollLeft = Math.max(0, ratio * sc.scrollWidth - sc.clientWidth / 2);
    });
    if (window.matchMedia) {
      var mq = window.matchMedia('(max-width: 760px)');
      var onMq = function () {
        if (!mq.matches && zoomIdx !== 0) {
          zoomIdx = 0;
          applyZoom();
        }
      };
      if (mq.addEventListener) mq.addEventListener('change', onMq);
      else if (mq.addListener) mq.addListener(onMq);
    }
  }

  // ---------- 初始化 ----------
  animateCounts();
  syncChips();
  applyFilters();
  // 移动端：初始把星图横向滚动到中部（保定市区星点最密集处）
  var scInit = $('atlas-map-scroll');
  if (scInit && window.matchMedia && window.matchMedia('(max-width: 760px)').matches) {
    scInit.scrollLeft = Math.max(0, (scInit.scrollWidth - scInit.clientWidth) / 2);
  }
})();
