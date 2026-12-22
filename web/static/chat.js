const $ = (id) => document.getElementById(id);
const icon = (name, cls = "i sm") => `<svg class="${cls}"><use href="#i-${name}"/></svg>`;

let me = null;
let currentId = null;
let currentMode = "chat";      // "chat" | "code"
let busy = false;
let pending = [];               // anexos prontos para enviar
let imageMode = false;
let videoMode = false;
let imgModelo = localStorage.getItem("xenai-img-modelo") === "v2" ? "v2" : "v1";
let videoOpts = Object.assign({ modelo: "v1", formato: "horizontal", segundos: 30 },
  JSON.parse(localStorage.getItem("xenai-video") || "{}"));
let searchOn = false;
let thinkOn = localStorage.getItem("xenai-pensar") === "1";

const SUGGESTIONS = {
  chat: [
    ["bulb", "Quem é você?", "conheça a Xenai"],
    ["book", "Explique o que é fotossíntese", "de forma simples"],
    ["image", "Gere uma imagem de um gato astronauta", "com a IA de imagens"],
    ["globe", "Pesquise quem foi Santos Dumont", "com pesquisa automática"],
  ],
  code: [
    ["code", "Crie um site de portfólio para um fotógrafo", "moderno e escuro"],
    ["code", "Crie uma landing page para uma pizzaria", "com cardápio e contato"],
    ["code", "Crie uma calculadora bonita", "com HTML, CSS e JavaScript"],
    ["code", "Crie um site de contagem regressiva para o Ano Novo", "animado"],
  ],
};

async function api(url, opts = {}) {
  const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
  if (r.status === 401) { location.href = "/login"; throw new Error("unauthorized"); }
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw new Error(typeof d.detail === "string" ? d.detail : "Erro na requisição");
  }
  return r;
}

// ---------- markdown simples e seguro ----------
function esc(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function safeUrl(u) {
  return /^(https?:\/\/|\/s\/|\/media\/)/.test(u) ? u : "#";
}
function inline(s) {
  return s
    .replace(/!\[([^\]]*)\]\((\/media\/[0-9a-f]{32}\.png)\)/g, (m, alt, u) => `<img class="gen" src="${u}" alt="${alt}">`)
    .replace(/!\[[^\]]*\]\((\/media\/videos\/[0-9a-f]{32}\.mp4)\)/g, (m, u) =>
      `<video class="gen-video" src="${u}" controls playsinline preload="metadata"></video>`)
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, u) => {
      const url = safeUrl(u.replace(/&amp;/g, "&"));
      return `<a href="${url}" target="_blank" rel="noopener">${t}</a>`;
    })
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
}
function renderMarkdown(text) {
  const parts = text.split(/```/);
  let html = "";
  parts.forEach((part, i) => {
    if (i % 2 === 1) {
      const m = part.match(/^([\w+#.-]*)[ \t]*\n/);
      const lang = (m ? m[1] : "").toLowerCase() || (/<!DOCTYPE|<html/i.test(part) ? "html" : "");
      const code = m ? part.slice(m[0].length) : part;
      const podeVer = ["html", "python", "py", "javascript", "js", "svg"].includes(lang);
      html += `<div class="codebox" data-lang="${esc(lang)}"><div class="code-head"><span>${esc(lang || "código")}</span>
        <button data-act="copy" title="Copiar">${icon("copy")}<span>Copiar</span></button>
        <button data-act="dl" title="Baixar arquivo">${icon("download")}<span>Baixar</span></button>
        ${podeVer ? `<button class="run" data-act="run" title="Visualizar o resultado">${icon(lang.startsWith("py") ? "play" : "eye")}<span>${lang.startsWith("py") ? "Rodar" : "Visualizar"}</span></button>` : ""}
        </div><pre><code>${esc(code)}</code></pre></div>`;
      return;
    }
    for (const b of esc(part).split(/\n{2,}/)) {
      const lines = b.split("\n").filter((l) => l.trim() !== "");
      if (!lines.length) continue;
      const ehTabela = lines.length >= 2 && lines.every((l) => /^\s*\|.*\|\s*$/.test(l)) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[1]);
      if (ehTabela) {   // tabela markdown: rola para o lado no celular em vez de estourar a tela
        const celulas = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => inline(c.trim()));
        const cab = celulas(lines[0]);
        const corpo = lines.slice(2).map(celulas);
        html += `<div class="md-table"><table><thead><tr>${cab.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>`
          + corpo.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("") + "</tbody></table></div>";
        continue;
      }
      if (lines.every((l) => /^\s*[-*•]\s+/.test(l))) {
        html += "<ul>" + lines.map((l) => `<li>${inline(l.replace(/^\s*[-*•]\s+/, ""))}</li>`).join("") + "</ul>";
      } else if (lines.every((l) => /^\s*\d+[.)]\s+/.test(l))) {
        html += "<ol>" + lines.map((l) => `<li>${inline(l.replace(/^\s*\d+[.)]\s+/, ""))}</li>`).join("") + "</ol>";
      } else if (/^#{1,4}\s/.test(lines[0]) && lines.length === 1) {
        html += `<p><strong>${inline(lines[0].replace(/^#+\s/, ""))}</strong></p>`;
      } else {
        html += `<p>${inline(lines.join("<br>"))}</p>`;
      }
    }
  });
  return html;
}
const EXT_COR = { py: "py", html: "html", js: "js", css: "css" };
function tamanho(b) { return b > 1024 * 1024 ? (b / 1048576).toFixed(1) + " MB" : b > 1024 ? Math.round(b / 1024) + " KB" : b + " B"; }
function renderExtra(extra) {
  let html = "";
  if (extra && extra.site) {
    const url = `${location.origin}/s/${extra.site}`;
    html += `<a class="site-card" href="/s/${extra.site}" target="_blank" rel="noopener">
      ${icon("link", "i")}<div><b>Site publicado</b><br><span style="font-size:13px">${esc(url)}</span></div></a>
      <div class="site-actions">
        <button class="btn ghost" data-site-view="${esc(extra.site)}">${icon("eye")}<span>Visualizar aqui</span></button>
        <a class="btn ghost" href="/api/sites/${esc(extra.site)}/zip" download>${icon("download")}<span>Baixar arquivos (.zip)</span></a>
      </div>`;
  }
  if (extra && extra.files && extra.files.length) {
    html += `<div class="files">${extra.files.map((f) => `
      <a class="file-card" href="${safeUrl(f.url)}" download="${esc(f.nome)}">
        <span class="fi">${esc((f.ling || "txt").slice(0, 4))}</span>
        <span class="meta"><b>${esc(f.nome)}</b><small>${tamanho(f.bytes || 0)} · toque para baixar</small></span>
        <span class="dl">${icon("download", "i")}</span></a>`).join("")}</div>`;
  }
  if (extra && extra.sources && extra.sources.length) {
    html += `<div class="sources">${extra.sources.map((s) =>
      `<a href="${safeUrl(s.url)}" target="_blank" rel="noopener">${icon("globe")}<span>${esc(s.titulo || s.url)}</span></a>`
    ).join("")}</div>`;
  }
  return html;
}
function stripSiteLine(text) {
  return text.replace(/\n*\*\*Site publicado:\*\* \[[^\]]*\]\([^)]*\)\s*$/, "");
}

