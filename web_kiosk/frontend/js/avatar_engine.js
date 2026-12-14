/**
 * Motor de Avatar 2D Reactivo en HTML5 Canvas (60 FPS para Raspberry Pi 4 Modelo B).
 *
 * Incluye DOS modos visuales intercambiables en tiempo real (0 MB de videos .mp4):
 * 1. 'portrait' (por defecto): Anima los retratos originales de alta definición de Guaicaipuro y Miranda
 *    mediante desplazamiento suave de mandíbula/labio inferior, cavidad bucal por visemas (Web Audio FFT),
 *    parpadeo en coordenadas exactas, respiración y halo reactivo.
 * 2. 'vector': Avatar 2D ilustrado vectorial puro por capas en Canvas.
 */
const PORTRAIT_RIGS = {
  guaicaipuro: {
    src: "/static/assets/characters/guaicaipuro_reference.png",
    // Encuadre cuadrado centrado en rostro, penacho y collar (evita marca inferior)
    crop: { sx: 0, sy: 0, sw: 1080, sh: 1380 },
    eyes: [
      { x: 0.432, y: 0.354, rx: 0.044, ry: 0.011 },
      { x: 0.630, y: 0.354, rx: 0.044, ry: 0.011 },
    ],
    eyelidColor: "#6d3d24",
    eyelashColor: "#1b0f0a",
    mouth: { x: 0.528, y: 0.464, rx: 0.076 },
    jaw: { cx: 0.528, top: 0.463, bottom: 0.548, rx: 0.135 },
  },
  miranda: {
    src: "/static/assets/characters/miranda_reference.png",
    crop: { sx: 30, sy: 0, sw: 1020, sh: 1320 },
    eyes: [
      { x: 0.525, y: 0.228, rx: 0.043, ry: 0.011 },
      { x: 0.706, y: 0.228, rx: 0.043, ry: 0.011 },
    ],
    eyelidColor: "#b87f49",
    eyelashColor: "#2d1e12",
    mouth: { x: 0.608, y: 0.369, rx: 0.072 },
    jaw: { cx: 0.608, top: 0.368, bottom: 0.448, rx: 0.13 },
  },
};

const LOADED_PORTRAITS = {};
Object.keys(PORTRAIT_RIGS).forEach((cid) => {
  const img = new Image();
  img.src = PORTRAIT_RIGS[cid].src;
  LOADED_PORTRAITS[cid] = img;
});

class ReactiveAvatar2D {
  constructor(canvas, characterId = "guaicaipuro", options = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.character = characterId;
    this.isPreview = Boolean(options.isPreview);
    this.renderMode = options.renderMode || "portrait"; // 'portrait' | 'vector'

    this.state = "idle"; // 'idle' | 'listening' | 'thinking' | 'speaking'
    this.running = false;
    this.rafId = null;

    this.mouthOpen = 0;
    this.mouthRound = 0;
    this.micLevel = 0;
    this.blinkAmount = 0;
    this.nextBlinkAt = performance.now() + 1800 + Math.random() * 2500;
    this.blinkStart = 0;
    this.isBlinking = false;

    this.audioCtx = null;
    this.analyser = null;
    this.mediaSource = null;
    this.freqData = null;
  }

  setCharacter(characterId) {
    this.character = characterId;
  }

  setRenderMode(mode) {
    this.renderMode = mode === "vector" ? "vector" : "portrait";
  }

  toggleRenderMode() {
    this.renderMode = this.renderMode === "portrait" ? "vector" : "portrait";
    return this.renderMode;
  }

  setState(newState) {
    this.state = newState;
    if (newState !== "speaking") {
      this.mouthOpen = 0;
      this.mouthRound = 0;
    }
  }

  setMicLevel(level) {
    this.micLevel = Math.max(0, Math.min(1, level));
  }

  attachAudioElement(audioEl) {
    if (!audioEl || this.mediaSource) return;
    try {
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      this.audioCtx = new AudioContextClass();
      this.analyser = this.audioCtx.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.smoothingTimeConstant = 0.62;
      this.mediaSource = this.audioCtx.createMediaElementSource(audioEl);
      this.mediaSource.connect(this.analyser);
      this.analyser.connect(this.audioCtx.destination);
      this.freqData = new Uint8Array(this.analyser.frequencyBinCount);
    } catch (err) {
      console.warn("WebAudio LipSync usará modo rítmico de respaldo:", err);
    }
  }

