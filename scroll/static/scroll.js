/* ============================================================
   红迹长卷（/scroll/）· scroll.js
   渐进增强：
     1. 顶部全站阅读进度条（.scroll-progress > i）
     2. 右侧年份刻度高亮当前章（桌面固定 / 窄屏吸顶横向条）
     3. 章节与事件卡片的入场动画（IntersectionObserver）
     4. ?year= 锚点定位（模板已渲染 .sc-chapter.is-focus）
   无 JS、脚本报错或 prefers-reduced-motion 时，全部内容保持可见可读；
   隐藏初始态只在 html.sc-js 生效，而 sc-js 仅在 IO 可用且未开启减弱动效时添加。
   ============================================================ */
(function () {
  'use strict';

  var page = document.querySelector('.scroll-page');
  if (!page) return;

  var reduce = false;
  try {
    reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch (e) {
    reduce = false;
  }
  var hasIO = typeof window.IntersectionObserver === 'function';

  var docEl = document.documentElement;
  var chapters = Array.prototype.slice.call(page.querySelectorAll('.sc-chapter'));
  var rail = page.querySelector('.sc-rail');
  var railList = rail ? rail.querySelector('.sc-rail__list') : null;
  var railNow = page.querySelector('#scRailNow');
  var railLinks = {};
  Array.prototype.forEach.call(page.querySelectorAll('.sc-rail__link'), function (a) {
    var y = a.getAttribute('data-year');
    if (y) railLinks[y] = a;
  });

  /* ---------------- 1. 顶部阅读进度条 ---------------- */
  var bar = page.querySelector('#scrollBar');

  function updateProgress() {
    if (!bar || reduce) return;
    var max = docEl.scrollHeight - window.innerHeight;
    var y = window.pageYOffset || docEl.scrollTop || 0;
    var p = max > 0 ? Math.min(Math.max(y / max, 0), 1) : 0;
    bar.style.transform = 'scaleX(' + p.toFixed(4) + ')';
  }

  /* ---------------- 2. 当前章高亮 ---------------- */
  var activeYear = null;

  function revealRailLink(link) {
    if (!railList || window.innerWidth >= 1280) return;
    if (railList.scrollWidth <= railList.clientWidth + 1) return;
    var lr = link.getBoundingClientRect();
    var cr = railList.getBoundingClientRect();
    if (lr.left >= cr.left + 8 && lr.right <= cr.right - 8) return;
    var left = railList.scrollLeft + (lr.left - cr.left) - (cr.width - lr.width) / 2;
    if (reduce || typeof railList.scrollTo !== 'function') {
      railList.scrollLeft = left;
    } else {
      try {
        railList.scrollTo({ left: left, behavior: 'smooth' });
      } catch (e) {
        railList.scrollLeft = left;
      }
    }
  }

  function updateActive() {
    if (!chapters.length) return;
    var nav = document.querySelector('.nav');
    var navH = nav ? nav.offsetHeight : 0;
    var railH = (window.innerWidth < 1280 && rail) ? rail.offsetHeight : 0;
    var line = navH + railH + 48;
    var year = chapters[0].getAttribute('data-year');
    var atBottom = window.innerHeight + (window.pageYOffset || 0) >= docEl.scrollHeight - 2;

    if (atBottom) {
      year = chapters[chapters.length - 1].getAttribute('data-year');
    } else {
      for (var i = 0; i < chapters.length; i++) {
        if (chapters[i].getBoundingClientRect().top <= line) {
          year = chapters[i].getAttribute('data-year');
        } else {
          break;
        }
      }
    }
    if (year === activeYear) return;
    activeYear = year;

    Object.keys(railLinks).forEach(function (y) {
      var link = railLinks[y];
      var on = y === year;
      link.classList.toggle('is-active', on);
      if (on) {
        link.setAttribute('aria-current', 'location');
        revealRailLink(link);
      } else if (link.hasAttribute('aria-current')) {
        link.removeAttribute('aria-current');
      }
    });
    if (railNow) railNow.textContent = year;
  }

  /* ---------------- 3. 入场动画 ---------------- */
  var revealEls = Array.prototype.slice.call(page.querySelectorAll('.sc-anim'));

  if (!reduce && hasIO && revealEls.length) {
    docEl.classList.add('sc-js');

    // 同章内错开出场：章头 0ms，事件依次 70ms 递增（最多 210ms）
    revealEls.forEach(function (el) {
      var chapter = el.closest ? el.closest('.sc-chapter') : null;
      var delay = 0;
      if (chapter) {
        var sibs = Array.prototype.slice.call(chapter.querySelectorAll('.sc-anim'));
        var idx = sibs.indexOf(el);
        if (idx > 0) delay = Math.min(idx, 3) * 70;
      }
      el.setAttribute('data-sc-delay', String(delay));
    });

    var io = new IntersectionObserver(function (entries, obs) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var el = entry.target;
        var d = parseInt(el.getAttribute('data-sc-delay') || '0', 10) || 0;
        el.style.transitionDelay = d + 'ms';
        el.classList.add('is-in');
        obs.unobserve(el);
        window.setTimeout(function () {
          el.style.transitionDelay = '';
        }, 760 + d);
      });
    }, { rootMargin: '0px 0px -6% 0px', threshold: 0.08 });

    revealEls.forEach(function (el) {
      io.observe(el);
    });

    // 兜底：无论 IO 是否正常回调，3 秒后所有内容都必须可见
    window.setTimeout(function () {
      revealEls.forEach(function (el) {
        if (!el.classList.contains('is-in')) el.classList.add('is-in');
      });
    }, 3000);
  }

  /* ---------------- 4. ?year= 锚点定位 ---------------- */
  var focus = page.querySelector('.sc-chapter.is-focus');
  if (focus) {
    try {
      if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual';
    } catch (e) { /* 忽略 */ }
    var jumpToFocus = function () {
      try {
        focus.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
      } catch (e) {
        var top = focus.getBoundingClientRect().top + (window.pageYOffset || 0) - 100;
        window.scrollTo(0, Math.max(top, 0));
      }
    };
    if (typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(function () {
        window.requestAnimationFrame(jumpToFocus);
      });
    } else {
      window.setTimeout(jumpToFocus, 30);
    }
  }

  /* ---------------- 5. 滚动监听（rAF 节流） ---------------- */
  var ticking = false;
  function onScroll() {
    if (ticking) return;
    ticking = true;
    var run = function () {
      ticking = false;
      updateProgress();
      updateActive();
    };
    if (typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(run);
    } else {
      run();
    }
  }

  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  window.addEventListener('load', onScroll);

  updateProgress();
  updateActive();
})();
