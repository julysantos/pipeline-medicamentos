# pipeline-medicamentos

Pipeline de dados públicos de medicamentos no Databricks, com arquitetura medalhão. Baixa as bases da ANVISA, guarda cada versão dos arquivos e as transforma em tabelas Delta.

> **Projeto de estudo, em andamento.** A seção [Status](#status) separa o que já funciona do que ainda é plano.

## O problema

Para saber o preço máximo de um medicamento e se o registro dele está ativo, é preciso cruzar duas bases da ANVISA que não foram feitas para conversar:

- a lista de preços da **CMED**, com o código de barras, o código GGREM e os preços por alíquota de ICMS;
- a base de **registros**, com a situação de cada produto.

As duas são sobrescritas na fonte, sem histórico, e têm formatos diferentes. O objetivo é chegar a uma tabela de referência em que um código de barras leve ao produto, ao preço máximo e à situação do registro.

## Arquitetura

```mermaid
flowchart LR
    A[ANVISA<br/>CMED e registros] -->|bases.py| L[(Landing<br/>arquivos originais)]
    L --> B[(Bronze<br/>tudo como texto)]
    B --> S[(Silver<br/>tipos e qualidade)]
    S -.-> G[(Gold<br/>produto_referencia)]
```

Linha contínua: já rodou no Databricks. Linha tracejada: ainda não.

| Camada | Onde | O que guarda |
|---|---|---|
| Landing | Volume `medicamentos.landing.fontes` | Arquivos como chegam, numa pasta por data de download, e o manifesto |
| Bronze | `medicamentos.bronze` | Cópia fiel em Delta: colunas como texto, data de ingestão e arquivo de origem |
| Silver | `medicamentos.silver` | Preços numéricos, códigos de barras em linhas e checagens de qualidade |
| Gold | `medicamentos.gold` | Produto de referência por código de barras |

## Fontes

| Base | Tamanho | Formato | Cuidados |
|---|---|---|---|
| [Preços CMED](https://dados.anvisa.gov.br/dados/TA_PRECO_MEDICAMENTO.csv) | 17 MB, 26.635 linhas, 74 colunas | CSV com `;`, UTF-8 com BOM | Vírgula decimal, `*` no fim de alguns preços e quebras de linha dentro de campos |
| [Registros de medicamentos](https://dados.anvisa.gov.br/dados/DADOS_ABERTOS_MEDICAMENTOS.csv) | 46 MB, cerca de 230 mil linhas, 11 colunas | CSV com `;`, Latin-1 | Cerca de 81% das linhas são repetições exatas |

O script também baixa um indicador do Farmácia Popular (hipertensão) e os dados mensais do SNGPC, com cerca de 1,27 GB por mês. Essas duas bases ainda não entram nas tabelas.

## Ingestão

O [`bases.py`](src/databricks/scripts/bases.py) é Python puro, sem Spark, e roda igual no computador e no Databricks.

- **Não baixa de novo sem motivo.** Compara o `ETag` da fonte com o do último download e pula o que não mudou.
- **Não deixa arquivo pela metade.** Baixa em streaming para um `.part` e só renomeia no fim.
- **Confere a integridade.** Compara o tamanho com o `Content-Length` e calcula o SHA-256 durante o download.
- **Repete só o que é passageiro.** Conexão, timeout, HTTP 429 e 5xx têm até 3 tentativas, com espera crescente. Um 404 falha na hora.
- **Registra cada download.** Um JSON por arquivo baixado, com origem, tamanho, hash e data.
- **Avisa o orquestrador.** O código de saída diferente de zero faz a task do Job falhar.

## Decisões

| Decisão | Por quê |
|---|---|
| Manter os arquivos originais com data | A fonte sobrescreve os arquivos. Com a landing, dá para refazer as tabelas e comparar versões |
| Bronze toda em texto | Um preço como `27,44*` chega intacto, e a regra de conversão fica visível na silver |
| Manifesto com um JSON por download | Não depende de acrescentar linhas a um arquivo, e o script continua sem Spark |
| Recarregar a bronze por completo | As bases são pequenas, e rodar duas vezes não duplica linhas. A carga incremental fica para as maiores |
| Spark para dados que hoje são pequenos | CMED e registros caberiam no PostgreSQL. O volume vem com o SNGPC: 12 meses dão cerca de 15 GB de CSV |

## Como rodar

### No computador

Precisa de [uv](https://docs.astral.sh/uv/) e Python 3.12 ou mais novo.

```bash
git clone https://github.com/julysantos/pipeline-medicamentos.git
cd pipeline-medicamentos
uv run python src/databricks/scripts/bases.py --fontes cmed registro
```

Os arquivos vão para `dados/`. Use `--destino` para mudar a pasta e `--help` para ver as opções.

### No Databricks

Feito no Free Edition, só com computação serverless.

1. Crie o catálogo `medicamentos` e execute [`sql/00_estrutura.sql`](sql/00_estrutura.sql).
2. Ligue o repositório ao workspace com uma Git folder.
3. Crie um Job com uma task **Python script** apontando para o `bases.py`, com estes parâmetros:

```json
["--destino", "/Volumes/medicamentos/landing/fontes", "--fontes", "cmed", "registro"]
```

4. Execute o notebook [`01_bronze.py`](notebooks/01_bronze.py), que carrega os arquivos nas tabelas `bronze.cmed` e `bronze.registro`.
5. Execute o notebook [`02_silver_cmed.py`](notebooks/02_silver_cmed.py), que checa a qualidade e grava `silver.cmed_apresentacao` e `silver.cmed_ean`.
6. Execute [`sql/01_comentarios.sql`](sql/01_comentarios.sql) para documentar as tabelas no Unity Catalog.

## Testes

```bash
uv run pytest
```

São 34 testes do script de ingestão, sem acesso à rede. Eles cobrem a escolha do último download, as novas tentativas, a divergência de tamanho, o manifesto, os argumentos e os códigos de saída.

Nas tabelas, cada carga é comparada com uma contagem feita direto no arquivo. Na bronze da CMED, o arquivo e o Spark deram o mesmo resultado: 26.635 linhas e 26.635 códigos GGREM distintos. Na dos registros, 230.352 linhas no snapshot de 16/12/2026.

Na silver, a CMED vira duas tabelas: 26.635 apresentações, com 52 colunas de preço em `decimal(12,2)`, e 27.895 códigos de barras. A conferência pegou um erro de uma linha só: contando por registro em vez de GGREM, o total caía para 27.894. Um mesmo produto tem dois GGREMs com o mesmo registro e o mesmo código de barras, e por isso a chave de preço é o GGREM.

<!-- TODO: seção "Resultados" com prints, sem o e-mail visível:
     docs/img/job.png (Job verde) e docs/img/bronze_cmed.png (tabela no Catalog Explorer) -->

## Status

Atualizado em 16/12/2026.

**Pronto**
- Script de ingestão com testes
- Estrutura no Unity Catalog: schemas e Volume
- Ingestão da CMED e dos registros executada como Job no Databricks
- Bronze da CMED e dos registros, conferidas com os arquivos de origem
- Silver da CMED: preços numéricos, códigos de barras em linhas e checagens que interrompem a carga

**Em andamento**
- Comentários de tabelas e colunas no Unity Catalog

**Planejado**
- Gold `produto_referencia`
- Auto Loader e Declarative Pipelines com Expectations
- Histórico de preços (SCD2)
- SNGPC e indicadores do Farmácia Popular nas tabelas
- Agendamento do Job

## Uso de IA

Escrevo a lógica do pipeline e uso IA como apoio. O Claude ajuda com roteiros, revisão, testes e o rascunho deste README. O Genie, do Databricks, entra para explicar erros e rascunhar consultas e comentários. Nada entra sem eu entender e conferir com os dados.

Dois exemplos com o Genie:

- **Acertou.** Pedi uma consulta para contar os códigos de barras ligados a mais de um GGREM. Ele respondeu 161, o mesmo número obtido direto no arquivo da ANVISA.
- **Errou com segurança.** No rascunho dos comentários das tabelas, escreveu por extenso a sigla GGREM e afirmou que nada precisava de conferência. A expansão não aparece no dicionário oficial da CMED, então saiu do texto.

## Autoria

Feito por [July Santos](https://github.com/julysantos). Os dados são públicos e pertencem às fontes citadas. O projeto não tem vínculo com a ANVISA nem com o Ministério da Saúde.