// ---------- mensagens ----------
function thread() {
  let t = $("messages").querySelector(".thread");
  if (!t) {
    $("messages").innerHTML = "";
    t = document.createElement("div");
    t.className = "thread";
    $("messages").appendChild(t);
  }
  return t;
}
const KIND_ICON = { video: "video", audio: "audio", conversa: "forward", imagem: "image" };
function attachmentsHtml(list) {
  if (!list || !list.length) return "";
  return `<div class="attach-row">${list.map((a) =>
    a.kind === "imagem" && a.url
      ? `<img class="thumb" src="${a.url}" alt="${esc(a.name)}">`
      : a.kind === "video" && a.url
        ? `<video src="${a.url}" ${a.poster ? `poster="${a.poster}"` : ""} controls playsinline preload="none"></video>`
        : `<span class="chip"><span class="k">${icon(KIND_ICON[a.kind] || "file")}</span><span>${esc(a.name)}</span></span>`
  ).join("")}</div>`;
}
function msgActions(el, role) {
  const acts = document.createElement("div");
  acts.className = "msg-acts";
  acts.innerHTML = (role === "assistant" ? `<button data-mact="copy" title="Copiar">${icon("copy")}</button>` : "")
    + `<button data-mact="fwd" title="Encaminhar">${icon("forward")}</button>`;
  (role === "assistant" ? el.querySelector(".content") : el).appendChild(acts);
}
function setIdx(el, idx) {
  if (idx == null || el.dataset.idx) return;
  el.dataset.idx = idx;
  msgActions(el, el.classList.contains("user") ? "user" : "assistant");
}
function nextIdx() { return thread().querySelectorAll(".msg[data-idx]").length; }
function addMessage(role, text, extra = {}, idx = null) {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  if (role === "user") {
    el.innerHTML = attachmentsHtml(extra.attachments);
    if (text) {
      const b = document.createElement("div");
      b.className = "bubble";
      b.textContent = text;
      el.appendChild(b);
    }
  } else {
    el.innerHTML = `<img class="logo sm" src="/static/logo.svg" alt=""><div class="content"></div>`;
    el.querySelector(".content").innerHTML = text ? htmlPensamento(extra && extra.pensamento, extra && extra.pensou_s)
      + renderMarkdown(stripSiteLine(text)) + renderExtra(extra) : "";
    if (extra && extra.pendente && extra.job) acompanharVideo(el, extra.job, extra.video);
  }
  thread().appendChild(el);
  setIdx(el, idx);
  scrollDown();
  return el;
}
function scrollDown() { const m = $("messages"); m.scrollTop = m.scrollHeight; }

function showWelcome() {
  const name = (me?.name || "").split(" ")[0];
  const code = currentMode === "code";
  $("messages").innerHTML = `
    <div class="welcome">
      <img class="logo lg" src="/static/logo.svg" alt="Xenai">
      <h2>${code ? "Xena Code" : `${name ? `Olá, ${esc(name)}! ` : ""}Como posso ajudar?`}</h2>
      <p>${code ? "Descreva o site que você quer. A Xena cria o código e publica com um link próprio."
                : "Converse, envie fotos e arquivos, gere imagens ou peça para pesquisar."}</p>
      <div class="suggestions">${SUGGESTIONS[currentMode].map(([ic, a, b]) =>
        `<button data-q="${esc(a)}">${icon(ic, "i")}<div>${esc(a)}<small>${esc(b)}</small></div></button>`
      ).join("")}</div>
    </div>`;
  $("messages").querySelectorAll(".suggestions button").forEach((btn) => {
    btn.onclick = () => { $("input").value = btn.dataset.q; updateSend(); send(); };
  });
}

function setMode(mode) {
  currentMode = mode;
  const code = mode === "code";
  $("mode-badge").classList.toggle("hidden", !code);
  $("t-code").classList.toggle("on", code);
  $("t-image").classList.toggle("hidden", code);
  $("t-video").classList.toggle("hidden", code);
  $("t-search").classList.toggle("hidden", code);
  if (code) { imageMode = false; videoMode = false; searchOn = false; updateTools(); }
  $("input").placeholder = code ? "Descreva o site que você quer criar" : "Pergunte para a Xenai";
}
function updateTools() {
  $("t-image").classList.toggle("on", imageMode);
  $("t-video").classList.toggle("on", videoMode);
  renderVideoOpts();
  renderImgOpts();
  $("t-search").classList.toggle("on", searchOn);
  $("t-think").classList.toggle("on", thinkOn && !imageMode && !videoMode);
  if (currentMode !== "code") {
    $("input").placeholder = imageMode ? "Descreva a imagem que você quer gerar"
      : videoMode ? "Descreva o vídeo que você quer"
      : pending.some((a) => a.kind === "conversa") ? "Diga o que fazer com isso, ou só envie para ela continuar"
      : "Pergunte para a Xenai";
  }
}

// ---------- créditos / usuário ----------
function applyUser(u) {
  me = u;
  $("user-name").textContent = u.name;
  $("avatar").textContent = (u.name[0] || "?").toUpperCase();
  $("s-avatar").textContent = (u.name[0] || "?").toUpperCase();
  $("s-name").textContent = u.name;
  $("s-email").textContent = u.email;
  $("learn").checked = u.learn;
  $("memory").checked = u.memory;
  const c = u.credits;
  $("c-msgs").textContent = c.msgs_left;
  $("c-imgs").textContent = c.imgs_left;
  $("s-msgs").textContent = `${c.msgs_left} de ${c.msgs_limit} restantes`;
  $("s-imgs").textContent = `${c.imgs_left} de ${c.imgs_limit} restantes`;
  $("m-msgs").style.width = `${(100 * c.msgs_left) / c.msgs_limit}%`;
  $("m-imgs").style.width = `${(100 * c.imgs_left) / c.imgs_limit}%`;
}
async function refreshUser() { applyUser(await (await api("/api/me")).json()); }

// ---------- conversas ----------
async function loadConversations() {
  const list = await (await api("/api/conversations")).json();
  const box = $("conv-list");
  box.innerHTML = "";
  for (const c of list) {
    const el = document.createElement("div");
    el.className = "conv" + (c.id === currentId ? " active" : "");
    el.innerHTML = `${c.mode === "code" ? `<span class="tag">${icon("code")}</span>` : ""}<span class="t"></span>
      <span class="acts"><button title="Renomear">${icon("pencil")}</button><button title="Apagar">${icon("trash")}</button></span>`;
    el.querySelector(".t").textContent = c.title;
    el.onclick = () => openConversation(c.id);
    const [ren, del] = el.querySelectorAll(".acts button");
    ren.onclick = async (e) => {
      e.stopPropagation();
      const t = prompt("Novo nome da conversa:", c.title);
      if (t && t.trim()) {
        await api(`/api/conversations/${c.id}`, { method: "PATCH", body: JSON.stringify({ title: t }) });
        loadConversations();
      }
    };
    del.onclick = async (e) => {
      e.stopPropagation();
      if (!confirm("Apagar esta conversa?")) return;
      await api(`/api/conversations/${c.id}`, { method: "DELETE" });
      if (c.id === currentId) newChat(currentMode);
      loadConversations();
    };
    box.appendChild(el);
  }
}

async function openConversation(id) {
  if (busy) return;
  currentId = id;
  const data = await (await api(`/api/conversations/${id}/messages`)).json();
  setMode(data.mode);
  $("messages").innerHTML = "";
  if (!data.messages.length) showWelcome();
  data.messages.forEach((m, i) => addMessage(m.role, m.content, m.extra || {}, i));
  loadConversations();
  if (window.innerWidth < 768) toggleSidebar(false);
}

function newChat(mode = "chat") {
  if (busy) return;
  currentId = null;
  setMode(mode);
  showWelcome();
  loadConversations();
  if (window.innerWidth < 768) toggleSidebar(false);
  $("input").focus();
}

