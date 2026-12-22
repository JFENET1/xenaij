const $ = (id) => document.getElementById(id);
let currentId = null;
let busy = false;

const SUGGESTIONS = [
  ["Quem é você?", "conheça a Xenai"],
  ["Explique o que é fotossíntese", "de forma simples"],
  ["Me dê dicas para estudar melhor", "e render mais"],
  ["Escreva um poema sobre o mar", "curtinho"],
];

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
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function inline(s) {
  return s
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
    const blocks = esc(part).split(/\n{2,}/);
    for (const b of blocks) {
      const lines = b.split("\n").filter((l) => l.trim() !== "");
      if (!lines.length) continue;
      if (lines.every((l) => /^\s*[-*•]\s+/.test(l))) {
        html += "<ul>" + lines.map((l) => `<li>${inline(l.replace(/^\s*[-*•]\s+/, ""))}</li>`).join("") + "</ul>";
      } else if (lines.every((l) => /^\s*\d+[.)]\s+/.test(l))) {
        html += "<ol>" + lines.map((l) => `<li>${inline(l.replace(/^\s*\d+[.)]\s+/, ""))}</li>`).join("") + "</ol>";
      } else {
        html += `<p>${inline(lines.join("<br>"))}</p>`;
      }
    }
  });
  return html;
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
function addMessage(role, text) {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  if (role === "user") {
    const b = document.createElement("div");
    b.className = "bubble";
    b.textContent = text;
    el.appendChild(b);
  } else {
    el.innerHTML = `<div class="logo sm">X</div><div class="content"></div>`;
    el.querySelector(".content").innerHTML = text ? renderMarkdown(text) : "";
  }
  thread().appendChild(el);
  scrollDown();
  return el;
}
function scrollDown() {
  const m = $("messages");
  m.scrollTop = m.scrollHeight;
}
function showWelcome() {
  const name = ($("user-name").textContent || "").split(" ")[0];
  $("messages").innerHTML = `
    <div class="welcome">
      <div class="logo lg">X</div>
      <h2>${name ? `Olá, ${esc(name)}! ` : ""}Como posso ajudar?</h2>
      <div class="suggestions">${SUGGESTIONS.map(
        ([a, b]) => `<button data-q="${esc(a)}">${esc(a)}<small>${esc(b)}</small></button>`
      ).join("")}</div>
    </div>`;
  $("messages").querySelectorAll(".suggestions button").forEach((btn) => {
    btn.onclick = () => { $("input").value = btn.dataset.q; send(); };
  });
}

// ---------- conversas ----------
async function loadConversations() {
  const r = await api("/api/conversations");
  const list = await r.json();
  const box = $("conv-list");
  box.innerHTML = "";
  for (const c of list) {
    const el = document.createElement("div");
    el.className = "conv" + (c.id === currentId ? " active" : "");
    el.innerHTML = `<span class="t"></span><span class="acts">
      <button title="Renomear">✎</button><button title="Apagar">🗑</button></span>`;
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
      if (c.id === currentId) { currentId = null; showWelcome(); }
      loadConversations();
    };
    box.appendChild(el);
  }
}

async function openConversation(id) {
  if (busy) return;
  currentId = id;
  const r = await api(`/api/conversations/${id}/messages`);
  const msgs = await r.json();
  $("messages").innerHTML = "";
  if (!msgs.length) showWelcome();
  for (const m of msgs) addMessage(m.role, m.content);
  loadConversations();
  if (window.innerWidth < 768) toggleSidebar(false);
}

function newChat() {
  if (busy) return;
  currentId = null;
  showWelcome();
  loadConversations();
  $("input").focus();
}

// ---------- envio com streaming ----------
async function send() {
  const text = $("input").value.trim();
  if (!text || busy) return;
  busy = true;
  $("input").value = "";
  autoGrow();
  updateSend();
  try {
    if (!currentId) {
      const r = await api("/api/conversations", { method: "POST" });
      currentId = (await r.json()).id;
    }
    if ($("messages").querySelector(".welcome")) $("messages").innerHTML = "";
    addMessage("user", text);
    const el = addMessage("assistant", "");
    const content = el.querySelector(".content");
    content.innerHTML = `<div class="thinking"><i></i><i></i><i></i></div>`;

    const r = await api(`/api/conversations/${currentId}/chat`, {
      method: "POST", body: JSON.stringify({ message: text }),
    });
    loadConversations();
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let full = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      full += dec.decode(value, { stream: true });
      content.innerHTML = renderMarkdown(full);
      content.classList.add("cursor");
      scrollDown();
    }
    content.classList.remove("cursor");
    content.innerHTML = renderMarkdown(full || "(sem resposta)");
    loadConversations();
  } catch (err) {
    if (err.message !== "unauthorized") addMessage("assistant", "⚠️ " + err.message);
  } finally {
    busy = false;
    updateSend();
    $("input").focus();
  }
}

// ---------- interface ----------
function autoGrow() {
  const t = $("input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 200) + "px";
}
function updateSend() {
  $("send").disabled = busy || !$("input").value.trim();
}
function toggleSidebar(show) {
  $("sidebar").classList.toggle("hidden", !show);
  $("open-side").hidden = show;
}

$("input").addEventListener("input", () => { autoGrow(); updateSend(); });
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});
$("composer").onsubmit = (e) => { e.preventDefault(); send(); };
$("new-chat").onclick = newChat;
$("close-side").onclick = () => toggleSidebar(false);
$("open-side").onclick = () => toggleSidebar(true);
$("logout").onclick = async () => {
  await fetch("/api/logout", { method: "POST" });
  location.href = "/login";
};

(async function init() {
  const r = await api("/api/me");
  const u = await r.json();
  $("user-name").textContent = u.name;
  $("user-email").textContent = u.email;
  $("avatar").textContent = (u.name[0] || "?").toUpperCase();
  if (window.innerWidth < 768) toggleSidebar(false);
  showWelcome();
  loadConversations();
})();
