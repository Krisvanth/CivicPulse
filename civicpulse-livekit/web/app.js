"use strict";

const { Room, RoomEvent, Track } = window.LivekitClient;
const startButton = document.querySelector("#start");
const newChatButton = document.querySelector("#new-chat");
const orbButton = document.querySelector("#orb");
const micButton = document.querySelector("#mic");
const micIconOn = document.querySelector("#mic-icon-on");
const micIconOff = document.querySelector("#mic-icon-off");
const endButton = document.querySelector("#end");
const playbackButton = document.querySelector("#playback");
const themeToggle = document.querySelector("#theme-toggle");
const themeIconMoon = document.querySelector("#theme-icon-moon");
const themeIconSun = document.querySelector("#theme-icon-sun");
const emptyState = document.querySelector("#empty-state");
const transcript = document.querySelector("#transcript");
const chatStage = document.querySelector(".chat-stage");
const statusText = document.querySelector("#status");
const stagePill = document.querySelector("#stage-pill");
const deptPill = document.querySelector("#dept-pill");
const notice = document.querySelector("#notice");
const form = document.querySelector("#message");
const input = document.querySelector("#text");
const sendButton = document.querySelector("#send");
const audio = document.querySelector("#audio");
let active;

const STAGE_LABELS = {
  planner: "Intake Planner",
  intake: "Grievance Intake",
  confirmation: "Awaiting Confirmation",
  submitted: "Complaint Submitted",
  out_of_scope: "General Assistant",
};

function computeOrbState() {
  if (!active) return "idle";
  if (active.reconnecting || !active.connected || !active.agent) return "connecting";
  const agentState = (active.agentState || "").toLowerCase();
  if (agentState === "speaking") return "speaking";
  if (agentState === "thinking") return "thinking";
  return active.micOn ? "listening" : "idle";
}

function render() {
  const connected = Boolean(active?.connected);
  const ready = connected && Boolean(active?.agent);

  startButton.hidden = Boolean(active);
  startButton.disabled = Boolean(active);
  endButton.hidden = !active;
  endButton.disabled = !active;

  micButton.disabled = !connected || Boolean(active?.micPending);
  const micMuted = Boolean(active && !active.micOn);
  micButton.classList.toggle("muted", connected && micMuted);
  micIconOn.hidden = connected && micMuted;
  micIconOff.hidden = !(connected && micMuted);
  micButton.title = active?.micOn ? "Mute microphone"
    : active?.hadMic ? "Unmute microphone" : "Enable microphone";
  micButton.setAttribute("aria-label", micButton.title);

  input.disabled = !ready || Boolean(active?.sending);
  input.placeholder = ready
    ? "Type a message..."
    : active
      ? "Connecting..."
      : "Start a voice session to speak or type...";
  sendButton.disabled = input.disabled || !input.value.trim();

  playbackButton.hidden = !connected || Boolean(active?.room.canPlaybackAudio);
  emptyState.hidden = transcript.children.length > 0;

  if (ready) {
    const stageLabel = STAGE_LABELS[active.stage] || "Grievance Intake";
    stagePill.textContent = stageLabel;
    stagePill.hidden = false;
    if (active.department) {
      deptPill.textContent = active.complaintId
        ? `${active.department} · ${active.complaintId}`
        : active.department;
      deptPill.hidden = false;
    } else {
      deptPill.hidden = true;
    }
  } else {
    stagePill.hidden = true;
    deptPill.hidden = true;
  }

  orbButton.dataset.state = computeOrbState();

  statusText.textContent = !active ? "Start voice conversation"
    : active.reconnecting ? "Reconnecting..."
    : !connected ? "Connecting..."
    : !ready ? "Waiting for CivicPulse..."
    : active.agentState === "speaking" ? "Speaking"
    : active.agentState === "thinking" ? "Thinking..."
    : active.micOn ? "Listening"
    : "Muted — tap to unmute";
}

function applyTheme(theme) {
  const isDark = theme === "dark";
  document.documentElement.dataset.theme = isDark ? "dark" : "light";
  themeIconMoon.hidden = isDark;
  themeIconSun.hidden = !isDark;
  const label = isDark ? "Switch to light mode" : "Switch to dark mode";
  themeToggle.title = label;
  themeToggle.setAttribute("aria-label", label);
}

applyTheme(localStorage.getItem("civicpulse_theme") || "light");

themeToggle.addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("civicpulse_theme", next);
  applyTheme(next);
});