// ---------- anexos ----------
function renderPending() {
  const box = $("pending");
  box.classList.toggle("hidden", !pending.length);
  box.innerHTML = pending.map((a, i) =>
    `<span class="chip">${(a.poster || (a.kind === "imagem" && a.url)) ? `<img src="${a.poster || a.url}" alt="">`
      : a.kind === "loading" ? '<div class="spinner"></div>' : `<span class="k">${icon(KIND_ICON[a.kind] || "file")}</span>`}<span>${esc(a.name)}</span>
     <button type="button" data-i="${i}" title="Remover">${icon("x")}</button></span>`).join("");
  box.querySelectorAll("button").forEach((b) => b.onclick = () => { pending.splice(+b.dataset.i, 1); renderPending(); updateSend(); });
  updateTools();
}
async function uploadFiles(files) {
  for (const f of files) {
    const ehVideo = /^video\//.test(f.type) || /\.(mp4|mov|webm|mkv|3gp|m4v)$/i.test(f.name);
    const tmp = { name: ehVideo ? `Analisando o vídeo ${f.name}...` : `Enviando ${f.name}...`, kind: "loading" };
    pending.push(tmp); renderPending();
    try {
      const fd = new FormData();
      fd.append("file", f);
      const r = await fetch("/api/upload", { method: "POST", body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Falha no envio");
      pending[pending.indexOf(tmp)] = d;
    } catch (e) {
      pending.splice(pending.indexOf(tmp), 1);
      alert(`Não foi possível enviar ${f.name}: ${e.message}`);
    }
    renderPending(); updateSend();
  }
}

// ---------- envio com streaming ----------
async function send() {
  const text = $("input").value.trim();
  const ready = pending.filter((a) => a.id);
  if ((!text && !ready.length) || busy || pending.some((a) => a.kind === "loading")) return;
  busy = true;
  document.body.classList.add("thinking");
  const attachments = ready.slice();
  const pediuVideo = videoMode || /\b(v[íi]deo|clipe|anima[çc][ãa]o)\b/i.test(text);
  pending = []; renderPending();
  $("input").value = "";
  autoGrow(); updateSend();
  try {
    if (!currentId) {
      const r = await api("/api/conversations", { method: "POST", body: JSON.stringify({ mode: currentMode }) });
      currentId = (await r.json()).id;
    }
    if ($("messages").querySelector(".welcome")) $("messages").innerHTML = "";
    const base = nextIdx();
    addMessage("user", text, { attachments }, base);
    const el = addMessage("assistant", "");
    const content = el.querySelector(".content");
    let jobVisto = false;
    const setStatus = (s) => {
      if (s.startsWith("::job::")) {   // vídeo: passa a acompanhar o trabalho em segundo plano
        if (!jobVisto) { jobVisto = true; acompanharVideo(el, s.slice(7), { ...videoOpts }); }
        return;
      }
      if (jobVisto) return;
      if (s.startsWith("::gen-image::")) { mostrarGenImagem(content, s.slice(13)); return; }
      content.innerHTML = `<div class="status"><div class="spinner"></div><span class="shine">${esc(s)}</span></div>`;
    };
    if (imageMode) mostrarGenImagem(content, "Preparando...");
    else if (pediuVideo) setGen(content, { tipo: "video", formato: videoOpts.formato, msg: "Preparando o vídeo...", p: 0 });
    else setStatus("Pensando...");

    const r = await api(`/api/conversations/${currentId}/chat`, {
      method: "POST",
      body: JSON.stringify({
        message: text, attachments: attachments.map((a) => a.id), mode: currentMode,
        search: searchOn ? "on" : "auto", image: imageMode, video: videoMode,
        pensar: thinkOn && !imageMode && !videoMode, tz: new Date().getTimezoneOffset(),
        imagem_modelo: imgModelo, video_modelo: videoOpts.modelo, video_formato: videoOpts.formato, video_segundos: videoOpts.segundos,
      }),
    });
    imageMode = false; videoMode = false; updateTools();
    loadConversations();
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let raw = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      raw += dec.decode(value, { stream: true });
      const [body] = raw.split("\u0003");
      const statuses = [...body.matchAll(/\u0001([^\u0002]*)\u0002/g)];
      const visible = body.replace(/\u0001[^\u0002]*\u0002?/g, "");
      const sep = separarPensamento(visible);
      if (sep.pens !== null && !jobVisto) {
        pararGen(content);
        mostrarPensando(content, sep);
      } else if (visible.trim() && !jobVisto) {
        pararGen(content);
        content.classList.add("writing");
        content.innerHTML = comMagia(renderMarkdown(stripSiteLine(visible)));
      } else if (statuses.length) {
        setStatus(statuses[statuses.length - 1][1]);
      }
      scrollDown();
    }
    const [body, extraJson] = raw.split("\u0003");
    const visible = body.replace(/\u0001[^\u0002]*\u0002?/g, "");
    let extra = {};
    try { extra = extraJson ? JSON.parse(extraJson) : {}; } catch { /* ignora */ }
    pararGen(content);
    content.classList.remove("writing");
    const fimSep = separarPensamento(visible);
    content.innerHTML = htmlPensamento(extra.pensamento ?? fimSep.pens, extra.pensou_s)
      + renderMarkdown(stripSiteLine(fimSep.resp || "(sem resposta)")) + renderExtra(extra);
    content.querySelectorAll("img.gen, video.gen-video").forEach((m) => m.classList.add("reveal"));
    setIdx(el, base + 1);
    scrollDown();
    loadConversations();
  } catch (err) {
    if (err.message === "unauthorized") return;
    // a conexão caiu durante um vídeo: ele continua sendo feito no servidor e aparece na conversa
    if (pediuVideo && currentId && !/crédito/i.test(err.message)) { busy = false; openConversation(currentId); }
    else addMessage("assistant", "Aviso: " + err.message);
  } finally {
    busy = false;
    document.body.classList.remove("thinking");
    updateSend();
    refreshUser();
    $("input").focus();
  }
}

// ---------- configurações ----------
async function renderMemorias() {
  const box = $("mem-list");
  if (!me.memory) { box.innerHTML = ""; return; }
  const d = await (await api("/api/memorias")).json();
  box.innerHTML = d.fatos.map((f) => `<div class="mem-item"><span>${esc(f.texto)}</span>
      <button data-mem="${f.id}" title="Esquecer">${icon("x")}</button></div>`).join("")
    + `<div class="mem-foot"><span>${d.fatos.length} lembranças · ${d.conversas_lembradas} conversas resumidas</span>
       ${d.fatos.length || d.conversas_lembradas ? '<button data-mem="all">Apagar memória</button>' : ""}</div>`;
}
$("mem-list").onclick = async (e) => {
  const b = e.target.closest("[data-mem]");
  if (!b) return;
  if (b.dataset.mem === "all") {
    if (!confirm("Apagar tudo o que a Xenai lembra de você?")) return;
    await api("/api/memorias", { method: "DELETE" });
  } else await api(`/api/memorias/${b.dataset.mem}`, { method: "DELETE" });
  renderMemorias();
};
$("memory").onchange = async (e) => {
  applyUser(await (await api("/api/me", { method: "PATCH", body: JSON.stringify({ memory: e.target.checked }) })).json());
  renderMemorias();
};
async function openSettings() {
  await refreshUser();
  renderMemorias();
  renderVozes();
  renderFx();
  $("settings").classList.remove("hidden");
  const sites = await (await api("/api/sites")).json();
  $("site-list").innerHTML = sites.length
    ? sites.map((s) => `<a href="/s/${s.slug}" target="_blank" rel="noopener">${icon("link")}<span>${esc(s.title)}</span></a>`).join("")
    : `<small style="color:var(--muted)">Nenhum site ainda. Use o modo Xena Code para criar.</small>`;
}
$("open-settings").onclick = openSettings;
$("close-settings").onclick = () => { $("settings").classList.add("hidden"); if (amostraAudio) amostraAudio.pause(); };
$("settings").onclick = (e) => { if (e.target.id === "settings") $("settings").classList.add("hidden"); };
$("learn").onchange = async (e) => {
  applyUser(await (await api("/api/me", { method: "PATCH", body: JSON.stringify({ learn: e.target.checked }) })).json());
};
$("edit-name").onclick = () => {
  $("name-card").classList.toggle("hidden");
  $("name-input").value = me.name;
  $("name-input").focus();
};
$("save-name").onclick = async () => {
  try {
    applyUser(await (await api("/api/me", { method: "PATCH", body: JSON.stringify({ name: $("name-input").value }) })).json());
    $("name-card").classList.add("hidden");
  } catch (e) { alert(e.message); }
};
// ---------- voz do CallHere
let amostraAudio = null;
function renderVozes() {
  const box = $("voice-list");
  if (!box || !me || !me.voices) return;
  document.querySelectorAll("#voz-vel button").forEach((b) => b.classList.toggle("on", b.dataset.vel === (me.voz_vel || "rapida")));
  box.innerHTML = me.voices.map((v) => `
    <div class="voice ${v.id === me.voice ? "sel" : ""}" data-v="${v.id}">
      <button class="voice-play" data-play="${v.id}" title="Ouvir ${esc(v.nome)}">${icon("play")}</button>
      <div class="txt"><b>${esc(v.nome)}</b><small>${esc(v.desc)}</small></div>
      <span class="voice-check"></span>
    </div>`).join("");
}
$("voz-vel").onclick = async (e) => {
  const b = e.target.closest("[data-vel]");
  if (!b || b.dataset.vel === me.voz_vel) return;
  applyUser(await (await api("/api/me", { method: "PATCH", body: JSON.stringify({ voz_vel: b.dataset.vel }) })).json());
  renderVozes();
};
$("voice-list").onclick = async (e) => {
  const play = e.target.closest("[data-play]");
  if (play) {
    const id = play.dataset.play;
    const tocandoEsta = amostraAudio && amostraAudio._id === id && !amostraAudio.paused;
    if (amostraAudio) { amostraAudio.pause(); amostraAudio = null; }
    document.querySelectorAll(".voice-play").forEach((b) => (b.innerHTML = icon("play")));
    if (tocandoEsta) return;
    play.innerHTML = '<div class="spinner"></div>';
    amostraAudio = new Audio(`/api/voz/amostra/${id}?vel=${me.voz_vel || "rapida"}`);
    amostraAudio._id = id;
    amostraAudio.onplaying = () => (play.innerHTML = icon("stop"));
    amostraAudio.onended = amostraAudio.onerror = () => (play.innerHTML = icon("play"));
    amostraAudio.play().catch(() => (play.innerHTML = icon("play")));
    return;
  }
  const item = e.target.closest("[data-v]");
  if (item && item.dataset.v !== me.voice) {
    applyUser(await (await api("/api/me", { method: "PATCH", body: JSON.stringify({ voice: item.dataset.v }) })).json());
    renderVozes();
  }
};

// ---------- efeitos visuais
function renderFx() {
  const pref = localStorage.getItem("xenai-fx") || "auto";
  document.querySelectorAll("#fx-seg button").forEach((b) => b.classList.toggle("active", b.dataset.fx === pref));
}
$("fx-seg").onclick = (e) => {
  const b = e.target.closest("[data-fx]");
  if (!b) return;
  const fx = b.dataset.fx;
  if (fx === "auto") localStorage.removeItem("xenai-fx"); else localStorage.setItem("xenai-fx", fx);
  const fraco = matchMedia("(pointer: coarse)").matches || innerWidth < 820 || / wv\)/.test(navigator.userAgent)
    || (navigator.deviceMemory && navigator.deviceMemory <= 4) || (navigator.hardwareConcurrency || 8) <= 4;
  document.documentElement.classList.toggle("lite", fx === "leve" || (fx === "auto" && fraco));
  renderFx();
};

