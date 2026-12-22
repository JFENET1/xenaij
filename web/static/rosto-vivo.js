// ===================================================================
// Rosto vivo da Xenai (WebGL): anima o retrato realista direto na placa de vídeo
//   mandíbula, cantos da boca (sorriso/largura), bochechas, sobrancelhas
//   (subir, centro, franzir), pálpebras (piscar/apertar) e cabeça.
//   Cada pixel é deslocado por "ímãs" suaves em volta dos pontos do rosto.
// ===================================================================
window.RostoVivo = (() => {
  const VS = `attribute vec2 a; varying vec2 v;
    void main(){ v = vec2(a.x * .5 + .5, .5 - a.y * .5); gl_Position = vec4(a, 0., 1.); }`;
  const FS = `
    #ifdef GL_FRAGMENT_PRECISION_HIGH
    precision highp float;
    #else
    precision mediump float;
    #endif
    varying vec2 v;
    uniform sampler2D tx;
    uniform vec2 e0, e1, c0, c1, m, pivot;
    uniform float iod, fw, fh, chin, neck, bw, px;
    uniform vec3 lid0, lid1;
    uniform float jaw, smile, wide, b0, b1, inner, furrow, blink, squint;
    uniform vec4 head;   // ângulo, escala, deslocamento x, y

    float G(vec2 p, vec2 c, vec2 r) { vec2 d = (p - c) / r; return exp(-dot(d, d)); }

    vec3 olho(vec3 col, vec2 s, vec2 e, vec3 lid, float cl) {
      if (cl < 0.02) return col;
      float ew = iod * .25, eh = iod * .1;
      float r = length((s - e) / vec2(ew, eh));
      float dentro = 1. - smoothstep(.55, 1., r);
      if (dentro <= 0.) return col;
      float topo = e.y - eh, linha = topo + cl * eh * 2.1;
      float cobre = 1. - smoothstep(linha - px * 2., linha + px * 1., s.y);
      // pálpebra com volume: mais clara em cima, sombra perto dos cílios, e um pouco da textura da foto
      float t = clamp((s.y - topo) / max(linha - topo, 1e-4), 0., 1.);
      vec3 c = mix(lid * 1.04, lid * .72, t * t);
      c = mix(c, col * .55 + c * .45, .25);
      float cilio = (1. - smoothstep(0., px * 2.4, abs(s.y - linha))) * smoothstep(.3, .6, cl);
      c = mix(c, vec3(.09, .05, .04), cilio * .8);
      return mix(col, c, max(cobre, cilio * .8) * dentro);
    }

    void main() {
      vec2 q = v - pivot - head.zw;
      float ca = cos(-head.x), sa = sin(-head.x);
      vec2 p = vec2(ca * q.x - sa * q.y, sa * q.x + ca * q.y) / head.y + pivot;
      vec2 D = vec2(0.);
      // mandíbula: estica logo abaixo da boca, o queixo desce inteiro, o pescoço volta
      float jp = jaw * fh * .063;
      float wx = exp(-pow((p.x - m.x) / (fw * .40), 2.));
      float wy = smoothstep(m.y, m.y + fh * .10, p.y) * (1. - smoothstep(chin, neck, p.y));
      D.y += jp * wx * wy;
      // cantos da boca: sorriso (para cima e para fora), tristeza (para baixo), largura das vogais
      vec2 rc = vec2(fw * .16, fw * .12);
      vec2 d0 = normalize(c0 - m), d1 = normalize(c1 - m);
      float fora = fw * (.03 * max(smile, 0.) + .025 * wide);
      float sobe = fw * (smile > 0. ? .05 : .06) * smile;
      D += G(p, c0, rc) * (d0 * fora + vec2(0., -sobe));
      D += G(p, c1, rc) * (d1 * fora + vec2(0., -sobe));
      // bochechas sobem no sorriso
      float bo = fw * .018 * max(smile, 0.);
      D.y -= bo * (G(p, e0 + vec2(0., iod * .6), vec2(fw * .18)) + G(p, e1 + vec2(0., iod * .6), vec2(fw * .18)));
      // sobrancelhas
      vec2 br0 = e0 + vec2(0., -iod * .4), br1 = e1 + vec2(0., -iod * .4);
      vec2 rb = vec2(iod * .36, iod * .26);
      D.y -= iod * .15 * (b0 * G(p, br0, rb) + b1 * G(p, br1, rb));
      vec2 cen = normalize(e1 - e0);
      vec2 in0 = br0 + cen * iod * .17, in1 = br1 - cen * iod * .17;
      vec2 ri = vec2(iod * .17, iod * .16);
      float g0 = G(p, in0, ri), g1 = G(p, in1, ri);
      D.y -= iod * .12 * inner * (g0 + g1);
      D += furrow * iod * (g0 * (cen * .06 + vec2(0., .07)) + g1 * (-cen * .06 + vec2(0., .07)));
      // olhos sorrindo: a pálpebra de baixo sobe
      vec2 rl = vec2(iod * .3, iod * .09);
      D.y -= squint * iod * .05 * (G(p, e0 + vec2(0., iod * .13), rl) + G(p, e1 + vec2(0., iod * .13), rl));

      vec2 s = p - D;
      vec3 col = texture2D(tx, clamp(s, 0., 1.)).rgb;
      float cl = blink;
      col = olho(col, s, e0, lid0, cl);
      col = olho(col, s, e1, lid1, cl);
      // a boca aberta por dentro
      if (jp > px * .4) {
        vec2 mc = vec2(m.x, m.y + jp * .42);
        vec2 mr = vec2(bw * (.3 + .06 * jaw) * (1. + .3 * max(wide, 0.) + .15 * min(wide, 0.)), jp * .52 + px * .6);
        float a = 1. - smoothstep(.7, 1., length((p - mc) / mr));
        float t = clamp((p.y - (mc.y - mr.y)) / (2. * mr.y), 0., 1.);
        col = mix(col, mix(vec3(.08, .02, .04), vec3(.42, .13, .16), t * t), a);
      }
      gl_FragColor = vec4(col, 1.);
    }`;

  const progs = new WeakMap();
  function programa(gl) {
    if (progs.has(gl)) return progs.get(gl);
    const sh = (tipo, src) => {
      const s = gl.createShader(tipo);
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, VS));
    gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const u = {};
    ["tx", "e0", "e1", "c0", "c1", "m", "pivot", "iod", "fw", "fh", "chin", "neck", "bw", "px", "lid0", "lid1",
     "jaw", "smile", "wide", "b0", "b1", "inner", "furrow", "blink", "squint", "head"].forEach((n) => { u[n] = gl.getUniformLocation(p, n); });
    const r = { p, buf, u, a: gl.getAttribLocation(p, "a") };
    progs.set(gl, r);
    return r;
  }

  /** g: geometria em pixels de uma imagem N x N (olhos, cantos da boca, centro da boca, medidas e cor das pálpebras). */
  function criar(canvas, img, g) {
    const gl = canvas.getContext("webgl", { antialias: false, premultipliedAlpha: false, preserveDrawingBuffer: false });
    if (!gl) return null;
    let P;
    try { P = programa(gl); } catch (e) { console.warn("[rosto] WebGL:", e); return null; }
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB, gl.RGB, gl.UNSIGNED_BYTE, img);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    const N = g.N, n2 = (pt) => [pt[0] / N, pt[1] / N];
    const fixos = () => {
      const u = P.u;
      gl.useProgram(P.p);
      gl.uniform1i(u.tx, 0);
      gl.uniform2fv(u.e0, n2(g.olhos[0])); gl.uniform2fv(u.e1, n2(g.olhos[1]));
      gl.uniform2fv(u.c0, n2(g.cantos[0])); gl.uniform2fv(u.c1, n2(g.cantos[1]));
      gl.uniform2fv(u.m, [g.bx / N, g.by / N]); gl.uniform2fv(u.pivot, [0.5, 0.62]);
      gl.uniform1f(u.iod, g.iod / N); gl.uniform1f(u.fw, g.fw / N); gl.uniform1f(u.fh, g.fh / N);
      gl.uniform1f(u.chin, g.queixo / N); gl.uniform1f(u.neck, g.fimPescoco / N); gl.uniform1f(u.bw, g.bw / N);
      gl.uniform1f(u.px, 1 / N);
      gl.uniform3fv(u.lid0, g.palpebra[0].map((c) => c / 255)); gl.uniform3fv(u.lid1, g.palpebra[1].map((c) => c / 255));
    };
    return {
      desenhar(s) {
        const lado = Math.round(canvas.clientWidth * Math.min(2, window.devicePixelRatio || 1)) || 512;
        if (canvas.width !== lado) { canvas.width = canvas.height = lado; }
        gl.viewport(0, 0, canvas.width, canvas.height);
        fixos();
        const u = P.u;
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.uniform1f(u.jaw, s.jaw); gl.uniform1f(u.smile, s.smile); gl.uniform1f(u.wide, s.wide);
        gl.uniform1f(u.b0, s.b0); gl.uniform1f(u.b1, s.b1); gl.uniform1f(u.inner, s.inner);
        gl.uniform1f(u.furrow, s.furrow); gl.uniform1f(u.blink, s.blink); gl.uniform1f(u.squint, s.squint);
        gl.uniform4fv(u.head, s.head);
        gl.bindBuffer(gl.ARRAY_BUFFER, P.buf);
        gl.enableVertexAttribArray(P.a);
        gl.vertexAttribPointer(P.a, 2, gl.FLOAT, false, 0, 0);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      },
    };
  }
  return { criar };
})();
