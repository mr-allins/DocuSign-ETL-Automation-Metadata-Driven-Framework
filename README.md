# DocuSign ETL Automation: Metadata-Driven Framework

Este sistema é uma solução robusta de **Extração, Transformação e Carga (ETL)** projetada para integrar dados da API do DocuSign a ambientes de Data Warehouse.

A arquitetura foi construída sob o princípio de não necessitar de manutenções em linhas de codigo: Para tal, o sistema foi desenvolvido com o intuito de ser agnóstico a mudanças de regras de negócio, permitindo que manutenções de parametros sejam feitas exclusivamente via configuração **YAML**.


## 🚀 Funcionamento da Engenharia

* **Metadata-Driven Design:** O motor de processamento interpreta o YAML para realizar seleções e gerar classes dinamicamente, gerando parametros que serão utilizados pelo sistema.
* **Arquitetura Funcional:** Grande parte do sistema é estruturado em arquitetura funcional, possibilitando a adição ou modificação de funções isoladas sem afetar o funcionamento do sistema, além de facilitar testes isolados e logs padronizados. 
* **Resiliência Nativa:** Implementação de decoradores para gestão de **Exponential Backoff**, revalidação de **Token** de acesso a **API**, tratamento de **Rate Limiting** (429) e falhas transientes de rede.
* **Integridade Transacional:** Uso de Context Managers para garantir a atomicidade das operações no banco de dados; o sistema realiza `rollback` automático em caso de falha em qualquer lote.

---

## 🛠️ Estrutura do Projeto

O sistema é modularizado para separar a infraestrutura da lógica de fluxo:

| Módulo               | Responsabilidade                                                         |
|:---------------------|:-------------------------------------------------------------------------|
| `main.py`            | Ponto de entrada e orquestrador do agendamento.                          |
| `src/workflows.py`   | Lógica de execução dos ciclos (Full e Incremental).                      |
| `src/json_filter.py` | Motor de processamento de caminhos e filtros dinâmicos.                  |
| `src/type_filter.py` | Modulo responsavel pela definição dos filtros dinamicos.                 |
| `src/docusign.py`    | Cliente de comunicação com a API REST DocuSign.                          |
| `src/auth.py`        | Provedor de identidade e gestão de tokens JWT.                           |
| `src/decorators.py`  | Decoradores responsaveis pelas funções automatizadas do sistema.         |
| `src/db.py`          | ANINHAMENTO de persistência e execução de Bulk Upserts.                  |
| `src/config.py`      | Validação de invariantes e tipagem das configurações.                    |
| `src/auth_loader.py` | Validação de invariantes e tipagem das configurações.                    |
| `src/logger.py`      | Gestão de logs com IDs de execução únicos.                               |
| `src/state.py`       | Persistência de estado entre ciclos de execução.                         |

---

## ⚙️ Configuração YAML

O comportamento do sistema é definido no `config_automacao.yaml`.

### 🔐 1. api_credentials
A categoria de api_credentials é formalizada pelo uso da chave `api_credentials` seguida por quatro chaves `module`, `method`, `params` e `return` onde return deve obrigatóriamente possuir as seguintes tres chaves `INTEGRATION_KEY`, `USER_ID`, `RSA_PRIVATE`:
```yaml
api_credentials:
  module: ""  # Caminho para o arquivo que contem seu script de coleta de credenciais
  method: "" # Nome da função que serám utilizada para retornar as credenciais
  params: # Dicionario  de parametros necessarios para a função em especifico
    param: "" # atributo: "valor"
    param2: ""
    param3: ""
  return: # A função especifica deve retornar uma classe contendo os atributos a seguir
    INTEGRATION_KEY: "" # Nome do atributo na classe de retorno correspondente ao valor de "INTEGRATION_KEY"
    USER_ID: "" # Nome do atributo na classe de retorno correspondente ao valor de "USER_ID"
    RSA_PRIVATE: "" # Nome do atributo na classe de retorno correspondente ao valor de "RSA_PRIVATE"
```