$("logout").onclick = async () => { await fetch("/api/logout", { method: "POST" }); location.href = "/login"; };

// ---------- interface ----------
function autoGrow() { const t = $("input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 200) + "px"; }
function updateSend() {
  const has = $("input").value.trim() || pending.some((a) => a.id);
  $("send").disabled = busy || !has || pending.some((a) => a.kind === "loading");
}
function toggleSidebar(show) {
  $("sidebar").classList.toggle("closed", !show);
  $("open-side").classList.toggle("hidden", show);
}

$("input").addEventListener("input", () => { autoGrow(); updateSend(); });
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && window.innerWidth >= 768) { e.preventDefault(); send(); }
});
$("composer").onsubmit = (e) => { e.preventDefault(); send(); };
$("new-chat").onclick = () => newChat("chat");
$("new-code").onclick = () => newChat("code");
$("close-side").onclick = () => toggleSidebar(false);
$("open-side").onclick = () => toggleSidebar(true);
$("t-attach").onclick = () => $("file").click();
$("file").onchange = (e) => { uploadFiles([...e.target.files]); e.target.value = ""; };
$("t-think").onclick = () => {
  thinkOn = !thinkOn; localStorage.setItem("xenai-pensar", thinkOn ? "1" : "0");
  if (thinkOn) { imageMode = false; videoMode = false; }
  updateTools(); $("input").focus();
};
$("t-image").onclick = () => { imageMode = !imageMode; if (imageMode) { searchOn = false; videoMode = false; } updateTools(); $("input").focus(); };
$("t-video").onclick = () => { videoMode = !videoMode; if (videoMode) { searchOn = false; imageMode = false; } updateTools(); $("input").focus(); };
$("t-search").onclick = () => { searchOn = !searchOn; if (searchOn) { imageMode = false; videoMode = false; } updateTools(); $("input").focus(); };
$("t-code").onclick = () => {
  const target = currentMode === "code" ? "chat" : "code";
  if (currentId) newChat(target); else { setMode(target); showWelcome(); }
};
document.addEventListener("paste", (e) => {
  const files = [...(e.clipboardData?.files || [])];
  if (files.length) { e.preventDefault(); uploadFiles(files); }
});

(async function init() {
  await refreshUser();
  if (window.innerWidth < 768) toggleSidebar(false);
  setMode("chat");
  showWelcome();
  loadConversations();
})();

// ---------- luz dinâmica (só no modo completo, no máximo 1x por quadro) ----------
(() => {
  const au = document.querySelector(".aurora");
  let pend = null;
  addEventListener("pointermove", (e) => {
    if (document.documentElement.classList.contains("lite") || e.pointerType === "touch") return;
    const first = !pend;
    pend = e;
    if (first) requestAnimationFrame(() => {
      au.style.setProperty("--mx", pend.clientX + "px");
      au.style.setProperty("--my", pend.clientY + "px");
      const card = pend.target.closest && pend.target.closest(".suggestions button");
      if (card) {
        const r = card.getBoundingClientRect();
        card.style.setProperty("--lx", `${pend.clientX - r.left}px`);
        card.style.setProperty("--ly", `${pend.clientY - r.top}px`);
      }
      pend = null;
    });
  }, { passive: true });
})();


// ---------- ações nas mensagens e nos blocos de código ----------
const EXT = { python: "py", py: "py", html: "html", javascript: "js", js: "js", css: "css", json: "json", csv: "csv",
  sql: "sql", bash: "sh", sh: "sh", java: "java", c: "c", cpp: "cpp", typescript: "ts", ts: "ts", md: "md",
  markdown: "md", svg: "svg", php: "php", go: "go", rust: "rs", kotlin: "kt", xml: "xml", yaml: "yml" };
function baixarTexto(nome, texto) {
  if (window.XenaiNativo) {   // no app Android, salva direto na pasta Downloads
    const b64 = btoa(unescape(encodeURIComponent(texto)));
    if (XenaiNativo.salvarArquivo(nome, b64)) return;
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([texto], { type: "application/octet-stream" }));
  a.download = nome;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
function feito(btn, txt = "Copiado") {
  const old = btn.innerHTML;
  btn.innerHTML = icon("check") + (btn.querySelector("span") ? `<span>${txt}</span>` : "");
  setTimeout(() => (btn.innerHTML = old), 1400);
}
$("messages").addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]");
  if (b) {
    const box = b.closest(".codebox");
    const code = box.querySelector("code").textContent;
    const lang = box.dataset.lang;
    if (b.dataset.act === "copy") { navigator.clipboard?.writeText(code); feito(b); }
    if (b.dataset.act === "dl") {
      const ext = EXT[lang] || "txt";
      const nomes = { py: "script.py", html: "index.html", js: "script.js", css: "style.css" };
      baixarTexto(nomes[ext] || `arquivo.${ext}`, code); feito(b, "Baixado");
    }
    if (b.dataset.act === "run") abrirPreview(lang, code);
    return;
  }
  const sv = e.target.closest("[data-site-view]");
  if (sv) { abrirPreview("site", sv.dataset.siteView); return; }
  const ma = e.target.closest("[data-mact]");
  if (ma) {
    const msg = ma.closest(".msg");
    if (ma.dataset.mact === "copy") {
      const c = msg.querySelector(".content").cloneNode(true);
      c.querySelectorAll(".msg-acts, .code-head, .site-actions").forEach((x) => x.remove());
      navigator.clipboard?.writeText(c.innerText.trim()); feito(ma);
    }
    if (ma.dataset.mact === "fwd") abrirEncaminhar(currentId, [+msg.dataset.idx]);
  }
});

