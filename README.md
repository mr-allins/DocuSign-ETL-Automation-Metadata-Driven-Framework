# DocuSign ETL Automation: Metadata-Driven Framework

ETL que leva os dados da API REST do DocuSign (envelopes, destinatários, usuários e grupos) para um
Data Warehouse SQL Server. Regras de negócio, mapeamento de colunas, filtros, credenciais e
agendamento ficam num arquivo **YAML**: mudar o que é coletado ou para onde vai não exige mexer no
código.

> Versão pública de um sistema que está em produção. Não contém dados, credenciais nem
> configurações da instituição. O histórico de commits ficou no repositório interno.

---

## 📌 Contexto e decisões

### O problema
Uma instituição financeira pública de médio porte precisava acompanhar os contratos assinados
pelo DocuSign: o que foi enviado, quem assinou, o que expirou e em qual agência. A unidade jurídica
e os analistas das agências dependiam disso com urgência.

A equipe de sistemas estava ocupada com outras tarefas, sem prazo para assumir o projeto. Na empresa, só uma pessoa programava em Python:
o autor deste projeto, então estagiário. A escolha era fazer ou o projeto não acontecer.

### As restrições
1. **Urgência:** precisava entrar em produção rápido.
2. **Continuidade:** um estagiário sai. O sistema tinha que sobreviver sem o autor.
3. **Quem mantém:** a manutenção ficaria com pessoas que não programam em Python.

### As decisões
| Decisão | Por quê | Custo aceito |
|:--|:--|:--|
| **Regras no YAML, não no código** | Coluna nova, filtro novo, tabela nova ou conta nova são mudanças de configuração. Quem mantém não precisa saber Python. | Escrever e manter o interpretador do YAML. |
| **Mapeamento próprio (`from` / `select` / `where` / `UNION` / `case`)** | O JSON do DocuSign é aninhado (envelope → destinatários → campos). A mini-linguagem descreve o achatamento numa sintaxe parecida com SQL, que o time de dados já conhece. | Uma sintaxe a mais para documentar (abaixo). |
| **Lógica em Python puro, sem framework de orquestração** | Airflow, dbt ou Singer exigiriam que a equipe aprendesse e operasse mais uma ferramenta. Quem conhece lógica de programação consegue ler funções pequenas e isoladas. | Retry, agendamento e estado implementados à mão. |
| **Contratos que falham no início (fail-fast)** | YAML errado, credencial inválida ou banco fora do ar param o serviço na subida, com a lista de tudo o que está errado, e não no meio de uma carga. | Validação mais longa no `config.py`. |
| **Credenciais por contrato** | O YAML aponta um módulo e uma função que devolvem as credenciais (Vault, variável de ambiente, o que a infraestrutura usar). Trocar o cofre não muda o ETL. | Uma indireção a mais. |
| **Upsert com MERGE automático** | O sistema lê a chave primária da tabela de destino e decide entre MERGE e INSERT. Rodar de novo a mesma janela não duplica nada. | Consulta ao catálogo (`sys.*`) a cada lote. |

### O resultado
O sistema hoje alimenta toda a base de acompanhamento de dados contratuais da instituição, usada
pela unidade jurídica e pelas agências.

### Integração com o tratamento de erros (fora deste repositório)
Na produção, o ETL é uma das peças:
- **Erros de inserção e de MERGE** (registro com chave nula, tipo incompatível, violação no banco)
  não derrubam o lote. Vão para o log com o registro completo.
- **Um sistema à parte** lê esse log, trata os dados, avisa o analista responsável e faz a
  **inserção sob supervisão**.
- Por isso `db.py` registra a falha e segue, em vez de abortar a carga.
- Melhorias feitas depois na versão de produção também não estão aqui.

---

## 🚀 Funcionamento

```mermaid
flowchart LR
    Y[config.yaml] --> C[config.py<br/>validação fail-fast]
    C --> M[main.py<br/>agendamento]
    M --> W[workflows.py<br/>full / incremental]
    W -->|página por página| D[docusign.py<br/>API REST + JWT]
    D --> J[json_filter.py<br/>mapeamento YAML]
    J --> B[db.py<br/>MERGE / INSERT]
    B --> DW[(Data Warehouse)]
    B -.erros.-> L[log] -.-> S[tratamento supervisionado]
    W --> E[state.json<br/>marca d'água por conta]
```

- **Carga completa (`full_load: True`):** trunca as tabelas no primeiro lote e recoleta tudo desde
  `default_lookback_date`.
- **Ciclo incremental:** a cada `intervalo_minutos`, coleta o que mudou desde a última coleta de cada
  conta e encerra antes de `hora_finalizacao`.
