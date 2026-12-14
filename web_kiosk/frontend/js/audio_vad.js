/**
 * Captura de Micrófono con Detección Automática de Silencio (VAD) para Kiosco en Raspberry Pi 4.
 *
 * Usa MediaRecorder + Web Audio RMS para detectar:
 * 1. Cuándo el visitante empieza a hablar.
 * 2. Cuándo termina su frase (1.35 s de silencio continuo tras haber hablado), enviando el audio
 *    automáticamente sin obligarlo a esperar un timeout fijo de 30 segundos.
 */
class VoiceRecorderVAD {
  constructor(options = {}) {
    this.onVolume = options.onVolume || (() => {});
    this.onStop = options.onStop || (() => {});
    this.onError = options.onError || (() => {});

    this.silenceDurationMs = options.silenceDurationMs || 1400;
    this.maxDurationMs = options.maxDurationMs || 15000;
    this.speechThreshold = options.speechThreshold || 0.032;

    this.stream = null;
    this.mediaRecorder = null;
    this.audioCtx = null;
    this.analyser = null;
    this.rafId = null;
    this.chunks = [];
    this.isRecording = false;
  }

  async start() {
    if (this.isRecording) return;

    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (err) {
      this.onError("No se pudo acceder al micrófono. Verifica que esté conectado y permitido.");
      return;
    }

    const mimeCandidates = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/mp4",
    ];
    let selectedMime = "";
    for (const m of mimeCandidates) {
      if (window.MediaRecorder && MediaRecorder.isTypeSupported(m)) {
        selectedMime = m;
        break;
      }
    }

    this.chunks = [];
    this.mediaRecorder = selectedMime
      ? new MediaRecorder(this.stream, { mimeType: selectedMime })
      : new MediaRecorder(this.stream);

    this.mediaRecorder.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) {
        this.chunks.push(ev.data);
      }
    };

    this.mediaRecorder.onstop = () => {
      const blob = new Blob(this.chunks, { type: this.mediaRecorder.mimeType || "audio/webm" });
      this._cleanupAudioGraph();
      this.onStop(blob);
    };

    // Configurar medidor RMS para VAD
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    this.audioCtx = new AudioContextClass();
    const source = this.audioCtx.createMediaStreamSource(this.stream);
    this.analyser = this.audioCtx.createAnalyser();
    this.analyser.fftSize = 512;
    source.connect(this.analyser);

    const timeData = new Float32Array(this.analyser.fftSize);
    const startedAt = performance.now();
    let speechDetected = false;
    let lastVoiceAt = startedAt;

    this.isRecording = true;
    this.mediaRecorder.start(150);

    const monitor = (now) => {
      if (!this.isRecording) return;

      this.analyser.getFloatTimeDomainData(timeData);
      let sumSq = 0;
      for (let i = 0; i < timeData.length; i++) {
        sumSq += timeData[i] * timeData[i];
      }
      const rms = Math.sqrt(sumSq / timeData.length);
      const normLevel = Math.min(1, rms * 7.5);
      this.onVolume(normLevel);

      if (rms >= this.speechThreshold) {
        speechDetected = true;
        lastVoiceAt = now;
      }

      // Corte automático por silencio una vez que el visitante habló
      if (speechDetected && now - lastVoiceAt > this.silenceDurationMs && now - startedAt > 900) {
        this.stop();
        return;
      }

      // Corte si nunca habló en 7 segundos o alcanzó duración máxima
      if ((!speechDetected && now - startedAt > 7500) || now - startedAt > this.maxDurationMs) {
        this.stop();
        return;
      }

      this.rafId = requestAnimationFrame(monitor);
    };

    this.rafId = requestAnimationFrame(monitor);
  }

  stop() {
    if (!this.isRecording) return;
    this.isRecording = false;
    if (this.rafId) cancelAnimationFrame(this.rafId);
    if (this.mediaRecorder && this.mediaRecorder.state !== "inactive") {
      this.mediaRecorder.stop();
    } else {
      this._cleanupAudioGraph();
    }
  }

  _cleanupAudioGraph() {
    this.onVolume(0);
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    if (this.audioCtx) {
      this.audioCtx.close().catch(() => {});
      this.audioCtx = null;
    }
  }
}

window.VoiceRecorderVAD = VoiceRecorderVAD;
