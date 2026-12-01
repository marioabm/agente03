/**
 * Lógica do frontend do chat.
 *
 * Regra de arquitetura: o navegador NUNCA fala diretamente com o Azure.
 * Todas as requisições passam pelo backend FastAPI local via `fetch`.
 */

// Endereço do backend FastAPI local
const API_BASE_URL = "http://127.0.0.1:8000";

// Elementos da interface
const agentNameEl = document.getElementById("agent-name");
const agentSubtitleEl = document.getElementById("agent-subtitle");
const connectionStatusEl = document.getElementById("connection-status");
const newChatBtn = document.getElementById("new-chat-btn");
const errorBannerEl = document.getElementById("error-banner");
const errorMessageEl = document.getElementById("error-message");
const retryBtn = document.getElementById("retry-btn");
const messagesContainerEl = document.getElementById("messages-container");
const chatFormEl = document.getElementById("chat-form");
const messageInputEl = document.getElementById("message-input");
const sendBtn = document.getElementById("send-btn");

// Estado da conversa na sessão atual
let conversationId = null;
let isSending = false;
let agentDisplayName = "mariomoura2agente03";

/**
 * Atualiza o selo de status no cabeçalho (connecting, online ou error).
 */
function atualizarStatus(tipo, texto) {
  connectionStatusEl.className = `status-badge status-${tipo}`;
  connectionStatusEl.textContent = texto;
}

/**
 * Exibe ou oculta o banner de erro amigável no topo da área de mensagens.
 */
function mostrarErro(mensagem, permitirTentarNovamente = false) {
  errorMessageEl.textContent = mensagem;
  retryBtn.classList.toggle("hidden", !permitirTentarNovamente);
  errorBannerEl.classList.remove("hidden");
}

function limparErro() {
  errorMessageEl.textContent = "";
  errorBannerEl.classList.add("hidden");
}

/**
 * Habilita ou desabilita os controles de digitação conforme o estado da conversa.
 */
function atualizarControles() {
  const prontoParaEnviar = Boolean(conversationId) && !isSending;
  messageInputEl.disabled = !prontoParaEnviar;
  sendBtn.disabled = !prontoParaEnviar || messageInputEl.value.trim().length === 0;
  newChatBtn.disabled = isSending;
}

/**
 * Mantém a lista de mensagens rolada até o final.
 */
function rolarParaFinal() {
  messagesContainerEl.scrollTop = messagesContainerEl.scrollHeight;
}

/**
 * Adiciona uma bolha de mensagem de forma segura (usa textContent para evitar XSS).
 */
function adicionarMensagem(autorTipo, texto) {
  const row = document.createElement("div");
  row.className = `message-row ${autorTipo}`;

  if (autorTipo === "user" || autorTipo === "agent") {
    const label = document.createElement("span");
    label.className = "message-author";
    label.textContent = autorTipo === "user" ? "Você" : agentDisplayName;
    row.appendChild(label);
  }

  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  bubble.textContent = texto;
  row.appendChild(bubble);

  messagesContainerEl.appendChild(row);
  rolarParaFinal();
  return row;
}

/**
 * Mostra o indicador "digitando..." enquanto o agente processa a resposta.
 */
function mostrarDigitando() {
  const row = document.createElement("div");
  row.className = "message-row agent";
  row.id = "typing-row";

  const label = document.createElement("span");
  label.className = "message-author";
  label.textContent = agentDisplayName;

  const bubble = document.createElement("div");
  bubble.className = "message-bubble typing-indicator";

  const texto = document.createElement("span");
  texto.textContent = "digitando...";

  const dots = document.createElement("span");
  dots.className = "typing-dots";
  dots.setAttribute("aria-hidden", "true");
  dots.innerHTML = "<span></span><span></span><span></span>";

  bubble.appendChild(texto);
  bubble.appendChild(dots);
  row.appendChild(label);
  row.appendChild(bubble);

  messagesContainerEl.appendChild(row);
  rolarParaFinal();
}

/**
 * Remove o indicador "digitando..." da tela.
 */
function removerDigitando() {
  const typingRow = document.getElementById("typing-row");
  if (typingRow) {
    typingRow.remove();
  }
}

/**
 * Extrai uma mensagem de erro amigável a partir da resposta HTTP do backend.
 */