- **Paginação:** percorre todas as páginas da API, uma página por vez (memória controlada). Cada
  página é uma transação; se a gravação falha, aquela página sofre `rollback`.
- **Marca d'água:** fica salva por conta e corresponde ao horário de **início** da coleta. Assim, o
  que muda durante a coleta entra no ciclo seguinte. Se uma conta falha, a marca dela não avança e a
  mesma janela é recoletada; as outras contas seguem normalmente.
- **Resiliência:**
  - token JWT renovado antes de expirar;
  - backoff exponencial só para erros transitórios (rede, 429, 5xx);
  - erros definitivos (400, 401, 404) desistem na hora.
- **Logs:**
  - cada inicialização recebe um ID (`Boot-N`) que aparece em todas as linhas;
  - a escrita no arquivo usa uma fila e uma thread própria;
  - se o arquivo travar (antivírus, permissão), o log continua em outro arquivo.

---

## 🛠️ Estrutura do Projeto

| Módulo                  | Responsabilidade                                                    |
|:------------------------|:--------------------------------------------------------------------|
| `main.py`               | Ponto de entrada: sanity checks, primeiro ciclo e agendamento.      |
| `src/workflows.py`      | Ciclos full e incremental, paginação e marca d'água.                |
| `src/json_filter.py`    | Motor do mapeamento: caminhos, `UNION`, `WHERE`, `case`, explosão de listas. |
| `src/type_filter.py`    | Estratégias de conversão de tipo (`CAST_STRATEGIES`).               |
| `src/docusign.py`       | Cliente da API REST do DocuSign.                                    |
| `src/auth.py`           | Token JWT (RS256) e renovação automática.                           |
| `src/auth_loader.py`    | Carga dinâmica do módulo de credenciais e validação do contrato.    |
| `src/decorators.py`     | Retry com backoff, monitoramento de execução e autenticação.        |
| `src/db.py`             | Transação por lote e upsert (MERGE ou INSERT conforme a PK).        |
| `src/config.py`         | Leitura e validação do YAML.                                        |
| `src/logger.py`         | Logs com ID de execução e escrita resiliente.                       |
| `src/state_manager.py`  | Estado entre execuções (`state.json`).                              |
| `tests/`                | Testes automatizados (pytest).                                      |

---

## ▶️ Como rodar

```bash
pip install -r requirements.txt
python main.py
```

- O serviço lê `config.yaml` na pasta atual e grava `state.json` ao lado.
- O log vai para `logs/app.log`. Para mudar, defina a variável de ambiente `DOCUSIGN_LOG_FILE`.
- Testes:

```bash
pip install -r requirements-dev.txt
pytest
```

---

## ⚙️ Configuração YAML

O comportamento do sistema é definido no `config.yaml`. Um exemplo completo está no próprio arquivo.

### 🔐 1. api_credentials
Quatro chaves: `module`, `method`, `params` e `return`. O `return` precisa mapear `INTEGRATION_KEY`,
`USER_ID` e `RSA_PRIVATE`:
```yaml
api_credentials:
  module: ""   # Caminho do script que coleta as credenciais
  method: ""   # Função desse script que devolve as credenciais
  params:      # Parâmetros passados para a função
    param: ""
  return:      # A função devolve um objeto com estes atributos
    INTEGRATION_KEY: ""  # Nome do atributo que contém a Integration Key
    USER_ID: ""          # Nome do atributo que contém o User ID
    RSA_PRIVATE: ""      # Nome do atributo que contém a chave RSA privada
```

### 🔐 2. db_credentials
Mesmo formato. O `return` precisa mapear `CONNECTION_STRING`:
```yaml
db_credentials:
  module: ""
  method: ""
  params:
    param: ""
  return:
    CONNECTION_STRING: ""  # Nome do atributo que contém a connection string (SecretStr)
```

### 🔧 3. automacao
```yaml
automacao:
  full_load: True                     # True: trunca as tabelas e recoleta tudo na subida
  account_id: ["", ""]                # Uma ou mais contas DocuSign
  base_uri: ""                        # URL base da API
  auth_url: ""                        # URL do servidor de autenticação
  intervalo_minutos: 5                # Intervalo entre ciclos (> 0)
  hora_finalizacao: "21:00"           # HH:MM; não inicia ciclo que terminaria depois disso
  default_lookback_date: "01/01/2000" # Data inicial da carga completa e da primeira coleta
  token_expiration_seconds: 660       # Validade do token
  grace_period_seconds: 10            # Renova o token este tanto antes de expirar
  max_retries: 3                      # Tentativas por chamada
  retry_delay: 5                      # Espera inicial (segundos)
  retry_backoff: 2                    # Multiplicador da espera a cada falha
```

