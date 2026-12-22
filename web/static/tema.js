/* Xenai · temas de época: Natal (até 30/12) e Ano Novo (31/12 a 06/01), pela data do aparelho de cada pessoa.
   Teste: ?tema=natal | ?tema=anonovo | ?tema=nenhum */
(function () {
  "use strict";
  const H = document.documentElement;
  const leve = () => H.classList.contains("lite");

  function temaDeHoje() {
    const q = new URLSearchParams(location.search).get("tema");
    if (q) sessionStorage.setItem("xenai-tema", q);
    const forcado = sessionStorage.getItem("xenai-tema");
    if (forcado) return forcado;
    const d = new Date(), m = d.getMonth() + 1, dia = d.getDate();
    if ((m === 12 && dia === 31) || (m === 1 && dia <= 6)) return "anonovo";
    if (m === 12) return "natal";
    return "nenhum";
  }
  const anoNovo = () => { const d = new Date(); return d.getMonth() === 11 ? d.getFullYear() + 1 : d.getFullYear(); };

  /* ---------------- desenhos (feitos à mão, em SVG) ---------------- */
  const PAPAI_NOEL = `
<svg class="noel" viewBox="0 0 300 400" aria-hidden="true">
  <ellipse cx="150" cy="392" rx="110" ry="10" fill="rgba(0,0,0,.35)"/>
  <rect x="96" y="338" width="108" height="34" rx="8" fill="#a51c1c"/>
  <rect x="86" y="362" width="56" height="30" rx="12" fill="#151515"/>
  <rect x="158" y="362" width="56" height="30" rx="12" fill="#151515"/>
  <path d="M70 332 Q58 212 112 180 L188 180 Q242 212 230 332 Z" fill="#d62828"/>
  <path d="M112 180 Q100 230 104 320" stroke="#b51f1f" stroke-width="6" fill="none" opacity=".6"/>
  <rect x="142" y="196" width="16" height="126" fill="#f8fafc"/>
  <rect x="62" y="318" width="176" height="28" rx="14" fill="#f8fafc"/>
  <rect x="66" y="262" width="168" height="22" fill="#1d1d1d"/>
  <rect x="133" y="257" width="34" height="32" rx="5" fill="none" stroke="#fbbf24" stroke-width="6"/>
  <!-- braço com o presente -->
  <path d="M100 196 Q62 232 56 290 L80 293 Q86 246 116 222 Z" fill="#d62828"/>
  <g class="presente">
    <rect x="16" y="292" width="82" height="64" rx="7" fill="#15803d"/>
    <rect x="16" y="292" width="82" height="14" rx="5" fill="#166534"/>
    <rect x="51" y="292" width="12" height="64" fill="#fbbf24"/>
    <rect x="16" y="318" width="82" height="11" fill="#fbbf24"/>
    <ellipse cx="48" cy="287" rx="13" ry="8" fill="#fbbf24" transform="rotate(-20 48 287)"/>
    <ellipse cx="66" cy="287" rx="13" ry="8" fill="#fbbf24" transform="rotate(20 66 287)"/>
  </g>
  <ellipse cx="68" cy="292" rx="17" ry="9" fill="#f8fafc"/>
  <circle cx="66" cy="304" r="13" fill="#1d1d1d"/>
  <!-- braço acenando -->
  <g class="aceno">
    <path d="M200 194 Q246 170 262 114 L284 121 Q270 188 222 224 Z" fill="#d62828"/>
    <ellipse cx="274" cy="113" rx="18" ry="10" fill="#f8fafc" transform="rotate(18 274 113)"/>
    <circle cx="279" cy="94" r="16" fill="#1d1d1d"/>
  </g>
  <!-- rosto -->
  <circle cx="150" cy="128" r="47" fill="#f6c9a8"/>
  <path d="M97 126 Q92 204 120 238 Q135 262 150 264 Q165 262 180 238 Q208 204 203 126 Q192 160 170 160 Q150 170 130 160 Q108 160 97 126 Z" fill="#f8fafc"/>
  <path d="M104 170 Q112 196 126 210 M196 170 Q188 196 174 210 M150 200 L150 240" stroke="#e2e8f0" stroke-width="4" fill="none" stroke-linecap="round"/>
  <circle cx="121" cy="139" r="9" fill="#f28b82" opacity=".75"/>
  <circle cx="179" cy="139" r="9" fill="#f28b82" opacity=".75"/>
  <path d="M150 151 Q129 139 110 153 Q126 168 150 157 Q174 168 190 153 Q171 139 150 151 Z" fill="#fff" stroke="#e2e8f0" stroke-width="2"/>
  <circle cx="150" cy="141" r="9" fill="#ec9479"/>
  <path d="M126 122 Q134 113 142 122 M158 122 Q166 113 174 122" stroke="#3b2416" stroke-width="4.5" fill="none" stroke-linecap="round"/>
  <path d="M124 106 Q134 100 143 105 M157 105 Q166 100 176 106" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round"/>
  <!-- gorro -->
  <path d="M101 96 Q116 18 190 22 Q244 28 260 76 L242 90 Q226 60 202 58 L206 96 Z" fill="#d62828"/>
  <path d="M190 22 Q244 28 260 76 L250 82 Q236 44 196 34 Z" fill="#b51f1f" opacity=".7"/>
  <circle cx="254" cy="84" r="17" fill="#f8fafc"/>
  <rect x="94" y="82" width="118" height="28" rx="14" fill="#f8fafc"/>
</svg>`;

  const RENA = `<g><path d="M18 34 Q20 22 36 22 L58 22 Q70 22 72 30 L74 36 Q66 42 58 40 L30 40 Q20 42 18 34 Z"/>
    <path d="M66 26 L78 10 L86 10 L84 16 L76 28 Z"/><path d="M80 10 l-4 -8 M82 10 l2 -9 M80 6 l6 -3 M78 5 l-6 -2"
    stroke="currentColor" stroke-width="2" fill="none"/>
    <path d="M26 38 l-6 14 M34 38 l-2 15 M58 38 l4 14 M64 36 l8 12" stroke="currentColor" stroke-width="3" fill="none"/></g>`;
  const TRENO = `
<svg class="treno" viewBox="0 0 430 90" aria-hidden="true" style="color:rgba(8,12,28,.92)" fill="currentColor">
  <g transform="translate(310 18)">${RENA}</g><g transform="translate(222 22)">${RENA}</g><g transform="translate(134 18)">${RENA}</g>
  <path d="M140 46 Q110 50 96 52" stroke="currentColor" stroke-width="1.5" fill="none"/>
  <path d="M10 56 Q8 30 30 28 L84 28 Q96 28 98 44 L96 58 Z"/>
  <path d="M4 66 L100 66 Q112 66 110 54" stroke="currentColor" stroke-width="4" fill="none" stroke-linecap="round"/>
  <path d="M42 28 Q42 6 58 8 Q70 10 68 28 Z"/><circle cx="56" cy="6" r="7"/><path d="M50 2 Q62 -10 74 2" />
  <path d="M22 28 Q20 14 34 16 L40 28 Z"/>
</svg>`;

  const CENA_NATAL = () => `
<div class="cena-fundo">
<svg class="paisagem" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
  <defs>
    <linearGradient id="tn-ceu" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#03050f"/><stop offset=".55" stop-color="#0a1330"/><stop offset="1" stop-color="#172548"/></linearGradient>
    <radialGradient id="tn-lua"><stop offset="0" stop-color="#fffbea"/><stop offset=".7" stop-color="#fdf1c7"/><stop offset="1" stop-color="#f3dfa0"/></radialGradient>
    <radialGradient id="tn-halo"><stop offset="0" stop-color="rgba(255,244,200,.35)"/><stop offset="1" stop-color="rgba(255,244,200,0)"/></radialGradient>
    <linearGradient id="tn-neve" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#e8f0ff"/><stop offset="1" stop-color="#9fb3d9"/></linearGradient>
    <g id="tn-pinheiro"><path d="M0 0 L-46 70 L-22 70 L-58 130 L-28 130 L-70 200 L70 200 L28 130 L58 130 L22 70 L46 70 Z" fill="#0d3b2a"/>
      <rect x="-9" y="200" width="18" height="26" fill="#3b2412"/>
      <path d="M-36 84 Q0 102 36 84 M-48 146 Q0 168 48 146" stroke="#fbbf24" stroke-width="2" fill="none" opacity=".6"/>
      <circle cx="-30" cy="90" r="5" fill="#ef4444" class="pisca"/><circle cx="14" cy="96" r="5" fill="#fbbf24" class="pisca p2"/>
      <circle cx="-14" cy="152" r="5" fill="#22c55e" class="pisca p3"/><circle cx="36" cy="150" r="5" fill="#60a5fa" class="pisca"/>
      <circle cx="-44" cy="190" r="5" fill="#fbbf24" class="pisca p2"/><circle cx="20" cy="188" r="5" fill="#ef4444" class="pisca p3"/>
      <path d="M0 -14 l4 9 10 1 -8 6 3 10 -9 -5 -9 5 3 -10 -8 -6 10 -1 Z" fill="#fde047"/></g>
  </defs>
  <rect width="1600" height="1000" fill="url(#tn-ceu)"/>
  <g fill="#fff">${Array.from({ length: 70 }, (_, i) => {
    const x = (i * 197) % 1600, y = (i * 113) % 560, r = (i % 3) * .5 + .7;
    return `<circle cx="${x}" cy="${y}" r="${r}" class="estr e${i % 4}"/>`; }).join("")}</g>
  <circle cx="1210" cy="230" r="260" fill="url(#tn-halo)"/>
  <circle cx="1210" cy="230" r="118" fill="url(#tn-lua)"/>
  <circle cx="1170" cy="200" r="16" fill="#efdca3" opacity=".6"/><circle cx="1245" cy="270" r="22" fill="#efdca3" opacity=".5"/>
  <circle cx="1230" cy="185" r="9" fill="#efdca3" opacity=".6"/>
  <path d="M0 760 Q220 650 470 720 T980 700 T1600 690 L1600 1000 L0 1000 Z" fill="#6d82ad" opacity=".55"/>
  <use href="#tn-pinheiro" transform="translate(150 610) scale(.9)"/><use href="#tn-pinheiro" transform="translate(300 650) scale(.7)"/>
  <use href="#tn-pinheiro" transform="translate(1390 600) scale(1)"/><use href="#tn-pinheiro" transform="translate(1520 650) scale(.75)"/>
  <use href="#tn-pinheiro" transform="translate(1000 680) scale(.55)"/>
  <!-- casinha com janela acesa -->
  <g transform="translate(560 700)"><rect x="0" y="40" width="150" height="100" fill="#3b1d14"/><path d="M-14 46 L75 -14 L164 46 Z" fill="#e8f0ff"/>
    <rect x="22" y="70" width="38" height="34" fill="#fcd34d" class="janela"/><rect x="92" y="78" width="34" height="62" fill="#5b2a17"/>
    <rect x="110" y="-6" width="18" height="34" fill="#4a2419"/></g>
  <path d="M0 830 Q300 760 640 820 T1260 800 T1600 790 L1600 1000 L0 1000 Z" fill="url(#tn-neve)"/>
  <path d="M0 900 Q400 850 800 905 T1600 880 L1600 1000 L0 1000 Z" fill="#f4f8ff"/>
</svg>
<div class="voo">${TRENO}</div>
<div class="noel-box">${PAPAI_NOEL}</div>
<canvas class="neve"></canvas>
<div class="veu"></div>
</div>`;

  const CENA_ANONOVO = () => `
<div class="cena-fundo">
<svg class="paisagem" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
  <defs>
    <linearGradient id="an-ceu" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#02030a"/><stop offset=".6" stop-color="#0b0f2a"/><stop offset="1" stop-color="#1c1640"/></linearGradient>
    <linearGradient id="an-ouro" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff7d1"/><stop offset=".45" stop-color="#fcd34d"/><stop offset="1" stop-color="#d97706"/></linearGradient>
  </defs>
  <rect width="1600" height="1000" fill="url(#an-ceu)"/>
  <g fill="#fff">${Array.from({ length: 60 }, (_, i) => `<circle cx="${(i * 211) % 1600}" cy="${(i * 89) % 520}" r="${(i % 3) * .5 + .6}" class="estr e${i % 4}"/>`).join("")}</g>
  <text x="800" y="420" text-anchor="middle" font-size="330" font-weight="800" fill="url(#an-ouro)" opacity=".16"
    font-family="system-ui, sans-serif" letter-spacing="10">${anoNovo()}</text>
  <g fill="#070912">${Array.from({ length: 34 }, (_, i) => {
    const w = 30 + (i * 37) % 40, h = 90 + (i * 71) % 230, x = i * 48 - 10;
    let jan = "";
    for (let y = 1000 - h + 14; y < 990; y += 22) for (let xx = x + 7; xx < x + w - 6; xx += 12)
      if ((xx * 7 + y * 3 + i) % 5 === 0) jan += `<rect x="${xx}" y="${y}" width="5" height="8" fill="#fcd34d" opacity=".55"/>`;
    return `<rect x="${x}" y="${1000 - h}" width="${w}" height="${h}"/>${jan}`; }).join("")}</g>
</svg>
<canvas class="fogos"></canvas>
<div class="veu"></div>
</div>`;

  /* ícones da época (mesmo estilo de traço dos ícones do app) */
  const ICONES = {
    natal: {
      "i-settings": '<path d="M12 2v20M3.3 7l17.4 10M3.3 17 20.7 7"/><path d="m9 3.5 3 2.5 3-2.5M9 20.5l3-2.5 3 2.5M2.6 10.3l3.8.8-1.4 3.6M21.4 10.3l-3.8.8 1.4 3.6M2.6 13.7 6.4 13 5 9.3M21.4 13.7l-3.8-.7 1.4-3.7"/>',
      "i-image": '<circle cx="12" cy="14" r="7.5"/><path d="M10 6.5h4V4h-4z"/><path d="M12 4V2.5"/><path d="M5 13c2.3 1.4 11.7 1.4 14 0M6 17c2 1 10 1 12 0"/>',
      "i-bulb": '<path d="M12 2.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 15.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
      "i-tasks": '<rect x="3" y="9" width="18" height="12" rx="2"/><path d="M2 9h20v-3H2zM12 6v15"/><path d="M12 6c-2-3-6-4-6-1.5S10 6 12 6c2 0 6-.9 6-1.5S14 3 12 6"/>',
    },
    anonovo: {
      "i-settings": '<path d="M12 2v4M12 18v4M2 12h4M18 12h4M4.9 4.9l2.8 2.8M16.3 16.3l2.8 2.8M4.9 19.1l2.8-2.8M16.3 7.7l2.8-2.8"/><circle cx="12" cy="12" r="2"/>',
      "i-bulb": '<path d="M7 3h10l-1 7a4 4 0 0 1-8 0z"/><path d="M12 14v6M8 21h8"/><path d="M8.5 7h7"/>',
      "i-tasks": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2"/><path d="M9 2h6M12 2v3"/>',
    },
  };
  const ORIGINAIS = {};
  function trocarIcones(tema) {
    const novos = ICONES[tema] || {};
    for (const id of new Set([...Object.keys(ICONES.natal), ...Object.keys(ICONES.anonovo)])) {
      const s = document.getElementById(id);
      if (!s) continue;
      if (!(id in ORIGINAIS)) ORIGINAIS[id] = s.innerHTML;
      s.innerHTML = novos[id] || ORIGINAIS[id];
    }
  }

  /* logo da época */
  const LOGO = { natal: "/static/logo-natal.svg", anonovo: "/static/logo-anonovo.svg", nenhum: "/static/logo.svg" };
  function trocarLogos(tema, raiz) {
    (raiz || document).querySelectorAll("img.logo, img[src^='/static/logo']").forEach((img) => {
      const alvo = LOGO[tema];
      if (!img.getAttribute("src").startsWith(alvo)) img.setAttribute("src", alvo);
    });
    const fav = document.querySelector("link[rel=icon]");
    if (fav) fav.href = LOGO[tema];
  }

  /* faixa de boas-vindas */
  function faixa(tema, raiz) {
    (raiz || document).querySelectorAll(".welcome, .auth-card").forEach((w) => {
      w.querySelector(".tema-faixa")?.remove();
      if (tema === "nenhum") return;
      const f = document.createElement("div");
      f.className = "tema-faixa";
      f.innerHTML = tema === "natal"
        ? `<svg viewBox="0 0 24 24"><path d="M12 2.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 15.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/></svg>Feliz Natal! Ho ho ho`
        : `<svg viewBox="0 0 24 24"><path d="M12 2v4M12 18v4M2 12h4M18 12h4M4.9 4.9l2.8 2.8M16.3 16.3l2.8 2.8M4.9 19.1l2.8-2.8M16.3 7.7l2.8-2.8"/></svg>Feliz Ano Novo! Bem-vindo a ${anoNovo()}`;
      const logo = w.querySelector(".logo");
      if (logo) logo.after(f); else w.prepend(f);
    });
  }

  /* ---------------- animações em canvas ---------------- */
  let parar = null;
  function animar(canvas, passo) {
    const ctx = canvas.getContext("2d");
    let W = 0, Hh = 0, rodando = true;
    function medir() {
      const dpr = Math.min(leve() ? 1 : 1.5, devicePixelRatio || 1);
      W = innerWidth; Hh = innerHeight;
      canvas.width = W * dpr; canvas.height = Hh * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    medir(); addEventListener("resize", medir);
    let ult = performance.now();
    function quadro(t) {
      if (!rodando) return;
      const dt = Math.min(50, t - ult) / 16.7; ult = t;
      if (!document.hidden) passo(ctx, W, Hh, dt);
      requestAnimationFrame(quadro);
    }
    requestAnimationFrame(quadro);
    return () => { rodando = false; removeEventListener("resize", medir); };
  }

  function neve(canvas) {
    const flocos = [];
    const novo = (topo) => ({ x: Math.random() * innerWidth, y: topo ? -10 : Math.random() * innerHeight,
      r: Math.random() * 2.4 + .8, v: Math.random() * .7 + .35, f: Math.random() * 6.28, o: Math.random() * .5 + .45 });
    return animar(canvas, (ctx, W, Hh, dt) => {
      const quer = leve() ? 45 : 120;
      while (flocos.length < quer) flocos.push(novo(false));
      flocos.length = Math.min(flocos.length, quer);
      ctx.clearRect(0, 0, W, Hh);
      ctx.fillStyle = "#fff";
      for (const s of flocos) {
        s.f += .012 * dt; s.y += s.v * dt * (s.r / 2); s.x += Math.sin(s.f) * .45 * dt;
        if (s.y > Hh + 5) Object.assign(s, novo(true));
        ctx.globalAlpha = s.o; ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.283); ctx.fill();
      }
      ctx.globalAlpha = 1;
    });
  }

  function fogos(canvas) {
    const pts = [], foguetes = []; let espera = 20;
    const cores = ["#fcd34d", "#fde68a", "#ffffff", "#f59e0b", "#60a5fa", "#f472b6", "#a78bfa", "#34d399"];
    return animar(canvas, (ctx, W, Hh, dt) => {
      espera -= dt;
      if (espera <= 0) {
        foguetes.push({ x: W * (.12 + Math.random() * .76), y: Hh, vy: -(Hh * .011 + Math.random() * 3), alvo: Hh * (.12 + Math.random() * .35),
          cor: cores[(Math.random() * cores.length) | 0] });
        espera = leve() ? 75 + Math.random() * 60 : 32 + Math.random() * 40;
      }
      ctx.globalCompositeOperation = "destination-out";
      ctx.fillStyle = "rgba(0,0,0,.22)"; ctx.fillRect(0, 0, W, Hh);
      ctx.globalCompositeOperation = "lighter";
      for (let i = foguetes.length - 1; i >= 0; i--) {
        const f = foguetes[i]; f.y += f.vy * dt;
        ctx.fillStyle = f.cor; ctx.fillRect(f.x - 1, f.y, 2, 6);
        if (f.y <= f.alvo) {
          const n = leve() ? 40 : 80;
          for (let k = 0; k < n; k++) {
            const a = k / n * 6.283, v = 1.2 + Math.random() * 2.6;
            pts.push({ x: f.x, y: f.y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, vida: 1, cor: Math.random() < .25 ? "#fff" : f.cor });
          }
          foguetes.splice(i, 1);
        }
      }
      for (let i = pts.length - 1; i >= 0; i--) {
        const p = pts[i]; p.vx *= .985; p.vy = p.vy * .985 + .035 * dt; p.x += p.vx * dt; p.y += p.vy * dt; p.vida -= .011 * dt;
        if (p.vida <= 0) { pts.splice(i, 1); continue; }
        ctx.globalAlpha = p.vida; ctx.fillStyle = p.cor; ctx.beginPath(); ctx.arc(p.x, p.y, 1.7, 0, 6.283); ctx.fill();
      }
      ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
    });
  }

  /* ---------------- aplicar ---------------- */
  let atual = null, obs = null;
  function aplicar(tema) {
    if (tema === atual) return;
    atual = tema;
    H.classList.remove("tema-natal", "tema-anonovo");
    document.querySelector(".cena-fundo")?.remove();
    if (parar) { parar(); parar = null; }
    trocarIcones(tema); trocarLogos(tema); faixa(tema);
    if (tema === "nenhum") return;
    H.classList.add("tema-" + tema);
    document.body.insertAdjacentHTML("afterbegin", tema === "natal" ? CENA_NATAL() : CENA_ANONOVO());
    const cena = document.querySelector(".cena-fundo");
    parar = tema === "natal" ? neve(cena.querySelector(".neve")) : fogos(cena.querySelector(".fogos"));
  }

  function iniciar() {
    aplicar(temaDeHoje());
    // novas mensagens / tela inicial: logo e faixa da época
    obs = new MutationObserver((muts) => {
      if (atual === "nenhum") return;
      for (const m of muts) for (const n of m.addedNodes) {
        if (n.nodeType !== 1) continue;
        if (n.matches?.("img.logo") || n.querySelector?.("img.logo")) trocarLogos(atual, n.parentNode || n);
        if (n.matches?.(".welcome") || n.querySelector?.(".welcome")) faixa(atual, n.parentNode || n);
      }
    });
    obs.observe(document.body, { childList: true, subtree: true });
    // troca sozinho na virada (ex.: 31/12 à meia-noite entra o Ano Novo)
    setInterval(() => aplicar(temaDeHoje()), 60000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar); else iniciar();
})();
