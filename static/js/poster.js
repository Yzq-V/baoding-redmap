/* 参观足迹海报：零依赖 Canvas 2D 生成 1080×1440 PNG，弹层预览 + 下载
 * 数据来源：页面内嵌的 <script type="application/json" id="poster-data">（模板由服务端渲染，只读）。
 * 不写库、不引第三方库；无 JS 时按钮不存在，不影响足迹页其它功能。
 */
(function () {
  'use strict';

  var btn = document.getElementById('btn-poster');
  var dataEl = document.getElementById('poster-data');
  if (!btn || !dataEl) return;

  var data;
  try {
    data = JSON.parse(dataEl.textContent);
  } catch (e) {
    return;
  }
  var items = Array.isArray(data.items) ? data.items : [];
  var stats = data.stats || {};
  var user = (data.user || '').trim();

  var W = 1080, H = 1440;
  var SERIF = '"Noto Serif SC", "Source Han Serif SC", "Songti SC", "SimSun", "STSong", serif';
  var SANS = '-apple-system, BlinkMacSystemFont, "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei", sans-serif';
  var MONO = '"SF Mono", "Cascadia Mono", Consolas, "Courier New", monospace';
  var C = {
    paper: '#F3EADA',
    gold: '#E8CE79',
    gold500: '#C9A227',
    gold400: '#D9B84A',
    dark: '#2A1E05',
    ink: '#1F1410'
  };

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
    ctx.strokeStyle = 'rgba(232,206,121,.22)';
    ctx.lineWidth = 1;
    ctx.strokeRect(48, 48, W - 96, H - 96);

    /* ---------- 页眉：印章 + 站名 + 英文 ---------- */
    ctx.fillStyle = C.gold500;
    roundRect(ctx, 92, 88, 60, 60, 6);
    ctx.fill();
    ctx.fillStyle = C.dark;
    ctx.font = '700 38px ' + SERIF;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('红', 122, 121);

    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = C.paper;
    ctx.font = '700 34px ' + SERIF;
    ctx.fillText('保定红色足迹', 170, 131);

    ctx.textAlign = 'right';
    ctx.fillStyle = 'rgba(232,206,121,.85)';
    ctx.font = '600 19px ' + MONO;
    setSpacing(ctx, '3px');
    ctx.fillText('MY FOOTPRINTS', 988, 114);
    setSpacing(ctx, '0px');
    ctx.fillStyle = 'rgba(243,234,218,.62)';
    ctx.font = '400 20px ' + SANS;
    ctx.fillText('参观足迹 · 个人海报', 988, 146);

    ctx.strokeStyle = 'rgba(232,206,121,.35)';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(92, 186); ctx.lineTo(988, 186); ctx.stroke();

    /* ---------- 标题 ---------- */
    var title = user ? (user + ' 的红色足迹') : '我的红色足迹';
    ctx.textAlign = 'left';
    ctx.fillStyle = C.paper;
    ctx.font = '700 84px ' + SERIF;
    /* 标题太长就缩字号，给右侧印章留位（可用宽 760） */
    var fs = 84;
    while (fs > 52 && ctx.measureText(title).width > 760) {
      fs -= 4;
      ctx.font = '700 ' + fs + 'px ' + SERIF;
    }
    ctx.fillText(title, 92, 312);
    ctx.fillStyle = C.gold500;
    ctx.fillRect(92, 344, 128, 5);

    /* 印章：足迹（右上，微微倾斜） */
    ctx.save();
    ctx.translate(928, 286);
    ctx.rotate(-7 * Math.PI / 180);
    ctx.strokeStyle = 'rgba(232,206,121,.8)';
    ctx.lineWidth = 3;
    ctx.strokeRect(-48, -56, 96, 112);
    ctx.strokeStyle = 'rgba(232,206,121,.35)';
    ctx.lineWidth = 1;
    ctx.strokeRect(-41, -49, 82, 98);
    ctx.fillStyle = 'rgba(232,206,121,.92)';
    ctx.font = '700 40px ' + SERIF;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('足', 0, -22);
    ctx.fillText('迹', 0, 24);
    ctx.restore();

    /* ---------- 副题 ---------- */
    var sub = '走过 ' + (stats.sites || 0) + ' 处不可移动革命文物 · 覆盖 ' + (stats.counties || 0) +
      ' 个县区 · 累计 ' + (stats.checkins || 0) + ' 次打卡';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = 'rgba(243,234,218,.86)';
    ctx.font = '400 28px ' + SANS;
    ctx.fillText(fitText(ctx, sub, 896), 92, 404);

    /* ---------- 数据带 ---------- */
    ctx.fillStyle = 'rgba(20,10,9,.30)';
    roundRect(ctx, 92, 444, 896, 142, 8);
    ctx.fill();
    ctx.strokeStyle = 'rgba(232,206,121,.22)';
    ctx.lineWidth = 1;
    roundRect(ctx, 92, 444, 896, 142, 8);
    ctx.stroke();

    var cells = [
      [stats.sites || 0, '处文物'],
      [stats.counties || 0, '个县区'],
      [stats.checkins || 0, '次打卡'],
      [stats.photos || 0, '张照片']
    ];
    for (var i = 0; i < cells.length; i++) {
      var cx = 92 + 28 + i * 214;
      ctx.fillStyle = 'rgba(201,162,39,.55)';
      ctx.fillRect(cx, 474, 3, 82);
      ctx.fillStyle = C.gold;
      ctx.font = '700 64px ' + SERIF;
      ctx.textAlign = 'left';
      ctx.fillText(String(cells[i][0]), cx + 20, 534);
      ctx.fillStyle = 'rgba(243,234,218,.74)';
      ctx.font = '400 22px ' + SANS;
      ctx.fillText(cells[i][1], cx + 20, 566);
    }

    /* ---------- 足迹时间线 ---------- */
    ctx.fillStyle = C.gold;
    ctx.font = '700 34px ' + SERIF;
    ctx.textAlign = 'left';
    ctx.fillText('足迹时间线', 92, 672);
    ctx.fillStyle = 'rgba(243,234,218,.55)';
    ctx.font = '400 22px ' + SANS;
    ctx.textAlign = 'right';
    ctx.fillText('按参观日期', 988, 672);
    ctx.strokeStyle = 'rgba(232,206,121,.25)';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(92, 692); ctx.lineTo(988, 692); ctx.stroke();

    var maxRows = 8;
    var list = items.slice(0, maxRows);
    var rowH = 62;
    var y0 = 736;
    for (var j = 0; j < list.length; j++) {
      var it = list[j] || {};
      var rowY = y0 + j * rowH;
      var midY = rowY + 26;

      /* 日期 */
      ctx.textAlign = 'left';
      ctx.fillStyle = C.gold;
      ctx.font = '600 24px ' + MONO;
      var dateTxt = String(it.date || '').replace(/-/g, '.');
      ctx.fillText(dateTxt, 92, midY + 8);

      /* 连接线 + 节点 */
      if (j < list.length - 1) {
        ctx.strokeStyle = 'rgba(232,206,121,.25)';
        ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(246, midY + 10); ctx.lineTo(246, rowY + rowH + 20); ctx.stroke();
      }
      ctx.fillStyle = C.gold500;
      ctx.beginPath(); ctx.arc(246, midY, 6, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = 'rgba(232,206,121,.35)';
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(246, midY, 11, 0, Math.PI * 2); ctx.stroke();

      /* 文物名 */
      ctx.textAlign = 'left';
      ctx.fillStyle = C.paper;
      ctx.font = '700 30px ' + SERIF;
      ctx.fillText(fitText(ctx, it.name || '（文物已删除）', 438), 272, midY + 10);

      /* 县区 · 类别（右对齐） */
      var meta = [it.county, it.category].filter(Boolean).join(' · ');
      if (meta) {
        ctx.textAlign = 'right';
        ctx.fillStyle = 'rgba(243,234,218,.66)';
        ctx.font = '400 22px ' + SANS;
        ctx.fillText(fitText(ctx, meta, 250), 988, midY + 8);
      }
    }

    if (items.length > maxRows) {
      ctx.textAlign = 'left';
      ctx.fillStyle = 'rgba(243,234,218,.66)';
      ctx.font = '400 24px ' + SANS;
      ctx.fillText('… 另有 ' + (items.length - maxRows) + ' 处足迹，详见「我的足迹」页', 272, y0 + maxRows * rowH + 14);
    }

    /* ---------- 页脚 ---------- */
    ctx.strokeStyle = 'rgba(232,206,121,.28)';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(92, 1316); ctx.lineTo(988, 1316); ctx.stroke();

    ctx.textAlign = 'left';
    ctx.fillStyle = 'rgba(243,234,218,.80)';
    ctx.font = '400 22px ' + SANS;
    ctx.fillText('数据来源：保定红色足迹地图 · 河北省文物局公布革命文物名录', 92, 1354);
    ctx.fillStyle = 'rgba(243,234,218,.56)';
    ctx.font = '400 20px ' + SANS;
    ctx.fillText('数据仅供教学演示，不作为文物认定依据 · 生成于 ' + today(), 92, 1388);

    return cv;
  }

  /* ---------- 弹层预览 ---------- */
  var modal = null;
  var blobUrl = null;
  var lastFocus = null;

  function fileName() {
    var u = safeName(user);
    return 'baoding-red-footprint' + (u ? '-' + u : '') + '-' + todayCompact() + '.png';
  }

  function buildModal() {
    modal = document.createElement('div');
    modal.className = 'poster-modal';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('aria-labelledby', 'poster-modal-title');
    modal.hidden = true;
    modal.innerHTML =
      '<div class="poster-modal__backdrop" data-poster-close></div>' +
      '<div class="poster-modal__panel" role="document">' +
        '<div class="poster-modal__head">' +
          '<h2 class="poster-modal__title" id="poster-modal-title">参观海报预览</h2>' +
          '<button type="button" class="poster-modal__close" aria-label="关闭海报预览" data-poster-close>×</button>' +
        '</div>' +
        '<div class="poster-modal__stage"><img class="poster-modal__img" alt="" decoding="async"></div>' +
        '<div class="poster-modal__foot">' +
          '<p class="poster-modal__hint">1080 × 1440 PNG · 可保存或分享，数据来自当前足迹记录</p>' +
          '<div class="poster-modal__actions">' +
            '<button type="button" class="btn btn--ghost" data-poster-close>关闭</button>' +
            '<a class="btn btn--gold" id="poster-download" href="#" download>下载海报 PNG</a>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(modal);

    modal.addEventListener('click', function (e) {
      if (e.target.closest('[data-poster-close]')) closeModal();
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
    var dl = modal.querySelector('#poster-download');
    img.alt = '参观足迹海报预览：' + (user ? user + ' 的' : '') + '红色足迹，走过 ' + (stats.sites || 0) + ' 处文物，覆盖 ' + (stats.counties || 0) + ' 个县区';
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

  btn.addEventListener('click', function () {
    var cv = drawPoster();
    if (!cv) return;
    openModal(cv);
  });

  /* 暴露给自动化验收：生成数据 URL（不打开弹层） */
  window.__posterCanvas = drawPoster;
})();
