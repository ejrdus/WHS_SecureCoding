document.addEventListener("DOMContentLoaded", () => {
  const input = document.querySelector("#message");
  const sendButton = document.querySelector("#send");
  const messages = document.querySelector("#messages");
  const error = document.querySelector("#chat-error");
  if (!input || !sendButton || !messages || !error) return;

  const socket = io({ auth: { csrf_token: document.body.dataset.csrfToken } });
  const sendMessage = () => {
    const message = input.value.trim();
    if (message) {
      socket.emit("send_message", { message });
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
  socket.on("message", (data) => {
    const item = document.createElement("li");
    item.textContent = `${data.username}: ${data.message}`;
    messages.appendChild(item);
  });
  socket.on("chat_error", (data) => { error.textContent = data.message; });
  socket.on("connect_error", () => { error.textContent = "채팅 연결을 확인할 수 없습니다. 페이지를 새로고침하세요."; });
});