// ---------- encaminhar conversa / mensagem (com imagens, vídeos e arquivos) ----------
let fwdOrigem = null;
async function abrirEncaminhar(cid, indices) {
  if (!cid) return;
  fwdOrigem = { cid, indices };
  $("fwd-what").textContent = indices ? "A mensagem (e as imagens, vídeos ou arquivos dela) vai junto para a Xenai continuar."
    : "A conversa inteira (com imagens, vídeos e arquivos) vai junto para a Xenai continuar de onde parou.";
  const list = await (await api("/api/conversations")).json();
  $("fwd-list").innerHTML = `<button class="new" data-to="new">${icon("plus")}<span>Nova conversa</span></button>
    <button class="new" data-to="code">${icon("code")}<span>Nova no Xena Code</span></button>`
    + list.map((c) => `<button data-to="${c.id}">${icon(c.mode === "code" ? "code" : "chat")}<span>${esc(c.title)}</span></button>`).join("");
  $("fwd").classList.remove("hidden");
}
$("close-fwd").onclick = () => $("fwd").classList.add("hidden");
$("fwd").onclick = (e) => { if (e.target.id === "fwd") $("fwd").classList.add("hidden"); };
$("fwd-list").onclick = async (e) => {
  const b = e.target.closest("[data-to]");
  if (!b || !fwdOrigem || busy) return;
  b.innerHTML = '<div class="spinner"></div><span>Encaminhando...</span>';
  try {
    const itens = await (await api("/api/forward", { method: "POST", body: JSON.stringify(fwdOrigem) })).json();
    $("fwd").classList.add("hidden");
    const to = b.dataset.to;
    if (to === "new") newChat("chat");
    else if (to === "code") newChat("code");
    else await openConversation(+to);
    pending = itens; renderPending(); updateSend();
    $("input").focus();
  } catch (err) { alert(err.message); $("fwd").classList.add("hidden"); }
};

// ---------- visualizar código (HTML, JavaScript, SVG e Python) ----------
let pvAtual = null, pvLog = "";
const CAPTURA = `<script>(function(){var out=[];function env(){try{parent.postMessage({xenaiPreview:1,log:out.join("\\n").slice(-6000)},"*")}catch(e){}}
window.addEventListener("error",function(e){out.push("Erro: "+e.message+(e.lineno?" (linha "+e.lineno+")":""));env()});
["log","info","warn","error"].forEach(function(k){var o=console[k];console[k]=function(){out.push(Array.prototype.map.call(arguments,function(a){try{return typeof a==="object"?JSON.stringify(a):String(a)}catch(e){return String(a)}}).join(" "));env();o.apply(console,arguments)}});
window.addEventListener("load",env)})()<\/script>`;
function paginaPython(code) {
  const js = JSON.stringify(code).replace(/</g, "\\u003c");
  return `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0;font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;background:#0f0f10;color:#e8e8e8}
#st{padding:10px 14px;color:#c58af9;border-bottom:1px solid #26262a;font-family:system-ui,sans-serif}
pre{margin:0;padding:14px;white-space:pre-wrap;word-break:break-word}.e{color:#f87171}img{max-width:100%;background:#fff;display:block;margin:10px 14px}</style></head>
<body><div id="st">Carregando o Python (a primeira vez demora alguns segundos)...</div><pre id="out"></pre><div id="plots"></div>
<script src="https://cdn.jsdelivr.net/pyodide/v0.27.2/full/pyodide.js"><\/script>
<script>
const code=${js};const out=document.getElementById("out"),st=document.getElementById("st");let log="";
function add(t,err){log+=t+"\\n";const s=document.createElement("span");if(err)s.className="e";s.textContent=t+"\\n";out.appendChild(s);env()}
function env(){parent.postMessage({xenaiPreview:1,log:log.slice(-6000)},"*")}
window.mostrarGrafico=function(b64){const i=document.createElement("img");i.src="data:image/png;base64,"+b64;document.getElementById("plots").appendChild(i);log+="[gráfico gerado]\\n";env()};
(async()=>{try{if(typeof loadPyodide==="undefined")throw new Error("Não consegui carregar o Python. Verifique a internet.");
const py=await loadPyodide({stdout:t=>add(t),stderr:t=>add(t,true)});st.textContent="Rodando...";
await py.loadPackagesFromImports(code);
py.runPython("import builtins, js\\nbuiltins.input = lambda p='': (js.prompt(str(p)) or '')");
if(/matplotlib|pyplot/.test(code)){py.runPython("import matplotlib\\nmatplotlib.use('Agg')\\nimport matplotlib.pyplot as plt, io, base64, js\\ndef _show(*a, **k):\\n    b=io.BytesIO(); plt.savefig(b, format='png', bbox_inches='tight'); plt.close('all'); js.mostrarGrafico(base64.b64encode(b.getvalue()).decode())\\nplt.show=_show")}
await py.runPythonAsync(code);
if(/matplotlib|pyplot/.test(code))py.runPython("import matplotlib.pyplot as plt\\nif plt.get_fignums(): plt.show()");
st.textContent=log.trim()?"Concluído":"Concluído (o código não imprimiu nada)";}
catch(e){add(String(e.message||e).split("\\n").slice(-6).join("\\n"),true);st.textContent="O código deu erro";}env()})();
<\/script></body></html>`;
}
function abrirPreview(lang, code) {
  pvAtual = { lang, code }; pvLog = "";
  const f = $("pv-frame");
  f.removeAttribute("src"); f.removeAttribute("srcdoc");
  $("pv-send").classList.toggle("hidden", lang === "site");
  if (lang === "site") {
    $("pv-title").textContent = "Site publicado";
    f.src = `/s/${code}`;
  } else if (lang.startsWith("py")) {
    $("pv-title").textContent = "Python";
    f.srcdoc = paginaPython(code);
  } else if (lang === "javascript" || lang === "js") {
    $("pv-title").textContent = "JavaScript";
    f.srcdoc = `<!doctype html><meta charset="utf-8"><style>body{margin:0;font:14px ui-monospace,monospace;background:#0f0f10;color:#e8e8e8}pre{padding:14px;white-space:pre-wrap}</style><pre id="o"></pre>${CAPTURA}
<script>(function(){var o=document.getElementById("o"),l=console.log;console.log=function(){o.textContent+=Array.prototype.join.call(arguments," ")+"\\n";l.apply(console,arguments)}})()<\/script><script>${code.replace(/<\/script/gi, "<\\/script")}<\/script>`;
  } else {
    $("pv-title").textContent = lang === "svg" ? "SVG" : "Visualização do HTML";
    f.srcdoc = /<head[^>]*>/i.test(code) ? code.replace(/<head[^>]*>/i, (m) => m + CAPTURA) : CAPTURA + code;
  }
  $("preview").classList.remove("hidden");
}
addEventListener("message", (e) => {
  if (e.source === $("pv-frame").contentWindow && e.data && e.data.xenaiPreview) pvLog = e.data.log || "";
});
function fecharPreview() { $("preview").classList.add("hidden"); $("pv-frame").removeAttribute("srcdoc"); $("pv-frame").removeAttribute("src"); }
$("close-preview").onclick = fecharPreview;
$("pv-rerun").onclick = () => pvAtual && abrirPreview(pvAtual.lang, pvAtual.code);
$("pv-send").onclick = () => {
  const res = pvLog.trim();
  $("input").value = res
    ? `Rodei o código e o resultado foi este:\n\`\`\`\n${res}\n\`\`\`\n${/erro|error|traceback/i.test(res) ? "Pode corrigir?" : "O que acha?"}`
    : "Rodei o código e ele não mostrou nenhuma saída nem erro.";
  fecharPreview(); autoGrow(); updateSend(); $("input").focus();
};

