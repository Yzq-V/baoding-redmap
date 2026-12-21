/* a11y.js —— 跨模板的无障碍补丁
 * 只读页面结构、在运行时补齐缺失的语义属性（不改模板文件）：
 * - 筛选 chips 的 × 链接补 aria-label
 * - 分页 / 面包屑导航补 aria-label，当前页补 aria-current
 * - 地图容器补 region 角色与名称
 * - 新窗口链接补 rel="noopener"
 */
(function () {
  'use strict';

  function patch() {
    /* 1. 筛选 chips：移除按钮读屏时不能只念“×” */
    var chips = document.querySelectorAll('.chip');
    for (var i = 0; i < chips.length; i++) {
      var chip = chips[i];
      var label = (chip.textContent || '').replace(/×/g, '').trim();
      var links = chip.querySelectorAll('a');
      for (var j = 0; j < links.length; j++) {
        if (!links[j].getAttribute('aria-label')) {
          links[j].setAttribute('aria-label', '移除筛选：' + label);
        }
      }
    }

    /* 2. 分页 */
    var pagers = document.querySelectorAll('.pager');
    for (var k = 0; k < pagers.length; k++) {
      var pager = pagers[k];
      if (pager.tagName === 'NAV' && !pager.getAttribute('aria-label')) {
        pager.setAttribute('aria-label', '分页导航');
      }
      var cur = pager.querySelector('.is-current');
      if (cur) cur.setAttribute('aria-current', 'page');
    }

    /* 3. 面包屑 */
    var crumbs = document.querySelectorAll('nav.crumb');
    for (var m = 0; m < crumbs.length; m++) {
      if (!crumbs[m].getAttribute('aria-label')) crumbs[m].setAttribute('aria-label', '面包屑导航');
    }

    /* 4. 地图容器 */
    var map = document.getElementById('map');
    if (map && !map.getAttribute('aria-label')) {
      map.setAttribute('role', 'region');
      map.setAttribute('aria-label', '保定红色足迹分布地图');
    }

    /* 5. 新窗口链接 */
    var blanks = document.querySelectorAll('a[target="_blank"]');
    for (var n = 0; n < blanks.length; n++) {
      var a = blanks[n];
      var rel = a.getAttribute('rel') || '';
      if (rel.indexOf('noopener') === -1) {
        a.setAttribute('rel', (rel + ' noopener').trim());
      }
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', patch);
  else patch();
})();