async function extrairMensagemErro(response) {
  try {
    const data = await response.json();
    if (data && typeof data.detail === "string") {
      return data.detail;
    }
  } catch {
    // Se a resposta não for JSON válido, segue para a mensagem padrão
  }
  return `O servidor retornou um erro inesperado (HTTP ${response.status}).`;
}

/**
 * Cria uma nova conversa no backend (`POST /api/conversations`) e guarda o `conversation_id`.
 */
async function iniciarNovaConversa() {
  limparErro();
  conversationId = null;
  isSending = true;
  atualizarStatus("connecting", "Conectando...");
  atualizarControles();

  // Limpa as mensagens anteriores da tela
  messagesContainerEl.innerHTML = "";

  try {
    const response = await fetch(`${API_BASE_URL}/api/conversations`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
    });

    if (!response.ok) {
      const detalhe = await extrairMensagemErro(response);
      throw new Error(detalhe);
    }

    const data = await response.json();
    conversationId = data.conversation_id;

    // Atualiza o nome e subtítulo do agente dinamicamente a partir do backend
    if (data.agent_name) {
      agentDisplayName = data.agent_name;
      agentNameEl.textContent = data.agent_name;
      document.title = `Chat • ${data.agent_name}`;
    }
    if (data.subtitle) {
      agentSubtitleEl.textContent = data.subtitle;
    }

    atualizarStatus("online", "Online");
    adicionarMensagem(
      "agent",
      `Olá! Sou ${agentDisplayName}. Como posso ajudar você hoje?`
    );
  } catch (erro) {
    atualizarStatus("error", "Indisponível");
    const mensagemAmigavel =
      erro instanceof TypeError
        ? "Não foi possível conectar ao backend local. Verifique se o servidor FastAPI está rodando em http://127.0.0.1:8000."
        : erro.message;

    mostrarErro(mensagemAmigavel, true);
  } finally {
    isSending = false;
    atualizarControles();
    if (conversationId) {
      messageInputEl.focus();
    }
  }
}

/**
 * Envia a mensagem do usuário para o backend (`POST /api/chat`) na mesma conversa.
 */
async function enviarMensagem(textoMensagem) {
  const mensagemLimpa = textoMensagem.trim();
  if (!mensagemLimpa || !conversationId || isSending) {
    return;
  }

  limparErro();
  isSending = true;
  atualizarControles();

  // Exibe imediatamente a mensagem enviada pelo usuário
  adicionarMensagem("user", mensagemLimpa);

  // Limpa o campo e restaura sua altura original
  messageInputEl.value = "";
  messageInputEl.style.height = "auto";

  // Mostra o feedback visual de espera
  mostrarDigitando();

  try {
    const response = await fetch(`${API_BASE_URL}/api/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        conversation_id: conversationId,
        message: mensagemLimpa,
      }),
    });

    if (!response.ok) {
      const detalhe = await extrairMensagemErro(response);
      throw new Error(detalhe);
    }

    const data = await response.json();
    removerDigitando();
    adicionarMensagem("agent", data.reply);
  } catch (erro) {
    removerDigitando();
    const mensagemAmigavel =
      erro instanceof TypeError
        ? "Falha de conexão com o backend. Confira se o servidor FastAPI continua rodando."
        : erro.message;

    adicionarMensagem(
      "system",
      `Não foi possível obter resposta agora: ${mensagemAmigavel}`
    );
  } finally {
    isSending = false;
    atualizarControles();
    messageInputEl.focus();
  }
}

// --- Eventos da interface ---

// Ajuste automático de altura do textarea enquanto o usuário digita
messageInputEl.addEventListener("input", () => {
  messageInputEl.style.height = "auto";
  messageInputEl.style.height = `${Math.min(messageInputEl.scrollHeight, 140)}px`;
  atualizarControles();
});

// Enviar com Enter (Shift+Enter insere quebra de linha)
messageInputEl.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (!sendBtn.disabled) {
      chatFormEl.requestSubmit();
    }
  }
});

// Envio pelo formulário (botão Enviar)
chatFormEl.addEventListener("submit", (event) => {
  event.preventDefault();
  enviarMensagem(messageInputEl.value);
});

// Botão "Nova conversa"
newChatBtn.addEventListener("click", () => {
  iniciarNovaConversa();
});

// Botão "Tentar novamente" no banner de erro
retryBtn.addEventListener("click", () => {
  iniciarNovaConversa();
});

// Ao abrir a página, cria automaticamente a primeira conversa
document.addEventListener("DOMContentLoaded", () => {
  iniciarNovaConversa();
});