### 🔐 2. db_credentials
A categoria de db_credentials é formalizada pelo uso da chave `db_credentials` seguida por quatro chaves `module`, `method`, `params` e `return` onde return deve obrigatóriamente possuir a chave `CONNECTION_STRING`:
```yaml
api_credentials:
  module: ""  # Caminho para o arquivo que contem seu script de coleta de credenciais
  method: "" # Nome da função que serám utilizada para retornar as credenciais
  params: # Dicionario  de parametros necessarios para a função em especifico
    param: "" # atributo: "valor"
    param2: ""
    param3: ""
  return: # A função especifica deve retornar uma classe contendo o atributo a seguir
    CONNECTION_STRING: "" # Nome do atributo na classe de retorno correspondente ao valor de "CONNECTION_STRING"
```

### 🔧 3. Regras de negócio (automação)
A categoria de automação é formalizada pelo uso da chave `automacao` e ela é seguinte por uma vasta lista de chaves como a seguir:
```yaml
automacao:
  full_load: True # True ou False para decidir se o sistema irá truncar as tabelas e inserir todos os dados da API novamente
  account_id: ["", ""] # Lista de contas que o sistema deve coletar dados
  base_uri: "" # URL base dos requests da API
  auth_url: "" # URL para coleta do token de autenticação da API
  intervalo_minutos: 00 # Tempo de intervalo entre cada ciclo
  hora_finalizacao: "00:00" # Ultimo horario permitido para o sistema rodar um novo ciclo.
  default_lookback_date: "00/00/0000" # Data padrão para from_date quando não há última coleta no state.json
  token_expiration_seconds: 0 # Segundos de validade do token
  grace_period_seconds: 0 # Período de segurança antes de expirar o token
  max_retries: 0 # Quantidade de novas tentativas por falha
  retry_delay: 0 # Delay inicial (em segundos)
  retry_backoff: 0 # Fator exponencial (>1) para aumentar o delay a cada falha
```

### 3.1 Retries com backoff:
> **Fórmula do backoff exponencial**: 
> $$ x = d \cdot b^{m} $$
> **onde:** `max_retries = m`, `retry_delay = d`, `retry_backoff = b`.

### 🔎 4. Regras de Negócio (filtros de envelope)
A categoria de filtros de envelope é formalizada pelo uso da chave `envelope_filters` seguida por uma lista de `"atributo":` `"valor"`:
* A lista de filtros pode ser localizada em `https://developers.docusign.com/docs/esign-rest-api/reference/envelopes/envelopes/liststatuschanges/`
```yaml
envelope_filters:
  atributo: "valor"  # Caminho para o arquivo que contem seu script de coleta de credenciais
  atributo1: "valor1" # Nome da função que serám utilizada para retornar as credenciais
```

### 🔍 5. Regras de Negócio (filtros de usuario)


### 💾 6. ETL
A categoria ETL é formalizada pelo uso da chave `ETL` seguida por duas chaves `connection_string` e `driver`:
```yaml
database:
    connection_string: ""
    driver: ""
```

### 6.1 Exemplo acesso ao banco de dados:

```yaml
database:
    connection_string: ""
    driver: ""
```

### 6.2 Mapeamento de ETL:

#### Exemplo de Mapeamento de ETL:

