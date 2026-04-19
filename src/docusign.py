from logging import Logger

import requests
from typing import List, Dict, Tuple
from .decorators import execution_watcher, auto_auth, retry_on_failure

@execution_watcher
@retry_on_failure
@auto_auth
def list_users(base_uri: str, account_id: str, nextUri: str|bool = True, token=None, **kwargs) -> Tuple:
    """
    Lista usuários da conta.
    """
    if nextUri == True:
        endpoint = f"{base_uri}/restapi/v2.1/accounts/{account_id}/users"
        headers = {"Authorization": f"Bearer {token}"}
        resp = requests.get(endpoint, headers=headers, params=kwargs.get("params", {}))
    else:
        endpoint = f"{base_uri}/restapi/v2.1/accounts/{account_id}{nextUri}"
        headers = {"Authorization": f"Bearer {token}"}
        resp = requests.get(endpoint, headers=headers)

    if resp.status_code == 400 and "INVALID_REQUEST_PARAMETER" in resp.text:
        raise ValueError(f"Erro na requisição: {resp.status_code} - {resp.text}")

    resp.raise_for_status()

    data = resp.json()
    nextUri = data.get("nextUri") or False
    return resp.json().get("users", []), nextUri


@execution_watcher
@retry_on_failure
@auto_auth
def list_envelopes(base_uri: str, account_id: str, nextUri: str|bool = True, token = None, **kwargs) -> Tuple:
    """
    Lista envelopes com filtros (datas, status).
    Trata o caso específico de 'Nenhum dado encontrado' (400) da DocuSign.
    """
    if nextUri == True:
        endpoint = f"{base_uri}/restapi/v2.1/accounts/{account_id}/envelopes"
        headers = {"Authorization": f"Bearer {token}"}
        resp = requests.get(endpoint, headers=headers, params=kwargs.get("params", {}))
    else:
        endpoint = f"{base_uri}/restapi/v2.1/{nextUri}"
        headers = {"Authorization": f"Bearer {token}"}
        resp = requests.get(endpoint, headers=headers)

    if resp.status_code == 400 and "INVALID_REQUEST_PARAMETER" in resp.text:
        raise ValueError(f"Erro na requisição: {resp.status_code} - {resp.text}")
    resp.raise_for_status()

    data = resp.json()
    nextUri = data.get("nextUri") or False
    print(data.get("totalSetSize"))
    return resp.json().get("envelopes", []), nextUri