"use strict";

const { Room, RoomEvent, Track } = window.LivekitClient;
const startButton = document.querySelector("#start");
const micButton = document.querySelector("#mic");
const endButton = document.querySelector("#end");
const playbackButton = document.querySelector("#playback");
const transcript = document.querySelector("#transcript");
const statusText = document.querySelector("#status");
const notice = document.querySelector("#notice");
const form = document.querySelector("#message");
const input = document.querySelector("#text");
const sendButton = document.querySelector("#send");
const audio = document.querySelector("#audio");
let active;

function render() {
  const connected = active?.connected;
  const ready = connected && active.agent;
  startButton.disabled = Boolean(active);
  endButton.disabled = !active;
  micButton.disabled = !connected || active.micPending;
  micButton.textContent = active?.micOn ? "Mute microphone"
    : active?.hadMic ? "Unmute microphone" : "Enable microphone";
  input.disabled = !ready || active.sending;
  sendButton.disabled = input.disabled;
  playbackButton.hidden = !connected || active.room.canPlaybackAudio;
  statusText.textContent = !active ? "Ready to start."
    : active.reconnecting ? "Reconnecting..."
    : !connected ? "Connecting to LiveKit..."
    : !ready ? "Room connected. Waiting for the agent..."
    : `${active.stage === "intake" ? "Grievance intake agent" : "Intake planner"}${
      active.agentState ? `: ${active.agentState}.` : " connected."}`;
}

function addMessage(speaker, text) {
  if (!text.trim()) return;
  const row = document.createElement("li");
  const name = document.createElement("strong");
  name.textContent = `${speaker}: `;
  const message = document.createElement("span");
  message.dir = "auto";
  message.textContent = text;
  row.append(name, message);
  transcript.append(row);
  transcript.scrollTop = transcript.scrollHeight;
}

function readAgent(call, participant) {
  const stage = participant.attributes["civicpulse.stage"];
  if (!stage || active !== call) return;
  clearTimeout(call.agentTimeout);
  call.agent = participant;
  call.stage = stage;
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

startButton.addEventListener("click", async () => {
  const room = new Room();
  const call = { room, request: new AbortController() };
  active = call;
  transcript.replaceChildren();
  notice.textContent = "";
  render();

  room.registerTextStreamHandler("lk.transcription", async (reader, participant) => {
    try {
      const text = await reader.readAll();
      if (active !== call || reader.info.attributes?.["lk.transcription_final"] === "false") return;
      if (participant.identity === room.localParticipant.identity) {
        addMessage("You", text);
      } else {
        addMessage("CivicPulse", text);
      }
    } catch (error) {
      if (active === call) notice.textContent = `Unable to read the transcript: ${error.message}`;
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
    void closeCall(call, "Disconnected. Start a new conversation to try again.");
  });

  // Ask the browser to unlock audio while the Start click is still active.
  void room.startAudio().catch(() => {
    if (active === call) notice.textContent = "Select Enable speaker audio if you cannot hear the agent.";
  });
  try {
    const response = await fetch("/session", { method: "POST", signal: call.request.signal });
    if (!response.ok) throw new Error(`Session request failed (${response.status}).`);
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
});

micButton.addEventListener("click", () => {
  if (active?.connected) void setMicrophone(active, !active.micOn);
});
endButton.addEventListener("click", () => {
  if (active) void closeCall(active, "Call ended. You can start a new conversation.");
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
