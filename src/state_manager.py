import os
import json
import logging
from datetime import datetime, timedelta
from typing import Optional

logger = logging.getLogger("StateManager")


class StateManager:
    """
    Persiste entre execuções:
      - boot_count: identificador sequencial de cada inicialização (usado nos logs).
      - accounts: marca d'água (início da última coleta bem-sucedida) por conta.

    A marca d'água é o horário de INÍCIO da coleta, não do fim: o que for alterado na API
    durante a coleta entra na janela do ciclo seguinte em vez de se perder.
    Cada conta tem a sua, para que a falha de uma não faça a outra pular dados.
    """

    def __init__(self, file_path: str):
        self.file_path = file_path
        self._state = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.file_path):
            try:
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (OSError, json.JSONDecodeError) as e:
                logger.warning(f"state.json ilegível ({e}); iniciando estado vazio.")
        return {"boot_count": 0, "accounts": {}}

    def _save(self) -> None:
        # Grava num temporário e troca, para não corromper o estado se o processo cair no meio
        tmp = f"{self.file_path}.tmp"
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self._state, f, indent=2)
        os.replace(tmp, self.file_path)

    def increment_boot(self) -> int:
        self._state["boot_count"] = self._state.get("boot_count", 0) + 1
        self._save()
        return self._state["boot_count"]

    def get_last_run(self, account_id: Optional[str] = None, default_days_ago: int = 1,
                     formatted: bool = False) -> str:
        val = self._state.get("accounts", {}).get(account_id) if account_id else None
        if not val:
            # Compatibilidade com o state.json antigo (uma marca única para todas as contas)
            val = self._state.get("last_run")
        if not val:
            val = (datetime.now() - timedelta(days=default_days_ago)).isoformat()

        if formatted:
            return datetime.fromisoformat(val).strftime("%d/%m/%Y %H:%M:%S")
        return val

    def update_last_run(self, account_id: str, started_at: datetime) -> None:
        self._state.setdefault("accounts", {})[account_id] = started_at.isoformat()
        self._save()
