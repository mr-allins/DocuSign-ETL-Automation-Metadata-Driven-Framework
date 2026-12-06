from src.type_filter import CAST_STRATEGIES


def cast(dtype, value, dlen=None):
    return CAST_STRATEGIES[dtype](value, dtype, dlen)


def test_datetime_utc_para_brasilia_com_7_digitos_de_fracao():
    assert cast("datetime", "2025-12-01T15:30:00.1234567Z") == "2025-12-01 12:30:00"


def test_date_zera_horario_no_fuso_de_brasilia():
    # 01:00 UTC ainda é dia anterior em Brasília
    assert cast("date", "2025-12-02T01:00:00Z") == "2025-12-01 00:00:00"


def test_simnao():
    assert cast("simnao", "true") == "Sim"
    assert cast("simnao", "False") == "Não"
    assert cast("simnao", "talvez") is None


def test_varchar_trunca_no_tamanho():
    assert cast("varchar", "abcdef", 3) == "abc"


def test_int_aceita_texto_decimal():
    assert cast("int", "42.0") == 42