#### Retries com backoff
Espera antes da tentativa *n* (a partir da 2ª): $d \cdot b^{\,n-2}$, com `retry_delay = d` e
`retry_backoff = b`, até `max_retries` tentativas. Só erros transitórios (rede, 429, 5xx) são
retentados.

### 🔎 4. envelope_filters
Pares `"atributo": "valor"` repassados à API.
[Lista de filtros](https://developers.docusign.com/docs/esign-rest-api/reference/envelopes/envelopes/liststatuschanges/).
```yaml
envelope_filters:
  "include": "recipients, custom_fields"
  "order_by": "status_changed"
  "count": 1000
```
O `from_date` é preenchido pelo sistema (marca d'água ou `default_lookback_date`).

### 🔍 5. user_filters
Pares `"atributo": "valor"` repassados à listagem de usuários.
[Lista de filtros](https://developers.docusign.com/docs/esign-rest-api/reference/users/users/list/).
```yaml
user_filters:
  additional_info: "true"
```
No ciclo incremental, o sistema preenche `last_modified_since`.

### 💾 6. ETL
Cada chave sob `ETL` é uma tabela de destino, com o banco (`dw`), o `schema` e os passos (`steps`)
que dizem como achatar o JSON:
```yaml
ETL:
  NOME_DA_TABELA:          # Só o nome, sem schema ou banco
    dw: "NOME_DO_BANCO"
    schema: "dbo"
    steps:
      - from: "envelopes"
        select:
          "NOME_DA_COLUNA TIPO(TAMANHO)": "atributoJson"
```

#### Passos e caminhos
- `from` define em que ponto do JSON o passo está. Os níveis são separados por `.`
  (`envelopes.recipients.signers`).
- O valor de cada coluna em `select` é um caminho relativo a esse ponto e também pode descer níveis
  (`sender.userId`).
- Se o caminho for uma lista, cada item gera uma linha.
- Passos seguintes herdam as colunas dos anteriores.
- Uma lista vazia não descarta o registro: as colunas daquele passo ficam nulas.

```yaml
DM_DOCUSIGN_DESTINATARIO_ENVELOPE:
  dw: "DW_DOCUSIGN"
  schema: "dbo"
  steps:
    - from: "envelopes"
      select:
        "CD_ENVELOPE varchar(50)": "envelopeId"
    - from: "envelopes.recipients.signers UNION envelopes.recipients.carbonCopies"
      select:
        "CD_DESTINATARIO_ENVELOPE varchar(50)": "recipientIdGuid"
        "NM_DESTINATARIO varchar(100)": "name"
```

#### UNION
Junta duas ou mais listas no mesmo passo. Os itens de todas viram linhas da mesma tabela:
```yaml
- from: "envelopes.recipients.signers UNION envelopes.recipients.carbonCopies"
```

#### WHERE
Filtra os itens de uma lista. Operadores: `=`, `!=`, `>`, `<`, `>=`, `<=` e `IN`. A comparação é
numérica quando os dois lados são números; senão, compara texto.
```yaml
- from: "envelopes.customFields.listCustomFields"
  where: "name = 'Agência'"
  select:
    "DS_AGENCIA varchar(5)": "value"
```
```yaml
where: "status IN 'sent,completed,delivered'"
```

#### CASE
Mapeia valores. Use `(case)` no lugar do tamanho e uma lista com `from`, `when`/`then` e `else`:
```yaml
"DS_SITUACAO varchar(case)":
  - from: "status"
  - when: "completed"
    then: "Concluído"
  - when: "voided"
    then: "Cancelado"
  - else: "Em andamento"
```

#### Tipos
```yaml
datetime:   YYYY-MM-DD hh:mm:ss, convertido de UTC para Brasília (UTC-3)
date:       YYYY-MM-DD 00:00:00, no fuso de Brasília
now:        data e hora do processamento (ignora o atributo)
varchar(n): texto truncado em n caracteres (string, char e text são sinônimos)
int:        inteiro (integer é sinônimo)
decimal:    número real (float e double são sinônimos)
bool:       True ou False (boolean é sinônimo)
simnao:     'Sim' ou 'Não'
```
Valor que não converte vira `NULL`.

#### Criando um tipo novo
Crie a função em `src/type_filter.py` e registre-a em `CAST_STRATEGIES`:
```python
def _cast_nome_do_tipo(value, dtype, dlen):
    """
    value: valor do atributo no JSON
    dtype: nome do tipo usado no YAML
    dlen:  tamanho entre parênteses, se houver
    """
    return value

CAST_STRATEGIES = {
    'nome_do_tipo': _cast_nome_do_tipo,
}
```
Depois, acrescente o tipo em `ALLOWED_TYPES` (`src/config.py`) e na lista acima.
