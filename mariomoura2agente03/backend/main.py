"""
Backend FastAPI para o aplicativo web de chat com agente no Microsoft Foundry.

Endpoints disponíveis:
- GET  /api/health        -> Verifica se a API está no ar.
- POST /api/conversations -> Cria uma nova conversa no agente.
- POST /api/chat          -> Envia uma mensagem na conversa existente e retorna a resposta.
"""

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Permite executar tanto da raiz (`uvicorn backend.main:app`) quanto de dentro de `backend/` (`uvicorn main:app`)
try:
    from backend.foundry_client import (
        FoundryAgentClient,
        FoundryAuthError,
        FoundryConfigError,
        FoundryServiceError,
    )
except ImportError:
    from foundry_client import (  # type: ignore
        FoundryAgentClient,
        FoundryAuthError,
        FoundryConfigError,
        FoundryServiceError,
    )

# Configuração básica de logs no terminal
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Carrega variáveis de ambiente do arquivo .env (na raiz do projeto ou na pasta backend)
RAIZ_PROJETO = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ_PROJETO / ".env")
load_dotenv(Path(__file__).resolve().parent / ".env")

AZURE_AI_PROJECT_ENDPOINT = os.getenv("AZURE_AI_PROJECT_ENDPOINT", "").strip()
AZURE_AI_AGENT_NAME = os.getenv("AZURE_AI_AGENT_NAME", "").strip()
APP_SUBTITLE = os.getenv(
    "APP_SUBTITLE",
    "Assistente inteligente conectado ao Microsoft Foundry",
).strip()

# Origens permitidas no CORS (somente frontend local; nunca usar "*" em produção)
ORIGENS_PADRAO = "http://localhost:5500,http://127.0.0.1:5500"
ALLOWED_ORIGINS = [
    origem.strip()
    for origem in os.getenv("ALLOWED_ORIGINS", ORIGENS_PADRAO).split(",")
    if origem.strip()
]


# --- Modelos de entrada e saída (validação com Pydantic) ---


class HealthResponse(BaseModel):
    status: str


class ConversationResponse(BaseModel):
    conversation_id: str
    agent_name: str
    subtitle: str


class ChatRequest(BaseModel):
    conversation_id: str
    message: str


class ChatResponse(BaseModel):
    reply: str


# --- Ciclo de vida da aplicação FastAPI ---


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Inicializa o cliente do Microsoft Foundry quando o servidor sobe
    e fecha os recursos com segurança quando o servidor desliga.
    """
    foundry_client = FoundryAgentClient(
        endpoint=AZURE_AI_PROJECT_ENDPOINT,
        agent_name=AZURE_AI_AGENT_NAME,
    )
    app.state.foundry_client = foundry_client

    try:
        foundry_client.iniciar()
    except Exception as exc:
        # Mantém o servidor vivo (para /api/health funcionar e retornar erro claro nas rotas de chat)
        logger.warning(
            "Aviso na inicialização do cliente Foundry (tentará novamente na primeira requisição): %s",
            exc,
        )

    try:
        yield
    finally:
        foundry_client.fechar()


app = FastAPI(
    title="Chat Microsoft Foundry API",
    description="Backend intermediário seguro entre o frontend web e o agente no Microsoft Foundry.",
    version="1.0.0",
    lifespan=lifespan,
)

# Habilita CORS apenas para a origem do frontend local configurado
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


# --- Endpoints da API ---


@app.get("/api/health", response_model=HealthResponse, tags=["Monitoramento"])
def health_check() -> HealthResponse:
    """Verifica se o backend está online."""
    return HealthResponse(status="ok")


@app.post(
    "/api/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Chat"],
)
def create_conversation(request: Request) -> ConversationResponse:
    """
    Cria uma nova conversa no agente do Microsoft Foundry e retorna o `conversation_id`.
    """
    foundry_client: FoundryAgentClient = request.app.state.foundry_client

    try:
        conversation_id = foundry_client.criar_conversa()
        return ConversationResponse(
            conversation_id=conversation_id,
            agent_name=foundry_client.agent_name,
            subtitle=APP_SUBTITLE,
        )
    except FoundryConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except FoundryAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except FoundryServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@app.post("/api/chat", response_model=ChatResponse, tags=["Chat"])
def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    """
    Recebe `conversation_id` e `message`, envia para o agente na mesma conversa
    e devolve `{ "reply": "..." }`.
    """
    conversation_id = payload.conversation_id.strip()
    mensagem = payload.message.strip()

    # Validação explícita para evitar chamadas inválidas ao agente
    if not conversation_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="O campo 'conversation_id' é obrigatório. Inicie uma nova conversa.",
        )

    if not mensagem:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A mensagem não pode estar vazia.",
        )

    foundry_client: FoundryAgentClient = request.app.state.foundry_client

    try:
        reply = foundry_client.enviar_mensagem(
            conversation_id=conversation_id,
            message=mensagem,
        )
        return ChatResponse(reply=reply)
    except FoundryConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except FoundryAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except FoundryServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
