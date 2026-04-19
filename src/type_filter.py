import re
from datetime import datetime, timedelta, timezone


def _cast_simnao(value, dtype, dlen):
    val_str = str(value).lower().strip()
    if val_str in ['true', '1', 'yes', 's', 'on', 'verdadeiro']: return "Sim"
    if val_str in ['false', '0', 'no', 'n', 'off', 'falso']: return "Não"
    return None


def _cast_datetime_now(value, dtype, dlen):
    fuso_brasil = timezone(timedelta(hours=-3))
    return datetime.now(fuso_brasil).strftime("%Y-%m-%d %H:%M:%S")


def _cast_datetime_or_date(value, dtype, dlen):
    val_str = str(value).strip()

    # Ajuste de Nanosegundos (DocuSign 7 digitos -> Python 6 digitos)
    if '.' in val_str:
        match = re.search(r"(\.\d+)(.*)", val_str)
        if match:
            fracao, resto = match.groups()
            if len(fracao) > 7:
                val_str = val_str.replace(fracao + resto, fracao[:7] + resto)

    # Padroniza UTC 'Z'
    if val_str.endswith('Z'):
        val_str = val_str.replace('Z', '+00:00')

    try:
        # Parse ISO
        dt_obj = datetime.fromisoformat(val_str)
    except ValueError:
        # Fallback Data Simples
        dt_obj = datetime.strptime(val_str, "%Y-%m-%d")
        dt_obj = dt_obj.replace(tzinfo=timezone.utc)

    # Conversão de Fuso (UTC-3)
    fuso_brasil = timezone(timedelta(hours=-3))
    dt_brasil = dt_obj.astimezone(fuso_brasil)

    # Formatação final
    if dtype == 'datetime':
        return dt_brasil.strftime("%Y-%m-%d %H:%M:%S")
    elif dtype == 'date':
        return dt_brasil.strftime("%Y-%m-%d 00:00:00")

    return None


def _cast_text(value, dtype, dlen):
    val_str = str(value)
    # Truncamento se dlen for definido
    if isinstance(dlen, int) and len(val_str) > dlen:
        return val_str[:dlen]
    return val_str


def _cast_int(value, dtype, dlen):
    return int(float(value))


def _cast_float(value, dtype, dlen):
    return float(value)


def _cast_bool(value, dtype, dlen):
    return str(value).lower() in ['true', '1', 'yes', 's']


# Dicionário que mapeia a string do YAML para a função correspondente
CAST_STRATEGIES = {
    'simnao': _cast_simnao,
    'ds_conta': _cast_conta_nome,
    'datetime': _cast_datetime_or_date,
    'date': _cast_datetime_or_date,
    'varchar': _cast_text,
    'string': _cast_text,
    'char': _cast_text,
    'text': _cast_text,
    'int': _cast_int,
    'integer': _cast_int,
    'decimal': _cast_float,
    'float': _cast_float,
    'double': _cast_float,
    'bool': _cast_bool,
    'boolean': _cast_bool,
    'now': _cast_datetime_now
}