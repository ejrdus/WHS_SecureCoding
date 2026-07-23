document.addEventListener("DOMContentLoaded", () => {
  const panel = document.querySelector("[data-peer-id]");
  const input = document.querySelector("#dm-input");
  const sendButton = document.querySelector("#dm-send");
  const messages = document.querySelector("#dm-messages");
  const error = document.querySelector("#chat-error");
  if (!panel || !input || !sendButton || !messages || !error) return;

  const peerId = panel.dataset.peerId;
  const meId = panel.dataset.meId;
  const socket = io({ auth: { csrf_token: document.body.dataset.csrfToken } });

  socket.on("connect", () => socket.emit("join_dm", { peer_id: peerId }));

  const sendMessage = () => {
    const message = input.value.trim();
    if (message) {
      socket.emit("send_dm", { peer_id: peerId, message });
      input.value = "";
    }
  };
  sendButton.addEventListener("click", sendMessage);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      sendMessage();
    }
  });
  socket.on("dm_message", (data) => {
    const item = document.createElement("li");
    // textContent를 사용하여 XSS를 방지한다.
    item.className = data.sender_id === meId ? "mine" : "theirs";
    const who = document.createElement("strong");
    who.textContent = data.username;
    item.appendChild(who);
    item.appendChild(document.createTextNode(`: ${data.message}`));
    messages.appendChild(item);
    messages.scrollTop = messages.scrollHeight;
  });
  socket.on("chat_error", (data) => { error.textContent = data.message; });
  socket.on("connect_error", () => { error.textContent = "채팅 연결을 확인할 수 없습니다. 페이지를 새로고침하세요."; });
});
