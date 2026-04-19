import os
import yaml
import re
from dataclasses import dataclass, field
from typing import Dict, Any, List, Union
from .auth_loader import AuthModuleExecutor

# --- CONSTANTES DE CONTRATO ---

# Define tipos permitidos para validações futuras no mapeamento de dados
ALLOWED_TYPES = {
    'simnao', 'datetime', 'date', 'varchar', 'string', 'char', 'text',
    'int', 'integer', 'decimal', 'float', 'double', 'bool', 'boolean'
}

@dataclass
class ETLContext:
    """Objeto de metadados que preserva o destino dos dados durante o fluxo."""
    dw: str
    schema: str
    steps: List[Dict[str, Any]]

@dataclass
class EnvelopeFilters:
    # Container para filtros de envelopes, inicializa como dicionário vazio
    data: Dict[str, Any] = field(default_factory=dict)

@dataclass
class UserFilters:
    # Container para filtros de usuários, inicializa como dicionário vazio
    data: Dict[str, Any] = field(default_factory=dict)

@dataclass
class AppConfig:
    api_credentials: Any
    db_credentials: Any
    envelope_filters: EnvelopeFilters
    user_filters: UserFilters
    etl_mapping: Dict[str, ETLContext]
    account_id: Union[str, List[str]]
    base_uri: str
    default_lookback: str
    interval_min: int
    full_load: bool
    hora_finalizacao: str
    token_expiration_seconds: int
    grace_period_seconds: int
    auth_url: str
    max_retries: int
    retry_delay: int
    retry_backoff: int
    _source_file: str = field(default="", repr=False)

    def __post_init__(self):
        # Validação de Invariantes: Garante que o intervalo de execução seja positivo
        if self.interval_min <= 0:
            raise ValueError(f"Contrato violado: 'intervalo_minutos' deve ser > 0.")
        # Valida o formato de hora (HH:MM) usando Expressão Regular
        if not re.match(r'^([01]\d|2[0-3]):([0-5]\d)$', self.hora_finalizacao):
            raise ValueError(f"Contrato violado: 'hora_finalizacao' deve ser HH:MM. Recebido: {self.hora_finalizacao}")

    @classmethod
    def load(cls, path: str) -> 'AppConfig':
        # Resolve o caminho absoluto do arquivo YAML
        abs_path = os.path.abspath(path)
        # Verifica se o arquivo físico existe no disco
        if not os.path.exists(abs_path):
            raise FileNotFoundError(f"Arquivo não encontrado: {abs_path}")

        # Abre e carrega o conteúdo do YAML
        with open(abs_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f) or {}

        # Lista para acumular todas as violações de contrato antes de lançar exceção
        errors: List[str] = []

        # Helper: Valida campos de texto obrigatórios
        def req(section, key, parent):
            val = section.get(key)
            if val is None or (isinstance(val, str) and not val.strip()):
                errors.append(f"[{parent}] Campo obrigatório ausente ou vazio: '{key}'")
                return ""
            return val

        # Helper: Valida e converte campos numéricos
        def req_int(section, key, parent, default=None):
            val = section.get(key)
            if val is None:
                if default is not None: return default
                errors.append(f"[{parent}] Campo numérico obrigatório ausente: '{key}'")
                return 0
            try:
                return int(val)
            except (ValueError, TypeError):
                errors.append(f"[{parent}] '{key}' deve ser int. Recebido: {val}")
                return 0

        # Helper: Valida campos booleanos estritamente
        def req_bool(section, key, parent):
            val = section.get(key)
            if val is None:
                errors.append(f"[{parent}] Campo booleano obrigatório ausente: '{key}'")
                return False
            if not isinstance(val, bool):
                errors.append(f"[{parent}] '{key}' deve ser True ou False (bool). Recebido: {val}")
                return False
            return val

        # --- 1. CARGA DINÂMICA DE AUTENTICAÇÃO (FAIL-FAST) ---
        # Resolve api_credentials (Exige RSA_PRIVATE, USER_ID, INTEGRATION_KEY)
        api_creds = AuthModuleExecutor.resolve_api_auth(
            data.get('api_credentials', {}), errors
        )

        # Resolve db_credentials (Exige CONNECTION_STRING)
        db_creds = AuthModuleExecutor.resolve_db_auth(
            data.get('db_credentials', {}), errors
        )

        # --- 2. PROCESSAMENTO DO ETL (METADADOS DE DESTINO) ---
        etl_raw = data.get('ETL', {})
        etl_rules = {}
        for table_name, cfg in etl_raw.items():
            # 'dw' pode ser vazio para Oracle, mas a chave deve existir para SQL Server
            dw = cfg.get('dw', "")
            # 'schema' e 'steps' são vitais para qualquer operação
            schema = req(cfg, 'schema', f'ETL.{table_name}')
            steps = cfg.get('steps', [])

            if not steps:
                errors.append(f"[ETL.{table_name}] O campo 'steps' é obrigatório.")

            etl_rules[table_name] = ETLContext(dw=dw, schema=schema, steps=steps)

        # --- 3. EXTRAÇÃO DA SEÇÃO AUTOMAÇÃO ---
        a_data = data.get('automacao', {})

        # Tratamento para account_id (String ou Lista)
        raw_account_id = a_data.get('account_id')
        if raw_account_id is None:
            errors.append("[automacao] Campo obrigatório ausente: 'account_id'")
            account_id = ""
        else:
            account_id = [str(i) for i in raw_account_id] if isinstance(raw_account_id, list) else str(
                raw_account_id)

        # Demais campos obrigatórios
        base_uri = req(a_data, 'base_uri', "automacao")
        auth_url = req(a_data, 'auth_url', 'automacao')
        interval_min = req_int(a_data, 'intervalo_minutos', 'automacao')
        full_load = a_data.get('full_load', False)
        hora_finalizacao = str(a_data.get('hora_finalizacao', "23:00"))
        default_lookback = str(a_data.get('default_lookback_date', '01/01/2000'))
        token_expiration_seconds = req_int(a_data, 'token_expiration_seconds', 'automacao', 600)
        grace_period_seconds = req_int(a_data, 'grace_period_seconds', 'automacao', 60)
        max_retries = req_int(a_data, 'max_retries', 'automacao', 3)
        retry_delay = req_int(a_data, 'retry_delay', 'automacao', 5)
        retry_backoff = req_int(a_data, 'retry_backoff', 'automacao', 2)

        if errors:
            raise ValueError("Violações de Contrato no YAML:\n" + "\n".join([f" - {e}" for e in errors]))

        return cls(
            api_credentials=api_creds,
            db_credentials=db_creds,
            etl_mapping=etl_rules,
            envelope_filters=EnvelopeFilters(data=data.get('envelope_filters', {})),
            user_filters=UserFilters(data=data.get('user_filters', {})),
            account_id=account_id,
            base_uri=base_uri,
            auth_url=auth_url,
            default_lookback=default_lookback,
            interval_min=interval_min,
            full_load=full_load,
            hora_finalizacao=hora_finalizacao,
            token_expiration_seconds=token_expiration_seconds,
            grace_period_seconds=grace_period_seconds,
            _source_file=abs_path,
            max_retries = max_retries,
            retry_delay = retry_delay,
            retry_backoff = retry_backoff
        )

    def get_audit_dict(self) -> dict:
        # Gera um dicionário para logar as configurações carregadas sem expor segredos
        return {
            "1. api_credentials": self.api_credentials,
            "2. db_credentials": self.db_credentials,
            "3. automacao": {
                "account_id": self.account_id,
                "base_uri": self.base_uri,
                "auth_url": self.auth_url,
                "full_load": self.full_load,
                "intervalo_minutos": self.interval_min,
                "hora_finalizacao": self.hora_finalizacao,
                "default_lookback_date": self.default_lookback,
                "token_expiration_seconds": self.token_expiration_seconds,
                "grace_period_seconds": self.grace_period_seconds,
                "max_retries": self.max_retries,
                "retry_delay": self.retry_delay,
                "retry_backoff": self.retry_backoff
            },
            "4. envelope_filters": self.envelope_filters.data,
            "5. user_filters": self.user_filters.data,
            "6. ETL": self.etl_mapping
        }

    def _mask_secret(self, value: str) -> str:
        # Mascara strings de conexão que contenham padrões de senha
        if not value: return ""
        if any(x in value for x in ["Password", "PWD", "Uid"]):
            return "****** (Oculto)"
        return value