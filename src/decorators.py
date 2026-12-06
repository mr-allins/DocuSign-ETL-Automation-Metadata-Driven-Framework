import inspect
import logging
import time
import functools
import requests
from typing import Callable, Dict, Any, Tuple
from .auth import ensure_docusign_token as _auth_logic


logger = logging.getLogger("SystemMonitor")


def _sanitize_params(params: Dict[str, Any]) -> Dict[str, Any]:
    """Limpa dados sensíveis."""
    safe_data = params.copy()
    if 'token' in safe_data and safe_data['token'] is not None:
        safe_data['token'] = '******'
    return safe_data


def _analyze_error(e: requests.RequestException) -> Tuple[bool, int]:
    """
    Contrato:
    - Entrada: Exceção específica de Requests (garante acesso a e.response).
    - Saída: Tupla (Deve retentar?, Status Code).
    """
    status = 0
    if e.response is not None:
        status = e.response.status_code

    # 0 = Conexão/DNS, 429 = Rate Limit, 5xx = Server Error
    should_retry = (status == 0) or (status == 429) or (status >= 500)
    return should_retry, status


def _process_retry_decision(
        e: requests.RequestException,
        func_name: str,
        attempt: int,
        max_retries: int,
        duration: float,
        next_delay: float
) -> bool:
    """
    Retorna:
        True  -> deve retentar
        False -> desistir, erro final
    """

    should_retry, status = _analyze_error(e)

    # Erro não retentável
    if not should_retry:
        logger.warning(f"[ABORT] {func_name} falhou com erro {status} (Não transiente).")
        return False

    # Tentativas esgotadas
    if attempt >= max_retries:
        logger.error(f"[GIVE UP] {func_name} falhou após {max_retries} tentativas. Último erro: {status}.")
        return False

    # Continuar tentando
    logger.warning(
        f"[RETRY] {attempt}/{max_retries} em '{func_name}' falhou ({duration:.2f}s). "
        f"Erro {status}. Próxima em {next_delay}s."
    )

    return True


# --- DECORADORES ---

def execution_watcher(func: Callable) -> Callable:
    sig = inspect.signature(func)

    @functools.wraps(func)
    def wrapper(*args, **kwargs) -> Any:  # Wrapper retorna Qualquer coisa que a func original retornar
        func_name = func.__name__
        start_time = time.time()


        bound = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        nextUri = bound.arguments.get("nextUri")
        if nextUri == True:
            logger.info(f"[START] {func_name} | Params: {_sanitize_params(kwargs)}")
        else:
            logger.info(f"[START] {func_name} | nextUri: {nextUri}")

        try:
            result = func(*args, **kwargs)
            elapsed = time.time() - start_time

            meta = f"Items: {len(result)}" if isinstance(result, list) else "Success"
            logger.info(f"[END] {func_name} | Tempo: {elapsed:.2f}s | {meta}")
            return result

        except Exception as e:
            elapsed = time.time() - start_time
            logger.critical(f"[ERRO CONTROLADO] {func_name} abortou ciclo ({elapsed:.2f}s). Erro: {e}", exc_info=True)
            return None

    return wrapper


def retry_on_failure(func: Callable) -> Callable:
    """
    Decorador dinâmico: lê parâmetros de retry do AppConfig global.
    """

    @functools.wraps(func)
    def wrapper(*args, **kwargs) -> Any:
        # Acessa a configuração global injetada no módulo de auth
        from .auth import _app_config

        # Fallback para valores padrão caso o config não esteja carregado
        max_retries = _app_config.max_retries if _app_config else 3
        current_delay = _app_config.retry_delay if _app_config else 5
        backoff = _app_config.retry_backoff if _app_config else 2

        attempts = 0
        while True:
            attempt_start = time.time()
            try:
                return func(*args, **kwargs)
            except requests.RequestException as e:
                attempts += 1
                duration = time.time() - attempt_start

                # O JUIZ: erro não transiente (400, 401, 404...) ou tentativas esgotadas -> desiste na hora,
                # sem dormir à toa. A exceção sobe para o execution_watcher, que registra e devolve None.
                if not _process_retry_decision(e, func.__name__, attempts, max_retries, duration, current_delay):
                    raise

                time.sleep(current_delay)
                current_delay *= backoff

    return wrapper


def auto_auth(func: Callable) -> Callable:
    return _auth_logic(func)