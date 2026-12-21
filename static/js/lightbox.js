/* 照片灯箱：点详情页的实拍照片，在当前页放大查看，不跳走、不留新标签
 * 关闭方式：点遮罩、点右上角 ×、按 Esc
 * 键盘可访问：照片本身可 Tab 聚焦、Enter/空格打开；打开后焦点进关闭按钮，
 * Tab 不会跑出弹窗；关闭后焦点回到原来那张照片。
 */
(function () {
  'use strict';

  var box = null;
  var lastFocus = null;
  var hideTimer = null;

  function build() {
    box = document.createElement('div');
    box.className = 'lb';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-label', '照片查看');
    box.setAttribute('aria-hidden', 'true');
    box.innerHTML =
      '<button class="lb__x" type="button" aria-label="关闭照片查看">×</button>' +
      '<figure class="lb__fig">' +
        '<img alt="">' +
        '<figcaption></figcaption>' +
      '</figure>';
    document.body.appendChild(box);
    box.addEventListener('click', function (e) {
      if (e.target === box || (e.target.closest && e.target.closest('.lb__x'))) close();
    });
    document.addEventListener('keydown', function (e) {
      if (!box || !box.classList.contains('is-on')) return;
      if (e.key === 'Escape' || e.key === 'Esc') { e.preventDefault(); close(); return; }
      if (e.key !== 'Tab') return;
      /* 弹窗里只有关闭按钮可聚焦，Tab / Shift+Tab 都留在弹窗内 */
      var focusables = box.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])');
      if (!focusables.length) return;
      var first = focusables[0];
      var last = focusables[focusables.length - 1];
      if (e.shiftKey) {
        if (document.activeElement === first || !box.contains(document.activeElement)) {
          e.preventDefault(); last.focus();
        }
      } else if (document.activeElement === last || !box.contains(document.activeElement)) {
        e.preventDefault(); first.focus();
      }
    });
  }

  function open(src, caption, trigger) {
    if (!box) build();
    clearTimeout(hideTimer);
    lastFocus = trigger || document.activeElement;
    var img = box.querySelector('img');
    img.src = src;
    img.alt = caption || '实拍照片';
    box.querySelector('figcaption').textContent = caption || '';
    box.setAttribute('aria-hidden', 'false');
    /* 先强制一次样式计算，保证首次打开也有淡入 / 上浮过渡 */
    void box.offsetWidth;
    box.classList.add('is-on');
    document.body.style.overflow = 'hidden';
    box.querySelector('.lb__x').focus();
  }

  function close() {
    if (!box || !box.classList.contains('is-on')) return;
    box.classList.remove('is-on');
    box.setAttribute('aria-hidden', 'true');
    /* 淡出 .28s 结束后再撤掉图片地址，避免关闭瞬间画面闪空 */
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () {
      if (!box || box.classList.contains('is-on')) return;
      box.querySelector('img').removeAttribute('src');
    }, 320);
    document.body.style.overflow = '';
    if (lastFocus && typeof lastFocus.focus === 'function') lastFocus.focus();
    lastFocus = null;
  }

  function bindTrigger(img) {
    if (!img.hasAttribute('tabindex')) img.setAttribute('tabindex', '0');
    img.setAttribute('role', 'button');
    var caption = img.getAttribute('data-lb-caption') || img.alt || '';
    if (caption && !img.getAttribute('aria-label')) img.setAttribute('aria-label', '查看大图：' + caption);
    img.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
        e.preventDefault();
        open(img.getAttribute('data-lb') || img.src, caption, img);
      }
    });
  }

  document.addEventListener('click', function (e) {
    var img = e.target.closest ? e.target.closest('img[data-lb]') : null;
    if (!img) return;
    e.preventDefault();
    open(img.getAttribute('data-lb') || img.src, img.getAttribute('data-lb-caption') || img.alt, img);
  });

  function init() {
    var imgs = document.querySelectorAll('img[data-lb]');
    for (var i = 0; i < imgs.length; i++) bindTrigger(imgs[i]);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
