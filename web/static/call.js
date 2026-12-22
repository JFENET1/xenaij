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
  let fila = [], tocando = null, respostaAcabou = true, ultimoLvl = 0, boca = 0, ultimaBoca = 0;

  // ---------- rosto em holograma (mulher, homem ou só a esfera)
  function escolherRosto(r) {
    if (!["nenhum", "mulher", "homem"].includes(r)) r = "nenhum";
    localStorage.setItem("xenai-rosto", r);
    ui.holo.dataset.rosto = r;
    ui.box.classList.toggle("com-rosto", r !== "nenhum");
    ui.rosto.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.rosto === r));
  }
  ui.rosto.querySelectorAll("button").forEach((b) => { b.onclick = () => escolherRosto(b.dataset.rosto); });
  escolherRosto(localStorage.getItem("xenai-rosto") || "nenhum");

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
    const alvoBoca = fase === "falando" ? Math.min(1, out * 6) : 0;
    boca += (alvoBoca - boca) * 0.45;
    if (Math.abs(boca - ultimaBoca) > 0.015) { ui.holo.style.setProperty("--fala", boca.toFixed(2)); ultimaBoca = boca; }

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
    outAnalyser = ctx.createAnalyser(); outAnalyser.fftSize = 1024;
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