// ---------- encaminhar conversa pela lista lateral
let convCache = [];
const _loadConv = loadConversations;
loadConversations = async function () {
  await _loadConv();
  convCache = await (await api("/api/conversations")).json();
  $("conv-list").querySelectorAll(".conv").forEach((el) => {
    if (el.querySelector("[data-fwdconv]")) return;
    const b = document.createElement("button");
    b.title = "Encaminhar conversa"; b.dataset.fwdconv = "1"; b.innerHTML = icon("forward");
    el.querySelector(".acts").prepend(b);
  });
};
$("conv-list").addEventListener("click", (e) => {
  const b = e.target.closest("[data-fwdconv]");
  if (!b) return;
  e.stopPropagation();
  const idx = [...$("conv-list").children].indexOf(b.closest(".conv"));
  if (convCache[idx]) abrirEncaminhar(convCache[idx].id, null);
}, true);

// ---------- arquivos encaminhados de outros apps (app Android: "Compartilhar > Xenai")
// O app entrega os arquivos em pedaços, só para esta página (nunca para as visualizações de código).
let shareRecebendo = null;
window.xenaiShareInicio = (info) => {
  shareRecebendo = { info, partes: (info.itens || []).map(() => []) };
  if (!busy) newChat("chat");
  if (info.texto) { $("input").value = info.texto; autoGrow(); updateSend(); }
  if ((info.itens || []).length) { pending.push({ name: "Recebendo do outro app...", kind: "loading", share: 1 }); renderPending(); }
};
window.xenaiSharePedaco = (i, b64) => {
  if (!shareRecebendo) return;
  const bin = atob(b64); const u8 = new Uint8Array(bin.length);
  for (let k = 0; k < bin.length; k++) u8[k] = bin.charCodeAt(k);
  shareRecebendo.partes[i].push(u8);
};
window.xenaiShareFim = async () => {
  if (!shareRecebendo) return;
  const { info, partes } = shareRecebendo;
  shareRecebendo = null;
  pending = pending.filter((a) => !a.share); renderPending();
  const files = (info.itens || []).map((it, k) => new File(partes[k], it.nome, { type: it.tipo }));
  if (files.length) await uploadFiles(files);
  updateSend();
};


// ---------- gerador de vídeo: V1 / V2, formato e duração ----------
const VIDEO_INFO = {
  v1: "imagens com movimento",
  v2: "animação quadro a quadro",
  v3: "permanência + efeitos sonoros",
};
const PROXIMO_V = { v1: "v2", v2: "v3", v3: "v1" };
function renderImgOpts() {
  const mostrar = imageMode && currentMode !== "code";
  $("img-opts").classList.toggle("hidden", !mostrar);
  if (!mostrar) return;
  $("io-v").textContent = imgModelo.toUpperCase();
  $("io-vdesc").textContent = imgModelo === "v2" ? "com permanência" : "rápida";
  $("io-model").classList.toggle("v2", imgModelo === "v2");
  $("io-info").textContent = imgModelo === "v2"
    ? "V2: mantém o mesmo personagem, cores e estilo nas próximas imagens desta conversa, com mais detalhes (~15 s)."
    : "V1: imagem nova e rápida a cada pedido (~8 s).";
}
$("io-model").onclick = () => { imgModelo = imgModelo === "v1" ? "v2" : "v1"; localStorage.setItem("xenai-img-modelo", imgModelo); renderImgOpts(); };
function cenasPara(seg) { return Math.max(2, Math.min(45, Math.round(seg / 7))); }
function estimarMin(seg, modelo) {
  const n = cenasPara(seg);
  const q = Math.min(20, Math.ceil(Math.max(7, seg / n) * 2.5));
  const s = modelo === "v3" ? n * (8 + q * 4.5 + 6) + 40
    : modelo === "v2" ? n * (7 + 7 * 3.5 + 4) + 25 : n * 9 + seg * 0.25 + 25;
  return Math.max(1, Math.round(s / 60));
}
function renderVideoOpts() {
  const box = $("video-opts");
  const mostrar = videoMode && currentMode !== "code";
  box.classList.toggle("hidden", !mostrar);
  if (!mostrar) return;
  $("vo-v").textContent = videoOpts.modelo.toUpperCase();
  $("vo-vdesc").textContent = VIDEO_INFO[videoOpts.modelo];
  $("vo-model").classList.toggle("v2", videoOpts.modelo === "v2");
  $("vo-model").classList.toggle("v3", videoOpts.modelo === "v3");
  document.querySelectorAll("#vo-format button").forEach((b) => b.classList.toggle("on", b.dataset.f === videoOpts.formato));
  $("vo-dur").value = String(videoOpts.segundos);
  const n = cenasPara(videoOpts.segundos);
  $("vo-info").textContent = ({
      v1: "V1: uma imagem por cena com movimento de câmera (mais rápido). ",
      v2: "V2: a IA desenha e anima cada quadro da cena (mais fluido). ",
      v3: "V3: mesmo personagem e estilo do começo ao fim, 2,5x mais quadros desenhados, 30 quadros por segundo e efeitos sonoros. ",
    })[videoOpts.modelo]
    + `Fica pronto em ~${estimarMin(videoOpts.segundos, videoOpts.modelo)} min · usa ${n} créditos de imagem · com narração${videoOpts.modelo === "v3" ? ", trilha e efeitos sonoros" : " e trilha"}.`;
}
function salvarVideoOpts() { localStorage.setItem("xenai-video", JSON.stringify(videoOpts)); renderVideoOpts(); }
$("vo-model").onclick = () => { videoOpts.modelo = PROXIMO_V[videoOpts.modelo] || "v1"; salvarVideoOpts(); };
$("vo-format").onclick = (e) => { const b = e.target.closest("[data-f]"); if (b) { videoOpts.formato = b.dataset.f; salvarVideoOpts(); } };
$("vo-dur").onchange = (e) => { videoOpts.segundos = +e.target.value; salvarVideoOpts(); };

// ---------- caixa "criando": quadrado roxo e preto que vai tirando o desfoque ----------
const ESTRELA = '<svg viewBox="0 0 24 24"><defs><linearGradient id="gmg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#8ab4f8"/><stop offset=".5" stop-color="#c58af9"/><stop offset="1" stop-color="#f0b3ff"/></linearGradient></defs><path fill="url(#gmg)" d="M12 1.5c.6 5.2 4.3 8.9 10.5 10.5-6.2 1.6-9.9 5.3-10.5 10.5-.6-5.2-4.3-8.9-10.5-10.5C7.7 10.4 11.4 6.7 12 1.5z"/></svg>';
const MAGIA = `<span class="magic">${ESTRELA}<i></i><i></i><i></i><i></i></span>`;
function comMagia(html) {   // a estrela mágica fica grudada no fim do texto que está sendo escrito
  const m = html.match(/<\/(p|li)>(<\/(ul|ol)>)?\s*$/);
  return m ? html.slice(0, m.index) + MAGIA + html.slice(m.index) : html + MAGIA;
}
function setGen(content, { tipo, formato, msg, p, previa, hint }) {
  let box = content.querySelector(".gen-box");
  if (!box) {
    content.classList.remove("writing");
    content.innerHTML = `<div class="gen-box ${formato || "quadrado"}"><div class="mesh"></div><img class="prev hidden" alt="">
      <div class="hint"></div><div class="lbl">${ESTRELA}<span></span><b></b></div><div class="bar"></div></div>`;
    box = content.querySelector(".gen-box");
    box.dataset.tipo = tipo;
  }
  if (p != null) box.style.setProperty("--p", Math.max(0, Math.min(1, p)).toFixed(3));
  if (msg != null) box.querySelector(".lbl span").textContent = msg;
  const pc = parseFloat(box.style.getPropertyValue("--p") || 0);
  box.querySelector(".lbl b").textContent = `${Math.round(pc * 100)}%`;
  if (hint != null) box.querySelector(".hint").textContent = hint;
  if (previa) {
    const img = box.querySelector(".prev");
    if (img.getAttribute("src") !== previa) { img.src = previa; img.classList.remove("hidden"); }
  }
  return box;
}
function mostrarGenImagem(content, msg) {
  setGen(content, { tipo: "imagem", formato: "quadrado", msg });
  if (content._genTimer) return;
  const t0 = performance.now();
  content._genTimer = setInterval(() => {   // a imagem leva ~6 s: o desfoque vai saindo nesse ritmo
    const t = (performance.now() - t0) / 1000;
    setGen(content, { p: 0.95 * (1 - Math.exp(-t / 4.5)) });
  }, 120);
}
function pararGen(content) { if (content._genTimer) { clearInterval(content._genTimer); content._genTimer = null; } }

