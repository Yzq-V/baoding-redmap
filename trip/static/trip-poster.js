/* trip-poster.js —— 参观计划行程海报：零依赖 Canvas 2D 生成 1080×1440 PNG，弹层预览 + 下载
 * 数据来源：页面内嵌 <script type="application/json" id="trip-poster-data">（服务端只读渲染）。
 * 复用 site.css 的 .poster-modal* 弹层样式；不写库、不引第三方库；无 JS 时按钮隐藏、不影响其它功能。
 */
(function () {
  'use strict';

  var btn = document.getElementById('btn-trip-poster');
  var dataEl = document.getElementById('trip-poster-data');
  if (!btn || !dataEl) return;

  var data;
  try {
    data = JSON.parse(dataEl.textContent);
  } catch (e) {
    return;
  }
  var trip = data.trip || {};
  var plan = data.plan || {};
  var days = Array.isArray(plan.days) ? plan.days : [];
  var summary = plan.summary || {};
  var owner = String(trip.owner || '').trim();

  var W = 1080, H = 1440;
  var SERIF = '"Noto Serif SC", "Source Han Serif SC", "Songti SC", "SimSun", "STSong", serif';
  var SANS = '-apple-system, BlinkMacSystemFont, "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei", sans-serif';
  var MONO = '"SF Mono", "Cascadia Mono", Consolas, "Courier New", monospace';

  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
  }
  function todayCompact() {
    var d = new Date();
    return '' + d.getFullYear() + pad2(d.getMonth() + 1) + pad2(d.getDate());
  }
  function safeName(s) {
    return String(s || '').replace(/[\\/:*?"<>|\s]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 24);
  }
  function fitText(ctx, text, maxW) {
    text = String(text == null ? '' : text);
    if (ctx.measureText(text).width <= maxW) return text;
    var t = text;
    while (t.length > 1 && ctx.measureText(t + '…').width > maxW) t = t.slice(0, -1);
    return t + '…';
  }
  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }
  function setSpacing(ctx, v) {
    try { ctx.letterSpacing = v; } catch (e) { /* 旧浏览器忽略 */ }
  }
  function modeLabel(m) { return m === 'walking' ? '步行' : '自驾'; }
  function num(v, d) {
    var n = Number(v);
    return isFinite(n) ? n : (d || 0);
  }

  /* 从 plan.days 里抽出每天可展示的站点（kind === 'stop'） */
  function collect() {
    return days.map(function (d, i) {
      var stops = (Array.isArray(d.stops) ? d.stops : []).map(function (s) {
        return { name: s.name || '', county: s.county || '', arrive: s.arrive || '', leave: s.leave || '' };
      });
      /* 兜底：若 days 没有 stops 字段，从 timeline 里取 stop 行 */
      if (!stops.length && Array.isArray(d.timeline)) {
        d.timeline.forEach(function (r) {
          if (r && r.kind === 'stop') {
            stops.push({ name: r.name || '', county: r.county || '', arrive: r.arrive || '', leave: r.leave || '' });
          }
        });
      }
      var totals = d.totals || {};
      return { day: d.day || (i + 1), stops: stops, totals: totals };
    });
  }

  function drawPoster() {
    var cv = document.createElement('canvas');
    cv.width = W;
    cv.height = H;
    var ctx = cv.getContext('2d');
    if (!ctx) return null;

    /* ---------- 底：深红渐变 + 暗纹斜格 + 左上金光 ---------- */
    var bg = ctx.createLinearGradient(0, 0, 0, H);
    bg.addColorStop(0, '#8C1A1D');
    bg.addColorStop(0.55, '#6B1215');
    bg.addColorStop(1, '#4E0B0D');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    ctx.save();
    ctx.strokeStyle = 'rgba(232,206,121,.055)';
    ctx.lineWidth = 1.5;
    for (var d = -H; d < W + H; d += 54) {
      ctx.beginPath(); ctx.moveTo(d, 0); ctx.lineTo(d + H, H); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(d, 0); ctx.lineTo(d - H, H); ctx.stroke();
    }
    ctx.restore();

    var glow = ctx.createRadialGradient(120, 40, 0, 120, 40, 620);
    glow.addColorStop(0, 'rgba(201,162,39,.16)');
    glow.addColorStop(1, 'rgba(201,162,39,0)');
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, W, H);

    /* ---------- 双线装裱框 ---------- */
    ctx.strokeStyle = 'rgba(232,206,121,.55)';
    ctx.lineWidth = 2;
    ctx.strokeRect(36, 36, W - 72, H - 72);
    ctx.strokeStyle = 'rgba(232,206,121,.26)';
    ctx.lineWidth = 1;
    ctx.strokeRect(48, 48, W - 96, H - 96);

    /* ---------- 页眉 ---------- */
    ctx.fillStyle = '#C9A227';
    ctx.fillRect(84, 84, 54, 54);
    ctx.strokeStyle = 'rgba(42,30,5,.45)';
    ctx.lineWidth = 2;
    ctx.strokeRect(88, 88, 46, 46);
    ctx.fillStyle = '#2A1E05';
    ctx.font = '700 32px ' + SERIF;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('红', 111, 113);

    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = '#E8CE79';
    ctx.font = '700 30px ' + SERIF;
    ctx.fillText('保定红色足迹', 154, 122);

    ctx.textAlign = 'right';
    ctx.fillStyle = 'rgba(232,206,121,.75)';
    ctx.font = '600 15px ' + SANS;
    setSpacing(ctx, '4px');
    ctx.fillText('TRIP PLAN', 924, 114);
    setSpacing(ctx, '1px');
    ctx.fillStyle = 'rgba(243,234,218,.62)';
    ctx.font = '400 17px ' + SANS;
    ctx.fillText('参观计划 · 分天行程', 924, 138);
    setSpacing(ctx, '0px');

    /* 右上角印章「行程」 */
    ctx.save();
    ctx.translate(990, 108);
    ctx.rotate(-6 * Math.PI / 180);
    ctx.fillStyle = 'rgba(201,162,39,.14)';
    ctx.strokeStyle = '#C9A227';
    ctx.lineWidth = 2.5;
    roundRect(ctx, -34, -34, 68, 68, 4);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = '#E8CE79';
    ctx.font = '700 24px ' + SERIF;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('行', 0, -12);
    ctx.fillText('程', 0, 13);
    ctx.restore();

    /* ---------- 标题区 ---------- */
    var y = 168;
    if (owner) {
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillStyle = '#E8CE79';
      ctx.font = '600 22px ' + SANS;
      ctx.fillText(fitText(ctx, '来自 ' + owner + ' 的参观计划', 840), 84, y + 4);
      y += 34;
    }
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = '#FBF6EC';
    ctx.font = '700 64px ' + SERIF;
    var title = fitText(ctx, trip.title || '保定红色足迹 · 参观计划', 840);
    ctx.fillText(title, 84, y + 62);
    y += 62;

    /* 金色标题条 */
    var bar = ctx.createLinearGradient(84, 0, 180, 0);
    bar.addColorStop(0, '#C9A227');
    bar.addColorStop(1, 'rgba(201,162,39,.25)');
    ctx.fillStyle = bar;
    ctx.fillRect(84, y + 18, 96, 5);
    y += 36;

    /* 副题 */
    var sub = [num(trip.days, days.length) + ' 天', trip.pace_label || '', modeLabel(trip.mode)];
    if (trip.start_time && trip.end_time) sub.push('每天 ' + trip.start_time + '–' + trip.end_time);
    if (trip.origin_name) sub.push('从 ' + trip.origin_name + ' 出发');
    ctx.fillStyle = 'rgba(243,234,218,.82)';
    ctx.font = '400 22px ' + SANS;
    ctx.fillText(fitText(ctx, sub.filter(Boolean).join(' · '), 900), 84, y + 30);
    y += 30;

    /* ---------- 数据带 ---------- */
    var totalStops = 0;
    days.forEach(function (d) { totalStops += (Array.isArray(d.stops) ? d.stops.length : 0); });
    var bandY = y + 28;
    var bandH = 108;
    ctx.fillStyle = 'rgba(20,10,9,.26)';
    roundRect(ctx, 84, bandY, 912, bandH, 6);
    ctx.fill();
    ctx.strokeStyle = 'rgba(232,206,121,.38)';
    ctx.lineWidth = 1;
    roundRect(ctx, 84, bandY, 912, bandH, 6);
    ctx.stroke();

    var totalMin = num(summary.total_min, 0);
    var hours = totalMin ? (totalMin / 60).toFixed(1) : '0';
    var cells = [
      { n: String(num(summary.days, days.length)), l: '天' },
      { n: String(num(summary.stops, totalStops)), l: '站文物' },
      { n: String(num(summary.total_km, 0)), l: '公里' },
      { n: hours, l: '小时（含路上）' }
    ];
    var cw = 912 / cells.length;
    cells.forEach(function (c, i) {
      var cx = 84 + cw * i + cw / 2;
      if (i > 0) {
        ctx.strokeStyle = 'rgba(232,206,121,.28)';
        ctx.beginPath();
        ctx.moveTo(84 + cw * i, bandY + 22);
        ctx.lineTo(84 + cw * i, bandY + bandH - 22);
        ctx.stroke();
      }
      ctx.textAlign = 'center';
      ctx.textBaseline = 'alphabetic';
      ctx.fillStyle = '#E8CE79';
      ctx.font = '700 44px ' + SERIF;
      ctx.fillText(c.n, cx, bandY + 58);
      ctx.fillStyle = 'rgba(243,234,218,.68)';
      ctx.font = '400 17px ' + SANS;
      ctx.fillText(c.l, cx, bandY + 86);
    });

    /* ---------- 分天行程 ---------- */
    var listTop = bandY + bandH + 34;
    var listBottom = 1272;
    var avail = listBottom - listTop;
    var dayList = collect();
    var dayCount = dayList.length;
    var headerH = 40;
    var dayGap = 12;
    var fixed = dayCount * headerH + Math.max(0, dayCount - 1) * dayGap;
    var lineH = 44;
    var fontSize = 25;
    var maxStops = totalStops;
    var truncated = 0;
    var extraLine = 0;
    if (totalStops > 0) {
      var per = (avail - fixed) / totalStops;
      if (per < 44) {
        lineH = Math.max(26, Math.floor(per));
        fontSize = lineH >= 36 ? 23 : (lineH >= 30 ? 20 : 18);
      }
      if (lineH < 26 || fixed + totalStops * 26 > avail) {
        /* 放不下：截断，留一行提示 */
        extraLine = 28;
        var fit = Math.max(1, Math.floor((avail - fixed - extraLine) / 26));
        if (fit < totalStops) {
          lineH = 26;
          fontSize = 18;
          maxStops = fit;
          truncated = totalStops - fit;
        }
      }
    }

    ctx.textBaseline = 'alphabetic';
    var cy = listTop;
    var shown = 0;
    if (!dayCount || totalStops === 0) {
      ctx.textAlign = 'left';
      ctx.fillStyle = 'rgba(243,234,218,.7)';
      ctx.font = '400 24px ' + SANS;
      ctx.fillText('这份行程还没有排入站点，去参观计划工作台重新生成一份吧。', 84, cy + 40);
    }
    for (var di = 0; di < dayCount; di++) {
      var day = dayList[di];
      /* 天标题行 */
      ctx.textAlign = 'left';
      ctx.fillStyle = '#E8CE79';
      ctx.font = '700 26px ' + SERIF;
      ctx.fillText('DAY ' + day.day + ' · 第 ' + day.day + ' 天', 84, cy + 27);
      var meta = [];
      meta.push(day.stops.length + ' 站');
      if (day.totals.km != null) meta.push(num(day.totals.km, 0) + ' 公里');
      if (day.totals.min != null) meta.push('约 ' + (num(day.totals.min, 0) / 60).toFixed(1) + ' 小时');
      if (day.totals.end_time) meta.push('预计 ' + day.totals.end_time + ' 结束');
      ctx.textAlign = 'right';
      ctx.fillStyle = 'rgba(243,234,218,.62)';
      ctx.font = '400 17px ' + SANS;
      ctx.fillText(fitText(ctx, meta.join(' · '), 480), 996, cy + 26);
      /* 标题下细线 */
      ctx.strokeStyle = 'rgba(232,206,121,.22)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(84, cy + 37);
      ctx.lineTo(996, cy + 37);
      ctx.stroke();
      cy += headerH;

      if (!day.stops.length) {
        /* 空天：给一行占位说明，避免海报留白 */
        ctx.textAlign = 'left';
        ctx.textBaseline = 'alphabetic';
        ctx.fillStyle = 'rgba(243,234,218,.62)';
        ctx.font = '400 18px ' + SANS;
        ctx.fillText('第 ' + day.day + ' 天未安排站点，可增加天数或调整设置后重新规划。', 116, cy + 26);
        cy += 38 + dayGap;
        continue;
      }

      var stopStartY = cy;
      var drawnHere = 0;
      for (var si = 0; si < day.stops.length; si++) {
        if (shown >= maxStops) break;
        var s = day.stops[si];
        var rowMid = cy + lineH / 2;
        /* 时间线节点 */
        ctx.fillStyle = '#C9A227';
        ctx.beginPath();
        ctx.arc(94, rowMid, 4.5, 0, Math.PI * 2);
        ctx.fill();
        /* 时间 */
        var t = s.arrive ? (s.leave ? s.arrive + '–' + s.leave : s.arrive) : '';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillStyle = 'rgba(232,206,121,.85)';
        ctx.font = '400 16px ' + MONO;
        ctx.fillText(t, 116, rowMid + 1);
        /* 名称 */
        ctx.fillStyle = '#FBF6EC';
        ctx.font = '600 ' + fontSize + 'px ' + SERIF;
        ctx.fillText(fitText(ctx, s.name, 600), 286, rowMid);
        /* 县区 */
        ctx.textAlign = 'right';
        ctx.fillStyle = 'rgba(243,234,218,.58)';
        ctx.font = '400 16px ' + SANS;
        ctx.fillText(fitText(ctx, s.county || '', 120), 996, rowMid + 1);
        ctx.textBaseline = 'alphabetic';
        cy += lineH;
        drawnHere++;
        shown++;
      }
      /* 当天节点竖线（从第一站到最后一站） */
      if (drawnHere > 1) {
        ctx.strokeStyle = 'rgba(201,162,39,.35)';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(94, stopStartY + lineH / 2);
        ctx.lineTo(94, stopStartY + (drawnHere - 0.5) * lineH);
        ctx.stroke();
      }
      if (di < dayCount - 1) cy += dayGap;
      if (shown >= maxStops && di < dayCount - 1 && dayList.slice(di + 1).some(function (x) { return x.stops.length; })) break;
    }
    if (truncated > 0) {
      ctx.textAlign = 'left';
      ctx.textBaseline = 'alphabetic';
      ctx.fillStyle = 'rgba(243,234,218,.66)';
      ctx.font = '400 18px ' + SANS;
      ctx.fillText('… 另有 ' + truncated + ' 站未在此海报展示，详见线上行程。', 84, Math.min(cy + 22, listBottom + 18));
    }

    /* ---------- 页脚 ---------- */
    ctx.strokeStyle = 'rgba(232,206,121,.35)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(84, 1316);
    ctx.lineTo(996, 1316);
    ctx.stroke();

    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = 'rgba(243,234,218,.68)';
    ctx.font = '400 17px ' + SANS;
    ctx.fillText('数据来源：保定红色足迹地图 · 时间按离线距离估算，不估算费用', 84, 1350);
    ctx.fillStyle = 'rgba(243,234,218,.5)';
    ctx.font = '400 15px ' + SANS;
    ctx.fillText('行程仅供参考，不作为文物认定依据 · 出发前请确认开放时间', 84, 1380);

    ctx.textAlign = 'right';
    ctx.fillStyle = 'rgba(232,206,121,.7)';
    ctx.font = '400 15px ' + MONO;
    ctx.fillText(today(), 996, 1380);

    return cv;
  }

  /* ---------- 弹层预览（复用 site.css .poster-modal*） ---------- */
  var modal = null;
  var blobUrl = null;
  var lastFocus = null;

  function fileName() {
    var u = safeName(owner);
    return 'baoding-trip' + (u ? '-' + u : '') + '-' + todayCompact() + '.png';
  }

  function buildModal() {
    modal = document.createElement('div');
    modal.className = 'poster-modal trip-poster-modal';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('aria-labelledby', 'trip-poster-title');
    modal.hidden = true;
    modal.innerHTML =
      '<div class="poster-modal__backdrop" data-trip-poster-close></div>' +
      '<div class="poster-modal__panel" role="document">' +
        '<div class="poster-modal__head">' +
          '<h2 class="poster-modal__title" id="trip-poster-title">行程海报预览</h2>' +
          '<button type="button" class="poster-modal__close" aria-label="关闭行程海报预览" data-trip-poster-close>×</button>' +
        '</div>' +
        '<div class="poster-modal__stage"><img class="poster-modal__img" alt="" decoding="async"></div>' +
        '<div class="poster-modal__foot">' +
          '<p class="poster-modal__hint">1080 × 1440 PNG · 可保存或分享，内容来自当前参观计划</p>' +
          '<div class="poster-modal__actions">' +
            '<button type="button" class="btn btn--ghost" data-trip-poster-close>关闭</button>' +
            '<a class="btn btn--gold" id="trip-poster-download" href="#" download>下载行程海报 PNG</a>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(modal);

    modal.addEventListener('click', function (e) {
      if (e.target.closest('[data-trip-poster-close]')) closeModal();
    });
    modal.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { e.preventDefault(); closeModal(); return; }
      if (e.key !== 'Tab') return;
      var f = modal.querySelectorAll('button, a[href]');
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
  }

  function openModal(canvas) {
    if (!modal) buildModal();
    lastFocus = document.activeElement;
    var img = modal.querySelector('.poster-modal__img');
    var dl = modal.querySelector('#trip-poster-download');
    img.alt = '行程海报预览：' + (trip.title || '参观计划') + '，共 ' + num(summary.days, days.length) + ' 天 ' + num(summary.stops, 0) + ' 站';
    if (blobUrl) { try { URL.revokeObjectURL(blobUrl); } catch (e) {} blobUrl = null; }

    function finish(url) {
      blobUrl = url;
      img.src = url;
      dl.href = url;
      dl.setAttribute('download', fileName());
      modal.hidden = false;
      modal.classList.remove('is-on');
      void modal.offsetWidth;
      modal.classList.add('is-on');
      document.documentElement.classList.add('poster-open');
      var closeBtn = modal.querySelector('.poster-modal__close');
      if (closeBtn) closeBtn.focus();
    }

    if (canvas.toBlob) {
      canvas.toBlob(function (blob) {
        if (blob) finish(URL.createObjectURL(blob));
        else finish(canvas.toDataURL('image/png'));
      }, 'image/png');
    } else {
      finish(canvas.toDataURL('image/png'));
    }
  }

  function closeModal() {
    if (!modal || modal.hidden) return;
    modal.classList.remove('is-on');
    document.documentElement.classList.remove('poster-open');
    var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    setTimeout(function () { modal.hidden = true; }, reduce ? 0 : 180);
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  btn.hidden = false;
  btn.addEventListener('click', function () {
    var cv = drawPoster();
    if (!cv) return;
    openModal(cv);
  });

  /* 暴露给自动化验收：生成 canvas（不打开弹层） */
  window.__tripPosterCanvas = drawPoster;
})();
