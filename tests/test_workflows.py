from datetime import datetime
from types import SimpleNamespace

import pytest

from src import workflows
from src.config import ETLContext, EnvelopeFilters, UserFilters
from src.state_manager import StateManager


class FakeDB:
    writes = []

    def __init__(self, db_creds):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def bulk_upsert_insert(self, table_name, data, dw, schema, truncate=False):
        FakeDB.writes.append((table_name, [r["CD_ENVELOPE"] for r in data], truncate))


def paged_api(pages_by_account, fail_accounts=()):
    """Simula a paginação da DocuSign: cada página devolve (itens, nextUri)."""
    def list_envelopes(base_uri, account_id, nextUri=True, params=None):
        if account_id in fail_accounts:
            return None  # o que o execution_watcher devolve numa falha
        pages = pages_by_account[account_id]
        idx = 0 if nextUri is True else int(nextUri)
        nxt = str(idx + 1) if idx + 1 < len(pages) else False
        return [{"envelopeId": e} for e in pages[idx]], nxt

    def list_users(base_uri, account_id, nextUri=True, params=None):
        if account_id in fail_accounts:
            return None
        return [], False
    return list_users, list_envelopes


@pytest.fixture
def config():
    FakeDB.writes = []
    return SimpleNamespace(
        base_uri="https://x", default_lookback="01/01/2000", db_credentials={},
        user_filters=UserFilters(), envelope_filters=EnvelopeFilters(),
        etl_mapping={"FT": ETLContext(dw="DW", schema="dbo", steps=[
            {"from": "envelopes", "select": {"CD_ENVELOPE varchar(50)": "envelopeId"}}])},
    )


def install(monkeypatch, api):
    list_users, list_envelopes = api
    monkeypatch.setattr(workflows, "list_users", list_users)
    monkeypatch.setattr(workflows, "list_envelopes", list_envelopes)
    monkeypatch.setattr(workflows, "DatabaseManager", FakeDB)


def test_incremental_percorre_todas_as_paginas(monkeypatch, config, tmp_path):
    install(monkeypatch, paged_api({"A": [["E1", "E2"], ["E3"], ["E4"]]}))
    workflows.job_cycle(config, ["A"], StateManager(str(tmp_path / "s.json")))
    assert [w[1] for w in FakeDB.writes] == [["E1", "E2"], ["E3"], ["E4"]]
    assert all(w[2] is False for w in FakeDB.writes)


def test_marca_dagua_e_o_inicio_e_falha_nao_avanca_conta(monkeypatch, config, tmp_path):
    install(monkeypatch, paged_api({"A": [["E1"]]}, fail_accounts={"B"}))
    sm = StateManager(str(tmp_path / "s.json"))
    sm.update_last_run("B", datetime(2025, 12, 1, 8, 0))

    antes = datetime.now()
    workflows.job_cycle(config, ["A", "B"], sm)

    assert datetime.fromisoformat(sm.get_last_run("A")) <= datetime.now()
    assert datetime.fromisoformat(sm.get_last_run("A")) >= antes
    assert sm.get_last_run("B") == "2025-12-01T08:00:00"


def test_full_load_trunca_so_no_primeiro_lote(monkeypatch, config, tmp_path):
    install(monkeypatch, paged_api({"A": [["E1"], ["E2"]], "B": [["E3"]]}))
    workflows.job_full_load(config, ["A", "B"], StateManager(str(tmp_path / "s.json")))
    assert FakeDB.writes == [("FT", ["E1"], True), ("FT", ["E2"], False), ("FT", ["E3"], False)]


def test_full_load_aborta_se_api_falha(monkeypatch, config, tmp_path):
    install(monkeypatch, paged_api({}, fail_accounts={"A"}))
    with pytest.raises(workflows.CollectionError):
        workflows.job_full_load(config, ["A"], StateManager(str(tmp_path / "s.json")))
