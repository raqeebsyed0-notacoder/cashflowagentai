/* Qafloor voice: record a WAV, send it to the team, read the team answer back.
 *
 * The chain runs on the server: speech to text, then the team, then text to
 * speech. This file only captures the microphone, hands over one WAV and
 * plays back what the server returns. It never writes the recording or the
 * reply to storage, never downloads anything, and revokes every audio URL as
 * soon as it is done with it.
 */
(function () {
  "use strict";

  if (window.qafloorVoiceLoaded) {
    return;
  }
  window.qafloorVoiceLoaded = true;

  var SAMPLE_RATE = 16000;
  var SILENCE_START_MS = 1500;
  var SILENCE_END_MS = 900;
  var MAX_MS = 60000;
  var SPEECH_RMS = 0.012;

  function setText(el, value) {
    if (el) el.textContent = value;
  }

  function show(el, visible) {
    if (!el) return;
    if (visible) el.removeAttribute("hidden");
    else el.setAttribute("hidden", "");
  }

  function writeBytes(view, offset, bytes) {
    for (var i = 0; i < bytes.length; i += 1) view.setUint8(offset + i, bytes[i]);
  }

  function wavHeader(view, sampleRate, dataFrames, blockAlign) {
    writeBytes(view, 0, [0x52, 0x49, 0x46, 0x46]);
    view.setUint32(4, 36 + dataFrames * blockAlign, true);
    writeBytes(view, 8, [0x57, 0x41, 0x56, 0x45]);
    writeBytes(view, 12, [0x66, 0x6d, 0x74, 0x20]);
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * blockAlign, true);
    view.setUint16(32, blockAlign, true);
    view.setUint16(34, 16, true);
    writeBytes(view, 36, [0x64, 0x61, 0x74, 0x61]);
    view.setUint32(40, dataFrames * blockAlign, true);
  }

  function encodeWav(chunks, sampleRate) {
    if (!chunks.length) return null;
    var blockAlign = 2;
    var buffer = new ArrayBuffer(44 + chunks.length * blockAlign);
    var view = new DataView(buffer);
    wavHeader(view, sampleRate, chunks.length, blockAlign);
    for (var i = 0; i < chunks.length; i += 1) {
      var sample = Math.max(-1, Math.min(1, chunks[i]));
      view.setInt16(44 + i * blockAlign,
        sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  function decodeWav(wav) {
    var arrayBuffer = wav.arrayBuffer();
    var view = new DataView(arrayBuffer);
    if (view.byteLength < 44) return null;
    return {
      sampleRate: view.getUint32(24, true),
      frames: view.getUint32(40, true) / 2,
      dataOffset: 44
    };
  }

  function resampleTo16k(wav) {
    var info = decodeWav(wav);
    if (!info) return null;
    if (info.sampleRate === SAMPLE_RATE) return wav;
    var source = new DataView(wav.arrayBuffer());
    var outFrames = Math.max(0, Math.floor((info.frames * SAMPLE_RATE) / info.sampleRate));
    var out = new ArrayBuffer(44 + outFrames * 2);
    var outView = new DataView(out);
    wavHeader(outView, SAMPLE_RATE, outFrames, 2);
    for (var f = 0; f < outFrames; f += 1) {
      var position = (f * info.sampleRate) / SAMPLE_RATE + info.dataOffset;
      var i0 = Math.floor(position - info.dataOffset);
      var frac = position - info.dataOffset - i0;
      var a = source.getInt16(info.dataOffset + i0 * 2, true);
      var b = source.getInt16(
        info.dataOffset + Math.min(info.frames - 1, i0 + 1) * 2, true);
      outView.setInt16(44 + f * 2, Math.round(a + (b - a) * frac), true);
    }
    return new Blob([out], { type: "audio/wav" });
  }

  function newWidget(root) {
    var state = {
      root: root,
      callButton: root.querySelector("[data-voice-call]"),
      panel: root.querySelector(".voice-panel"),
      stateEl: root.querySelector("[data-voice-state]"),
      levelEl: root.querySelector("[data-voice-level]"),
      textEl: root.querySelector("[data-voice-text]"),
      answerEl: root.querySelector("[data-voice-answer]"),
      audioEl: root.querySelector("[data-voice-audio]"),
      hangupEl: root.querySelector("[data-voice-hangup]"),
      csrf: root.getAttribute("data-csrf") || "",
      stream: null,
      context: null,
      processor: null,
      source: null,
      chunks: [],
      silentMs: 0,
      startedAt: 0,
      speechStarted: false,
      lastLevel: 0,
      sampleRate: SAMPLE_RATE,
      stopping: false,
      controller: null,
      objectUrl: null,
      busy: false
    };

    function setState(next) {
      root.setAttribute("data-state", next);
    }

    function setLabel(label) {
      if (state.callButton) {
        var current = state.callButton.querySelector(".voice-call__label");
        if (current) current.textContent = label;
      }
    }

    function clearAudio() {
      if (state.objectUrl) {
        URL.revokeObjectURL(state.objectUrl);
        state.objectUrl = null;
      }
      if (state.audioEl) {
        state.audioEl.pause();
        state.audioEl.removeAttribute("src");
        state.audioEl.hidden = true;
      }
    }

    function reset() {
      clearAudio();
      state.chunks = [];
      state.silentMs = 0;
      state.speechStarted = false;
      state.lastLevel = 0;
      state.sampleRate = SAMPLE_RATE;
      state.stopping = false;
      state.busy = false;
      setState("idle");
      setLabel("Call Qa");
      if (state.panel) state.panel.hidden = true;
      if (state.textEl) {
        state.textEl.textContent = "";
        show(state.textEl, false);
      }
      if (state.answerEl) {
        state.answerEl.textContent = "";
        show(state.answerEl, false);
      }
      if (state.stateEl) state.stateEl.textContent = "";
      if (state.levelEl) state.levelEl.style.width = "0%";
    }

    function releaseMicrophone() {
      if (state.stream) {
        state.stream.getTracks().forEach(function (track) { track.stop(); });
        state.stream = null;
      }
      if (state.processor) {
        state.processor.onaudioprocess = null;
        try { state.processor.disconnect(); } catch (e) { /* already gone */ }
      }
      if (state.source) {
        try { state.source.disconnect(); } catch (e) { /* already gone */ }
      }
      if (state.controller) {
        state.controller.abort();
        state.controller = null;
      }
      if (state.context && state.context.state === "running") {
        state.context.close();
      }
      state.context = null;
      state.processor = null;
      state.source = null;
    }

    function stopAndSend() {
      if (state.stopping) return;
      state.stopping = true;
      setTimeout(function () {
        state.stopping = false;
        releaseMicrophone();
        sendRecording();
      }, 0);
    }

    function start() {
      if (state.busy) return;
      var signedIn = root.getAttribute("data-signed-in") === "1";
      var configured = root.getAttribute("data-configured") === "1";
      if (!signedIn || !configured) {
        setText(state.stateEl, signedIn
          ? "Voice is not set up on this instance yet."
          : "Sign in to call Qa.");
        show(state.panel, true);
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        setText(state.stateEl, "This browser has no microphone to use. Try a browser with microphone access.");
        show(state.panel, true);
        return;
      }
      state.busy = true;
      state.controller = new AbortController();
      setState("listening");
      setLabel("Listening");
      setText(state.stateEl, "Listening. Press Call again or hang up when you are done.");
      show(state.panel, true);

      navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      }).then(function (stream) {
        state.stream = stream;
        var AudioContext = window.AudioContext || window.webkitAudioContext;
        if (!AudioContext) throw new Error("no-audio-context");
        var context = new AudioContext();
        state.context = context;
        state.sampleRate = context.sampleRate;
        var source = context.createMediaStreamSource(stream);
        state.source = source;
        var processor = context.createScriptProcessor(4096, 1, 1);
        state.processor = processor;
        processor.onaudioprocess = function (event) {
          var input = event.inputBuffer.getChannelData(0);
          var sum = 0;
          for (var i = 0; i < input.length; i += 1) sum += input[i] * input[i];
          var rms = Math.sqrt(sum / input.length);
          state.lastLevel = rms;
          if (state.levelEl) state.levelEl.style.width = Math.min(100, rms * 400) + "%";
          if (rms > SPEECH_RMS) {
            state.speechStarted = true;
            state.silentMs = 0;
          } else {
            state.silentMs += 100;
          }
          for (var j = 0; j < input.length; j += 1) state.chunks.push(input[j]);
          var elapsed = Date.now() - state.startedAt;
          if (elapsed > MAX_MS) {
            stopAndSend();
          } else if (state.silentMs > (state.speechStarted ? SILENCE_END_MS : SILENCE_START_MS)) {
            stopAndSend();
          }
        };
        source.connect(processor);
        processor.connect(context.destination);
        state.startedAt = Date.now();
      }).catch(function (err) {
        state.busy = false;
        releaseMicrophone();
        var name = err && err.name;
        if (name === "NotAllowedError" || name === "SecurityError") {
          setText(state.stateEl, "The browser blocked the microphone. Allow microphone access for this site in the site settings, then press Call again.");
        } else if (name === "NotFoundError" || name === "DevicesNotFoundError") {
          setText(state.stateEl, "No microphone was found. Use a device with a microphone, then press Call again.");
        } else if (name === "NotReadableError" || name === "TrackStartError") {
          setText(state.stateEl, "The microphone is already in use by another app. Close it and press Call again.");
        } else {
          setText(state.stateEl, "The microphone could not be started. Try again.");
        }
        show(state.panel, true);
      });
    }

    function sendRecording() {
      var recorded = encodeWav(state.chunks, state.sampleRate);
      var wav = recorded ? resampleTo16k(recorded) : null;
      if (!wav) {
        setState("idle");
        setLabel("Call Qa");
        setText(state.stateEl, "I did not hear anything. Press Call and speak when you hear the tone.");
        show(state.panel, true);
        return;
      }
      setState("working");
      setLabel("Working");
      setText(state.stateEl, "Working it out.");
      var controller = new AbortController();
      state.controller = controller;
      fetch("/voice/answer", {
        method: "POST",
        headers: {
          "Content-Type": "audio/wav",
          "X-CSRF-Token": state.csrf
        },
        body: wav,
        signal: controller.signal
      }).then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (payload) {
          return { status: response.status, payload: payload };
        });
      }).then(function (result) {
        releaseMicrophone();
        state.busy = false;
        var payload = (result && result.payload) || {};
        if (payload.transcript) {
          show(state.textEl, true);
          setText(state.textEl, "You said: " + payload.transcript);
        }
        if (payload.reply) {
          show(state.answerEl, true);
          setText(state.answerEl, payload.reply);
        }
        if (payload.ok && payload.audio_base64) {
          var bytes = atob(payload.audio_base64);
          var buffer = new ArrayBuffer(bytes.length);
          for (var i = 0; i < bytes.length; i += 1) buffer[i] = bytes.charCodeAt(i);
          state.objectUrl = URL.createObjectURL(
            new Blob([buffer], { type: "audio/wav" })
          );
          state.audioEl.src = state.objectUrl;
          state.audioEl.hidden = false;
          var played = state.audioEl.play();
          if (played && played.catch) played.catch(function () { /* the player controls playback */ });
          setText(state.stateEl, "Answered aloud. The answer and its numbers are on screen too.");
        } else if (payload.ok) {
          setText(state.stateEl, "Answered. The audio is unavailable, so the answer is on screen.");
        } else if (payload.reason === "silence") {
          setText(state.stateEl, payload.reply || "I did not hear you. Press Call and speak when you hear the tone.");
        } else if (payload.reason === "not_configured") {
          setText(state.stateEl, payload.reply || "Voice is not set up on this instance yet.");
        } else if (payload.reason === "tts_unavailable") {
          setText(state.stateEl, "The voice service did not answer, so the answer is on screen only.");
        } else if (payload.reason === "no_audio" || payload.reason === "not_audio") {
          setText(state.stateEl, payload.reply || "The recording was not received. Press Call and try again.");
        } else if (payload.reason === "csrf") {
          setText(state.stateEl, payload.reply || "The page session expired. Reload the page and press Call again.");
        } else {
          setText(state.stateEl, payload.reply || "The voice service did not answer. Nothing was invented.");
        }
        setState("idle");
        setLabel("Call Qa");
        show(state.panel, true);
      }).catch(function (err) {
        releaseMicrophone();
        state.busy = false;
        if (err && err.name === "AbortError") {
          setState("idle");
          setLabel("Call Qa");
          setText(state.stateEl, "Call ended.");
        } else {
          setState("idle");
          setLabel("Call Qa");
          setText(state.stateEl, "The voice service did not answer. Nothing was invented and nothing was kept.");
        }
        show(state.panel, true);
      });
    }

    if (state.callButton) state.callButton.addEventListener("click", start);
    if (state.hangupEl) state.hangupEl.addEventListener("click", function () {
      releaseMicrophone();
      state.busy = false;
      reset();
      setText(state.stateEl, "Call ended. Nothing was kept.");
      show(state.panel, true);
    });

    reset();
  }

  function init() {
    var roots = document.querySelectorAll("[data-voice-widget]");
    for (var i = 0; i < roots.length; i += 1) {
      var root = roots[i];
      if (root.getAttribute("data-voice-ready") === "1") continue;
      root.setAttribute("data-voice-ready", "1");
      newWidget(root);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();