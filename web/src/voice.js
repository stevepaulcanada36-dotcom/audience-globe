// Voice: the microphone goes to our server, which passes it to Boson AI's Higgs Realtime and sends speech back.
const RATE = 24000;
const WORKLET = `registerProcessor("mic", class extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Int16Array(2400); this.n = 0; }
  process([input]) {
    for (const v of input[0] ?? []) {
      this.buf[this.n++] = Math.max(-1, Math.min(1, v)) * 32767;
      if (this.n === this.buf.length) { this.port.postMessage(this.buf.slice().buffer); this.n = 0; }
    }
    return true;
  }
});`;
const encode = (buffer) => { const b = new Uint8Array(buffer); let s = ""; for (let i = 0; i < b.length; i += 4096) s += String.fromCharCode(...b.subarray(i, i + 4096)); return btoa(s); };

export function makeVoice({ $, el, tools }) {
  let talk = null;
  const status = (t) => ($("#voice-status").textContent = t);
  const log = $("#voice-log");
  function line(who, text) {
    const n = el("p", { className: who }, text);
    log.append(n);
    while (log.children.length > 40) log.firstChild.remove();
    log.scrollTop = log.scrollHeight;
    return n;
  }

  function stop(note) {
    const t = talk;
    talk = null;
    if (!t) return;
    clearInterval(t.clock);
    t.mic?.getTracks().forEach((k) => k.stop());
    t.audio.close();
    if (t.ws.readyState < 2) t.ws.close();
    document.body.classList.remove("talking");
    $("#voice-form").hidden = true;
    $("#voice-end").textContent = "Close";
    status(note ?? "Ended.");
  }

  async function start({ title, person = null, product = "", hello }) {
    stop();
    log.replaceChildren();
    $("#voice").hidden = false;
    $("#voice-title").textContent = title;
    $("#voice-end").textContent = "Close";
    status("Connecting…");
    const audio = new AudioContext({ sampleRate: RATE }), q = new URLSearchParams(person === null ? {} : { person, product });
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/voice?${q}`);
    const t = (talk = { ws, audio, at: 0, playing: new Set(), item: null, itemStart: 0, spoken: null, heard: 0 });
    const send = (e) => ws.readyState === 1 && ws.send(JSON.stringify(e));
    t.say = (text) => { hush(); send({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text }] } }); send({ type: "response.create" }); };

    // Stop speaking at once when the person talks, and tell the model how much of its reply was heard.
    function hush() {
      if (!t.playing.size) return;
      t.playing.forEach((s) => { s.onended = null; s.stop(); });
      t.playing.clear();
      send({ type: "conversation.item.truncate", item_id: t.item, content_index: 0, audio_end_ms: Math.max(0, Math.round((audio.currentTime - t.itemStart) * 1000)) });
      t.muted = t.item;
      t.at = 0;
    }
    function play(e) {
      if (e.item_id === t.muted) return;
      const pcm = new Int16Array(Uint8Array.from(atob(e.delta), (c) => c.charCodeAt(0)).buffer), buf = audio.createBuffer(1, pcm.length, RATE);
      buf.copyToChannel(Float32Array.from(pcm, (v) => v / 32768), 0);
      const node = audio.createBufferSource(), when = Math.max(audio.currentTime + 0.06, t.at);
      node.buffer = buf;
      node.connect(audio.destination);
      if (e.item_id !== t.item) { t.item = e.item_id; t.itemStart = when; }
      node.start(when);
      t.at = when + buf.duration;
      t.playing.add(node);
      document.body.classList.add("talking");
      status("Speaking");
      node.onended = () => { t.playing.delete(node); if (!t.playing.size && talk === t) { document.body.classList.remove("talking"); status(t.mic ? "Listening" : "Type a message"); } };
    }
    async function runTools(calls) {
      for (const c of calls) {
        let out;
        try {
          status("Working…");
          out = await tools[c.name](JSON.parse(c.arguments || "{}"));
        } catch (err) { out = { error: String(err.message ?? err).slice(0, 200) }; }
        if (talk !== t) return;
        line("did", out.did ?? c.name.replaceAll("_", " "));
        send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: c.call_id, output: JSON.stringify(out).slice(0, 5900) } });
      }
      send({ type: "response.create" });
    }
    ws.onmessage = async ({ data }) => {
      const e = JSON.parse(data);
      if (talk !== t && e.type !== "app.end") return;
      if (e.type === "app.ready") {
        $("#voice-form").hidden = false;
        $("#voice-end").textContent = "End";
        const until = Date.now() + e.seconds * 1000;
        t.clock = setInterval(() => { const s = Math.max(0, Math.round((until - Date.now()) / 1000)); $("#voice-time").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} left`; }, 500);
        status(t.mic ? "Listening" : "Type a message");
        t.ready = true;
        t.say(hello);
      } else if (e.type === "input_audio_buffer.speech_started") { hush(); status("Listening"); }
      else if (e.type === "conversation.item.input_audio_transcription.completed" && e.transcript?.trim()) line("me", e.transcript);
      else if (e.type === "response.created") t.spoken = null;
      else if (e.type === "response.output_audio.delta") play(e);
      else if (e.type === "response.output_audio_transcript.delta") { t.spoken ??= line("it", ""); t.spoken.textContent += e.delta; log.scrollTop = log.scrollHeight; }
      else if (e.type === "response.done") { const calls = (e.response?.output ?? []).filter((i) => i.type === "function_call" && i.executor !== "server"); if (calls.length && e.response.status === "completed") runTools(calls); }
      else if (e.type === "app.error") line("did", e.note);
      else if (e.type === "app.end" && talk === t) stop(e.note);
    };
    ws.onclose = () => talk === t && stop("The connection closed.");

    // The microphone is optional: without it, typing still works and replies are still spoken.
    try {
      await audio.resume();
      const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
      if (talk !== t) return mic.getTracks().forEach((k) => k.stop());
      const url = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
      await audio.audioWorklet.addModule(url);
      URL.revokeObjectURL(url);
      const node = new AudioWorkletNode(audio, "mic");
      node.port.onmessage = ({ data }) => t.ready && send({ type: "input_audio_buffer.append", audio: encode(data) });
      audio.createMediaStreamSource(mic).connect(node);
      t.mic = mic;
      if (t.ready && !t.playing.size) status("Listening");
    } catch {
      if (talk === t) line("did", "No microphone, so type instead. Replies are still spoken.");
    }
  }

  $("#voice-form").onsubmit = (e) => {
    e.preventDefault();
    const i = $("#voice-text"), text = i.value.trim();
    if (!text || !talk) return;
    line("me", text);
    talk.say(text);
    i.value = "";
  };
  $("#voice-end").onclick = () => { if (talk) stop(); else $("#voice").hidden = true; };
  return { start, stop };
}