function createMessageElement(speaker, text) {
  const isUser = speaker === "You";
  const row = document.createElement("li");
  row.className = `msg ${isUser ? "user" : "assistant"}`;

  const role = document.createElement("span");
  role.className = "msg-role";
  role.textContent = speaker;

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.dir = "auto";
  bubble.textContent = text;

  row.append(role, bubble);
  transcript.append(row);
  emptyState.hidden = true;
  chatStage.scrollTop = chatStage.scrollHeight;
  return { row, bubble };
}

function addMessage(speaker, text) {
  if (!text.trim()) return;
  createMessageElement(speaker, text);
}

function addEmailCard(email) {
  const row = document.createElement("li");
  row.className = "msg assistant email-msg";

  const role = document.createElement("span");
  role.className = "msg-role";
  role.textContent = "Dispatched Complaint Email";

  const card = document.createElement("div");
  card.className = "email-card";

  const head = document.createElement("div");
  head.className = "email-card-head";
  const title = document.createElement("strong");
  title.textContent = `Complaint ${email.complaint_id}`;
  const badge = document.createElement("span");
  const status = String(email.delivery_status || "SENT").toUpperCase();
  badge.className = `email-status ${status.toLowerCase()}`;
  badge.textContent = status === "SENT" ? "Email Sent" : status;
  head.append(title, badge);

  const meta = document.createElement("dl");
  meta.className = "email-meta";
  for (const [label, val] of [
    ["From", email.from_email],
    ["To", email.to],
    ["Subject", email.subject],
  ]) {
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = val || "";
    meta.append(dt, dd);
  }

  const body = document.createElement("pre");
  body.className = "email-body";
  body.textContent = email.body || "";

  card.append(head, meta, body);
  row.append(role, card);
  transcript.append(row);
  emptyState.hidden = true;
  chatStage.scrollTop = chatStage.scrollHeight;
}

function readAgent(call, participant) {
  const stage = participant.attributes["civicpulse.stage"];
  if (!stage || active !== call) return;
  clearTimeout(call.agentTimeout);
  call.agent = participant;
  call.stage = stage;
  call.department = participant.attributes["civicpulse.department"] || call.department;
  call.complaintId = participant.attributes["civicpulse.complaint_id"] || call.complaintId;
  call.agentState = participant.attributes["lk.agent.state"];
  render();
}

async function setMicrophone(call, enabled) {
  call.micPending = true;
  render();
  try {
    await call.room.localParticipant.setMicrophoneEnabled(enabled);
    if (active !== call) return;
    call.micOn = enabled;
    call.hadMic ||= enabled;
    notice.textContent = "";
  } catch (error) {
    if (active !== call) return;
    const unavailable = ["NotAllowedError", "NotFoundError", "NotReadableError"].includes(error.name);
    notice.textContent = unavailable
      ? "Microphone unavailable. You can still type a message."
      : `Unable to change microphone: ${error.message}`;
  } finally {
    call.micPending = false;
    if (active === call) render();
  }
}

async function closeCall(call, message) {
  if (active !== call) return;
  active = undefined;
  clearTimeout(call.agentTimeout);
  call.request.abort();
  audio.replaceChildren();
  input.value = "";
  render();
  if (message) statusText.textContent = message;
  try {
    await call.room.disconnect();
  } catch (error) {
    if (!active) notice.textContent = `Unable to close the room cleanly: ${error.message}`;
  }
}

