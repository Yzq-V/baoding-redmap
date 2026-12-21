/* 地图页移动端筛选面板折叠（不依赖模板结构改动）
 * ≤900px 时默认把左侧筛选面板收成一行摘要（「N 处 · 县区/级别」+「筛选 ▾」按钮），
 * 让地图直接出现在首屏；桌面宽度下隐藏摘要栏、面板保持展开。
 * 无 JS 时面板照常展开，不影响使用。
 */
(function () {
  'use strict';

  var panel = document.getElementById('panel');
  var page = document.querySelector('.map-page');
  if (!panel || !page) return;

  var mq = window.matchMedia('(max-width: 900px)');
  var countEl = document.getElementById('stat-count');
  var hintEl = document.getElementById('stat-hint');
  var filters = panel.querySelector('.map-panel__filters');
  if (filters && !filters.id) filters.id = 'map-panel-filters';

  var bar = document.createElement('div');
  bar.className = 'map-panel__bar';
  bar.innerHTML =
    '<span class="map-panel__summary" id="map-panel-summary"></span>' +
    '<button class="map-panel__toggle" type="button" aria-expanded="true" aria-controls="map-panel-filters">' +
      '<span class="map-panel__toggle-label">收起</span>' +
      '<span class="map-panel__toggle-caret" aria-hidden="true">▴</span>' +
    '</button>';
  panel.insertBefore(bar, panel.firstChild);

  var summary = bar.querySelector('.map-panel__summary');
  var toggle = bar.querySelector('.map-panel__toggle');
  var toggleLabel = bar.querySelector('.map-panel__toggle-label');
  var toggleCaret = bar.querySelector('.map-panel__toggle-caret');

  function refreshSummary() {
    var c = countEl ? countEl.textContent.trim() : '';
    var h = hintEl ? hintEl.textContent.trim() : '';
    var text = '';
    if (c) text = c + ' 处已定位';
    if (h) text += (text ? ' · ' : '') + h;
    summary.textContent = text || '文物分布';
  }

  function setCollapsed(collapsed) {
    panel.classList.toggle('is-collapsed', collapsed);
    page.classList.toggle('is-panel-collapsed', collapsed);
    toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    toggleLabel.textContent = collapsed ? '筛选' : '收起';
    toggleCaret.textContent = collapsed ? '▾' : '▴';
    toggle.setAttribute('aria-label', collapsed ? '展开筛选条件' : '收起筛选条件');
  }

  toggle.addEventListener('click', function () {
    panel.setAttribute('data-touched', '1');
    setCollapsed(!panel.classList.contains('is-collapsed'));
  });

  function applyMq() {
    if (mq.matches) {
      /* 移动端默认收起；用户手动展开后在同宽度内保持展开 */
      if (!panel.hasAttribute('data-touched')) setCollapsed(true);
    } else {
      setCollapsed(false);
      panel.removeAttribute('data-touched');
    }
  }

  if (mq.addEventListener) mq.addEventListener('change', applyMq);
  else if (mq.addListener) mq.addListener(applyMq);

  if (countEl || hintEl) {
    if (window.MutationObserver) {
      var mo = new MutationObserver(refreshSummary);
      if (countEl) mo.observe(countEl, { childList: true, characterData: true, subtree: true });
      if (hintEl) mo.observe(hintEl, { childList: true, characterData: true, subtree: true });
    }
  }

  refreshSummary();
  applyMq();
})();