```yaml
NOME_DA_TABELA:
  - from: "NOME_DO_ANINHAMENTO_JSON" # O uso de '- from' define o ANINHAMENTO no json que estará sendo observado pelo parsing
    select: # O uso de select define quais ETL ocorrem
      "NOME_DA_COLUNA TIPAGEM(QUANTIDADE)": "NOME_DO_ATRIBUTO_JSON"
      "NOME_DA_COLUNA2 TIPAGEM(QUANTIDADE)": "NOME_DO_ATRIBUTO_JSON2"
  - from: "NOME_DO_ANINHAMENTO_JSON2"
    select:
      "NOME_DA_COLUNA3 TIPAGEM(QUANTIDADE)": "NOME_DO_ATRIBUTO_JSON3"
```
#### Explicação de uso das aninhamentos no Mapeamento de ETL:
O uso dos aninhamentos serve definir de onde esta sendo retirado os atributos, é necessario navegar desdeo mais superficial até o mais profundo, seja por meio do from com 'aninhamento.aninhamento2' ou interno no atributo com 'aninhamento.atributo'.
```yaml
NOME_DA_TABELA: # Deve carregar somente o nome, sem schema ou DW.
  - from: "NOME_DO_ANINHAMENTO_JSON.NOME_DA_ANINHAMENTO_JSON2" # O alinhamento das aninhamentos é feito separado por '.'
    select: # O select pode incorporar mais de uma 'coluna tipagem: atributo' por vez
      "NOME_DA_COLUNA TIPAGEM(QUANTIDADE)": "NOME_DO_ATRIBUTO_JSON" 
  - from: "NOME_DA_ANINHAMENTO_JSON"
    select:
      "NOME_DA_COLUNA TIPAGEM(QUANTIDADE)": "NOME_DA_ANINHAMENTO_JSON2.NOME_DO_ATRIBUTO_JSON" # O atributo pode carregar aninhamentos proprias
```
#### Casos de usos especiais no Mapeamento de ETL:
* **Union**
O uso de union permite selecionar duas ou mais aninhamentos para a coleta sincronizada de dados, garantindo que sejam salvos em uma mesma linha achatada no DB.
```yaml
NOME_DA_TABELA:
  - from: "NOME_DO_ANINHAMENTO_JSON UNION NOME_DO_ANINHAMENTO_JSON2"
```
* **Where**
O uso de where permite selecionar um unico aninhamento especifico em uma lista de aninhamentos, por meio de um unico valor correspondente em um atributo especifico.
```yaml
NOME_DA_TABELA:
  - from: "NOME_DO_ANINHAMENTO_JSON"
    where: "NOME_DO_ATRIBUTO_JSON = 'valor'"
    select:
      "NOME_DA_COLUNA TIPAGEM(QUANTIDADE)": "NOME_DO_ATRIBUTO_JSON2"
```
#### Lista de Tipagens parao Mapeamento de ETL
**Existentes:** Existe uma lista de tipagens criadas para possibilitar o funcionamento do sistema, mas a criação ou modificação é posibilitada pela estrutura de codigos, em caso de modificações é recomendado atualizar esta parte do `README.md` e adicione ao `config.py` para evitar fail-fast.
```yaml
datetime: Retorna um YYYY-MM-DD hh:mm:ss
date: Retorna um YYYY-MM-DD 00:00:00
now: Retorna um YYYY-MM-DD hh:mm:ss com data e horario do parsing
varchar(n): Retorna um varchar com (n) caracteres
string(n): Mesmo que varchar(n)
char(n): Mesmo que varchar(n)
text(n): Mesmo que varchar(n)
int: Retorna um valor int
integer: Mesmo que int
decimal: Retorna um float
float: Mesmo que decimal
double: Mesmo que decimal
bool: Retorna True ou False
boolean: Mesmo que bool
simnao: Transforma True ou False em 'Sim' ou 'Não'
```
**Possibilidade de criar novos:**
É possivel criar novos tipos ou alterar os existentes acessando type_filter.py e gerando as seguintes modificações:

* **Criação da função**
```python
def _cast_nome_da_tipagem(value, dtype, dlen):
    """
    value: Valor recebido pelo atributo no json
    dtype: Definições especificas pela tipagem.
    dlen: Quantidade de caracteres maxima
    """
    return
```

* **Adição da função no mapa de tipagens**
```python
CAST_STRATEGIES = {
    'nome_da_tipagem': _cast_nome_da_tipagem,
    'nome_da_tipagem2': _cast_nome_da_tipagem2
}
```
* **Exemplo**
```python
def _cast_simnao(value, dtype, dlen):
    val_str = str(value).lower().strip()
    if val_str in ['true', '1', 'yes', 's', 'on', 'verdadeiro']: return "Sim"
    if val_str in ['false', '0', 'no', 'n', 'off', 'falso']: return "Não"
    return None

CAST_STRATEGIES = {
    'simnao': _cast_simnao,
}
```