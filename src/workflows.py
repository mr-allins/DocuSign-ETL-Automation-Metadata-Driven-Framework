import logging
from src.docusign import list_users, list_envelopes
from src.json_filter import run_etl
from src.db import DatabaseManager

logger = logging.getLogger("WorkflowManager")


def job_full_load(config, account_list, state_mgr):
    logger.info(">>> Iniciando Coleta Completa (Modo Stream) <<<")

    try:
        # O truncate deve ocorrer apenas na PRIMEIRA iteração da PRIMEIRA conta
        global_truncate = True
        total_geral = 0

        for account_id in account_list:
            user_next_uri = True
            envelope_next_uri = True

            while user_next_uri or envelope_next_uri:
                batch_users = []
                batch_envelopes = []

                # 1. Coleta apenas a página ATUAL
                if user_next_uri:
                    user_params = config.user_filters.data.copy()
                    user_params["from_date"] = config.default_lookback
                    # list_users retorna apenas os 1000 da página
                    batch_users, user_next_uri = list_users(config.base_uri, account_id, user_next_uri,
                                                          params=user_params)
                    logger.info(f"Página Usuários coletada. Itens: {len(batch_users)}.")

                if envelope_next_uri:
                    envelope_params = config.envelope_filters.data.copy()
                    envelope_params["from_date"] = config.default_lookback
                    # list_envelopes retorna apenas os 1000 da página
                    batch_envelopes, envelope_next_uri = list_envelopes(config.base_uri, account_id, envelope_next_uri,
                                                                      params=envelope_params)
                    logger.info(f"Página Envelopes coletada. Itens: {len(batch_envelopes)}.")

                # 2. Processa o ETL apenas para o BATCH atual (Memória controlada)
                processed_db = run_etl(config.etl_mapping, {"users": batch_users}, {"envelopes": batch_envelopes})

                # 3. Upsert imediato no Banco
                with DatabaseManager(db_creds=config.db_credentials) as db:
                    for table_name, rows in processed_db.items():
                        if rows:
                            ctx = config.etl_mapping[table_name]
                            # O MERGE no db.py garante que não haverá duplicatas no SQL
                            db.bulk_upsert_insert(
                                table_name=table_name,
                                data=rows,
                                dw=ctx.dw,
                                schema=ctx.schema,
                                truncate=global_truncate  # Truncate apenas no primeiro lote
                            )
                            total_geral += len(rows)

                # Após o primeiro lote de qualquer tabela, o truncate deve ser False para sempre
                global_truncate = False

        state_mgr.update_last_run()
        logger.info(f"Coleta finalizada. Total processado: {total_geral}")

    except Exception as e:
        logger.error(f"Falha Operacional no Full Load: {e}", exc_info=True)
        raise

def job_cycle(config, account_list, state_mgr):
    logger.info(">>> Iniciando Ciclo <<<")
    from_date = state_mgr.get_last_run()
    logger.info(f"Filtro de data: {from_date}")
    for account_id in account_list:
        try:
            user_params = config.user_filters.data.copy()
            user_params["last_modified_since"] = from_date
            envelope_params = config.envelope_filters.data.copy()
            envelope_params["from_date"] = from_date

            batch_users, _ = list_users(config.base_uri, account_id, params=user_params)
            if batch_users is None:
                logger.error("Falha ao coletar usuários — abortando ciclo sem atualizar state.")
                return

            batch_envelopes, _ = list_envelopes(config.base_uri, account_id, params=envelope_params)
            if batch_envelopes is None:
                logger.error("Falha ao coletar envelopes — abortando ciclo sem atualizar state.")

            logger.info(f"Coletados: {len(batch_users)} usuários, {len(batch_envelopes)} envelopes.")

            processed_db = run_etl(config.etl_mapping, {"users": batch_users}, {"envelopes": batch_envelopes})

            total = 0
            with DatabaseManager(db_creds=config.db_credentials) as db:
                for table_name, rows in processed_db.items():
                    if rows:
                        # Recuperamos o contexto original do YAML para esta tabela específica
                        ctx = config.etl_mapping[table_name]

                        # Passamos dw e schema de forma explícita para o banco
                        db.bulk_upsert_insert(
                            table_name=table_name,
                            data=rows,
                            dw=ctx.dw,
                            schema=ctx.schema
                        )
                        total += len(rows)
                    else:
                        logger.debug(f"Tabela {table_name} sem dados novos.")

            state_mgr.update_last_run()
            logger.info(f"Ciclo finalizado. Linhas inseridas: {total}")

        except Exception as e:
            logger.error(f"Falha Operacional no Ciclo: {e}", exc_info=True)
            return