// vídeo sendo produzido em segundo plano: mostra o progresso e atualiza quando ficar pronto
const acompanhando = new Set();
function acompanharVideo(el, jid, op) {
  const content = el.querySelector(".content");
  const fmt = op && op.formato ? op.formato : "horizontal";
  const desc = op ? `${(op.modelo || "v1").toUpperCase()} · ${fmt} · ${op.segundos >= 60 ? op.segundos / 60 + " min" : op.segundos + " s"}` : "";
  setGen(content, { tipo: "video", formato: fmt, msg: "Na fila...", p: 0.01,
    hint: `Criando seu vídeo ${desc}. Pode sair do app: ele aparece aqui quando ficar pronto.` });
  if (acompanhando.has(jid)) return;
  acompanhando.add(jid);
  const cidDoVideo = currentId;
  const tick = async () => {
    if (!document.body.contains(el) || !el.querySelector(".gen-box")) { acompanhando.delete(jid); return; }
    try {
      const j = await (await api(`/api/jobs/${jid}`)).json();
      if (j.status === "fila" || j.status === "rodando") {
        setGen(content, { msg: j.msg, p: Math.max(0.01, j.progresso || 0), previa: j.previa });
        setTimeout(tick, 2500);
        return;
      }
    } catch { setTimeout(tick, 6000); return; }
    acompanhando.delete(jid);
    setGen(content, { msg: "Pronto!", p: 1 });
    if (currentId === cidDoVideo && !busy) {
      await openConversation(cidDoVideo);
      const vs = document.querySelectorAll("#messages video.gen-video");
      if (vs.length) { vs[vs.length - 1].classList.add("reveal"); vs[vs.length - 1].scrollIntoView({ block: "center" }); }
    }
    refreshUser();
  };
  setTimeout(tick, 1200);
}


// ---------- modo Pensar: o raciocínio aparece numa caixa que dá para abrir ----------
function separarPensamento(v) {
  const i = v.indexOf("\u0005");
  if (i < 0) return { pens: null, resp: v, pensando: false };
  const j = v.indexOf("\u0006", i);
  return { pens: v.slice(i + 1, j < 0 ? undefined : j), resp: v.slice(0, i) + (j < 0 ? "" : v.slice(j + 1)), pensando: j < 0 };
}
function htmlPensamento(pens, secs, aberto = false, pensando = false) {
  if (pens == null || (!pensando && !String(pens).trim())) return "";
  const rot = pensando ? "Pensando..." : secs ? `Pensou por ${secs} s` : "Pensou";
  return `<details class="pensar${pensando ? " ativo" : ""}"${aberto ? " open" : ""}><summary>${ESTRELA}<span>${rot}</span>${icon("chev")}</summary>
    <div class="pensar-txt">${renderMarkdown(String(pens).trim() || "...")}</div></details>`;
}
function mostrarPensando(content, { pens, resp, pensando }) {
  let box = content.querySelector(":scope > details.pensar");
  if (!box) {
    content.innerHTML = htmlPensamento(pens, 0, true, true) + `<div class="resp"></div>`;
    box = content.querySelector(":scope > details.pensar");
    content._t0 = performance.now();
  }
  const secs = Math.round((performance.now() - (content._t0 || performance.now())) / 1000);
  box.classList.toggle("ativo", pensando);
  box.querySelector("summary span").textContent = pensando ? `Pensando... ${secs ? secs + " s" : ""}` : `Pensou por ${secs} s`;
  box.querySelector(".pensar-txt").innerHTML = (pensando ? comMagia(renderMarkdown(pens.trim() || "...")) : renderMarkdown(pens.trim() || "..."));
  if (!pensando && !box.dataset.fechou) { box.open = false; box.dataset.fechou = "1"; }
  const r = content.querySelector(":scope > .resp");
  content.classList.toggle("writing", !pensando && !!resp.trim());
  r.innerHTML = resp.trim() ? comMagia(renderMarkdown(stripSiteLine(resp))) : "";
  if (pensando) { const t = box.querySelector(".pensar-txt"); t.scrollTop = t.scrollHeight; }
}

// ---------- Tarefas ----------
function dataLocalInput(d) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
async function carregarTarefas() {
  const r = await (await api("/api/tarefas")).json();
  const box = $("t-lista");
  if (!r.tarefas.length) {
    box.innerHTML = `<div class="t-vazio">${icon("tasks", "i")}<span>Nenhuma tarefa ainda.</span></div>`;
    return;
  }
  box.innerHTML = "";
  for (const t of r.tarefas) {
    const el = document.createElement("div");
    el.className = "card t-item" + (t.ativa ? "" : " off") + (t.nova ? " nova" : "");
    el.innerHTML = `<div class="t-info"><b></b><small>${icon("clock", "i sm")}<span></span></small></div>
      <div class="t-acts">
        ${t.conversation_id ? `<button class="icon-btn" data-a="abrir" title="Ver resultados">${icon("msg")}</button>` : ""}
        <button class="icon-btn" data-a="agora" title="Fazer agora">${icon("play")}</button>
        <label class="switch" title="${t.ativa ? "Pausar" : "Ativar"}"><input type="checkbox" ${t.ativa ? "checked" : ""}><span></span></label>
        <button class="icon-btn" data-a="apagar" title="Apagar">${icon("trash")}</button>
      </div>`;
    el.querySelector("b").textContent = t.titulo;
    el.querySelector("small span").textContent = t.ativa ? t.quando : (t.proxima ? "Pausada" : "Concluída");
    el.querySelector("input").onchange = async (e) => {
      const res = await api(`/api/tarefas/${t.id}`, { method: "PATCH", body: JSON.stringify({ ativa: e.target.checked }) }).catch((err) => { alert(err.message); });
      carregarTarefas();
    };
    el.querySelectorAll("[data-a]").forEach((b) => b.onclick = async () => {
      if (b.dataset.a === "abrir") { $("tarefas").classList.add("hidden"); openConversation(t.conversation_id); }
      if (b.dataset.a === "apagar" && confirm("Apagar esta tarefa?")) { await api(`/api/tarefas/${t.id}`, { method: "DELETE" }); carregarTarefas(); }
      if (b.dataset.a === "agora") {
        await api(`/api/tarefas/${t.id}/agora`, { method: "POST" });
        b.innerHTML = `<div class="spinner"></div>`; b.disabled = true;
        setTimeout(() => { carregarTarefas(); loadConversations(); }, 20000);
      }
    });
    box.appendChild(el);
  }
}
async function abrirTarefas() {
  const d = new Date(Date.now() + 60 * 60 * 1000); d.setMinutes(0, 0, 0);
  if (!$("t-quando").value) $("t-quando").value = dataLocalInput(d);
  $("t-erro").classList.add("hidden");
  $("tarefas").classList.remove("hidden");
  await carregarTarefas();
  api("/api/tarefas/vistas", { method: "POST" }).then(() => verNovidades(true));
  if (window.innerWidth < 768) toggleSidebar(false);
}
$("open-tarefas").onclick = abrirTarefas;
$("close-tarefas").onclick = () => $("tarefas").classList.add("hidden");
$("t-form").onsubmit = async (e) => {
  e.preventDefault();
  const prompt = $("t-prompt").value.trim();
  const quando = new Date($("t-quando").value).getTime();
  if (!prompt || !quando) return;
  try {
    await api("/api/tarefas", { method: "POST", body: JSON.stringify({ prompt, quando, repetir: $("t-repetir").value, tz: new Date().getTimezoneOffset() }) });
    $("t-prompt").value = "";
    $("t-erro").classList.add("hidden");
    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission().catch(() => {});
    carregarTarefas();
  } catch (err) { $("t-erro").textContent = err.message; $("t-erro").classList.remove("hidden"); }
};
let novasAntes = null;
async function verNovidades(silencio = false) {
  try {
    const r = await (await api("/api/tarefas/novidades")).json();
    $("t-badge").textContent = r.novas;
    $("t-badge").classList.toggle("hidden", !r.novas);
    $("open-side").classList.toggle("tem-novidade", r.novas > 0);
    if (!silencio && novasAntes !== null && r.novas > novasAntes) {
      loadConversations();
      const t = r.itens[r.itens.length - 1];
      if ("Notification" in window && Notification.permission === "granted" && document.hidden) {
        try { new Notification("Xenai: tarefa feita", { body: t ? t.titulo : "", icon: "/static/logo.svg" }); } catch { /* ignora */ }
      }
      if (t && t.conversation_id === currentId && !busy) openConversation(currentId);
    }
    novasAntes = r.novas;
  } catch { /* sem conexão: tenta de novo depois */ }
}
setInterval(verNovidades, 45000);
setTimeout(verNovidades, 3000);