async function startConversation() {
  if (active) return;
  const room = new Room();
  const call = { room, request: new AbortController(), segments: new Map() };
  active = call;
  transcript.replaceChildren();
  notice.textContent = "";
  render();

  room.registerTextStreamHandler("lk.transcription", async (reader, participant) => {
    try {
      const speaker = participant.identity === room.localParticipant.identity ? "You" : "CivicPulse";
      const segmentId = reader.info.attributes?.["lk.segment_id"] || reader.info.id;
      const isFinal = reader.info.attributes?.["lk.transcription_final"] !== "false";

      let entry = call.segments.get(segmentId);
      let accumulated = "";

      for await (const chunk of reader) {
        if (active !== call) return;
        accumulated += chunk;
        if (!accumulated.trim()) continue;
        if (!entry) {
          entry = createMessageElement(speaker, accumulated);
          entry.row.classList.add("streaming");
          call.segments.set(segmentId, entry);
        } else {
          entry.bubble.textContent = accumulated;
          chatStage.scrollTop = chatStage.scrollHeight;
        }
      }

      if (active !== call) return;
      if (entry && isFinal) {
        entry.row.classList.remove("streaming");
        call.segments.delete(segmentId);
      }
    } catch (error) {
      if (active === call) notice.textContent = `Unable to read the transcript: ${error.message}`;
    }
  });
  room.registerTextStreamHandler("civicpulse.email", async (reader) => {
    try {
      const raw = await reader.readAll();
      if (active !== call || !raw) return;
      const email = JSON.parse(raw);
      addEmailCard(email);
    } catch (error) {
      if (active === call) notice.textContent = `Unable to render email preview: ${error.message}`;
    }
  });
  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (active === call && track.kind === Track.Kind.Audio) audio.append(track.attach());
  });
  room.on(RoomEvent.TrackUnsubscribed, (track) => {
    for (const element of track.detach()) element.remove();
  });
  room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
    if (active === call) render();
  });
  room.on(RoomEvent.ParticipantConnected, (participant) => readAgent(call, participant));
  room.on(RoomEvent.ParticipantAttributesChanged, (_changes, participant) => readAgent(call, participant));
  room.on(RoomEvent.ParticipantDisconnected, (participant) => {
    if (active !== call || participant !== call.agent) return;
    call.agent = undefined;
    notice.textContent = "The agent left. End the call and start a new one.";
    render();
  });
  room.on(RoomEvent.Reconnecting, () => {
    if (active !== call) return;
    call.connected = false;
    call.reconnecting = true;
    render();
  });
  room.on(RoomEvent.Reconnected, () => {
    if (active !== call) return;
    call.connected = true;
    call.reconnecting = false;
    render();
  });
  room.on(RoomEvent.Disconnected, () => {
    if (active !== call) return;
    void closeCall(call, "Disconnected. Tap the orb to start again.");
  });

  // Ask the browser to unlock audio while the click is still active.
  void room.startAudio().catch(() => {
    if (active === call) notice.textContent = "Select Enable speaker audio if you cannot hear the agent.";
  });
  try {
    const response = await fetch("/session", { method: "POST", signal: call.request.signal });
    if (!response.ok) {
      const detail = (await response.text()).trim();
      throw new Error(detail || `Session request failed (${response.status}).`);
    }
    const { url, token } = await response.json();
    if (active !== call) return;
    await room.connect(url, token);
    if (active !== call) {
      await room.disconnect();
      return;
    }
    call.connected = true;
    call.agentTimeout = setTimeout(() => {
      if (active === call && !call.agent) {
        notice.textContent = "The agent did not join. Check that the CivicPulse worker is running.";
      }
    }, 20000);
    for (const participant of room.remoteParticipants.values()) readAgent(call, participant);
    render();
    void setMicrophone(call, true);
  } catch (error) {
    if (active !== call) return;
    notice.textContent = error.message;
    await closeCall(call, "Could not start the conversation.");
  }
}

startButton.addEventListener("click", () => void startConversation());
orbButton.addEventListener("click", () => {
  if (!active) {
    void startConversation();
  } else if (active.connected) {
    void setMicrophone(active, !active.micOn);
  }
});
newChatButton.addEventListener("click", async () => {
  if (active) {
    await closeCall(active, "Starting a new conversation...");
  }
  transcript.replaceChildren();
  render();
  void startConversation();
});
micButton.addEventListener("click", () => {
  if (active?.connected) void setMicrophone(active, !active.micOn);
});
endButton.addEventListener("click", () => {
  if (active) void closeCall(active, "Call ended. Tap the orb to start a new conversation.");
});
playbackButton.addEventListener("click", async () => {
  const call = active;
  if (!call) return;
  try {
    await call.room.startAudio();
  } catch (error) {
    if (active === call) notice.textContent = `Unable to play agent audio: ${error.message}`;
  }
});
input.addEventListener("input", () => {
  if (active) sendButton.disabled = input.disabled || !input.value.trim();
});
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const call = active;
  const text = input.value.trim();
  if (!call?.connected || !call.agent || call.sending || !text) return;
  call.sending = true;
  render();
  try {
    await call.room.localParticipant.sendText(text, {
      topic: "lk.chat",
      destinationIdentities: [call.agent.identity],
    });
    if (active !== call) return;
    addMessage("You", text);
    input.value = "";
  } catch (error) {
    if (active === call) notice.textContent = `Message was not sent: ${error.message}`;
  } finally {
    call.sending = false;
    if (active === call) {
      render();
      input.focus();
    }
  }
});

render();
