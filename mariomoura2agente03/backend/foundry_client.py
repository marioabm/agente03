"""
Módulo responsável por toda a comunicação com o agente no Microsoft Foundry.

Segue exatamente o padrão oficial do SDK `azure-ai-projects>=2.1.0` com
autenticação via `DefaultAzureCredential` (sem chaves de API no código).
"""

from contextlib import ExitStack
import logging
import threading
from typing import Optional

from azure.ai.projects import AIProjectClient
from azure.core.exceptions import AzureError, ClientAuthenticationError
from azure.identity import CredentialUnavailableError, DefaultAzureCredential

logger = logging.getLogger(__name__)


class FoundryConfigError(Exception):
    """Erro lançado quando as variáveis de ambiente obrigatórias não estão configuradas."""


class FoundryAuthError(Exception):
    """Erro lançado quando a autenticação Azure (ex.: az login) falha ou está ausente."""


class FoundryServiceError(Exception):
    """Erro lançado quando o agente ou serviço do Microsoft Foundry falha ou fica indisponível."""


class FoundryAgentClient:
    """
    Encapsula o ciclo de vida do cliente do Microsoft Foundry.

    Mantém `DefaultAzureCredential` e `AIProjectClient` abertos durante a
    execução da aplicação FastAPI e fecha tudo corretamente no encerramento.
    """

    def __init__(self, endpoint: str, agent_name: str) -> None:
        self.endpoint = endpoint.strip()
        self.agent_name = agent_name.strip()
        self._stack: Optional[ExitStack] = None
        self._project_client: Optional[AIProjectClient] = None
        self._openai_client = None
        self._lock = threading.Lock()

    def _validar_configuracao(self) -> None:
        """Garante que o endpoint e o nome do agente foram informados no .env."""
        if not self.endpoint or not self.agent_name:
            raise FoundryConfigError(
                "Configuração incompleta: defina AZURE_AI_PROJECT_ENDPOINT e "
                "AZURE_AI_AGENT_NAME no arquivo .env."
            )

    def iniciar(self) -> None:
        """
        Inicializa o credential e o AIProjectClient conforme o código de exemplo
        do Microsoft Foundry.
        """
        self._validar_configuracao()

        if self._project_client is not None:
            return

        stack = ExitStack()
        try:
            credential = stack.enter_context(DefaultAzureCredential())
            project_client = stack.enter_context(
                AIProjectClient(
                    endpoint=self.endpoint,
                    credential=credential,
                    allow_preview=True,
                )
            )
            self._stack = stack
            self._project_client = project_client
            # Vincula o cliente OpenAI ao agente já criado no Microsoft Foundry
            self._openai_client = project_client.get_openai_client(
                agent_name=self.agent_name
            )
            logger.info(
                "Cliente do Microsoft Foundry inicializado para o agente '%s'.",
                self.agent_name,
            )
        except Exception:
            stack.close()
            self._stack = None
            self._project_client = None
            self._openai_client = None
            raise

    def fechar(self) -> None:
        """Fecha de forma segura os clientes abertos ao desligar o servidor."""
        if self._stack is not None:
            self._stack.close()
        self._stack = None
        self._project_client = None
        self._openai_client = None
        logger.info("Cliente do Microsoft Foundry encerrado.")

    def _obter_openai_client(self):
        """
        Garante que o cliente OpenAI vinculado ao agente esteja pronto.
        Caso a inicialização inicial tenha falhado (ex.: falta de az login no boot),
        tenta inicializar novamente sob demanda de forma thread-safe.
        """
        if self._openai_client is None:
            with self._lock:
                if self._openai_client is None:
                    try:
                        self.iniciar()
                    except FoundryConfigError:
                        raise
                    except (CredentialUnavailableError, ClientAuthenticationError) as exc:
                        logger.exception("Falha de autenticação no Azure ao iniciar cliente.")
                        raise FoundryAuthError(
                            "Não foi possível autenticar no Azure. Execute 'az login' no terminal "
                            "e tente novamente."
                        ) from exc
                    except Exception as exc:
                        logger.exception("Erro ao conectar ao Microsoft Foundry.")
                        raise FoundryServiceError(
                            "Não foi possível conectar ao agente no Microsoft Foundry."
                        ) from exc
        return self._openai_client

    def criar_conversa(self) -> str:
        """
        Cria uma nova conversa no agente e retorna o `conversation_id`.
        """
        openai_client = self._obter_openai_client()
        try:
            # Agentes preview exigem uma conversa para manter o contexto entre turnos
            conversation = openai_client.conversations.create()
            return conversation.id
        except (CredentialUnavailableError, ClientAuthenticationError) as exc:
            logger.exception("Erro de autenticação ao criar conversa.")
            raise FoundryAuthError(
                "Sua sessão do Azure expirou ou não foi iniciada. Execute 'az login' "
                "e reinicie o backend."
            ) from exc
        except AzureError as exc:
            logger.exception("Erro do Azure ao criar conversa.")
            raise FoundryServiceError(
                "O serviço do Microsoft Foundry retornou um erro ao iniciar a conversa."
            ) from exc
        except Exception as exc:
            logger.exception("Erro inesperado ao criar conversa no agente.")
            raise FoundryServiceError(
                "O agente está temporariamente indisponível para iniciar uma nova conversa."
            ) from exc

    def enviar_mensagem(self, conversation_id: str, message: str) -> str:
        """
        Envia uma mensagem do usuário na conversa informada e retorna o texto
        de resposta gerado pelo agente.
        """
        openai_client = self._obter_openai_client()
        try:
            response = openai_client.responses.create(
                conversation=conversation_id,
                input=[{"role": "user", "content": message}],
            )
            texto_resposta = getattr(response, "output_text", None)
            if not texto_resposta:
                raise FoundryServiceError(
                    "O agente respondeu sem conteúdo de texto. Tente enviar novamente."
                )
            return texto_resposta
        except FoundryServiceError:
            raise
        except (CredentialUnavailableError, ClientAuthenticationError) as exc:
            logger.exception("Erro de autenticação ao enviar mensagem.")
            raise FoundryAuthError(
                "Falha de autenticação com o Azure. Execute 'az login' e tente novamente."
            ) from exc
        except AzureError as exc:
            logger.exception("Erro do Azure ao consultar o agente.")
            raise FoundryServiceError(
                "O serviço do Microsoft Foundry retornou um erro ao processar sua mensagem."
            ) from exc
        except Exception as exc:
            logger.exception("Erro inesperado ao enviar mensagem ao agente.")
            raise FoundryServiceError(
                "Não foi possível obter resposta do agente no momento. Tente novamente em instantes."
            ) from exc
