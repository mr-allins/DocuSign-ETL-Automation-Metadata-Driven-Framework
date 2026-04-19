import logging
from typing import List, Dict, Any
from sqlalchemy import create_engine, text

logger = logging.getLogger("DatabaseManager")


class DatabaseManager:
    def __init__(self, db_creds: Dict[str, Any]):
        """
        Ajuste 1: agora a connection string vem de db_creds:
        - db_creds["instance"] possui um atributo cujo nome está em db_creds["return_map"]["CONNECTION_STRING"]
        - getattr(instance, <nome>).get_secret_value() retorna a connection string (ODBC ou URL mssql+pyodbc)
        """
        instancia = db_creds.get("instance")
        mapa = db_creds.get("return_map")

        try:
            attr_conn = getattr(instancia, mapa["CONNECTION_STRING"])
            self.connection_string = attr_conn.get_secret_value()
        except Exception as e:
            logger.error(f"Contrato DB violado: Não foi possível obter a string de conexão. Erro: {e}")
            raise RuntimeError("Falha ao inicializar DatabaseManager via contrato dinâmico.")

        self._engine = None
        self._conn = None
        self._trans = None

    def __enter__(self):
        """
        3. Abre a conexão e inicia a transação.
        Executado automaticamente no inicio do 'with'.
        (Mantido: fast_executemany=True; apenas mudamos a origem da connection string)
        """
        try:
            # fast_executemany=True é vital para performance em SQL Server
            self._engine = create_engine(self.connection_string, fast_executemany=True)
            self._conn = self._engine.connect()
            self._trans = self._conn.begin()  # Inicia Transação
            return self
        except Exception as e:
            logger.error(f"Erro ao conectar no banco: {e}")
            raise

    def __exit__(self, exc_type, exc_val, exc_tb):
        """
        3. Fecha a conexão e decide Commit ou Rollback.
        Executado automaticamente no fim do 'with'.
        (Sem alterações)
        """
        if self._conn:
            if exc_type:
                # Se houve erro no código dentro do 'with', desfaz tudo
                self._trans.rollback()
                logger.warning(f"Rollback executado devido a erro: {exc_val}")
            else:
                # Se tudo correu bem, salva no banco
                self._trans.commit()

            self._conn.close()
            self._engine.dispose()  # Limpa recursos

    def bulk_upsert_insert(
        self,
        table_name: str,
        data: List[Dict[str, Any]],
        dw: str,               # Ajuste 2: adicionar DW (database alvo)
        schema: str,           # Ajuste 2: adicionar schema (schema alvo)
        truncate: bool = False
    ) -> None:
        """
        Insere dados em lote na tabela especificada.
        Se houver PK, usa MERGE (Upsert). Se não houver PK, usa INSERT simples.
        Loga e remove individualmente registros com PK nula.

        Ajuste 2: agora aceita `dw` e `schema` e usa nome 3-part em TRUNCATE/MERGE/INSERT
        """
        # Monta o nome 3-part para todas as operações
        schema = schema or "dbo"
        full_path = f"[{dw}].[{schema}].[{table_name}]"

        if truncate:
            # TRUNCATE agora qualificado com DW e schema
            query_truncate = text(f"TRUNCATE TABLE {full_path};")
            self._conn.execute(query_truncate)
            logger.info(f"Tabela '{full_path}': Truncada com sucesso.")

        if not data:
            return

        # 1. Coleta PKs para decidir a estratégia
        # Alterado para permitir atuação no DW correto.
        # Usa sys.* qualificado pelo database para garantir que a PK venha do DW/schema alvo.
        pk_query = text(f"""
            SELECT c.name AS COLUMN_NAME
            FROM [{dw}].sys.key_constraints kc
            JOIN [{dw}].sys.tables t   ON kc.parent_object_id = t.object_id
            JOIN [{dw}].sys.schemas s  ON s.schema_id = t.schema_id
            JOIN [{dw}].sys.index_columns ic
                 ON ic.object_id = t.object_id AND ic.index_id = kc.unique_index_id
            JOIN [{dw}].sys.columns c  ON c.object_id = t.object_id AND c.column_id = ic.column_id
            WHERE kc.type = 'PK'
              AND t.name = :table
              AND s.name = :schema
            ORDER BY ic.key_ordinal;
        """)
        pk_rows = self._conn.execute(pk_query, {"table": table_name, "schema": schema}).fetchall()
        pk_cols = [row[0] for row in pk_rows]

        # 2. FILTRO DE INTEGRIDADE: Identifica e loga quem tem PK Nula
        if pk_cols:
            valid_data = []
            for row in data:
                # Verifica se alguma coluna chave é None
                if any(row.get(pk) is None for pk in pk_cols):
                    logger.warning(f"Registro descartado na tabela '{full_path}' (PK NULA): {row}")
                else:
                    valid_data.append(row)

            data = valid_data  # Atualiza a lista apenas com os válidos

            if not data:
                return  # Se sobrou nada, sai.

        keys = list(data[0].keys())
        cols_sql = ", ".join([f"[{k}]" for k in keys])
        vals_sql = ", ".join([f":{k}" for k in keys])

        if pk_cols:
            # ESTRATÉGIA: MERGE (Tem PK, evita duplicatas) — agora usando full_path
            on_clause = " AND ".join([f"Target.[{k}] = Source.[{k}]" for k in pk_cols])
            upd_sql = ", ".join([f"Target.[{k}] = Source.[{k}]" for k in keys if k not in pk_cols])
            src_vals = ", ".join([f"Source.[{k}]" for k in keys])

            query = text(f"""
                MERGE INTO {full_path} AS Target
                USING (VALUES ({vals_sql})) AS Source ({cols_sql})
                ON {on_clause}
                WHEN MATCHED THEN
                    UPDATE SET {upd_sql}
                WHEN NOT MATCHED THEN
                    INSERT ({cols_sql}) VALUES ({src_vals});
            """)
        else:
            # ESTRATÉGIA: INSERT SIMPLES (Não tem PK, insere tudo) — agora usando full_path
            query = text(f"INSERT INTO {full_path} ({cols_sql}) VALUES ({vals_sql})")

        try:
            self._conn.execute(query, data)
            inseridos = len(data)
            logger.info(f"Tabela '{full_path}': {inseridos} linhas processadas.")
        except Exception as e:
            logger.error(f"Erro ao inserir na tabela {full_path}: {e}")