  resumeAudioContext() {
    if (this.audioCtx && this.audioCtx.state === "suspended") {
      this.audioCtx.resume();
    }
  }

  start() {
    if (this.running) return;
    this.running = true;
    const loop = (now) => {
      if (!this.running) return;
      this._update(now);
      this._draw(now);
      this.rafId = requestAnimationFrame(loop);
    };
    this.rafId = requestAnimationFrame(loop);
  }

  stop() {
    this.running = false;
    if (this.rafId) cancelAnimationFrame(this.rafId);
  }

  _update(now) {
    if (!this.isBlinking && now >= this.nextBlinkAt) {
      this.isBlinking = true;
      this.blinkStart = now;
    }
    if (this.isBlinking) {
      const elapsed = now - this.blinkStart;
      const duration = 155;
      if (elapsed >= duration) {
        this.isBlinking = false;
        this.blinkAmount = 0;
        this.nextBlinkAt = now + 2400 + Math.random() * 3400;
      } else {
        this.blinkAmount = Math.sin((elapsed / duration) * Math.PI);
      }
    }

    let targetOpen = 0;
    let targetRound = 0;

    if (this.state === "speaking") {
      if (this.analyser && this.freqData) {
        this.analyser.getByteFrequencyData(this.freqData);
        let low = 0, mid = 0, high = 0;
        for (let i = 1; i <= 3; i++) low += this.freqData[i];
        for (let i = 4; i <= 11; i++) mid += this.freqData[i];
        for (let i = 12; i <= 24; i++) high += this.freqData[i];

        low /= 3 * 255;
        mid /= 8 * 255;
        high /= 13 * 255;

        const energy = low * 0.45 + mid * 0.45 + high * 0.1;
        if (energy > 0.042) {
          targetOpen = Math.min(1.0, (energy - 0.038) * 2.45);
          targetRound = low > mid * 1.18 ? Math.min(1.0, (low - mid) * 2.8 + 0.35) : 0.15;
        }
      } else {
        targetOpen = 0.25 + 0.45 * Math.abs(Math.sin(now * 0.014)) * Math.abs(Math.cos(now * 0.006));
        targetRound = 0.3 + 0.4 * Math.sin(now * 0.009);
      }
    }

    const openLerp = targetOpen > this.mouthOpen ? 0.44 : 0.28;
    this.mouthOpen += (targetOpen - this.mouthOpen) * openLerp;
    this.mouthRound += (targetRound - this.mouthRound) * 0.25;
  }

  _draw(now) {
    const ctx = this.ctx;
    const w = this.canvas.width;
    const h = this.canvas.height;
    ctx.clearRect(0, 0, w, h);

    ctx.save();
    const scale = w / 540;
    ctx.scale(scale, scale);

    const cx = 270;
    const cy = 270;

    this._drawAuraAndMedallion(ctx, cx, cy, now);

    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, 226, 0, Math.PI * 2);
    ctx.clip();

    const portraitImg = LOADED_PORTRAITS[this.character];
    const usePortrait =
      this.renderMode === "portrait" &&
      portraitImg &&
      portraitImg.complete &&
      portraitImg.naturalWidth > 0;

    if (usePortrait) {
      this._drawReactivePortrait(ctx, cx, cy, now, portraitImg, PORTRAIT_RIGS[this.character]);
    } else {
      const breathY = Math.sin(now * 0.0022) * 3.2;
      const speakNod = this.state === "speaking" ? this.mouthOpen * 3.5 : 0;
      const headTilt =
        this.state === "listening"
          ? 0.035
          : this.state === "thinking"
          ? -0.03
          : Math.sin(now * 0.0011) * 0.014;

      if (this.character === "miranda") {
        this._drawMirandaBody(ctx, cx, cy + 5 + breathY);
        ctx.save();
        ctx.translate(cx, cy - 10 + breathY * 0.7 + speakNod);
        ctx.rotate(headTilt);
        this._drawMirandaHead(ctx);
        ctx.restore();
      } else {
        this._drawGuaicaipuroBody(ctx, cx, cy + 5 + breathY);
        ctx.save();
        ctx.translate(cx, cy - 7 + breathY * 0.7 + speakNod);
        ctx.rotate(headTilt);
        this._drawGuaicaipuroHead(ctx, now);
        ctx.restore();
      }
    }

