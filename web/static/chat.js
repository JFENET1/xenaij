const $ = (id) => document.getElementById(id);
const icon = (name, cls = "i sm") => `<svg class="${cls}"><use href="#i-${name}"/></svg>`;

let me = null;
let currentId = null;
let currentMode = "chat";      // "chat" | "code"
let busy = false;
let pending = [];               // anexos prontos para enviar
let imageMode = false;
let searchOn = false;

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
      const code = part.replace(/^[a-zA-Z0-9]*\n/, "");
      html += `<pre><code>${esc(code)}</code></pre>`;
      return;
    }
    for (const b of esc(part).split(/\n{2,}/)) {
      const lines = b.split("\n").filter((l) => l.trim() !== "");
      if (!lines.length) continue;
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
function renderExtra(extra) {
  let html = "";
  if (extra && extra.site) {
    const url = `${location.origin}/s/${extra.site}`;
    html += `<a class="site-card" href="/s/${extra.site}" target="_blank" rel="noopener">
      ${icon("link", "i")}<div><b>Site publicado</b><br><span style="font-size:13px">${esc(url)}</span></div></a>`;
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
function attachmentsHtml(list) {
  if (!list || !list.length) return "";
  return `<div class="attach-row">${list.map((a) =>
    a.kind === "imagem" && a.url
      ? `<img class="thumb" src="${a.url}" alt="${esc(a.name)}">`
      : `<span class="chip">${icon("file")}<span>${esc(a.name)}</span></span>`
  ).join("")}</div>`;
}
function addMessage(role, text, extra = {}) {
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
    el.querySelector(".content").innerHTML = text ? renderMarkdown(stripSiteLine(text)) + renderExtra(extra) : "";
  }
  thread().appendChild(el);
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
  $("t-search").classList.toggle("hidden", code);
  if (code) { imageMode = false; searchOn = false; updateTools(); }
  $("input").placeholder = code ? "Descreva o site que você quer criar" : "Pergunte alguma coisa para a Xenai";
}
function updateTools() {
  $("t-image").classList.toggle("on", imageMode);
  $("t-search").classList.toggle("on", searchOn);
  if (currentMode !== "code") {
    $("input").placeholder = imageMode ? "Descreva a imagem que você quer gerar" : "Pergunte alguma coisa para a Xenai";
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
  for (const m of data.messages) addMessage(m.role, m.content, m.extra || {});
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
    `<span class="chip">${a.url ? `<img src="${a.url}" alt="">` : icon("file")}<span>${esc(a.name)}</span>
     <button type="button" data-i="${i}" title="Remover">${icon("x")}</button></span>`).join("");
  box.querySelectorAll("button").forEach((b) => b.onclick = () => { pending.splice(+b.dataset.i, 1); renderPending(); updateSend(); });
}
async function uploadFiles(files) {
  for (const f of files) {
    const tmp = { name: `Enviando ${f.name}...`, kind: "loading" };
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
  pending = []; renderPending();
  $("input").value = "";
  autoGrow(); updateSend();
  try {
    if (!currentId) {
      const r = await api("/api/conversations", { method: "POST", body: JSON.stringify({ mode: currentMode }) });
      currentId = (await r.json()).id;
    }
    if ($("messages").querySelector(".welcome")) $("messages").innerHTML = "";
    addMessage("user", text, { attachments });
    const el = addMessage("assistant", "");
    const content = el.querySelector(".content");
    const setStatus = (s) => { content.innerHTML = `<div class="status"><div class="spinner"></div><span class="shine">${esc(s)}</span></div>`; };
    setStatus("Pensando...");

    const r = await api(`/api/conversations/${currentId}/chat`, {
      method: "POST",
      body: JSON.stringify({
        message: text, attachments: attachments.map((a) => a.id), mode: currentMode,
        search: searchOn ? "on" : "auto", image: imageMode,
      }),
    });
    imageMode = false; updateTools();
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
      if (visible.trim()) {
        content.innerHTML = renderMarkdown(stripSiteLine(visible)) + `<span class="status" style="display:inline-flex"><span class="spinner"></span></span>`;
      } else if (statuses.length) {
        setStatus(statuses[statuses.length - 1][1]);
      }
      scrollDown();
    }
    const [body, extraJson] = raw.split("\u0003");
    const visible = body.replace(/\u0001[^\u0002]*\u0002?/g, "");
    let extra = {};
    try { extra = extraJson ? JSON.parse(extraJson) : {}; } catch { /* ignora */ }
    content.innerHTML = renderMarkdown(stripSiteLine(visible || "(sem resposta)")) + renderExtra(extra);
    scrollDown();
    loadConversations();
  } catch (err) {
    if (err.message !== "unauthorized") addMessage("assistant", "Aviso: " + err.message);
  } finally {
    busy = false;
    document.body.classList.remove("thinking");
    updateSend();
    refreshUser();
    $("input").focus();
  }
}

// ---------- configurações ----------
async function openSettings() {
  await refreshUser();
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
  box.innerHTML = me.voices.map((v) => `
    <div class="voice ${v.id === me.voice ? "sel" : ""}" data-v="${v.id}">
      <button class="voice-play" data-play="${v.id}" title="Ouvir ${esc(v.nome)}">${icon("play")}</button>
      <div class="txt"><b>${esc(v.nome)}</b><small>${esc(v.desc)}</small></div>
      <span class="voice-check"></span>
    </div>`).join("");
}
$("voice-list").onclick = async (e) => {
  const play = e.target.closest("[data-play]");
  if (play) {
    const id = play.dataset.play;
    const tocandoEsta = amostraAudio && amostraAudio._id === id && !amostraAudio.paused;
    if (amostraAudio) { amostraAudio.pause(); amostraAudio = null; }
    document.querySelectorAll(".voice-play").forEach((b) => (b.innerHTML = icon("play")));
    if (tocandoEsta) return;
    play.innerHTML = '<div class="spinner"></div>';
    amostraAudio = new Audio(`/api/voz/amostra/${id}`);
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
$("t-image").onclick = () => { imageMode = !imageMode; if (imageMode) searchOn = false; updateTools(); $("input").focus(); };
$("t-search").onclick = () => { searchOn = !searchOn; if (searchOn) imageMode = false; updateTools(); $("input").focus(); };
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
