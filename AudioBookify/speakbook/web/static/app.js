window.onerror = function(msg, src, line) {
  var d = document.createElement('div');
  d.style.cssText = 'position:fixed;bottom:10px;left:10px;right:10px;background:#a33;color:#fff;padding:12px;border-radius:8px;z-index:99999;font-size:14px;';
  d.textContent = '页面代码出错：' + msg + '（' + (src||'').split('/').pop() + ' 第' + line + '行）';
  document.body.appendChild(d);
};

const $ = (id) => document.getElementById(id);
let currentFile = null;
let pollTimer = null;

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

/* ---------- 书库 ---------- */

async function fetchJson(url, opts = {}, timeoutMs = 8000) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    return await fetch(url, { ...opts, signal: ctl.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function loadBooks() {
  try {
    const data = await (await fetchJson("/api/books")).json();
    $("lib-path").textContent = data.dir;
    const box = $("book-list");
    box.innerHTML = "";
    if (!data.books.length) {
      box.textContent = "这个文件夹里没有 TXT 文件。点上面“选择文件夹…”换一个。";
      return;
    }
    for (const b of data.books) {
      const btn = document.createElement("button");
      btn.className = "book-btn";
      btn.textContent = `${b.name}（${b.size_kb} KB）`;
      btn.dataset.file = b.file;
      btn.onclick = () => selectBook(btn, b);
      box.appendChild(btn);
    }
  } catch (e) {
    $("book-list").innerHTML = '<p class="warn">连不上本机后台服务。如果开着代理（VPN/加速器），它可能拦截了 127.0.0.1 的请求：关掉代理再刷新试试。</p>';
  }
}

function selectBook(btn, b) {
  for (const el of document.querySelectorAll(".book-btn")) el.classList.remove("selected");
  btn.classList.add("selected");
  showDetail(b);
}

/* ---------- 选书库文件夹 ---------- */

$("btn-pick").onclick = async () => {
  $("btn-pick").disabled = true;
  $("btn-pick").textContent = "请在弹出的窗口里选择…";
  try {
    const r = await fetchJson("/api/pick-folder", { method: "POST" });
    const d = await r.json();
    if (d.folder) await loadBooks();
  } finally {
    $("btn-pick").disabled = false;
    $("btn-pick").textContent = "选择文件夹…";
  }
};

/* ---------- 这本书 ---------- */

async function showDetail(b) {
  currentFile = b.file;
  $("detail-body").textContent = "读取中…";
  $("controls").hidden = true;
  $("job").hidden = true;
  $("other-gen").innerHTML = "";
  try {
    const r = await fetchJson("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file: b.file }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `出错了（${r.status}）`);
    renderDetail(await r.json());
    $("controls").hidden = false;
    startPolling(); // 选了书就开始查这本书自己的进度
  } catch (e) {
    $("detail-body").innerHTML = `<p class="warn">${escapeHtml(e.message)}</p>`;
  }
}

function renderDetail(d) {
  const warns = [];
  if (d.gap_numbers.length) warns.push(`缺了这些章：${d.gap_numbers.join("、")}`);
  if (d.empty_chapters.length) warns.push(`这些章有标题没正文：${d.empty_chapters.slice(0, 20).join("、")}${d.empty_chapters.length > 20 ? "…" : ""}`);
  const costRows = Object.values(d.costs)
    .map((c) => `<div class="row"><span class="label">${escapeHtml(c.label)}</span><span>约 ${c.yuan} 元</span></div>`)
    .join("");
  const recog = d.recognition || { recognized: d.chapters > 0, note: `按"第X章"标题识别出 ${d.chapters} 章` };
  const recogRow = `<div class="row"><span class="label">章节识别</span><span>${escapeHtml(recog.note)}</span></div>`;
  const sample = d.first_titles.length
    ? `<div class="row"><span class="label">章节开头</span><span>${d.first_titles.map(escapeHtml).join("；")}</span></div>`
    : "";
  $("detail-body").innerHTML = `
    <div class="row"><span class="label">书名</span><span>${escapeHtml(d.name)}</span></div>
    <div class="row"><span class="label">章节</span><span>${d.chapters} 章${d.first_chapter !== null ? `（第 ${d.first_chapter} 到 ${d.last_chapter} 章）` : ""}，格式 ${escapeHtml(d.encoding)}</span></div>
    <div class="row"><span class="label">字数</span><span>${(d.cjk_count / 10000).toFixed(1)} 万汉字</span></div>
    <div class="row"><span class="label">预计能听</span><span>约 ${d.hours} 小时</span></div>
    ${costRows}
    ${recogRow}
    ${sample}
    ${warns.length ? `<p class="warn">注意：${warns.join("；")}</p>` : `<p class="ok">章节完整，没有缺号和空章。</p>`}
    ${d.chapters === 0 ? `<p class="warn">没识别出章节，会当作整本书生成；每段对应的章节号为空。</p>` : ""}
  `;
}

function minutesChosen() {
  const custom = $("minutes-custom").value;
  return custom ? parseFloat(custom) : parseFloat($("minutes").value);
}

/* ---------- 试听（F04） ---------- */

$("btn-audition").onclick = async () => {
  $("msg").textContent = "试听生成中，几秒钟…";
  try {
    const v = JSON.parse($("voice").value);
    const r = await fetchJson("/api/audition", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file: currentFile, provider: v.provider, voice_id: v.id }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "试听失败");
    const player = $("player");
    if (player.src.startsWith("blob:")) URL.revokeObjectURL(player.src);
    player.src = URL.createObjectURL(await r.blob());
    player.hidden = false;
    player.play();
    $("msg").textContent = "";
  } catch (e) {
    $("msg").innerHTML = `<span class="off">${escapeHtml(e.message)}</span>`;
  }
};

/* ---------- 开始生成（F06 / F08 确认） ---------- */

$("btn-start").onclick = async () => {
  const m = minutesChosen();
  if (!m || m < 1 || m > 120) {
    $("msg").innerHTML = `<span class="off">每段时长要填 1 到 120 的数字。</span>`;
    return;
  }
  const v = JSON.parse($("voice").value);
  const speed = parseFloat($("speed").value);
  const maxy = $("maxyuan").value ? parseFloat($("maxyuan").value) : null;
  const cost = v.provider === "edge" ? "0 元（免费）" : "见上面的“预计花费”";
  if (!confirm(`确认开始生成？\n\n书：${currentFile.split("\\").pop()}\n人声：${v.label}\n每段：${m} 分钟\n语速：${speed} 倍\n预计花费：${cost}\n\n做完的段不会重复花钱。`)) return;
  await sendStart({ file: currentFile, minutes: m, speed, voice_provider: v.provider, voice_id: v.id, max_yuan: maxy, confirm: true });
};

async function sendStart(body) {
  try {
    const r = await fetchJson("/api/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "启动失败");
    $("job").hidden = false;
    $("btn-stop").hidden = false;
    $("btn-resume").hidden = true;
    $("msg").textContent = "";
    startPolling();
  } catch (e) {
    $("msg").innerHTML = `<span class="off">${escapeHtml(e.message)}</span>`;
  }
}

$("btn-resume").onclick = () => sendStart({ file: currentFile, resume: true, confirm: true });

/* ---------- 进度（F07） ---------- */

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(poll, 1500);
  poll();
}

async function poll() {
  if (!currentFile) return;
  let s;
  try {
    s = await (await fetchJson("/api/status?file=" + encodeURIComponent(currentFile))).json();
  } catch (e) {
    return;
  }

  if (s.status === "无任务") {
    // 没有进度记录：如果是以前生成过的书，直接告诉用户成品在哪
    $("job").hidden = true;
    if (s.mp3_count) {
      $("other-gen").innerHTML = '<p class="ok">这本书以前生成过：输出文件夹里已有 ' + s.mp3_count + ' 个音频文件' + (s.has_cover ? '和封面' : '') + '。要重新生成，点下面的“开始生成”。</p>' +
        '<div class="btns"><button id="btn-discard-legacy" class="danger">删除这些音频</button></div>';
      const legacy = $("btn-discard-legacy");
      if (legacy) legacy.onclick = () => discardBook(s.mp3_count);
    } else {
      $("other-gen").innerHTML = "";
    }
    return;
  }

  $("other-gen").innerHTML = "";
  $("job").hidden = false;
  const pct = s.total ? Math.round((s.done / s.total) * 100) : 0;
  $("bar").style.width = pct + "%";
  const failed = (s.segments || []).filter((x) => x.status === "失败");
  const statusText = { running: "正在生成", paused: "已暂停", done: "全部完成", done_with_failed: "完成但有失败", error: "已停下" }[s.status] || s.status;
  let html = '<div class="row"><span class="label">状态</span><span>' + escapeHtml(statusText) + '（' + s.done + '/' + s.total + ' 段，' + pct + '%）</span></div>';
  if (s.message) html += '<p class="' + (s.status === "done" ? "ok" : "warn") + '">' + escapeHtml(s.message) + '</p>';
  if (s.cost_yuan !== undefined) html += '<div class="row"><span class="label">已花费</span><span>约 ' + s.cost_yuan + ' 元</span></div>';
  if (failed.length) html += '<p class="warn">失败的段：第 ' + failed.map((f) => f.index).join("、") + ' 段。点“继续生成”可以只补做失败的。</p>';

  if (s.status === "done" || s.status === "done_with_failed") {
    $("transfer").hidden = false;
    $("btn-open").hidden = false;
    $("btn-stop").hidden = true;
    $("btn-resume").hidden = failed.length === 0;
    $("btn-discard").hidden = false;
    clearInterval(pollTimer); pollTimer = null;
  } else if (s.status === "paused" || s.status === "error") {
    // 暂停和出错停下都允许续做或删除；保持轮询，后台若自动续做页面会自己跟上
    $("btn-stop").hidden = true;
    $("btn-resume").hidden = false;
    $("btn-discard").hidden = false;
  } else if (s.status === "running") {
    $("btn-stop").hidden = false;
    $("btn-resume").hidden = true;
    $("btn-discard").hidden = true;
  } else {
    // 待开始等状态：只显示进度，不给按钮
    $("btn-stop").hidden = true;
    $("btn-resume").hidden = true;
    $("btn-discard").hidden = true;
  }
  $("job-body").innerHTML = html;
}

async function discardBook(mp3Count) {
  const name = currentFile ? currentFile.split("\\").pop() : "这本书";
  const tip = mp3Count
    ? "将删除这本书的进度记录和输出文件夹里的 " + mp3Count + " 个音频文件（含封面）。\n\n原书 TXT 不会动。删除后已花的钱和做好的音频都找不回来。\n\n确定删除？"
    : "将删除这本书的进度记录。输出文件夹里还没有音频。\n\n原书 TXT 不会动。\n\n确定删除？";
  if (!confirm(tip)) return;
  try {
    const r = await fetchJson("/api/discard", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file: currentFile }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "删除失败");
    const d = await r.json();
    $("job").hidden = true;
    $("other-gen").innerHTML = '<p class="ok">已删除' + (d.removed_audio ? "（" + d.removed_audio + " 个文件）" : "") + "。要重新做这本书，点下面的“开始生成”。</p>";
    $("btn-open").hidden = true;
    $("btn-stop").hidden = true;
    $("btn-resume").hidden = true;
    $("btn-discard").hidden = true;
    $("transfer").hidden = true;
  } catch (e) {
    alert("删除失败：" + e.message);
  }
}

$("btn-discard").onclick = () => discardBook(null);

function samePath(a, b) {
  if (!a || !b) return false;
  return a.replace(/\\/g, "/").toLowerCase() === b.replace(/\\/g, "/").toLowerCase();
}

$("btn-stop").onclick = async () => {
  await fetchJson("/api/stop", { method: "POST" });
  $("btn-stop").hidden = true;
};

$("btn-open").onclick = async () => {
  const s = await (await fetchJson("/api/status?file=" + encodeURIComponent(currentFile))).json();
  if (s.output_dir) {
    await fetchJson("/api/open-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: s.output_dir }),
    });
  }
};

/* ---------- 初始化 ---------- */

(async () => {
  loadBooks();
  try {
    const data = await (await fetchJson("/api/voices")).json();
    $("voice").innerHTML = data.voices
      .map((v) => `<option value='${JSON.stringify(v)}'>${escapeHtml(v.label)}</option>`)
      .join("");
  } catch {
    $("voice").innerHTML = "<option>加载失败</option>";
  }
  poll(); // 如果上次有任务，直接显示进度
})();
