from src.config import ETLContext
from src.json_filter import parse_col_header, check_where_condition, run_etl


def test_parse_col_header():
    assert parse_col_header("NM_GRUPO varchar(100)") == ("NM_GRUPO", "varchar", 100)
    assert parse_col_header("ST_X SimNao") == ("ST_X", "simnao", None)
    assert parse_col_header("TP_X varchar(case)") == ("TP_X", "varchar", "case")


def test_where_operadores():
    item = {"name": "Agência", "n": "10", "status": "sent"}
    assert check_where_condition(item, "name = 'Agência'")
    assert not check_where_condition(item, "name != 'Agência'")
    assert check_where_condition(item, "n >= 10")
    assert not check_where_condition(item, "n > 10")
    assert check_where_condition(item, "status IN 'sent,completed'")
    assert not check_where_condition(item, "status IN 'voided'")


ENVELOPE = {
    "envelopeId": "E1",
    "status": "completed",
    "customFields": {"listCustomFields": [
        {"name": "Outro", "value": "x"},
        {"name": "Agência", "value": "0123"},
    ]},
    "recipients": {
        "signers": [{"recipientIdGuid": "R1", "name": "Ana"}],
        "carbonCopies": [{"recipientIdGuid": "R2", "name": "Bia"}],
    },
}


def test_union_achata_signers_e_carbon_copies():
    mapping = {"DEST": ETLContext(dw="DW", schema="dbo", steps=[
        {"from": "envelopes", "select": {"CD_ENVELOPE varchar(50)": "envelopeId"}},
        {"from": "envelopes.recipients.signers UNION envelopes.recipients.carbonCopies",
         "select": {"CD_DEST varchar(50)": "recipientIdGuid", "NM varchar(100)": "name"}},
    ])}
    rows = run_etl(mapping, {"users": []}, {"envelopes": [ENVELOPE]})["DEST"]
    assert rows == [
        {"CD_ENVELOPE": "E1", "CD_DEST": "R1", "NM": "Ana"},
        {"CD_ENVELOPE": "E1", "CD_DEST": "R2", "NM": "Bia"},
    ]


def test_where_seleciona_um_item_da_lista():
    mapping = {"FT": ETLContext(dw="DW", schema="dbo", steps=[
        {"from": "envelopes.customFields.listCustomFields", "where": "name = 'Agência'",
         "select": {"DS_AGENCIA varchar(5)": "value"}},
        {"from": "envelopes", "select": {"CD_ENVELOPE varchar(50)": "envelopeId"}},
    ])}
    rows = run_etl(mapping, {"users": []}, {"envelopes": [ENVELOPE]})["FT"]
    assert rows == [{"DS_AGENCIA": "0123", "CD_ENVELOPE": "E1"}]


def test_lista_vazia_nao_descarta_o_registro():
    env = {"envelopeId": "E2", "recipients": {}}
    mapping = {"DEST": ETLContext(dw="DW", schema="dbo", steps=[
        {"from": "envelopes", "select": {"CD_ENVELOPE varchar(50)": "envelopeId"}},
        {"from": "envelopes.recipients.signers", "select": {"CD_DEST varchar(50)": "recipientIdGuid"}},
    ])}
    rows = run_etl(mapping, {"users": []}, {"envelopes": [env]})["DEST"]
    assert rows == [{"CD_ENVELOPE": "E2", "CD_DEST": None}]


def test_usuario_explode_grupos_e_deduplica():
    user = {"userId": "U1", "groupList": [{"groupId": "G1"}, {"groupId": "G2"}]}
    mapping = {"GU": ETLContext(dw="DW", schema="dbo", steps=[
        {"from": "users", "select": {"CD_USUARIO varchar(50)": "userId",
                                      "CD_GRUPO varchar(20)": "groupList.groupId"}},
    ])}
    rows = run_etl(mapping, {"users": [user, user]}, {"envelopes": []})["GU"]
    assert rows == [{"CD_USUARIO": "U1", "CD_GRUPO": "G1"}, {"CD_USUARIO": "U1", "CD_GRUPO": "G2"}]


def test_case_mapeia_valores():
    mapping = {"FT": ETLContext(dw="DW", schema="dbo", steps=[
        {"from": "envelopes", "select": {"DS_SITUACAO varchar(case)": [
            {"from": "status"},
            {"when": "completed", "then": "Concluído"},
            {"else": "Em andamento"},
        ]}},
    ])}
    envs = [{"envelopeId": "E1", "status": "completed"}, {"envelopeId": "E2", "status": "sent"}]
    rows = run_etl(mapping, {"users": []}, {"envelopes": envs})["FT"]
    assert rows == [{"DS_SITUACAO": "Concluído"}, {"DS_SITUACAO": "Em andamento"}]