    ctx.restore();
    this._drawStateRing(ctx, cx, cy, now);
    ctx.restore();
  }

  /* =====================================================================
   * MODO 1: RETRATO ORIGINAL REACTIVO (60 FPS CANVAS WARP + LIPSYNC)
   * ===================================================================== */
  _drawReactivePortrait(ctx, cx, cy, now, img, rig) {
    const iw = img.naturalWidth;
    const ih = img.naturalHeight;
    const { sx, sy, sw, sh } = rig.crop;

    // Respiración suave y ligero cabeceo al hablar
    const breathScale = 1.0 + Math.sin(now * 0.0022) * 0.008;
    const nodY = Math.sin(now * 0.0022) * 2.5 + (this.state === "speaking" ? this.mouthOpen * 2.4 : 0);
    const swayX = Math.sin(now * 0.0012) * 1.8;

    const dstSize = 468;
    const aspect = sh / sw;
    const drawW = dstSize;
    const drawH = dstSize * aspect;
    const dx = cx - drawW / 2 + swayX;
    const dy = cy - 232 + nodY;

    ctx.save();
    ctx.translate(cx, cy);
    ctx.scale(breathScale, breathScale);
    ctx.translate(-cx, -cy);

    // Helper para mapear coordenada normalizada (0..1 de imagen completa) a canvas actual
    const mapX = (nx) => dx + ((nx * iw - sx) / sw) * drawW;
    const mapY = (ny) => dy + ((ny * ih - sy) / sh) * drawH;
    const scaleX = (nw) => ((nw * iw) / sw) * drawW;
    const scaleY = (nh) => ((nh * ih) / sh) * drawH;

    // 1. Dibujar retrato base
    ctx.drawImage(img, sx, sy, sw, sh, dx, dy, drawW, drawH);

    // 2. Parpadeo natural sobre los párpados exactos
    if (this.blinkAmount > 0.06) {
      rig.eyes.forEach((eye) => {
        const ex = mapX(eye.x);
        const ey = mapY(eye.y);
        const erx = scaleX(eye.rx);
        const ery = scaleY(eye.ry) * this.blinkAmount * 1.25;

        ctx.save();
        ctx.globalAlpha = Math.min(0.96, this.blinkAmount * 1.1);
        ctx.fillStyle = rig.eyelidColor;
        ctx.beginPath();
        ctx.ellipse(ex, ey, erx, Math.max(1.2, ery), 0, 0, Math.PI * 2);
        ctx.fill();

        if (this.blinkAmount > 0.65) {
          ctx.strokeStyle = rig.eyelashColor;
          ctx.lineWidth = 2.0;
          ctx.beginPath();
          ctx.moveTo(ex - erx * 0.9, ey + 1);
          ctx.quadraticCurveTo(ex, ey + 3.2, ex + erx * 0.9, ey + 1);
          ctx.stroke();
        }
        ctx.restore();
      });
    }

    // 3. Lip-Sync de mandíbula y boca sobre el retrato real
    if (this.mouthOpen > 0.03) {
      const jawDropPx = this.mouthOpen * 12.5;
      const jCx = mapX(rig.jaw.cx);
      const jTop = mapY(rig.jaw.top);
      const jBot = mapY(rig.jaw.bottom);
      const jRx = scaleX(rig.jaw.rx);
      const jRy = (jBot - jTop) * 0.56;
      const jCy = (jTop + jBot) * 0.5;

      // Recortar parche elíptico del labio inferior + mentón y desplazarlo hacia abajo
      const srcJawX = rig.jaw.cx * iw - rig.jaw.rx * iw;
      const srcJawY = rig.jaw.top * ih;
      const srcJawW = rig.jaw.rx * 2 * iw;
      const srcJawH = (rig.jaw.bottom - rig.jaw.top) * ih;

      const dstJawX = mapX(rig.jaw.cx - rig.jaw.rx);
      const dstJawY = jTop + jawDropPx;
      const dstJawW = jRx * 2;
      const dstJawH = jBot - jTop;

      ctx.save();
      ctx.beginPath();
      ctx.ellipse(jCx, jCy + jawDropPx * 0.65, jRx, jRy + jawDropPx * 0.35, 0, 0, Math.PI * 2);
      ctx.clip();
      ctx.drawImage(img, srcJawX, srcJawY, srcJawW, srcJawH, dstJawX, dstJawY, dstJawW, dstJawH);
      ctx.restore();

      // Cavidad bucal entre el labio superior fijo y el labio inferior desplazado
      const mx = mapX(rig.mouth.x);
      const my = mapY(rig.mouth.y) + jawDropPx * 0.42;
      const mRx = scaleX(rig.mouth.rx) * (1.0 - this.mouthRound * 0.32);
      const mRy = Math.max(1.8, jawDropPx * 0.58);

      ctx.save();
      ctx.beginPath();
      ctx.ellipse(mx, my, mRx, mRy, 0, 0, Math.PI * 2);
      const mouthGrad = ctx.createRadialGradient(mx, my, 1, mx, my, mRx);
      mouthGrad.addColorStop(0, "#190706");
      mouthGrad.addColorStop(0.78, "#2c0e0b");
      mouthGrad.addColorStop(1, "rgba(65, 25, 18, 0.85)");
      ctx.fillStyle = mouthGrad;
      ctx.fill();
      ctx.clip();

      // Sombra sutil de dientes superiores al abrir vocales claras
      if (this.mouthOpen > 0.22) {
        ctx.fillStyle = "rgba(226, 216, 205, 0.68)";
        ctx.fillRect(mx - mRx * 0.62, my - mRy * 0.95, mRx * 1.24, mRy * 0.52);
      }
      ctx.restore();
    }

    ctx.restore();
  }

  _drawAuraAndMedallion(ctx, cx, cy, now) {
    const isMiranda = this.character === "miranda";
    const baseColor = isMiranda ? "37, 99, 235" : "217, 119, 6";

    const pulse =
      this.state === "listening"
        ? 12 + this.micLevel * 32
        : this.state === "speaking"
        ? 8 + this.mouthOpen * 18
        : 4 + Math.sin(now * 0.0025) * 4;

    const grad = ctx.createRadialGradient(cx, cy, 165, cx, cy, 246 + pulse);
    grad.addColorStop(0, `rgba(${baseColor}, 0.30)`);
    grad.addColorStop(0.7, `rgba(${baseColor}, 0.11)`);
    grad.addColorStop(1, "rgba(0, 0, 0, 0)");

    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(cx, cy, 258, 0, Math.PI * 2);
    ctx.fill();

    const bgGrad = ctx.createLinearGradient(cx, cy - 224, cx, cy + 224);
    if (isMiranda) {
      bgGrad.addColorStop(0, "#162544");
      bgGrad.addColorStop(1, "#0b1324");
    } else {
      bgGrad.addColorStop(0, "#2c1a0e");
      bgGrad.addColorStop(1, "#120b07");
    }
    ctx.fillStyle = bgGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, 226, 0, Math.PI * 2);
    ctx.fill();
  }

  _drawStateRing(ctx, cx, cy, now) {
    const isMiranda = this.character === "miranda";
    let stroke = isMiranda ? "#3b82f6" : "#f59e0b";
    let lineW = 4.5;

    if (this.state === "listening") {
      stroke = "#ef4444";
      lineW = 5 + this.micLevel * 7;
    } else if (this.state === "thinking") {
      stroke = "#fbbf24";
      lineW = 5;
    } else if (this.state === "speaking") {
      stroke = isMiranda ? "#60a5fa" : "#fbbf24";
      lineW = 5 + this.mouthOpen * 4;
    }

    ctx.strokeStyle = stroke;
    ctx.lineWidth = lineW;
    ctx.beginPath();
    if (this.state === "thinking") {
      const start = (now * 0.004) % (Math.PI * 2);
      ctx.arc(cx, cy, 227, start, start + Math.PI * 1.35);
    } else {
      ctx.arc(cx, cy, 227, 0, Math.PI * 2);
    }
    ctx.stroke();
  }

  /* =====================================================================
   * MODO 2: VECTORIAL 2D POR CAPAS (GUAICAIPURO Y MIRANDA)
   * ===================================================================== */
  _drawGuaicaipuroBody(ctx, cx, cy) {
    ctx.fillStyle = "#9c5733";
    ctx.fillRect(cx - 36, cy + 48, 72, 65);

    const skinGrad = ctx.createLinearGradient(cx, cy + 95, cx, cy + 230);
    skinGrad.addColorStop(0, "#b5693f");
    skinGrad.addColorStop(1, "#7c4223");
    ctx.fillStyle = skinGrad;
    ctx.beginPath();
    ctx.moveTo(cx - 165, cy + 230);
    ctx.quadraticCurveTo(cx - 145, cy + 115, cx - 36, cy + 98);
    ctx.lineTo(cx + 36, cy + 98);
    ctx.quadraticCurveTo(cx + 145, cy + 115, cx + 165, cy + 230);
    ctx.closePath();
    ctx.fill();

    // Collar ceremonial doble de cuentas y colmillos blancos (fiel al diseño original)
    ctx.strokeStyle = "#3b2313";
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.arc(cx, cy + 86, 54, 0.35, Math.PI - 0.35);
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(cx, cy + 92, 68, 0.35, Math.PI - 0.35);
    ctx.stroke();

    ctx.fillStyle = "#efe6d5";
    for (const xOff of [-16, -5, 5, 16]) {
      ctx.beginPath();
      ctx.moveTo(cx + xOff - 3.5, cy + 158);
      ctx.lineTo(cx + xOff + 3.5, cy + 158);
      ctx.lineTo(cx + xOff * 1.25, cy + 206);
      ctx.closePath();
      ctx.fill();
    }
  }

  _drawGuaicaipuroHead(ctx, now) {
    const jawDrop = this.mouthOpen * 8;

    // 3 plumas blancas con puntas azul índigo (fiel al personaje original)
    const featherAngles = [-0.22, 0.0, 0.22];
    const sway = Math.sin(now * 0.002) * 0.025;
    featherAngles.forEach((ang, idx) => {
      ctx.save();
      ctx.translate(0, -72);
      ctx.rotate(ang + sway * (idx % 2 === 0 ? 1 : -1));
      const len = idx === 1 ? 150 : 138;

      ctx.fillStyle = "#e7dec8";
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.quadraticCurveTo(-18, -len * 0.55, 0, -len);
      ctx.quadraticCurveTo(18, -len * 0.55, 0, 0);
      ctx.fill();

      // Punta azul oscuro
      ctx.fillStyle = "#1e3a8a";
      ctx.beginPath();
      ctx.moveTo(-11, -len * 0.62);
      ctx.quadraticCurveTo(0, -len * 1.05, 11, -len * 0.62);
      ctx.quadraticCurveTo(0, -len * 0.52, -11, -len * 0.62);
      ctx.fill();
      ctx.restore();
    });

    ctx.fillStyle = "#14110f";
    ctx.beginPath();
    ctx.moveTo(-74, -40);
    ctx.quadraticCurveTo(-88, 50, -76, 118);
    ctx.lineTo(76, 118);
    ctx.quadraticCurveTo(88, 50, 74, -40);
    ctx.closePath();
    ctx.fill();

    ctx.fillStyle = "#9e5936";
    ctx.beginPath();
    ctx.ellipse(-74, 4, 11, 22, -0.1, 0, Math.PI * 2);
    ctx.ellipse(74, 4, 11, 22, 0.1, 0, Math.PI * 2);
    ctx.fill();

    const faceGrad = ctx.createLinearGradient(-65, -75, 65, 85);
    faceGrad.addColorStop(0, "#c47448");
    faceGrad.addColorStop(0.6, "#ad6239");
    faceGrad.addColorStop(1, "#8f4d2a");
    ctx.fillStyle = faceGrad;

    ctx.beginPath();
    ctx.moveTo(-68, -45);
    ctx.quadraticCurveTo(-70, 22, -46, 56 + jawDrop * 0.6);
    ctx.quadraticCurveTo(0, 88 + jawDrop, 46, 56 + jawDrop * 0.6);
    ctx.quadraticCurveTo(70, 22, 68, -45);
    ctx.quadraticCurveTo(0, -86, -68, -45);
    ctx.closePath();
    ctx.fill();

    // Cabello frontal negro
    ctx.fillStyle = "#111111";
    ctx.beginPath();
    ctx.moveTo(-70, -42);
    ctx.quadraticCurveTo(0, -76, 70, -42);
    ctx.quadraticCurveTo(55, -92, 0, -92);
    ctx.quadraticCurveTo(-55, -92, -70, -42);
    ctx.fill();

    // Pintura facial blanca/ocre sutil sobre pómulos y puente nasal
    ctx.strokeStyle = "rgba(241, 224, 205, 0.5)";
    ctx.lineWidth = 3.2;
    ctx.beginPath();
    ctx.moveTo(-58, 12);
    ctx.quadraticCurveTo(-24, 15, 0, -2);
    ctx.quadraticCurveTo(24, 15, 58, 12);
    ctx.stroke();

    this._drawEyesAndBrows(ctx, "#1c130e", "#3a2214");
    this._drawNose(ctx, "#8c4b28");
    this._drawVisemeMouth(ctx, 38 + jawDrop * 0.55, "#5c2814", "#7c2d12");
  }

  _drawMirandaBody(ctx, cx, cy) {
    const coatGrad = ctx.createLinearGradient(cx, cy + 92, cx, cy + 235);
    coatGrad.addColorStop(0, "#172554");
    coatGrad.addColorStop(1, "#0b132b");
    ctx.fillStyle = coatGrad;
    ctx.beginPath();
    ctx.moveTo(cx - 170, cy + 230);
    ctx.quadraticCurveTo(cx - 145, cy + 112, cx - 42, cy + 96);
    ctx.lineTo(cx + 42, cy + 96);
    ctx.quadraticCurveTo(cx + 145, cy + 112, cx + 170, cy + 230);
    ctx.closePath();
    ctx.fill();

    // Cuello alto militar rojo con borde dorado y pañuelo negro
    ctx.fillStyle = "#111827";
    ctx.fillRect(cx - 32, cy + 68, 64, 42);

    ctx.fillStyle = "#7f1d1d";
    ctx.strokeStyle = "#d97706";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(cx - 46, cy + 65);
    ctx.lineTo(cx - 18, cy + 112);
    ctx.lineTo(cx - 52, cy + 118);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(cx + 46, cy + 65);
    ctx.lineTo(cx + 18, cy + 112);
    ctx.lineTo(cx + 52, cy + 118);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    // Medalla plateada de 8 puntas en el pecho
    ctx.fillStyle = "#cbd5e1";
    ctx.beginPath();
    for (let i = 0; i < 16; i++) {
      const r = i % 2 === 0 ? 22 : 10;
      const a = (i * Math.PI) / 8;
      const mx = cx + Math.cos(a) * r;
      const my = cy + 162 + Math.sin(a) * r;
      if (i === 0) ctx.moveTo(mx, my);
      else ctx.lineTo(mx, my);
    }
    ctx.closePath();
    ctx.fill();
  }

  _drawMirandaHead(ctx) {
    const jawDrop = this.mouthOpen * 8;

    ctx.fillStyle = "#cbd5e1";
    ctx.beginPath();
    ctx.arc(0, -32, 76, Math.PI * 0.92, Math.PI * 2.08);
    ctx.fill();

    ctx.fillStyle = "#dfa887";
    ctx.beginPath();
    ctx.ellipse(-70, 5, 10, 20, 0, 0, Math.PI * 2);
    ctx.ellipse(70, 5, 10, 20, 0, 0, Math.PI * 2);
    ctx.fill();

    // Zarcillo dorado de Miranda
    ctx.strokeStyle = "#fbbf24";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(71, 24, 6.2, 0, Math.PI * 2);
    ctx.stroke();

    const faceGrad = ctx.createLinearGradient(-64, -75, 64, 85);
    faceGrad.addColorStop(0, "#e7b582");
    faceGrad.addColorStop(0.65, "#d49b63");
    faceGrad.addColorStop(1, "#b47b44");
    ctx.fillStyle = faceGrad;

    ctx.beginPath();
    ctx.moveTo(-66, -46);
    ctx.quadraticCurveTo(-68, 22, -44, 56 + jawDrop * 0.6);
    ctx.quadraticCurveTo(0, 86 + jawDrop, 44, 56 + jawDrop * 0.6);
    ctx.quadraticCurveTo(68, 22, 66, -46);
    ctx.quadraticCurveTo(0, -86, -66, -46);
    ctx.closePath();
    ctx.fill();

    ctx.fillStyle = "#cbd5e1";
    ctx.beginPath();
    ctx.moveTo(-68, -42);
    ctx.quadraticCurveTo(-36, -80, 0, -74);
    ctx.quadraticCurveTo(36, -80, 68, -42);
    ctx.quadraticCurveTo(46, -94, 0, -94);
    ctx.quadraticCurveTo(-46, -94, -68, -42);
    ctx.fill();

    this._drawEyesAndBrows(ctx, "#475569", "#3b2f2f");
    this._drawNose(ctx, "#9a6538");
    this._drawVisemeMouth(ctx, 38 + jawDrop * 0.55, "#7c3724", "#923d28");
  }

  _drawEyesAndBrows(ctx, browColor, irisColor) {
    const browLift =
      this.state === "listening"
        ? -4.5
        : this.state === "speaking"
        ? -this.mouthOpen * 3.5
        : 0;

    ctx.strokeStyle = browColor;
    ctx.lineWidth = 5.2;
    ctx.lineCap = "round";
    for (const dir of [-1, 1]) {
      ctx.beginPath();
      ctx.moveTo(dir * 16, -24 + browLift);
      ctx.quadraticCurveTo(dir * 32, -31 + browLift, dir * 48, -23 + browLift * 0.6);
      ctx.stroke();
    }

    const eyeOpenH = Math.max(1.2, 10.5 * (1 - this.blinkAmount));
    const gazeX = this.state === "thinking" ? 3.5 : 0;
    const gazeY = this.state === "thinking" ? -2.5 : 0;

    for (const dir of [-1, 1]) {
      const ex = dir * 31;
      const ey = -10;

      ctx.save();
      ctx.beginPath();
      ctx.ellipse(ex, ey, 15, eyeOpenH, 0, 0, Math.PI * 2);
      ctx.fillStyle = "#f8fafc";
      ctx.fill();
      ctx.clip();

      if (this.blinkAmount < 0.85) {
        ctx.fillStyle = irisColor;
        ctx.beginPath();
        ctx.arc(ex + gazeX, ey + gazeY, 7.2, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#09090b";
        ctx.beginPath();
        ctx.arc(ex + gazeX, ey + gazeY, 3.5, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(ex + gazeX - 2.2, ey + gazeY - 2.4, 1.9, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      ctx.strokeStyle = "#1e1b18";
      ctx.lineWidth = 2.4;
      ctx.beginPath();
      ctx.ellipse(ex, ey, 15.2, eyeOpenH, 0, Math.PI, Math.PI * 2);
      ctx.stroke();
    }
  }

  _drawNose(ctx, shadowColor) {
    ctx.strokeStyle = shadowColor;
    ctx.lineWidth = 3;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(0, -10);
    ctx.lineTo(-3, 14);
    ctx.quadraticCurveTo(0, 19, 8, 15);
    ctx.stroke();
  }

  _drawVisemeMouth(ctx, yPos, lipDark, lipFill) {
    const open = this.mouthOpen;
    const round = this.mouthRound;

    if (open < 0.04) {
      ctx.strokeStyle = lipDark;
      ctx.lineWidth = 3.6;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(-22, yPos);
      ctx.quadraticCurveTo(0, yPos + 4, 22, yPos);
      ctx.stroke();
      return;
    }

    const halfW = (24 - round * 9) * (0.85 + open * 0.25);
    const halfH = Math.max(2.5, open * (16 + round * 4));

    ctx.save();
    ctx.beginPath();
    ctx.ellipse(0, yPos + halfH * 0.25, halfW, halfH, 0, 0, Math.PI * 2);
    ctx.fillStyle = "#2b0908";
    ctx.fill();
    ctx.clip();

    if (open > 0.14) {
      ctx.fillStyle = "#f1f5f9";
      ctx.fillRect(-halfW * 0.78, yPos - halfH * 0.78, halfW * 1.56, halfH * 0.58);
    }

    ctx.fillStyle = "#b91c1c";
    ctx.beginPath();
    ctx.ellipse(0, yPos + halfH * 0.95, halfW * 0.65, halfH * 0.55, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    ctx.strokeStyle = lipFill;
    ctx.lineWidth = 3.2;
    ctx.beginPath();
    ctx.ellipse(0, yPos + halfH * 0.25, halfW, halfH, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
}

window.ReactiveAvatar2D = ReactiveAvatar2D;
