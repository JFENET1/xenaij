// ===================================================================
// CallHere: conversa por voz com a Xenai
//   microfone -> detecta quando você fala e quando para -> envia o áudio
//   servidor: Whisper transcreve, Xenai responde, voz neural fala frase a frase
// ===================================================================
(() => {
  const el = (id) => document.getElementById(id);
  const ui = { box: el("call"), orb: el("orb"), wrap: el("orb-wrap"), state: el("call-state"),
               lines: el("call-lines"), mute: el("call-mute"), end: el("call-end"), time: el("call-time"),
               holo: el("holo"), rosto: el("call-rosto"), cam: el("call-camera"), tela: el("call-tela"),
               vbox: el("call-video"), video: el("call-cam"), vtag: el("call-video-tag"), flip: el("call-flip") };

  let stream = null, ctx = null, micAnalyser = null, outAnalyser = null, raf = 0, clock = 0;
  let fase = "parado";           // ouvindo | enviando | pensando | falando | mudo | parado
  let muted = false, cid = null, turno = 0;
  let recorder = null, falando = false, inicioFala = 0, ultimaVoz = 0, ruido = 0.01;
  let fila = [], tocando = null, respostaAcabou = true, ultimoLvl = 0, boca = 0, ultimaBoca = 0, vogal = 0, freq = null;

  // ---------- rosto da Xenai: esfera, holograma ou realista (mulher ou homem)
  const antigo = localStorage.getItem("xenai-rosto");                      // versão anterior: nenhum/mulher/homem
  let modo = localStorage.getItem("xenai-rosto-modo") || (antigo && antigo !== "nenhum" ? "holo" : "esfera");
  let genero = localStorage.getItem("xenai-rosto-genero") || (antigo === "homem" ? "homem" : "mulher");
  const elModo = el("call-modo"), elGen = el("call-genero"), real = { box: el("real"), cv: el("real-cv") };
  function aplicarRosto() {
    localStorage.setItem("xenai-rosto-modo", modo);
    localStorage.setItem("xenai-rosto-genero", genero);
    ui.holo.dataset.rosto = modo === "holo" ? genero : "nenhum";
    ui.box.classList.toggle("com-rosto", modo !== "esfera");
    ui.box.classList.toggle("modo-real", modo === "real");
    elModo.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.modo === modo));
    elGen.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.genero === genero));
    if (modo === "real" && !ui.box.classList.contains("hidden")) carregarRosto(false);
  }
  elModo.querySelectorAll("button").forEach((b) => { b.onclick = () => { modo = b.dataset.modo; aplicarRosto(); }; });
  elGen.querySelectorAll("button").forEach((b) => { b.onclick = () => { genero = b.dataset.genero; aplicarRosto(); }; });
  el("call-novo").onclick = () => carregarRosto(true);

  // ---------- rosto realista: retrato gerado pela IA de imagens, animado ao vivo aqui no aparelho
  const rostos = {};            // genero -> rosto pronto
  let rostoAtual = null, pedidoRosto = 0;
  async function carregarRosto(novo) {
    const g = genero;
    if (!novo && rostos[g]) { rostoAtual = rostos[g]; return; }
    const meu = ++pedidoRosto;
    real.box.classList.add("carregando");
    try {
      const fd = new FormData();
      fd.append("genero", g);
      if (novo) fd.append("novo", "true");
      const r = await fetch("/api/call/rosto", { method: "POST", body: fd, credentials: "same-origin" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Não consegui criar o rosto.");
      const img = new Image();
      img.src = d.url;
      await img.decode();
      rostos[g] = prepararRosto(img, d.pontos);
      if (meu === pedidoRosto && genero === g) rostoAtual = rostos[g];
    } catch (e) {
      if (meu === pedidoRosto) linha(e.message || "Não consegui criar o rosto.", "erro");
    }
    if (meu === pedidoRosto) real.box.classList.remove("carregando");
  }

  function prepararRosto(img, p) {
    const N = 512, k = N / p.tamanho[0];
    const sc = (v) => v * k;
    const [fx, fy, fw, fh] = p.rosto.map(sc);
    const [od, oe] = p.olhos.map((o) => [sc(o[0]), sc(o[1])]);
    const [bd, be] = p.boca.map((o) => [sc(o[0]), sc(o[1])]);
    const iod = Math.hypot(oe[0] - od[0], oe[1] - od[1]);
    const g = {
      img, N, fw, fh, iod,
      olhos: [od, oe],
      bx: (bd[0] + be[0]) / 2, by: (bd[1] + be[1]) / 2 + fh * 0.03, bw: Math.hypot(be[0] - bd[0], be[1] - bd[1]),
      queixo: fy + fh * 0.98,
    };
    g.fimPescoco = Math.min(N, g.queixo + fh * 0.4);
    g.x0 = Math.max(0, g.bx - fw * 0.62); g.x1 = Math.min(N, g.bx + fw * 0.62);
    // máscara da mandíbula: forte no centro do queixo, some nas bochechas e no pescoço
    const m = document.createElement("canvas"); m.width = m.height = N;
    const mc = m.getContext("2d");
    const hz = mc.createLinearGradient(g.x0, 0, g.x1, 0);
    hz.addColorStop(0, "rgba(0,0,0,0)"); hz.addColorStop(0.22, "rgba(0,0,0,1)");
    hz.addColorStop(0.78, "rgba(0,0,0,1)"); hz.addColorStop(1, "rgba(0,0,0,0)");
    mc.fillStyle = hz; mc.fillRect(0, 0, N, N);
    mc.globalCompositeOperation = "destination-in";
    const vt = mc.createLinearGradient(0, g.by, 0, g.fimPescoco);
    vt.addColorStop(0, "rgba(0,0,0,1)"); vt.addColorStop(0.7, "rgba(0,0,0,1)"); vt.addColorStop(1, "rgba(0,0,0,0)");
    mc.fillStyle = vt; mc.fillRect(0, 0, N, N);
    g.mascara = m;
    // cor da pálpebra: a pele logo acima de cada olho
    const t = document.createElement("canvas"); t.width = t.height = N;
    const tc = t.getContext("2d", { willReadFrequently: true });
    tc.drawImage(img, 0, 0, N, N);
    g.palpebra = g.olhos.map(([x, y]) => {
      const d = tc.getImageData(Math.round(x - iod * 0.1), Math.round(y + iod * 0.32), Math.max(2, Math.round(iod * 0.2)), Math.max(2, Math.round(iod * 0.08))).data;   // pele da bochecha (cabelo quase nunca cobre)
      let r = 0, gg = 0, b = 0;
      for (let i = 0; i < d.length; i += 4) { r += d[i]; gg += d[i + 1]; b += d[i + 2]; }
      const n = d.length / 4;
      return [r / n * 0.9, gg / n * 0.88, b / n * 0.88].map(Math.round);
    });
    g.quadro = document.createElement("canvas"); g.quadro.width = g.quadro.height = N;
    g.queixoCv = document.createElement("canvas"); g.queixoCv.width = g.queixoCv.height = N;
    g.cantos = [bd, be];
    if (usarGL) {
      g.vivo = window.RostoVivo.criar(real.cv, img, g);
      if (!g.vivo) {   // sem WebGL: volta para o modo simples num canvas novo
        usarGL = false;
        const novo = real.cv.cloneNode();
        real.cv.replaceWith(novo);
        real.cv = novo;
      }
    }
    return g;
  }

  let usarGL = !!window.RostoVivo && !!document.createElement("canvas").getContext("webgl");

  // ---------- emoções: cada frase da Xenai ganha uma expressão
  const EMO = {
    neutra:     { smile: .15 },
    ouvindo:    { smile: .3, b: .18, squint: .05, tilt: .02 },
    pensativa:  { smile: 0, bL: .55, bR: .05, furrow: .25, squint: .2, tilt: -.03, nod: -2 },
    feliz:      { smile: .8, b: .35, squint: .3 },
    rindo:      { smile: 1, b: .5, squint: .6, nod: 2 },
    surpresa:   { smile: .1, b: 1, jaw: .18 },
    curiosa:    { smile: .25, bL: .6, bR: .35, tilt: .035 },
    triste:     { smile: -.55, inner: .9, nod: 4, tilt: .02 },
    preocupada: { smile: -.2, inner: .45, furrow: .55 },
    carinho:    { smile: .55, b: .15, squint: .35, tilt: .04 },
  };
  function emocaoDe(texto) {
    const t = (texto || "").toLowerCase();
    if (/(haha|kkk|hehe|rsrs|engraçad|piada|risada)/.test(t)) return "rindo";
    if (/(sinto muito|que pena|infelizmente|triste|lament|perdeu|perda|que chato)/.test(t)) return "triste";
    if (/(uau|nossa|caramba|sério\?|incrível|impressionante|que demais|não acredito|olha só)/.test(t)) return "surpresa";
    if (/(cuidado|atenção|perig|não faça|evite|preocup|risco|grave)/.test(t)) return "preocupada";
    if (/(hmm|deixa eu pensar|acho que|talvez|depende|na verdade|por um lado)/.test(t)) return "pensativa";
    if (/(obrigad|de nada|carinho|abraço|fico feliz|com prazer|querid)/.test(t)) return "carinho";
    if (/(ótimo|legal|maravilh|parabéns|que bom|perfeito|show|adoro|adorei|feliz|demais|top|oba|claro!)/.test(t)) return "feliz";
    if (/\?\s*$/.test(t)) return "curiosa";
    if (/!\s*$/.test(t)) return "feliz";
    return "neutra";
  }
  let emoFala = "neutra";
  const est = { smile: .15, b0: 0, b1: 0, inner: 0, furrow: 0, squint: 0, tilt: 0, nod: 0, jawB: 0 };
  function alvoDe(nome) {
    const e = EMO[nome] || EMO.neutra, b = e.b || 0;
    return { smile: e.smile ?? .15, b0: b + (e.bL || 0), b1: b + (e.bR || 0), inner: e.inner || 0, furrow: e.furrow || 0,
             squint: e.squint || 0, tilt: e.tilt || 0, nod: e.nod || 0, jawB: e.jaw || 0 };
  }
  let ultQuadro = performance.now(), falaLenta = 0, pulso = 0, pulsoPronto = 0, micro = 0, proxMicro = performance.now() + 4000, microAlvo = 0;

  function desenharVivo(agora, fala, g) {
    const dt = Math.min(0.1, (agora - ultQuadro) / 1000); ultQuadro = agora;
    const s = agora / 1000;
    const nome = window.__emoTeste || (fase === "falando" ? emoFala : fase === "ouvindo" ? "ouvindo"
               : (fase === "pensando" || fase === "enviando") ? "pensativa" : "neutra");
    const alvo = alvoDe(nome), k = 1 - Math.exp(-dt / 0.18);
    for (const c in alvo) est[c] += (alvo[c] - est[c]) * k;
    // ênfase na fala: as sobrancelhas sobem rapidinho quando a voz cresce
    falaLenta += (fala - falaLenta) * 0.06;
    if (fala - falaLenta > 0.26 && agora > pulsoPronto) { pulso = 0.4; pulsoPronto = agora + 380; }
    pulso *= Math.exp(-dt / 0.22);
    // microexpressões quando está parada
    if (agora > proxMicro) { microAlvo = (Math.random() - 0.3) * 0.35; proxMicro = agora + 3000 + Math.random() * 4000; setTimeout(() => { microAlvo = 0; }, 450); }
    micro += (microAlvo - micro) * k;
    // piscar
    if (inicioPisca < 0 && agora > proxPisca) inicioPisca = agora;
    let pis = 0;
    if (inicioPisca >= 0) {
      const t = (agora - inicioPisca) / 160;
      if (t >= 1) { inicioPisca = -1; proxPisca = agora + 2200 + Math.random() * 3800; } else pis = Math.sin(t * Math.PI);
    }
    abertura += (fala - abertura) * 0.7;
    aceno += (fala * 4 - aceno) * 0.15;
    const riso = nome === "rindo" ? Math.sin(s * 13) * 1.4 * Math.min(1, fala * 2) : 0;
    g.vivo.desenhar({
      jaw: Math.min(1.1, abertura + est.jawB), smile: est.smile + micro * 0.3, wide: vogal * Math.min(1, abertura * 2.5),
      b0: est.b0 + pulso + micro, b1: est.b1 + pulso + micro, inner: est.inner, furrow: est.furrow,
      blink: pis, squint: est.squint,
      head: [Math.sin(s * 0.55) * 0.014 + Math.sin(s * 1.3) * 0.004 + est.tilt, 1.07 + Math.sin(s * 1.7) * 0.004,
             Math.sin(s * 0.4) * 3 / 512, (Math.sin(s * 1.7) * 1.6 + aceno + est.nod + riso) / 512],
    });
    real.box.style.setProperty("--fala", fala.toFixed(2));
  }

  let proxPisca = performance.now() + 2500, inicioPisca = -1, abertura = 0, aceno = 0;
  function desenharReal(agora, fala) {
    const g = rostoAtual;
    if (!g) return;
    if (g.vivo) return desenharVivo(agora, fala, g);
    const N = g.N, q = g.quadro.getContext("2d");
    q.setTransform(1, 0, 0, 1, 0, 0);
    q.filter = "none";
    q.drawImage(g.img, 0, 0, N, N);
    // boca: a mandíbula desce acompanhando a voz
    abertura += (fala - abertura) * 0.5;
    const d = abertura * g.fh * 0.07;
    if (d > 0.4) {
      // deformação contínua: logo abaixo da boca a pele estica, o queixo desce inteiro e o pescoço volta ao lugar
      const faixa = g.fh * 0.1, alt = g.fimPescoco - g.queixo;
      const desl = (y) => y < g.by + faixa ? d * Math.sin(((y - g.by) / faixa) * Math.PI / 2)
                        : y < g.queixo ? d : d * (1 - (y - g.queixo) / alt);
      const j = g.queixoCv.getContext("2d");
      j.globalCompositeOperation = "source-over";
      j.clearRect(0, 0, N, N);
      const w = g.x1 - g.x0, kx = g.img.naturalWidth / N, ky = g.img.naturalHeight / N;
      for (let y = Math.floor(g.by); y < g.fimPescoco; y += 2) {
        const a = desl(y), b = desl(y + 2);
        j.drawImage(g.img, g.x0 * kx, y * ky, w * kx, 2 * ky, g.x0, y + a, w, 2 + (b - a) + 0.8);
      }
      j.globalCompositeOperation = "destination-in";
      j.drawImage(g.mascara, 0, 0);
      q.drawImage(g.queixoCv, 0, 0);
      // a boca aberta por dentro (macia, com sombra em cima e língua embaixo)
      const cy = g.by + d * 0.42, ry = d * 0.52 + 0.6, rx = g.bw * (0.3 + abertura * 0.06);
      q.save();
      q.filter = "blur(1.4px)";
      q.beginPath(); q.ellipse(g.bx, cy, rx, ry, 0, 0, Math.PI * 2); q.clip();
      const lg = q.createLinearGradient(0, cy - ry, 0, cy + ry);
      lg.addColorStop(0, "#14050a"); lg.addColorStop(0.55, "#2b0b10"); lg.addColorStop(1, "#6b2228");
      q.fillStyle = lg; q.fillRect(g.bx - rx, cy - ry, rx * 2, ry * 2);
      q.restore();
      q.filter = "none";
    }
    // piscar (rápido e natural, a cada 2,5 a 6 s)
    if (inicioPisca < 0 && agora > proxPisca) inicioPisca = agora;
    if (inicioPisca >= 0) {
      const t = (agora - inicioPisca) / 170;
      if (t >= 1) { inicioPisca = -1; proxPisca = agora + 2500 + Math.random() * 3500; }
      else {
        const b = Math.sin(t * Math.PI);
        q.filter = "blur(1px)";
        g.olhos.forEach(([x, y], i) => {
          const ew = g.iod * 0.3, eh = g.iod * 0.13, [r, gg, bb] = g.palpebra[i];
          q.save();
          q.beginPath(); q.ellipse(x, y, ew, eh * 1.25, 0, 0, Math.PI * 2); q.clip();
          const topo = y - eh * 1.25, baixo = topo + b * eh * 2.6;
          const lg = q.createLinearGradient(0, topo, 0, baixo);
          lg.addColorStop(0, `rgb(${r},${gg},${bb})`); lg.addColorStop(1, `rgb(${r * 0.82 | 0},${gg * 0.78 | 0},${bb * 0.78 | 0})`);
          q.fillStyle = lg; q.fillRect(x - ew, topo, ew * 2, baixo - topo);
          q.strokeStyle = "rgba(25,12,10,.75)"; q.lineWidth = 1.6;
          q.beginPath(); q.ellipse(x, baixo - eh * 0.2, ew * 0.95, eh * 0.35, 0, 0, Math.PI); q.stroke();
          q.restore();
        });
        q.filter = "none";
      }
    }
    // cabeça viva: respira, balança de leve e acena um pouco quando fala
    const c = real.cv.getContext("2d"), s = agora / 1000;
    aceno += (fala * 4 - aceno) * 0.15;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, N, N);
    c.translate(N / 2, N * 0.62);
    c.rotate(Math.sin(s * 0.55) * 0.014 + Math.sin(s * 1.3) * 0.004);
    c.scale(1.07 + Math.sin(s * 1.7) * 0.004, 1.07 + Math.sin(s * 1.7) * 0.004);
    c.translate(-N / 2 + Math.sin(s * 0.4) * 3, -N * 0.62 + Math.sin(s * 1.7) * 1.6 + aceno);
    c.drawImage(g.quadro, 0, 0);
    real.box.style.setProperty("--fala", fala.toFixed(2));
  }
  aplicarRosto();
  if (modo === "real") setTimeout(() => carregarRosto(false), 2500);

  // ---------- a Xenai vendo: câmera ou tela (uma de cada vez)
  let modoVer = null, verStream = null, frente = true;
  function pararVer() {
    if (verStream) verStream.getTracks().forEach((t) => t.stop());
    verStream = null; modoVer = null;
    ui.video.srcObject = null;
    ui.vbox.classList.add("hidden");
    ui.cam.classList.remove("ver-on"); ui.tela.classList.remove("ver-on");
  }
  async function ligarVer(modo) {
    if (modoVer === modo) { pararVer(); linha(modo === "camera" ? "Câmera desligada." : "Parei de ver a sua tela.", "info"); return; }
    pararVer();
    try {
      if (modo === "camera") {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error("sem");
        verStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: frente ? "user" : "environment", width: { ideal: 960 } }, audio: false });
      } else {
        if (!navigator.mediaDevices?.getDisplayMedia) {
          linha("Este aparelho não deixa compartilhar a tela por aqui. Funciona no navegador do computador (Chrome ou Edge).", "erro");
          return;
        }
        verStream = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 5 }, audio: false });
      }
    } catch (e) {
      verStream = null;
      if (modo === "camera") linha("Não consegui abrir a câmera. Libere a câmera nas permissões do navegador ou do app.", "erro");
      return;
    }
    modoVer = modo;
    ui.video.srcObject = verStream;
    ui.video.play().catch(() => {});
    ui.vbox.classList.remove("hidden");
    ui.vbox.classList.toggle("tela", modo === "tela");
    ui.vbox.classList.toggle("espelho", modo === "camera" && frente);
    ui.vtag.textContent = modo === "camera" ? "Xenai vendo" : "Xenai vendo a tela";
    (modo === "camera" ? ui.cam : ui.tela).classList.add("ver-on");
    verStream.getVideoTracks()[0].onended = () => { if (modoVer === modo) pararVer(); };
    linha(modo === "camera" ? "Câmera ligada: pode me mostrar as coisas e perguntar." : "Estou vendo a sua tela: pode perguntar sobre ela.", "info");
  }
  ui.cam.onclick = () => ligarVer("camera");
  ui.tela.onclick = () => ligarVer("tela");
  ui.flip.onclick = async (e) => { e.stopPropagation(); frente = !frente; if (modoVer === "camera") { pararVer(); await ligarVer("camera"); } };

  // tira uma "foto" do que a Xenai está vendo no momento em que você termina de falar
  function quadroAtual() {
    return new Promise((ok) => {
      const v = ui.video;
      if (!modoVer || !v.videoWidth) return ok(null);
      const larg = Math.min(modoVer === "tela" ? 1280 : 640, v.videoWidth);
      const c = document.createElement("canvas");
      c.width = larg; c.height = Math.round(v.videoHeight * larg / v.videoWidth);
      c.getContext("2d").drawImage(v, 0, 0, c.width, c.height);
      c.toBlob((b) => ok(b), "image/jpeg", modoVer === "tela" ? 0.88 : 0.8);
    });
  }

  const TEXTOS = { ouvindo: "Estou ouvindo...", enviando: "Enviando...", transcrevendo: "Entendendo...",
                   pesquisando: "Pesquisando na internet...", pensando: "Pensando...", falando: "Xenai falando",
                   olhando: "Olhando...",
                   mudo: "Microfone silenciado" };

  function setFase(f, texto) {
    fase = f;
    ui.box.dataset.fase = f;
    ui.state.textContent = texto || TEXTOS[f] || "";
  }

  function linha(texto, cls = "") {
    const p = document.createElement("p");
    p.className = cls;
    p.textContent = texto;
    ui.lines.appendChild(p);
    while (ui.lines.children.length > 30) ui.lines.firstChild.remove();
    ui.lines.scrollTop = ui.lines.scrollHeight;
    return p;
  }

  function nivel(an) {
    if (!an) return 0;
    const buf = new Float32Array(an.fftSize);
    an.getFloatTimeDomainData(buf);
    let s = 0;
    for (const v of buf) s += v * v;
    return Math.sqrt(s / buf.length);
  }

  function mimeType() {
    for (const t of ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"]) {
      if (window.MediaRecorder && MediaRecorder.isTypeSupported(t)) return t;
    }
    return "";
  }

  // ---------- laço de áudio: anima a esfera e detecta a sua fala
  function loop() {
    raf = requestAnimationFrame(loop);
    const agora = performance.now();
    const mic = nivel(micAnalyser);
    const out = nivel(outAnalyser);

    let lvl = 0;
    if (fase === "falando") lvl = Math.min(1, out * 5);
    else if (fase === "ouvindo") lvl = Math.min(1, mic * 7);
    if (Math.abs(lvl - ultimoLvl) > 0.02) { ui.orb.style.setProperty("--lvl", lvl.toFixed(2)); ultimoLvl = lvl; }
    // boca do holograma acompanha a voz da Xenai
    const alvoBoca = fase === "falando" ? Math.min(1, Math.max(0, out * 6.5 - 0.04)) : 0;
    boca += (alvoBoca - boca) * (alvoBoca > boca ? 0.65 : 0.3);
    if (fase === "falando" && outAnalyser) {
      if (!freq || freq.length !== outAnalyser.frequencyBinCount) freq = new Uint8Array(outAnalyser.frequencyBinCount);
      outAnalyser.getByteFrequencyData(freq);
      const hz = ctx.sampleRate / outAnalyser.fftSize, faixa = (a, b) => {
        let t = 0, n = 0;
        for (let i = Math.floor(a / hz); i <= Math.min(freq.length - 1, Math.ceil(b / hz)); i++) { t += freq[i]; n++; }
        return t / Math.max(1, n);
      };
      const grave = faixa(250, 1000), agudo = faixa(1800, 5000);
      const alvoV = Math.max(-0.7, Math.min(1, (agudo / (grave + 8) - 0.45) * 1.6));   // "i/e/s" = boca larga, "o/u" = boca redonda
      vogal += (alvoV - vogal) * 0.3;
    } else vogal *= 0.85;
    if (window.__falaTeste != null) boca = window.__falaTeste;   // só para testes automáticos
    if (Math.abs(boca - ultimaBoca) > 0.015) { ui.holo.style.setProperty("--fala", boca.toFixed(2)); ultimaBoca = boca; }
    if (modo === "real") desenharReal(agora, boca);

    if (fase !== "ouvindo" || muted) { descartarGravacao(); return; }
    // grava sempre enquanto escuta (assim o começo da frase não se perde)
    if (!recorder || recorder.state === "inactive") novaGravacao(agora);
    if (!falando && agora - inicioGravacao > 15000) { descartarGravacao(); novaGravacao(agora); }
    if (!falando) ruido = ruido * 0.995 + mic * 0.005;          // aprende o ruído do ambiente
    const limiar = Math.max(0.018, ruido * 3.2);
    if (mic > limiar) {
      ultimaVoz = agora;
      if (!falando) { falando = true; inicioFala = agora; }
    }
    if (falando && (agora - ultimaVoz > 1150 || agora - inicioFala > 25000)) {
      falando = false;
      const r = recorder;
      r._duracao = ultimaVoz - inicioFala;
      r.onstop = enviarGravacao;
      r.stop();
      recorder = null;
      fase = "enviando";                                          // para de gravar até a resposta acabar
    }
  }

  let inicioGravacao = 0;
  function novaGravacao(agora) {
    const mt = mimeType();
    const r = new MediaRecorder(stream, mt ? { mimeType: mt } : undefined);
    r._chunks = [];
    r.ondataavailable = (e) => e.data.size && r._chunks.push(e.data);
    r.start(250);
    recorder = r;
    inicioGravacao = agora;
  }
  function descartarGravacao() {
    if (recorder && recorder.state !== "inactive") { recorder.onstop = null; recorder.stop(); }
    recorder = null;
    falando = false;
  }

  async function enviarGravacao() {
    const dur = this._duracao || 0;
    const blob = new Blob(this._chunks, { type: this.mimeType || "audio/webm" });
    if (fase === "parado") return;
    if (dur < 350 || blob.size < 2000) { voltarAOuvir(); return; }      // barulho curto: ignora
    const meuTurno = ++turno;
    setFase("enviando");
    respostaAcabou = false;
    const fd = new FormData();
    fd.append("audio", blob, "fala" + (blob.type.includes("mp4") ? ".m4a" : ".webm"));
    if (cid) fd.append("cid", cid);
    const foto = await quadroAtual();
    if (foto) {
      fd.append("imagem", foto, "ver.jpg"); fd.append("fonte", modoVer);
      ui.vbox.classList.add("olhando");
    }
    let fraseAtual = null;
    try {
      const r = await fetch("/api/call", { method: "POST", body: fd, credentials: "same-origin" });
      if (!r.ok) {
        let msg = "Não consegui falar com o servidor.";
        try { msg = (await r.json()).detail || msg; } catch (_) {}
        linha(msg, "erro");
        if (r.status === 401) location.href = "/login";
        respostaAcabou = true;
        setFase(r.status === 402 ? "mudo" : "ouvindo", r.status === 402 ? "Sem créditos de mensagem" : null);
        return;
      }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const raw = buf.slice(0, i).trim();
          buf = buf.slice(i + 1);
          if (!raw || meuTurno !== turno) continue;
          const ev = JSON.parse(raw);
          if (ev.type === "estado" && fase !== "falando") setFase(ev.estado === "transcrevendo" ? "pensando" : "pensando", TEXTOS[ev.estado]);
          else if (ev.type === "voce") linha(ev.texto, "voce");
          else if (ev.type === "conversa") cid = ev.cid;
          else if (ev.type === "vazio") { respostaAcabou = true; setFase("ouvindo"); return; }
          else if (ev.type === "erro") linha(ev.erro, "erro");
          else if (ev.type === "fala") {
            if (!fraseAtual) fraseAtual = linha("");
            fraseAtual.textContent += (fraseAtual.textContent ? " " : "") + ev.texto;
            const au = new Audio();          // já começa a baixar enquanto o trecho anterior toca
            au.preload = "auto";
            au.src = ev.audio;
            au._emo = emocaoDe(ev.texto);
            au.load();
            fila.push(au);
            if (!tocando) tocarProxima();
          }
        }
      }
    } catch (e) {
      if (meuTurno === turno) linha("A conexão caiu. Tente falar de novo.", "erro");
    }
    ui.vbox.classList.remove("olhando");
    if (meuTurno !== turno) return;
    respostaAcabou = true;
    if (!tocando && fila.length === 0) voltarAOuvir();
  }

  function tocarProxima() {
    const a = fila.shift();
    if (!a) { tocando = null; if (respostaAcabou) voltarAOuvir(); return; }
    tocando = a;
    try {
      const src = ctx.createMediaElementSource(a);
      src.connect(outAnalyser);
    } catch (_) { /* sem análise de volume: tudo bem */ }
    emoFala = a._emo || "neutra";
    setFase("falando");
    a.onended = a.onerror = () => { if (tocando === a) tocarProxima(); };
    a.play().catch(() => { if (tocando === a) tocarProxima(); });
  }

  function interromper() {
    if (fase !== "falando" && fase !== "pensando" && fase !== "enviando") return;
    turno++;
    fila.forEach((x) => { x.src = ""; });
    fila = [];
    if (tocando) { tocando.pause(); tocando = null; }
    respostaAcabou = true;
    voltarAOuvir();
  }

  function voltarAOuvir() {
    if (fase === "parado") return;
    if (muted) setFase("mudo"); else setFase("ouvindo");
  }

  async function iniciar() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      alert("Seu navegador não permite usar o microfone aqui. Tente o Chrome atualizado.");
      return;
    }
    ui.lines.innerHTML = "";
    ui.box.classList.remove("hidden");
    setFase("pensando", "Conectando o microfone...");
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    } catch (e) {
      ui.box.classList.add("hidden");
      alert("Preciso da permissão do microfone para a chamada. Libere o microfone nas configurações do navegador ou do app.");
      return;
    }
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    await ctx.resume();
    micAnalyser = ctx.createAnalyser(); micAnalyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(micAnalyser);
    outAnalyser = ctx.createAnalyser(); outAnalyser.fftSize = 512; outAnalyser.smoothingTimeConstant = 0.2;
    outAnalyser.connect(ctx.destination);
    cid = null; muted = false; turno = 0; fila = []; tocando = null; ruido = 0.01;
    ui.mute.classList.remove("on");
    ui.mute.innerHTML = '<svg class="i"><use href="#i-mic"/></svg>';
    const t0 = Date.now();
    clock = setInterval(() => {
      const s = Math.floor((Date.now() - t0) / 1000);
      ui.time.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
    }, 1000);
    setFase("ouvindo", "Pode falar, estou ouvindo...");
    if (modo === "real") carregarRosto(false);
    loop();
  }

  async function encerrar() {
    const tinha = cid;
    turno++;
    fase = "parado";
    cancelAnimationFrame(raf);
    clearInterval(clock);
    fila = [];
    if (tocando) { tocando.pause(); tocando = null; }
    descartarGravacao();
    pararVer();
    if (stream) stream.getTracks().forEach((t) => t.stop());
    if (ctx) ctx.close();
    stream = ctx = micAnalyser = outAnalyser = null;
    ui.box.classList.add("hidden");
    try {
      if (typeof refreshUser === "function") refreshUser();
      if (typeof loadConversations === "function") await loadConversations();
      if (tinha && typeof openConversation === "function") openConversation(tinha);
    } catch (_) {}
  }

  ui.mute.onclick = () => {
    muted = !muted;
    ui.mute.classList.toggle("on", muted);
    ui.mute.innerHTML = `<svg class="i"><use href="#i-${muted ? "mic-off" : "mic"}"/></svg>`;
    if (muted) descartarGravacao();
    if (fase === "ouvindo" || fase === "mudo") voltarAOuvir();
  };
  ui.end.onclick = encerrar;
  ui.wrap.onclick = interromper;
  el("open-call").onclick = iniciar;
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && fase !== "parado") encerrar(); });
})();
