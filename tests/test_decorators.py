import pytest
import requests

from src import decorators


def http_error(status):
    resp = requests.Response()
    resp.status_code = status
    return requests.HTTPError(response=resp)


@pytest.fixture(autouse=True)
def sem_espera(monkeypatch):
    sleeps = []
    monkeypatch.setattr(decorators.time, "sleep", lambda s: sleeps.append(s))
    return sleeps


def make(errors, result="ok"):
    calls = []

    @decorators.retry_on_failure
    def f():
        calls.append(1)
        if len(calls) <= len(errors):
            raise errors[len(calls) - 1]
        return result
    return f, calls


def test_erro_nao_transiente_nao_retenta(sem_espera):
    f, calls = make([http_error(401)])
    with pytest.raises(requests.HTTPError):
        f()
    assert len(calls) == 1
    assert sem_espera == []


def test_transiente_retenta_com_backoff(sem_espera):
    f, calls = make([http_error(429), http_error(503)])
    assert f() == "ok"
    assert len(calls) == 3
    assert sem_espera == [5, 10]


def test_esgota_tentativas_sem_dormir_depois_da_ultima(sem_espera):
    f, calls = make([http_error(500)] * 5)
    with pytest.raises(requests.HTTPError):
        f()
    assert len(calls) == 3
    assert sem_espera == [5, 10]


def test_watcher_transforma_falha_em_none():
    @decorators.execution_watcher
    def g(nextUri=True):
        raise RuntimeError("x")
    assert g() is None
