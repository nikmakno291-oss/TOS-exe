const $ = (selector) => document.querySelector(selector);
let chats = [];
let active = -1;
let busy = false;
let aborter = null;

const messagesEl = $("#messages");
const welcome = $("#welcome");

function save() {
  try {
    localStorage.setItem("cropAIctop_chats", JSON.stringify(chats));
  } catch (error) {
    console.warn("Не удалось сохранить историю", error);
  }
}

function load() {
  try {
    chats = JSON.parse(localStorage.getItem("cropAIctop_chats") || "[]");
    if (!Array.isArray(chats)) chats = [];
  } catch {
    chats = [];
  }
  renderHistory();
  if (chats.length) {
    active = 0;
    renderChat();
  }
}

function renderHistory() {
  const el = $("#history");
  el.innerHTML = "";
  chats.forEach((chat, index) => {
    const item = document.createElement("div");
    item.className = "history-item" + (index === active ? " active" : "");
    item.textContent = chat.title || "Новый чат";
    item.onclick = () => {
      active = index;
      renderChat();
      renderHistory();
      $("#sidebar").classList.remove("open");
    };
    el.append(item);
  });
}

function addMessage(role, text) {
  const row = document.createElement("div");
  row.className = "message " + role;
  const avatar = document.createElement("div");
  avatar.className = "avatar";
  avatar.textContent = role === "user" ? "Я" : "✳";
  const body = document.createElement("div");
  body.className = "content";
  body.textContent = text;
  row.append(avatar, body);
  messagesEl.append(row);
  $("#chat").scrollTop = $("#chat").scrollHeight;
  return body;
}

function renderChat() {
  messagesEl.innerHTML = "";
  welcome.style.display = "none";
  if (active < 0) {
    welcome.style.display = "flex";
    return;
  }
  chats[active].messages.forEach((message) => {
    addMessage(message.role, message.content || "");
  });
}

function newChat() {
  chats.unshift({ title: "Новый чат", messages: [] });
  active = 0;
  save();
  renderHistory();
  renderChat();
  $("#sidebar").classList.remove("open");
}

$("#newChat").onclick = newChat;
$("#menu").onclick = () => $("#sidebar").classList.toggle("open");

$("#prompt").addEventListener("input", (event) => {
  event.target.style.height = "auto";
  event.target.style.height = Math.min(event.target.scrollHeight, 180) + "px";
});

$("#form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy) return;

  const input = $("#prompt");
  const text = input.value.trim();
  if (!text) return;

  if (active < 0) newChat();
  const chat = chats[active];
  chat.messages.push({ role: "user", content: text });
  if (chat.title === "Новый чат") chat.title = text.slice(0, 42);
  save();
  renderHistory();
  welcome.style.display = "none";
  addMessage("user", text);
  input.value = "";
  input.style.height = "auto";

  const output = addMessage("assistant", "");
  busy = true;
  $("#send").textContent = "■";
  aborter = new AbortController();

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: chat.messages }),
      signal: aborter.signal
    });

    if (!response.ok) {
      throw new Error((await response.text()) || ("HTTP " + response.status));
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let answer = "";
    let reasoningDetails = null;

    while (true) {
      const result = await reader.read();
      if (result.done) break;
      buffer += decoder.decode(result.value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        const data = line.slice(5).trim();
        if (!data || data === "[DONE]") continue;
        try {
          const packet = JSON.parse(data);
          const delta = packet.choices && packet.choices[0] && packet.choices[0].delta;
          if (!delta) continue;
          if (delta.content) {
            answer += typeof delta.content === "string"
              ? delta.content
              : JSON.stringify(delta.content);
            output.textContent = answer;
          }
          if (delta.reasoning_details) {
            reasoningDetails = delta.reasoning_details;
          }
          $("#chat").scrollTop = $("#chat").scrollHeight;
        } catch {
          // Игнорируем неполные или служебные SSE-строки.
        }
      }
    }

    if (!answer) answer = "Модель не вернула текстовый ответ.";
    output.textContent = answer;

    const assistantMessage = { role: "assistant", content: answer };
    if (reasoningDetails) assistantMessage.reasoning_details = reasoningDetails;
    chat.messages.push(assistantMessage);
    save();
  } catch (error) {
    output.textContent = error.name === "AbortError"
      ? "Генерация остановлена."
      : "Ошибка: " + error.message;
  } finally {
    busy = false;
    aborter = null;
    $("#send").textContent = "↑";
    renderHistory();
  }
});

$("#send").addEventListener("click", () => {
  if (busy && aborter) aborter.abort();
});

load();
