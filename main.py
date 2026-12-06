import os
import sys
import time
import schedule
from datetime import datetime, timedelta

from src.config import AppConfig
from src.auth import configure_auth, generate_new_token
from src.db import DatabaseManager
from src.workflows import job_full_load, job_cycle
from src.state_manager import StateManager
from src.logger import setup_logging, ExecutionContextFilter

# Configurações de Caminhos
CONFIG_FILE = "config.yaml"
# Caminho do log: variável de ambiente DOCUSIGN_LOG_FILE ou ./logs/app.log
LOG_FILE = os.environ.get("DOCUSIGN_LOG_FILE", os.path.join("logs", "app.log"))
STATE_FILE = "state.json"


def compute_deadline(start: datetime, hora_finalizacao: str) -> datetime:
    """
    Converte "HH:MM" no próximo instante com esse horário a partir de `start`.
    Se o serviço sobe depois do horário (ex.: sobe 22:00 com limite 02:00), o limite é no dia seguinte.
    Comparar datetimes, e não strings "HH:MM", evita o erro na virada da meia-noite.
    """
    h, m = map(int, hora_finalizacao.split(":"))
    deadline = start.replace(hour=h, minute=m, second=0, microsecond=0)
    if deadline <= start:
        deadline += timedelta(days=1)
    return deadline


if __name__ == "__main__":
    # 1. Inicialização do Estado e Identificação da Execução
    state_mgr = StateManager(STATE_FILE)
    boot_id = state_mgr.increment_boot()

    os.makedirs(os.path.dirname(os.path.abspath(LOG_FILE)), exist_ok=True)
    ExecutionContextFilter.current_execution_id = boot_id
    logger, listener = setup_logging(LOG_FILE)
    logger.info(f"--- Iniciando Serviço DocuSign ETL (Boot ID: {boot_id}) ---")

    try:
        # 2. Carga e Validação do Config
        app_config = AppConfig.load(CONFIG_FILE)
        logger.info(f"Configuração carregada de: {app_config._source_file}")

        # 3. Teste de Sanidade: Autenticação DocuSign
        configure_auth(app_config)
        generate_new_token(test=True)
        logger.info("Teste de Autenticação DocuSign: SUCESSO.")

        # 4. Teste de Sanidade: Conexão com Banco de Dados
        with DatabaseManager(db_creds=app_config.db_credentials) as db:
            # A simples entrada no bloco 'with' já testa a conexão
            pass
        logger.info("Teste de Conexão com Banco de Dados: SUCESSO.")

    except Exception as e:
        logger.critical(f"Falha no Sanity Check de inicialização: {e}")
        sys.exit(1)  # Aborta o serviço se os pilares básicos falharem

    try:
        # 5. Preparação da Lista de Contas (conforme definido no YAML)
        # O account_id no AppConfig já trata se é string única ou lista
        account_list = app_config.account_id
        if isinstance(account_list, str):
            account_list = [account_list]

        # 6. Execução do Primeiro Ciclo (Decisão baseada no full_load do YAML)
        # O workflows.py agora recebe o objeto de metadados ETLContext
        if app_config.full_load:
            logger.info("Iniciando Carga Total (Full Load)...")
            job_full_load(app_config, account_list, state_mgr)
        else:
            logger.info("Iniciando Ciclo Incremental...")
            job_cycle(app_config, account_list, state_mgr)

        # 7. Agendamento de Ciclos Futuros
        schedule.every(app_config.interval_min).minutes.do(
            job_cycle,
            config=app_config,
            account_list=account_list,
            state_mgr=state_mgr
        )
        logger.info(f"Agendamento concluído: Execução a cada {app_config.interval_min} minutos.")

        # 8. Loop de Manutenção e Monitoramento de Horário
        deadline = compute_deadline(datetime.now(), app_config.hora_finalizacao)
        while True:
            # Executa jobs que porventura estejam na fila
            schedule.run_pending()

            # --- LÓGICA DE PREVISÃO DE ENCERRAMENTO ---
            # Calcula quando seria o início da PRÓXIMA execução
            next_run_estimate = datetime.now() + timedelta(minutes=app_config.interval_min)

            # Se a próxima execução prevista for IGUAL ou APÓS o limite, encerra agora
            if next_run_estimate >= deadline:
                logger.info(
                    f"Finalizando: O próximo ciclo (est. {next_run_estimate:%d/%m %H:%M}) "
                    f"excederia o limite de {deadline:%d/%m %H:%M}."
                )
                break

            time.sleep(30)  # Espera técnica para reduzir uso de CPU

    except ValueError as ve:
        # Erros de Contrato (YAML inválido ou Mapeamento incorreto)
        logger.critical(f"Erro de Configuração/Contrato: \n{ve}")
        sys.exit(1)
    except Exception as e:
        # Erros Operacionais Críticos
        logger.critical(f"Falha Crítica na Execução: {str(e)}", exc_info=True)
        sys.exit(1)

    finally:
        # Encerra com segurança (importante)
        try:
            listener.stop()
        except Exception:
            pass