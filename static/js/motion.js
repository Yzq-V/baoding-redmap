/* ============================================================
   motion.js —— 通用动效（第二轮：交错入场 / 数字滚动 / 线条描绘 /
   滚动进度 / 顶栏阴影 / 视差 / 徽章弹出 / 页面淡出）
   渐进增强约定：
   - 内容默认可见（见 tokens.css / home.css / site.css）；
   - base.html 的 <head> 里给 <html> 加了 js-motion 才启用隐藏与动画；
   - 本脚本执行成功会置 window.__motionInit = true，
     加载失败时 base.html 的兜底脚本会撤掉 js-motion，内容恢复可见。
   动效只用 transform / opacity / textContent，不动布局属性。
   ============================================================ */
(function () {
  'use strict';

  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var hasIO = 'IntersectionObserver' in window;
  var doc = document;

  function safe(fn) {
    try { fn(); } catch (e) { /* 单个动效失败不影响其余功能与内容可见 */ }
  }

  function clamp(n, a, b) { return Math.max(a, Math.min(b, n)); }

  /* ---------- 1. 首屏标题落定 + 荧光笔触发 ---------- */
  function initHero() {
    var title = doc.querySelector('.hero-title');
    var lead = doc.querySelector('.hero__lead');
    function highlight() { if (lead) lead.classList.add('is-highlighted'); }
    if (!title) { if (reduced) highlight(); return; }
    var spans = title.querySelectorAll('.line > span');
    function settle() {
      title.classList.add('is-settled');
      if (lead) setTimeout(highlight, reduced ? 0 : 120);
    }
    if (reduced || !spans.length) { settle(); return; }
    var done = false;
    var last = spans[spans.length - 1];
    last.addEventListener('animationend', function () { done = true; settle(); });
    setTimeout(function () { if (!done) settle(); }, 1200);
  }

  /* ---------- 2. reveal：进入视口上浮淡入 + 同组交错 ---------- */
  function initReveal() {
    var items = doc.querySelectorAll('.reveal');
    var grids = doc.querySelectorAll('.stats-grid');

    function drawStats() {
      for (var i = 0; i < grids.length; i++) grids[i].classList.add('is-drawn');
    }

    if (!items.length) { drawStats(); return; }

    function staggerInfo(el) {
      var box = el.closest ? el.closest('[data-stagger], .stats-grid, .entries-grid') : null;
      if (!box) return null;
      var step = parseInt(box.getAttribute('data-stagger') || '70', 10) || 70;
      var kids = box.children;
      var idx = 0;
      for (var i = 0; i < kids.length; i++) {
        if (kids[i] === el) break;
        if (kids[i].classList && kids[i].classList.contains('reveal')) idx++;
      }
      return { step: step, index: clamp(idx, 0, 5) };
    }

    function show(el, delay) {
      setTimeout(function () {
        el.classList.add('in', 'is-in');
        if (el.closest && el.closest('.stats-grid')) drawStats();
        /* 过渡 520ms 结束后落定，避免截图/切后台时停在中间态 */
        setTimeout(function () { el.classList.add('is-settled'); }, 700);
      }, delay || 0);
    }

    if (reduced || !hasIO) {
      items.forEach(function (el) { el.classList.add('in', 'is-in', 'is-settled'); });
      drawStats();
      return;
    }

    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var el = entry.target;
        var st = staggerInfo(el);
        var delay = parseInt(el.dataset.delay || '0', 10) || 0;
        if (st) {
          delay = st.index * st.step;
          el.style.setProperty('--i', String(st.index));
        }
        show(el, delay);
        io.unobserve(el);
      });
    }, { threshold: 0.08, rootMargin: '0px 0px -2% 0px' });

    items.forEach(function (el) { io.observe(el); });

    /* 兜底：统计条 1.5s 内一定落定 */
    setTimeout(drawStats, 1500);
  }

  /* ---------- 3. 数字滚动：四次缓出 + 落定回弹 + 千分位 ---------- */
  function initCount() {
    var nums = doc.querySelectorAll('[data-count]');
    if (!nums.length) return;

    function fmt(n) {
      return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }

    function run(el) {
      if (el.dataset.counted === '1') return;
      var target = parseInt(el.dataset.count, 10);
      if (isNaN(target)) return;
      el.dataset.counted = '1';
      if (reduced) { el.textContent = fmt(target); return; }

      var start = performance.now();
      var dur = 900;
      var finished = false;
      function finish() {
        if (finished) return;
        finished = true;
        el.textContent = fmt(target);
        el.classList.add('is-landed');
      }
      function tick(now) {
        if (finished) return;
        var p = Math.min((now - start) / dur, 1);
        var eased = 1 - Math.pow(1 - p, 4);
        el.textContent = fmt(Math.round(target * eased));
        if (p < 1) requestAnimationFrame(tick);
        else finish();
      }
      el.textContent = '0';
      requestAnimationFrame(tick);
      /* 兜底：标签页切到后台 / rAF 被节流时，超时直接写终值 */
      setTimeout(finish, dur + 500);
    }

    if (reduced || !hasIO) return;

    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        run(entry.target);
        io.unobserve(entry.target);
      });
    }, { threshold: 0.4 });
    nums.forEach(function (el) { io.observe(el); });
  }

  /* ---------- 4. 线条描绘：时间轴竖线 + 节点圆点 ---------- */
  function initDraw() {
    var timelines = doc.querySelectorAll('.timeline');
    if (!timelines.length) return;

    function draw(tl) { tl.classList.add('is-drawn'); }

    for (var i = 0; i < timelines.length; i++) {
      var dots = timelines[i].querySelectorAll('.tl-item');
      for (var j = 0; j < dots.length; j++) {
        dots[j].style.setProperty('--i', String(clamp(j, 0, 5)));
      }
    }

    if (reduced || !hasIO) {
      timelines.forEach(draw);
      return;
    }

    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        draw(entry.target);
        io.unobserve(entry.target);
      });
    }, { threshold: 0.05 });
    timelines.forEach(function (tl) { io.observe(tl); });
    setTimeout(function () { timelines.forEach(draw); }, 1500);
  }

  /* ---------- 5. 顶栏滚动阴影 ---------- */
  function initNavScroll() {
    var nav = doc.querySelector('.nav');
    if (!nav) return;
    var ticking = false;
    function update() {
      ticking = false;
      if (window.scrollY > 8) nav.classList.add('is-scrolled');
      else nav.classList.remove('is-scrolled');
    }
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(update);
    }, { passive: true });
    update();
  }

  /* ---------- 6. 长页滚动进度条（时间线 / 文物详情 / 线路详情） ---------- */
  function initScrollProgress() {
    if (reduced) return;
    var path = location.pathname;
    var isLong = path === '/route/timeline' ||
      path.indexOf('/browse/site/') === 0 ||
      path.indexOf('/browse/museum/') === 0 ||
      (path.indexOf('/route/') === 0 && path !== '/route/' && path !== '/route/passport' && path !== '/route/timeline');
    if (!isLong) return;

    var bar = doc.createElement('div');
    bar.className = 'scroll-progress';
    bar.setAttribute('aria-hidden', 'true');
    bar.appendChild(doc.createElement('i'));
    doc.body.appendChild(bar);
    var fill = bar.firstChild;

    var ticking = false;
    function update() {
      ticking = false;
      var max = doc.documentElement.scrollHeight - window.innerHeight;
      var p = max > 0 ? clamp(window.scrollY / max, 0, 1) : 0;
      fill.style.transform = 'scaleX(' + p.toFixed(4) + ')';
    }
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(update);
    }, { passive: true });
    window.addEventListener('resize', update, { passive: true });
    update();
  }

  /* ---------- 7. 首页 hero 轻微视差（仅桌面精确指针） ---------- */
  function initHeroParallax() {
    var hero = doc.querySelector('.hero');
    if (!hero || reduced) return;
    var fine = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    if (!fine || window.innerWidth < 900) return;

    var ticking = false;
    function update() {
      ticking = false;
      var h = hero.offsetHeight || 1;
      var py = clamp(window.scrollY * 0.12, 0, Math.min(40, h * 0.3));
      hero.style.setProperty('--hero-py', py.toFixed(2));
    }
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(update);
    }, { passive: true });
    update();
  }

  /* ---------- 8. 浏览列表进入：前 12 项依次淡入 ---------- */
  function initListEnter() {
    if (reduced) return;
    var lists = doc.querySelectorAll('.relic-list');
    for (var i = 0; i < lists.length; i++) {
      var list = lists[i];
      var rows = list.children;
      var n = 0;
      for (var j = 0; j < rows.length && n < 12; j++) {
        if (rows[j].classList && rows[j].classList.contains('relic')) {
          rows[j].style.setProperty('--i', String(n));
          n++;
        }
      }
      if (!n) continue;
      list.classList.add('is-entering');
      (function (l) {
        setTimeout(function () { l.classList.remove('is-entering'); }, 900);
      })(list);
    }
  }

  /* ---------- 9. 红色护照已盖章印章弹出 ---------- */
  function initSealPop() {
    var items = doc.querySelectorAll('.pp-item.is-stamped');
    if (!items.length || reduced) return;
    function pop(el) { el.classList.add('is-popped'); }
    if (!hasIO) { items.forEach(pop); return; }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        pop(entry.target);
        io.unobserve(entry.target);
      });
    }, { threshold: 0.25 });
    items.forEach(function (el, i) {
      el.style.setProperty('--i', String(clamp(i, 0, 5)));
      io.observe(el);
    });
    setTimeout(function () { items.forEach(pop); }, 1500);
  }

  /* ---------- 10. 站内链接点击：页面轻量淡出（≤0.2s） ---------- */
  function initPageFade() {
    var timer = null;
    function reset() {
      clearTimeout(timer);
      doc.body.classList.remove('is-leaving');
    }
    doc.addEventListener('click', function (e) {
      if (e.defaultPrevented || e.button !== 0) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
      if (!a) return;
      if (a.target && a.target !== '_self') return;
      if (a.hasAttribute('download')) return;
      if (a.protocol !== 'http:' && a.protocol !== 'https:') return;
      if (a.host !== location.host) return;
      var href = a.getAttribute('href') || '';
      if (!href || href.charAt(0) === '#') return;
      var cur = location.pathname + location.search;
      var dest = a.pathname + a.search;
      if (dest === cur && !a.hash) return;
      doc.body.classList.add('is-leaving');
      clearTimeout(timer);
      timer = setTimeout(reset, 1000);
    });
    window.addEventListener('pageshow', reset);
  }

  doc.addEventListener('DOMContentLoaded', function () {
    window.__motionInit = true;
    safe(initHero);
    safe(initReveal);
    safe(initCount);
    safe(initDraw);
    safe(initNavScroll);
    safe(initScrollProgress);
    safe(initHeroParallax);
    safe(initListEnter);
    safe(initSealPop);
    safe(initPageFade);
  });
})();
