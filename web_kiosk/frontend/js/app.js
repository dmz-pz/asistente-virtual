/**
 * Orquestador principal de la interfaz de Kiosco Interactivo.
 */
(function () {
  const viewSelector = document.getElementById("view-selector");
  const viewStage = document.getElementById("view-stage");
  const healthIndicator = document.getElementById("health-indicator");

  const stageCharName = document.getElementById("stage-char-name");
  const stageCharSubtitle = document.getElementById("stage-char-subtitle");
  const statePill = document.getElementById("state-pill");
  const stateLabel = document.getElementById("state-label");

  const userTranscriptEl = document.getElementById("user-transcript");
  const assistantSubtitleEl = document.getElementById("assistant-subtitle");

  const btnBack = document.getElementById("btn-back");
  const btnStyleToggle = document.getElementById("btn-style-toggle");
  const btnMic = document.getElementById("btn-mic");
  const micBtnText = document.getElementById("mic-btn-text");
  const btnStopAudio = document.getElementById("btn-stop-audio");
  const btnToggleKeyboard = document.getElementById("btn-toggle-keyboard");
  const textAskForm = document.getElementById("text-ask-form");
  const textAskInput = document.getElementById("text-ask-input");
  const ttsPlayer = document.getElementById("tts-player");

  let activeCharacter = "guaicaipuro";
  let charactersMeta = {};
  let busy = false;

  // Mini avatares animados en las tarjetas de selección
  const previewGuaicaipuro = new ReactiveAvatar2D(
    document.getElementById("preview-guaicaipuro"),
    "guaicaipuro",
    { isPreview: true }
  );
  const previewMiranda = new ReactiveAvatar2D(
    document.getElementById("preview-miranda"),
    "miranda",
    { isPreview: true }
  );
  previewGuaicaipuro.start();
  previewMiranda.start();

  // Avatar principal del escenario
  const mainAvatar = new ReactiveAvatar2D(document.getElementById("avatar-canvas"), "guaicaipuro");

  function setKioskState(state, labelText) {
    mainAvatar.setState(state);
    statePill.className = `state-pill state-${state}`;
    stateLabel.textContent = labelText;

    if (state === "listening") {
      btnMic.classList.add("recording");
      micBtnText.textContent = "Escuchando... (toca para enviar)";
    } else {
      btnMic.classList.remove("recording");
      micBtnText.textContent = "Toca para hablar";
    }

    if (state === "speaking") {
      btnStopAudio.classList.remove("hidden");
    } else {
      btnStopAudio.classList.add("hidden");
    }
  }

  // Grabador de micrófono con corte por silencio (VAD)
  const recorder = new VoiceRecorderVAD({
    onVolume: (lvl) => mainAvatar.setMicLevel(lvl),
    onStop: async (audioBlob) => {
      await sendVoiceBlob(audioBlob);
    },
    onError: (msg) => {
      busy = false;
      setKioskState("idle", "Micrófono no disponible");
      assistantSubtitleEl.textContent = msg;
    },
  });

  async function initHealthAndCharacters() {
    try {
      const [hResp, cResp] = await Promise.all([
        fetch("/api/health"),
        fetch("/api/characters"),
      ]);
      const health = await hResp.json();
      charactersMeta = await cResp.json();

      const aiMode = health.gemini_configured ? "RAG + Gemini IA" : "Base Local Verificada (RAG)";
      healthIndicator.textContent = `Sistema activo · ${health.knowledge_entries} temas históricos cargados · Modo: ${aiMode}`;
    } catch (err) {
      healthIndicator.textContent = "Conectando con el servidor local...";
    }
  }

  async function playAssistantResponse(replyText, audioUrl) {
    assistantSubtitleEl.textContent = replyText;

    if (!audioUrl) {
      busy = false;
      setKioskState("idle", "Listo para escucharte");
      return;
    }

    try {
      mainAvatar.attachAudioElement(ttsPlayer);
      mainAvatar.resumeAudioContext();
      ttsPlayer.src = audioUrl;
      setKioskState("speaking", "Hablando...");
      await ttsPlayer.play();
    } catch (err) {
      console.warn("No se pudo reproducir el audio automáticamente:", err);
      busy = false;
      setKioskState("idle", "Listo para escucharte");
    }
  }

  ttsPlayer.addEventListener("ended", () => {
    busy = false;
    setKioskState("idle", "Listo para escucharte");
  });

  ttsPlayer.addEventListener("error", () => {
    busy = false;
    setKioskState("idle", "Listo para escucharte");
  });

  function stopCurrentSpeech() {
    if (!ttsPlayer.paused) {
      ttsPlayer.pause();
      ttsPlayer.currentTime = 0;
    }
    busy = false;
    setKioskState("idle", "Listo para escucharte");
  }

  async function selectCharacter(charId) {
    activeCharacter = charId;
    const meta = charactersMeta[charId] || {
      name: charId === "miranda" ? "Francisco de Miranda" : "Cacique Guaicaipuro",
      subtitle: charId === "miranda" ? "El Precursor · 1750–1816" : "Jefe de Jefes · Siglo XVI",
      accent_color: charId === "miranda" ? "#2563eb" : "#d97706",
    };

    document.documentElement.style.setProperty("--accent", meta.accent_color);
    stageCharName.textContent = meta.name;
    stageCharSubtitle.textContent = meta.subtitle;
    userTranscriptEl.classList.add("hidden");

    previewGuaicaipuro.stop();
    previewMiranda.stop();

    viewSelector.classList.remove("active");
    viewStage.classList.add("active");

    mainAvatar.setCharacter(charId);
    mainAvatar.start();

    busy = true;
    setKioskState("thinking", "Preparando saludo...");
    assistantSubtitleEl.textContent = "Iniciando conversación...";

    try {
      const resp = await fetch("/api/greet", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ character: charId }),
      });
      const data = await resp.json();
      await playAssistantResponse(data.reply_text, data.audio_url);
    } catch (err) {
      busy = false;
      setKioskState("idle", "Listo para escucharte");
      assistantSubtitleEl.textContent = "Bienvenido. Toca el micrófono para hacerme una pregunta.";
    }
  }

  async function sendTextQuestion(questionText) {
    const clean = (questionText || "").trim();
    if (!clean) return;

    stopCurrentSpeech();
    if (recorder.isRecording) recorder.stop();

    busy = true;
    userTranscriptEl.textContent = `Tú preguntaste: "${clean}"`;
    userTranscriptEl.classList.remove("hidden");
    assistantSubtitleEl.textContent = "Consultando memoria histórica...";
    setKioskState("thinking", "Pensando respuesta...");

    try {
      const resp = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ character: activeCharacter, text: clean }),
      });
      const data = await resp.json();
      await playAssistantResponse(data.reply_text, data.audio_url);
    } catch (err) {
      busy = false;
      setKioskState("idle", "Error de conexión");
      assistantSubtitleEl.textContent = "Ocurrió un problema comunicándome con el servidor local.";
    }
  }

  async function sendVoiceBlob(blob) {
    if (!blob || blob.size < 300) {
      busy = false;
      setKioskState("idle", "Listo para escucharte");
      return;
    }

    setKioskState("thinking", "Transcribiendo y pensando...");
    assistantSubtitleEl.textContent = "Escuché tu voz, procesando pregunta...";

    const formData = new FormData();
    formData.append("character", activeCharacter);
    formData.append("audio", blob, "pregunta.webm");

    try {
      const resp = await fetch("/api/voice-ask", {
        method: "POST",
        body: formData,
      });
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data = await resp.json();
      if (data.transcript) {
        userTranscriptEl.textContent = `Tú preguntaste: "${data.transcript}"`;
        userTranscriptEl.classList.remove("hidden");
      }
      await playAssistantResponse(data.reply_text, data.audio_url);
    } catch (err) {
      busy = false;
      setKioskState("idle", "Listo para escucharte");
      assistantSubtitleEl.textContent = "No pude procesar el audio en este intento. Por favor, intenta nuevamente.";
    }
  }

  // Eventos de UI
  document.querySelectorAll(".char-card").forEach((card) => {
    card.addEventListener("click", () => {
      selectCharacter(card.dataset.character);
    });
  });

  btnBack.addEventListener("click", () => {
    stopCurrentSpeech();
    if (recorder.isRecording) recorder.stop();
    mainAvatar.stop();
    viewStage.classList.remove("active");
    viewSelector.classList.add("active");
    previewGuaicaipuro.start();
    previewMiranda.start();
    initHealthAndCharacters();
  });

  btnMic.addEventListener("click", async () => {
    if (recorder.isRecording) {
      recorder.stop();
      return;
    }
    stopCurrentSpeech();
    busy = true;
    setKioskState("listening", "Escuchando tu pregunta...");
    assistantSubtitleEl.textContent = "Habla ahora con naturalidad; detectaré automáticamente cuando termines.";
    await recorder.start();
  });

  if (btnStyleToggle) {
    btnStyleToggle.addEventListener("click", () => {
      const mode = mainAvatar.toggleRenderMode();
      btnStyleToggle.textContent =
        mode === "portrait" ? "🎭 Estilo: Retrato Real" : "🎨 Estilo: Ilustrado 2D";
    });
  }

  btnStopAudio.addEventListener("click", stopCurrentSpeech);

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      sendTextQuestion(chip.dataset.prompt);
    });
  });

  btnToggleKeyboard.addEventListener("click", () => {
    textAskForm.classList.toggle("hidden");
    if (!textAskForm.classList.contains("hidden")) {
      textAskInput.focus();
    }
  });

  textAskForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const val = textAskInput.value;
    textAskInput.value = "";
    sendTextQuestion(val);
  });

  initHealthAndCharacters();
})();
