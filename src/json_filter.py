import logging

from .type_filter import CAST_STRATEGIES

logger = logging.getLogger("JsonFilter")

def parse_col_header(key_str):
    col_name, type_def = key_str.split(' ', 1)
    col_name = col_name.strip()
    type_def = type_def.strip().lower()

    special_inst = None

    if '(' in type_def:
        parts = type_def.split('(')
        base_type = parts[0]
        content = parts[1].replace(')', '').strip()

        if content == 'case':
            special_inst = 'case'
        else:
            try:
                special_inst = int(content)
            except:
                special_inst = None  # Se falhar, segue sem tamanho
    else:
        base_type = type_def

    return col_name, base_type, special_inst


def get_nested_value(data, path):
    if not path: return data
    if data is None: return None

    current = data
    try:
        parts = path.split('.')
        for i, key in enumerate(parts):
            if isinstance(current, list):
                remaining_path = ".".join(parts[i:])
                return [get_nested_value(item, remaining_path) for item in current]
            if isinstance(current, dict) and key in current:
                current = current[key]
            else:
                return None
        return current
    except:
        return None


# --- 2. Lógica do WHERE (TURBINADA) ---

def check_where_condition(item, where_clause):
    """
    Valida condições do YAML com suporte a operadores lógicos.
    Suporta: =, !=, >=, <=, >, <, IN
    """
    if not where_clause:
        return True

        # Normaliza a string (remove espaços extras internos que atrapalham o split)
    clause = where_clause.strip()

    # --- 1. Operador IN (Lista) ---
    # Sintaxe: status IN 'sent,completed,delivered'
    if " IN " in clause:
        key, values_str = clause.split(" IN ", 1)
        key = key.strip()

        # Limpa aspas da lista e quebra por vírgula
        values_str = values_str.strip().strip("'").strip('"')
        target_list = [v.strip() for v in values_str.split(',')]

        actual_val = str(get_nested_value(item, key)).strip()
        return actual_val in target_list

    # --- 2. Operadores de Comparação ---
    # A ordem importa! Checar compostos (>=) antes de simples (>)
    operators = [
        ('!=', lambda x, y: x != y),
        ('>=', lambda x, y: x >= y),
        ('<=', lambda x, y: x <= y),
        ('=', lambda x, y: x == y),
        ('>', lambda x, y: x > y),
        ('<', lambda x, y: x < y)
    ]

    for symbol, op_func in operators:
        if symbol in clause:
            key, target_raw = clause.split(symbol, 1)
            key = key.strip()
            target_val = target_raw.strip().strip("'").strip('"')

            # Busca valor no JSON
            actual_raw = get_nested_value(item, key)
            if actual_raw is None: return False  # Se não existe, falha na comparação

            # Tenta comparação numérica (se ambos forem números)
            try:
                num_actual = float(actual_raw)
                num_target = float(target_val)
                return op_func(num_actual, num_target)
            except ValueError:
                # Fallback para comparação de String
                return op_func(str(actual_raw).strip(), target_val)

    # Se não achou nenhum operador conhecido, retorna True (ou False, dependendo da sua rigidez)
    return True


# --- 3. Casting e Case ---

def apply_casting(value, dtype, dlen):
    if value is None: return None
    if isinstance(value, list):
        return [apply_casting(v, dtype, dlen) for v in value]
    if isinstance(value, str) and not value.strip(): return None

    strategy_func = CAST_STRATEGIES.get(dtype)

    if strategy_func:
        try:
            return strategy_func(value, dtype, dlen)
        except Exception:
            return None

    return value


def process_case_logic(target_item, case_list, output_dtype):
    source_path = None
    for item in case_list:
        if 'from' in item:
            source_path = item['from']
            break

    # Se não tiver from definido, tenta pegar do próprio item (root)
    # ou retorna None se não for possível.
    raw_val = str(get_nested_value(target_item, source_path) if source_path else "").strip()

    final_result = None
    found_match = False

    for item in case_list:
        if 'from' in item: continue

        if 'when' in item:
            if str(item['when']) == raw_val:
                found_match = True
                for k, v in item.items():
                    if k.startswith('then'):
                        final_result = v
                        break
                break

    if not found_match:
        for item in case_list:
            if 'else' in item:
                final_result = item['else']
                break

    return apply_casting(final_result, output_dtype, None)


def resolve_from_path(current_context, root_object, path_str, root_type):
    if not path_str: return [current_context]

    prefix = root_type + "."
    paths = path_str.split(" UNION ")
    results = []

    for p in paths:
        p = p.strip()
        target = current_context

        if p.startswith(prefix):
            p = p[len(prefix):]
            target = root_object
        elif p == root_type:
            p = ""
            target = root_object

        val = get_nested_value(target, p)

        if isinstance(val, list):
            results.extend(val)
        elif val is not None:
            results.append(val)

    return results


# --- 4. Engine Principal ---

