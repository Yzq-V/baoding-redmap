/* 页面跳转与表单提交的即时反馈
 * 1. 点站内链接立刻出现顶部进度条，避免"点了没反应"的错觉
 * 2. POST 表单提交后按钮进入处理中状态，防止重复提交
 * 3. 从 bfcache 返回时复位，避免进度条或按钮停在中间态
 */
(function () {
  'use strict';

  var bar = document.createElement('div');
  bar.className = 'loadbar';
  bar.setAttribute('aria-hidden', 'true');
  document.body.appendChild(bar);

  var timer = null;

  function start() {
    clearTimeout(timer);
    bar.classList.remove('is-done');
    // 强制回流，保证连续两次跳转时动画能重新播放
    void bar.offsetWidth;
    bar.classList.add('is-on');
  }

  function done() {
    bar.classList.remove('is-on');
    bar.classList.add('is-done');
    timer = setTimeout(function () {
      bar.classList.remove('is-done');
    }, 400);
  }

  function reset() {
    clearTimeout(timer);
    bar.classList.remove('is-on', 'is-done');
    var forms = document.querySelectorAll('form[data-submitting]');
    for (var j = 0; j < forms.length; j++) forms[j].removeAttribute('data-submitting');
    var btns = document.querySelectorAll('[data-busy]');
    for (var i = 0; i < btns.length; i++) {
      if (btns[i].hasAttribute('data-label')) {
        btns[i].disabled = false;
        btns[i].textContent = btns[i].getAttribute('data-label');
      }
      btns[i].removeAttribute('data-busy');
      btns[i].removeAttribute('aria-disabled');
    }
  }

  document.addEventListener('click', function (e) {
    var a = e.target.closest ? e.target.closest('a') : null;
    if (!a) return;
    if (a.target === '_blank' || a.hasAttribute('download')) return;
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    var href = a.getAttribute('href') || '';
    if (!href || href.charAt(0) === '#' || href.indexOf('javascript:') === 0) return;
    if (a.host && a.host !== location.host) return;
    start();
  }, true);

  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f || (f.method || '').toLowerCase() !== 'post') return;
    if (f.hasAttribute('data-nolock')) return;
    /* 同一次提交里第二次触发（连点/回车重复）直接拦住 */
    if (f.getAttribute('data-submitting') === '1') { e.preventDefault(); return; }
    var btn = e.submitter || f.querySelector('button[type="submit"], input[type="submit"]');
    if (!btn || btn.disabled) return;
    f.setAttribute('data-submitting', '1');
    /* 带 name 的提交按钮（如「通过 / 驳回」）改文字或禁用都会丢掉它的 name=value，
       只加忙碌标记、由上面的 data-submitting 防重复；只有无 name 的按钮才改字并禁用。 */
    if (btn.tagName === 'BUTTON' && !btn.name) {
      btn.setAttribute('data-label', btn.textContent);
      btn.setAttribute('data-busy', '1');
      btn.disabled = true;
      btn.textContent = '处理中…';
    } else {
      btn.setAttribute('data-busy', '1');
      btn.setAttribute('aria-disabled', 'true');
    }
    start();
  }, true);

  window.addEventListener('pageshow', function (e) {
    if (e.persisted) reset();
    else done();
  });
  window.addEventListener('load', done);

  /* 移动端导航单行横向滚动时，右侧加渐隐提示（CSS 用 .is-scrollable 控制），
     滚到最右端后取消，避免让人以为还有内容没看到。 */
  (function () {
    var links = document.querySelector('.nav__links');
    if (!links) return;
    function update() {
      var max = links.scrollWidth - links.clientWidth;
      var scrollable = max > 2;
      links.classList.toggle('is-scrollable', scrollable);
      links.classList.toggle('is-at-end', scrollable && links.scrollLeft >= max - 2);
    }
    links.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update, { passive: true });
    update();
    window.addEventListener('load', update);
  })();
})();
