import logging
from datetime import datetime

from src.docusign import list_users, list_envelopes
from src.json_filter import run_etl
from src.db import DatabaseManager

logger = logging.getLogger("WorkflowManager")


class CollectionError(RuntimeError):
    """A API não devolveu uma página (erro já registrado pelo execution_watcher)."""


def _fetch_page(fetch, label, config, account_id, next_uri, params):
    # list_users/list_envelopes devolvem None quando o execution_watcher captura uma falha
    result = fetch(config.base_uri, account_id, next_uri, params=params)
    if result is None:
        raise CollectionError(f"Falha ao coletar {label} da conta {account_id}.")
    return result


def _sync_account(config, account_id, user_params, envelope_params, truncate):
    """
    Percorre TODAS as páginas de usuários e envelopes de uma conta, processando e gravando
    uma página por vez (memória controlada). Cada página é uma transação no banco.

    truncate: se True, a primeira gravação de cada tabela trunca antes (carga completa).
    Retorna (linhas processadas, truncate ainda pendente).
    """
    user_next_uri = True
    envelope_next_uri = True
    total = 0

    while user_next_uri or envelope_next_uri:
        batch_users, batch_envelopes = [], []

        if user_next_uri:
            batch_users, user_next_uri = _fetch_page(
                list_users, "usuários", config, account_id, user_next_uri, user_params)
            logger.info(f"[{account_id}] Página de usuários coletada. Itens: {len(batch_users)}.")

        if envelope_next_uri:
            batch_envelopes, envelope_next_uri = _fetch_page(
                list_envelopes, "envelopes", config, account_id, envelope_next_uri, envelope_params)
            logger.info(f"[{account_id}] Página de envelopes coletada. Itens: {len(batch_envelopes)}.")

        processed_db = run_etl(config.etl_mapping, {"users": batch_users}, {"envelopes": batch_envelopes})

        with DatabaseManager(db_creds=config.db_credentials) as db:
            for table_name, rows in processed_db.items():
                if not rows and not truncate:
                    continue
                ctx = config.etl_mapping[table_name]
                # O MERGE no db.py garante que não haverá duplicatas no SQL
                db.bulk_upsert_insert(
                    table_name=table_name,
                    data=rows,
                    dw=ctx.dw,
                    schema=ctx.schema,
                    truncate=truncate
                )
                total += len(rows)

        # Após o primeiro lote, nenhuma tabela é truncada de novo
        truncate = False

    return total, truncate


def job_full_load(config, account_list, state_mgr):
    logger.info(">>> Iniciando Coleta Completa (Modo Stream) <<<")
    started_at = datetime.now()

    try:
        # O truncate ocorre apenas no PRIMEIRO lote da PRIMEIRA conta
        truncate = True
        total_geral = 0

        for account_id in account_list:
            user_params = config.user_filters.data.copy()
            user_params["from_date"] = config.default_lookback
            envelope_params = config.envelope_filters.data.copy()
            envelope_params["from_date"] = config.default_lookback

            total, truncate = _sync_account(config, account_id, user_params, envelope_params, truncate)
            total_geral += total
            state_mgr.update_last_run(account_id, started_at)

        logger.info(f"Coleta finalizada. Total processado: {total_geral}")

    except Exception as e:
        logger.error(f"Falha Operacional no Full Load: {e}", exc_info=True)
        raise


def job_cycle(config, account_list, state_mgr):
    logger.info(">>> Iniciando Ciclo <<<")

    for account_id in account_list:
        # Marca o início ANTES de coletar: é ele que vira a próxima marca d'água
        started_at = datetime.now()
        from_date = state_mgr.get_last_run(account_id)
        logger.info(f"[{account_id}] Filtro de data: {from_date}")

        try:
            user_params = config.user_filters.data.copy()
            user_params["last_modified_since"] = from_date
            envelope_params = config.envelope_filters.data.copy()
            envelope_params["from_date"] = from_date

            total, _ = _sync_account(config, account_id, user_params, envelope_params, truncate=False)

            state_mgr.update_last_run(account_id, started_at)
            logger.info(f"[{account_id}] Ciclo finalizado. Linhas processadas: {total}")

        except Exception as e:
            # A marca d'água desta conta não avança: o próximo ciclo recoleta a mesma janela.
            # As demais contas seguem normalmente.
            logger.error(f"[{account_id}] Falha Operacional no Ciclo (state mantido): {e}", exc_info=True)