def process_single_item(item, table_steps, root_type):
    # Buffer inicial
    buffer = [{'data': {}, 'ctx': item, 'id': item.get('envelopeId', 'Unknown')}]

    final_rows = []  # Para rastrear quem chegou ao fim

    for step_idx, step in enumerate(table_steps):
        next_buffer = []
        from_path = step.get('from')
        where_clause = step.get('where')
        select_cols = step.get('select', {})

        for row in buffer:
            # 1. Busca os alvos (Explode/Unnest)
            targets = resolve_from_path(row['ctx'], item, from_path, root_type)

            # --- CORREÇÃO 1: Trata lista vazia como [None] para não matar o registro ---
            # Se targets for vazio, significa que o caminho não existe ou a lista está vazia.
            # Forçamos uma iteração com None para manter os dados anteriores vivos.
            if not targets:
                # Opcional: Logar apenas se quiser saber quem tinha lista vazia
                # print(f"[AVISO] Envelope {row['id']}: Caminho '{from_path}' vazio. Preenchendo com None.")
                targets = [None]

            # 2. Filtro WHERE
            # Se o target for None (fruto da correção acima), ignoramos o Where (ou assumimos True)
            valid_targets = []
            for t in targets:
                if t is None:
                    valid_targets.append(None)
                elif check_where_condition(t, where_clause):
                    valid_targets.append(t)
                else:
                    # --- CORREÇÃO 2: Justificativa de Descarte por Filtro ---
                    logger.info(
                        f"[JUSTIFICATIVA] Envelope {row['id']} descartado no passo {step_idx}. Motivo: WHERE '{where_clause}' falhou para o valor: {t}")

            # Se todos foram filtrados pelo WHERE, esse ramo morre aqui.
            if not valid_targets and targets:
                continue

            for target in valid_targets:
                base_data = row['data'].copy()
                item_rows = [base_data]

                for key_def, config_val in select_cols.items():
                    col_name, dtype, special_inst = parse_col_header(key_def)

                    new_item_rows = []
                    for r in item_rows:
                        final_val = None
                        if target is not None:
                            if special_inst == 'case' and isinstance(config_val, list):
                                final_val = process_case_logic(target, config_val, dtype)
                            elif isinstance(config_val, str):
                                raw_val = get_nested_value(target, config_val)
                                final_val = apply_casting(raw_val, dtype, special_inst)

                        if isinstance(final_val, list):
                            for v in final_val:
                                nr = r.copy()
                                nr[col_name] = v
                                new_item_rows.append(nr)
                        else:
                            r[col_name] = final_val
                            new_item_rows.append(r)
                    item_rows = new_item_rows

                for final_r in item_rows:
                    next_buffer.append({'data': final_r, 'ctx': target, 'id': row['id']})

        buffer = next_buffer

    return [b['data'] for b in buffer]


def normalize_dict(item: dict) -> tuple:
    """Normaliza um dicionário para comparação consistente."""
    normalized = []
    for k, v in sorted(item.items()):
        val = str(v).strip().lower() if v is not None else ''
        normalized.append((k, val))
    return tuple(normalized)


def deduplicate_list_of_dicts(data: list[dict]) -> list[dict]:
    """
    Remove duplicatas considerando normalização dos valores.
    """
    unique_items = set()
    deduplicated_data = []

    for item in data:
        normalized_tuple = normalize_dict(item)
        if normalized_tuple not in unique_items:
            unique_items.add(normalized_tuple)
            deduplicated_data.append(item)

    return deduplicated_data


def run_etl(etl_config, json_users, json_envelopes):
    """
    etl_config: Agora recebe o dicionário app_config.etl_mapping (do config.py)
    """
    database = {}

    # Inicializa o buffer de tabelas com base nas chaves do dicionário
    for table_name in etl_config:
        database[table_name] = []

    # --- PROCESSAMENTO DE ENVELOPES ---
    envs = json_envelopes.get('envelopes', []) if json_envelopes else []
    for env in envs:
        for table_name, context in etl_config.items():
            steps = context.steps  # Acessa os passos definidos no objeto ETLContext

            # Verifica se o primeiro passo pertence ao domínio de Envelopes
            first_path = steps[0].get('from', '') if steps else ''
            if 'envelopes' in first_path or first_path == 'sender':
                rows = process_single_item(env, steps, 'envelopes')
                database[table_name].extend(rows)

    # --- PROCESSAMENTO DE USUÁRIOS ---
    usrs = json_users.get('users', []) if json_users else []
    for usr in usrs:
        for table_name, context in etl_config.items():
            steps = context.steps

            # Verifica se o primeiro passo pertence ao domínio de Usuários
            first_path = steps[0].get('from', '') if steps else ''
            if 'users' in first_path or first_path == 'groupList':
                rows = process_single_item(usr, steps, 'users')
                database[table_name].extend(rows)

    # Dedupagem final por tabela
    for table_name in database:
        database[table_name] = deduplicate_list_of_dicts(database[table_name])

    return database
