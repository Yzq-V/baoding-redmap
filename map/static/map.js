/* 地图页交互：加载标记、筛选、弹窗。数据全部来自 /map/markers，页面里不写死任何文物。 */
(function () {
  'use strict';

  var cfg = window.MAP_CONFIG || {};
  var map = L.map('map', {
    center: cfg.center,
    zoom: cfg.zoom,
    zoomControl: true,
    scrollWheelZoom: true,
    attributionControl: true
  });

  // 高德底图（GCJ-02），与采集坐标同一坐标系，不偏移
  L.tileLayer('https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}', {
    subdomains: ['1', '2', '3', '4'],
    maxZoom: 18,
    attribution: '底图 &copy; 高德地图'
  }).addTo(map);

  var cluster = L.markerClusterGroup({
    maxClusterRadius: 46,
    spiderfyOnMaxZoom: true,
    showCoverageOnHover: false,
    disableClusteringAtZoom: 13
  });
  map.addLayer(cluster);

  var els = {
    q: document.getElementById('f-q'),
    county: document.getElementById('f-county'),
    level: document.getElementById('f-level'),
    cat: document.getElementById('f-cat'),
    precise: document.getElementById('f-precise'),
    visited: document.getElementById('f-visited'),
    apply: document.getElementById('f-apply'),
    reset: document.getElementById('f-reset'),
    count: document.getElementById('stat-count'),
    hint: document.getElementById('stat-hint'),
    locate: document.getElementById('btn-locate')
  };

  // 从其他页面联动带过来的初始参数：初始筛选由服务端渲染进控件，这里只处理「定位到某处文物」
  var initial = cfg.initial || {};
  var pendingSiteId = initial.site_id ? Number(initial.site_id) : null;
  var markersById = {};

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function iconFor(item) {
    var cls = 'mk';
    if (!item.precise) cls += ' mk--ring';
    if (item.visited) cls += ' mk--visited';
    return L.divIcon({
      className: cls,
      html: '<span class="mk__dot"></span>',
      iconSize: [12, 12],
      iconAnchor: [6, 6],
      popupAnchor: [0, -8]
    });
  }

  function popupHtml(item) {
    var badge = '';
    if (item.levelShort === '全国重点') {
      badge = '<span class="tag tag--solid">全国重点</span>';
    } else if (item.levelShort === '省级') {
      badge = '<span class="tag tag--gold">省级</span>';
    } else if (item.levelShort) {
      badge = '<span class="tag">' + esc(item.levelShort) + '</span>';
    }
    var addr = item.address ? '<p class="mp__addr">' + esc(item.address) + '</p>' : '';
    var src = item.source ? '<p class="mp__src">坐标来源：' + esc(item.source || '') + '</p>' : '';
    var seen = item.visited ? '<span class="tag tag--gold">已去过</span>' : '';
    return '' +
      '<div class="mp">' +
        '<div class="mp__badges">' + badge + seen + '<span class="tag">' + esc(item.category) + '</span></div>' +
        '<h3 class="mp__title">' + esc(item.name) + '</h3>' +
        '<div class="mp__meta">' +
          '<span>' + esc(item.county) + '</span>' +
          '<span>' + esc(item.level) + '</span>' +
          (item.precise ? '<span>精确定位</span>' : '<span>县区级定位</span>') +
        '</div>' +
        addr +
        src +
        '<div class="mp__ops">' +
          '<a class="mp__go" href="' + esc(item.url) + '">查看详情 →</a>' +
          '<a class="mp__go mp__go--muted" href="/footprint/checkin?site_id=' + item.id + '">记一次 →</a>' +
          '<a class="mp__go mp__go--muted" href="/plan/?site_id=' + item.id + '">加入参观计划 →</a>' +
        '</div>' +
      '</div>';
  }

  var reqSeq = 0;

  function load() {
    var params = new URLSearchParams();
    var kw = els.q ? els.q.value.trim() : '';
    if (kw) params.set('q', kw);
    if (els.county.value) params.set('county', els.county.value);
    if (els.level.value) params.set('level', els.level.value);
    if (els.cat.value) params.set('category', els.cat.value);
    if (els.precise && els.precise.checked) params.set('precise', '1');
    if (els.visited && els.visited.checked) params.set('visited', '1');

    var seq = ++reqSeq;
    cluster.clearLayers();
    markersById = {};

    fetch(cfg.markersUrl + (params.toString() ? '?' + params.toString() : ''), {
      credentials: 'include',
      headers: { 'Accept': 'application/json' }
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (seq !== reqSeq) return;              // 丢弃过期响应
        var data = (res && res.data) || {};
        var items = data.items || [];
        var layers = items.map(function (item) {
          var m = L.marker([item.lat, item.lng], { icon: iconFor(item), title: item.name });
          m.bindPopup(popupHtml(item), { maxWidth: 300, minWidth: 220 });
          markersById[item.id] = m;
          return m;
        });
        cluster.addLayers(layers);
        els.count.textContent = items.length;
        els.hint.textContent = describe(items.length);

        // 联动定位：从文物详情页「在地图上看」带 site_id 过来，直接打开该处弹窗
        if (pendingSiteId != null) {
          var target = markersById[pendingSiteId];
          pendingSiteId = null;
          if (target) {
            var ll = target.getLatLng();
            map.setView(ll, 15, { animate: true });
            cluster.zoomToShowLayer(target, function () { target.openPopup(); });
            return;
          }
        }
        if (items.length) {
          map.fitBounds(cluster.getBounds().pad(0.12), { animate: true });
        }
      })
      .catch(function (err) {
        els.hint.textContent = '加载失败';
        console.error('[map] markers 加载失败', err);
      });
  }

  function describe(n) {
    var parts = [];
    var kw = els.q ? els.q.value.trim() : '';
    if (kw) parts.push('“' + kw + '”');
    if (els.county.value) parts.push(els.county.value);
    if (els.level.value) parts.push(els.level.value);
    if (els.cat.value) parts.push(els.cat.value);
    if (els.precise && els.precise.checked) parts.push('精确坐标');
    if (els.visited && els.visited.checked) parts.push('我去过的');
    return parts.length ? parts.join(' · ') : (n ? '保定全域' : '无结果');
  }

  els.apply.addEventListener('click', load);
  els.reset.addEventListener('click', function () {
    if (els.q) els.q.value = '';
    els.county.value = '';
    els.level.value = '';
    els.cat.value = '';
    if (els.precise) els.precise.checked = false;
    if (els.visited) els.visited.checked = false;
    load();
  });
  [els.county, els.level, els.cat, els.precise, els.visited].forEach(function (el) {
    if (el) el.addEventListener('change', load);   // 下拉/勾选一改立刻筛，符合"筛选"直觉
  });
  if (els.q) {
    els.q.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); load(); }
    });
  }
  els.locate.addEventListener('click', function () {
    map.setView(cfg.center, cfg.zoom, { animate: true });
  });

  load();
})();
