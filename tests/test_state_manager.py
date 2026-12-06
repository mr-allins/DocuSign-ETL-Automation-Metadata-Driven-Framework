import json
from datetime import datetime

from src.state_manager import StateManager


def test_marca_por_conta(tmp_path):
    path = tmp_path / "state.json"
    sm = StateManager(str(path))
    sm.update_last_run("A", datetime(2025, 12, 1, 10, 0))
    sm2 = StateManager(str(path))
    assert sm2.get_last_run("A") == "2025-12-01T10:00:00"
    assert sm2.get_last_run("B") != "2025-12-01T10:00:00"


def test_compatibilidade_com_state_antigo(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"last_run": "2025-11-30T08:00:00", "boot_count": 7}))
    sm = StateManager(str(path))
    assert sm.get_last_run("A") == "2025-11-30T08:00:00"
    assert sm.increment_boot() == 8


def test_arquivo_corrompido_vira_estado_vazio(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{quebrado")
    assert StateManager(str(path)).increment_boot() == 1
