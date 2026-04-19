import time
import jwt
import requests
from typing import NamedTuple, Callable, Optional, Any
from datetime import datetime, timedelta, timezone
from functools import wraps
from pydantic import SecretStr


# Classe de erro customizada para falhas no processo de JWT/DocuSign
class JWTError(Exception):
    pass


class DocuSignAuth(NamedTuple):
    access_token: SecretStr
    expires_at: datetime

    # Removido o @property para permitir a passagem do argumento grace_period
    def is_valid(self, grace_period: int) -> bool:
        return datetime.now(timezone.utc) < (self.expires_at - timedelta(seconds=grace_period))


# Variáveis de estado global para persistência do token em memória (Singleton-like)
_app_config: Any = None
_current_auth: Optional[DocuSignAuth] = None


def configure_auth(config_instance: Any):
    """
    Injeta a instância do AppConfig (que já contém api_credentials carregado).
    """
    global _app_config
    _app_config = config_instance


def generate_new_token(test = False) -> DocuSignAuth:
    if _app_config is None:
        raise RuntimeError("Módulo de autenticação não foi configurado com AppConfig.")

    # 1. Recupera o bundle de autenticação (instância do objeto + mapa de retorno)
    auth_bundle = _app_config.api_credentials
    instancia_origem = auth_bundle.get("instance")
    mapa_retorno = auth_bundle.get("return_map")

    try:
        # 2. Extração segura usando o mapeamento 'return' do YAML
        # val_rsa recebe o conteúdo do atributo apontado por RSA_PRIVATE
        attr_rsa = getattr(instancia_origem, mapa_retorno['RSA_PRIVATE'])
        attr_iss = getattr(instancia_origem, mapa_retorno['INTEGRATION_KEY'])
        attr_sub = getattr(instancia_origem, mapa_retorno['USER_ID'])

        # 3. Tratamento de SecretStr (se os atributos forem SecretStr, extraímos o valor)
        val_rsa = attr_rsa.get_secret_value() if hasattr(attr_rsa, 'get_secret_value') else str(attr_rsa)
        val_iss = attr_iss.get_secret_value() if hasattr(attr_iss, 'get_secret_value') else str(attr_iss)
        val_sub = attr_sub.get_secret_value() if hasattr(attr_sub, 'get_secret_value') else str(attr_sub)

    except (AttributeError, KeyError) as e:
        raise JWTError(f"Falha ao mapear atributos dinâmicos: {str(e)}")

    # 4. Preparação do Payload JWT
    now_ts = int(time.time())
    if test:
        exp_ts = now_ts
    else:
        exp_ts = now_ts + _app_config.token_expiration_seconds

    payload = {
        "iss": val_iss,
        "sub": val_sub,
        "aud": "account.docusign.com",
        "scope": "signature",
        "iat": now_ts,
        "exp": exp_ts
    }

    # 5. Assinatura do Token RS256
    try:
        jwt_token = jwt.encode(payload, val_rsa, algorithm="RS256")
    except Exception as e:
        raise JWTError(f"Erro ao assinar JWT com a chave RSA fornecida: {e}")

    # 6. Solicitação do Access Token via OAuth JWT Grant
    auth_endpoint = f"{_app_config.auth_url}/oauth/token"

    try:
        resp = requests.post(auth_endpoint, data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": jwt_token
        })
        resp.raise_for_status()

        return DocuSignAuth(
            access_token=SecretStr(resp.json()['access_token']),
            expires_at=datetime.fromtimestamp(exp_ts, tz=timezone.utc)
        )
    except Exception as e:
        raise JWTError(f"Erro na requisição de token DocuSign: {e}")


def ensure_docusign_token(func: Callable) -> Callable:
    """
    Decorador que garante a existência de um token válido.
    Agora chama 'is_valid' como método, passando o grace_period do config.
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        global _current_auth
        must_renew = True
        if _current_auth is not None:
            grace_period = _app_config.grace_period_seconds
            if _current_auth.is_valid(grace_period):
                must_renew = False

        if must_renew:
            _current_auth = generate_new_token()

        if 'token' not in kwargs:
            kwargs['token'] = _current_auth.access_token.get_secret_value()

        return func(*args, **kwargs)
    return wrapper