// ===================================================================
// Xenai Hub: eventos com missões (+10 mensagens e +10 imagens cada)
// ===================================================================
const HUB_ATALHO = {   // botão "Fazer": leva a pessoa direto para a missão
  "natal26-ola": () => preencher("Feliz Natal, Xenai!"),
  "natal26-img": () => preencher("Papai Noel com suas renas voando sobre uma cidade com neve", "imagem"),
  "natal26-ceia": () => preencher("Me passa uma receita fácil de rabanada para a ceia de Natal?"),
  "natal26-voz": () => $("open-call").click(),
  "natal26-video": () => preencher("Papai Noel entregando presentes numa noite de neve", "video"),
  "ano27-meta": () => preencher("Minha meta para 2027 é "),
  "ano27-fogos": () => preencher("Fogos de artifício coloridos sobre a praia de Copacabana na virada do ano", "imagem"),
  "ano27-site": () => { newChat("code"); preencher("Crie um site com contagem regressiva para o Ano Novo de 2027"); },
  "ano27-tarefa": () => abrirTarefas(),
  "pp-msgs": () => preencher("Oi Xenai! O que você sabe fazer?"),
  "pp-pensar": () => { if (!thinkOn) $("t-think").click(); preencher("Quanto é 15% de 240 mais o dobro de 37?"); },
  "pp-pesquisa": () => { if (!searchOn) $("t-search").click(); preencher("Quais são as notícias de hoje?"); },
  "pp-arquivo": () => $("file").click(),
  "pp-site": () => { newChat("code"); preencher("Crie um site de portfólio simples e bonito"); },
};
function preencher(texto, modo) {
  if (modo === "imagem" && !imageMode) $("t-image").click();
  if (modo === "video" && !videoMode) $("t-video").click();
  const inp = $("input");
  inp.value = texto; inp.dispatchEvent(new Event("input")); inp.focus();
  inp.setSelectionRange(texto.length, texto.length);
}
function hubQuando(ev) {
  if (ev.sempre) return `<span class="hub-pill vivo">Sempre disponível</span>`;
  const dia = (t) => new Date(t * 1000).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
  if (ev.estado === "futuro") return `<span class="hub-pill">${icon("lock")} Começa ${dia(ev.inicio)}</span>`;
  const resta = Math.ceil((ev.fim * 1000 - Date.now()) / 86400000);
  return `<span class="hub-pill vivo">Ao vivo · ${resta <= 1 ? "termina hoje" : `termina em ${resta} dias`}</span>`;
}
function hubBadge(n) {
  $("hub-badge").textContent = n;
  $("hub-badge").classList.toggle("hidden", !n);
}
async function carregarHub() {
  const d = await (await api("/api/hub")).json();
  hubBadge(d.para_resgatar);
  const box = $("hub-lista");
  box.innerHTML = "";
  for (const ev of d.eventos) {
    const feitas = ev.missoes.filter((m) => m.resgatada).length;
    const el = document.createElement("section");
    el.className = "hub-ev" + (ev.estado === "futuro" ? " futuro" : "");
    el.dataset.tema = ev.tema;
    el.innerHTML = `<div class="hub-capa"><div class="hub-ico">${icon(ev.icone, "i")}</div>
        <div class="hub-txt"><h4></h4><p></p></div>${hubQuando(ev)}</div>
      <div class="hub-barra" title="${feitas} de ${ev.missoes.length} missões resgatadas"><i style="width:${(100 * feitas) / ev.missoes.length}%"></i></div>
      <div class="hub-missoes"></div>`;
    el.querySelector("h4").textContent = ev.titulo;
    el.querySelector(".hub-txt p").textContent = `${ev.desc} ${feitas}/${ev.missoes.length} missões.`;
    const lista = el.querySelector(".hub-missoes");
    for (const m of ev.missoes) {
      const li = document.createElement("div");
      li.className = "hub-m" + (m.resgatada ? " ok" : "");
      const barra = m.meta > 1 && !m.resgatada ? `<div class="mp"><i style="width:${(100 * m.progresso) / m.meta}%"></i></div>` : "";
      let botao;
      if (ev.estado === "futuro") botao = `<button class="hub-acao" disabled>${icon("lock")} Em breve</button>`;
      else if (m.resgatada) botao = `<span class="hub-acao feito">${icon("check")} Resgatado</span>`;
      else if (m.feita) botao = `<button class="hub-acao resgatar" data-r="${m.id}">${icon("gift")} Resgatar</button>`;
      else botao = `<button class="hub-acao" data-f="${m.id}">Fazer${m.meta > 1 ? ` · ${m.progresso}/${m.meta}` : ""}</button>`;
      li.innerHTML = `<div class="mi">${icon(m.resgatada ? "check" : m.icone)}</div>
        <div class="mt"><b></b><small></small>${barra}</div>${botao}`;
      li.querySelector("b").textContent = m.titulo;
      li.querySelector("small").textContent = m.desc;
      if (!m.resgatada) li.querySelector("b").insertAdjacentHTML("beforeend", ` <em class="hub-tag">+${d.premio.msgs} msgs · +${d.premio.imgs} imgs</em>`);
      lista.appendChild(li);
    }
    box.appendChild(el);
  }
  box.querySelectorAll("[data-f]").forEach((b) => b.onclick = () => {
    $("hub").classList.add("hidden");
    if (window.innerWidth < 768) toggleSidebar(false);
    (HUB_ATALHO[b.dataset.f] || (() => $("input").focus()))();
  });
  box.querySelectorAll("[data-r]").forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api("/api/hub/resgatar", { method: "POST", body: JSON.stringify({ missao: b.dataset.r }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || "Não deu para resgatar agora.");
      premioHub(j.premio);
      await refreshUser();
      await carregarHub();
    } catch (e) { alert(e.message); b.disabled = false; }
  });
}
function premioHub(p) {
  let el = document.querySelector(".hub-premio");
  if (!el) { el = document.createElement("div"); el.className = "hub-premio"; document.body.appendChild(el); }
  el.innerHTML = `<b>+${p.msgs} mensagens · +${p.imgs} imagens</b><span>Missão concluída. Os créditos já estão na sua conta.</span>`;
  el.classList.add("on");
  clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove("on"), 2600);
}
$("open-hub").onclick = async () => {
  $("hub").classList.remove("hidden");
  if (window.innerWidth < 768) toggleSidebar(false);
  try { await carregarHub(); } catch (_) { $("hub-lista").textContent = "Não consegui carregar os eventos agora."; }
};
$("close-hub").onclick = () => $("hub").classList.add("hidden");
$("hub").addEventListener("click", (e) => { if (e.target.id === "hub") $("hub").classList.add("hidden"); });
// avisa na barra lateral quando tem missão pronta para resgatar
async function verHub() { try { hubBadge((await (await api("/api/hub")).json()).para_resgatar); } catch (_) {} }
setTimeout(verHub, 3000);
setInterval(verHub, 60000);
