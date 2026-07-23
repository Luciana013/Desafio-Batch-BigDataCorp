# Desafio Batch — Processamento de Clubes (JSONL → CSV)

## 1. Visão geral

Este programa lê um arquivo JSONL onde cada linha representa um clube de
futebol (com uma lista de jogadores embutida) e gera dois arquivos CSV:

* **`clubs.csv`** — uma linha por clube aprovado no filtro de campeonato.
  Relação **1:1** entre clube e linha do CSV.
* **`players.csv`** — uma linha por jogador válido, pertencente a um clube
  aprovado. Relação **1:N**: cada clube pode gerar zero, uma ou várias
  linhas em `players.csv`, ligadas pelo `Id do Clube`.

Apenas clubes que disputam **Série A** ou **Série B** são exportados;
clubes de qualquer outro campeonato (e seus respectivos jogadores) são
descartados por completo.

## 2. Requisitos

```text
Python 3.11 ou superior
```

Nenhuma dependência externa é necessária — apenas a standard library
(veja `requirements.txt`).

## 3. Como executar

```bash
python main.py sample_clubes.jsonl
```

Isso gera `clubs.csv` e `players.csv` no diretório atual.

Para especificar um diretório de saída diferente:

```bash
python main.py sample_clubes.jsonl --output-dir output
```

O diretório de saída é criado automaticamente caso não exista.

O caminho do arquivo de entrada é obrigatório e é sempre o **primeiro
argumento posicional** do programa — funciona com qualquer arquivo JSONL,
não apenas com o `sample_clubes.jsonl` fornecido.

Em caso de erro fatal (ex.: arquivo de entrada inexistente), o programa
imprime uma mensagem clara em `stderr` e termina com código de saída
diferente de zero. Registros individuais malformados dentro do arquivo
**não** são tratados como erro fatal — apenas são descartados, e o
processamento continua.

## 4. Saídas

Os arquivos são gerados dentro do diretório informado em `--output-dir`
(ou no diretório atual, se a opção não for usada):

```text
<output-dir>/clubs.csv
<output-dir>/players.csv
```

## 5. Como executar os testes

```bash
python -m unittest discover -s tests -v
```

## 6. Decisões técnicas

* **Processamento em streaming**: o arquivo de entrada é iterado linha a
  linha (`for line in file`), nunca lido inteiro com `read()`/`readlines()`.
  Cada linha é convertida em um objeto JSON, processada e imediatamente
  escrita nos arquivos de saída (que são abertos uma única vez, no início
  da execução). Nenhuma lista acumulativa de clubes ou jogadores é mantida
  em memória — apenas contadores e o registro da linha atual.
  Complexidade: **Tempo O(L + P)**, onde `L` é o número de linhas do JSONL
  e `P` é o número total de jogadores processados (cada linha e cada
  jogador são visitados exatamente uma vez); **Memória adicional O(1)**
  em relação ao tamanho do arquivo, já que o espaço usado pela linha/objeto
  atual não cresce com o volume total de dados.

* **Módulo `csv`**: os arquivos são escritos com `csv.DictWriter`, que
  aplica automaticamente o escaping RFC 4180 (aspas em campos com vírgula,
  aspas ou quebra de linha; duplicação de aspas internas). Os arquivos são
  abertos com `newline=""` e `encoding="utf-8"`, conforme recomendado pela
  documentação da standard library, para evitar linhas em branco extras no
  Windows e garantir suporte a caracteres acentuados.

* **Tratamento de JSON inválido**: cada linha é decodificada
  individualmente dentro de um `try/except json.JSONDecodeError`. Uma linha
  que falhe na decodificação, ou cujo valor decodificado não seja um objeto
  (`dict`) — por exemplo, uma lista ou um número — é contabilizada como
  "linha JSON inválida" e simplesmente ignorada; o processamento das
  demais linhas continua normalmente.

* **Validação real das datas**: `founding_date` e `debut_date` são
  validadas com `datetime.strptime(valor, "%Y-%m-%d")`, que rejeita tanto
  formatos incorretos (`31/12/2024`) quanto datas calendarialmente
  impossíveis (`2024-02-30`, `2024-13-01`). Datas inválidas resultam em
  campo vazio, mas **não** descartam o clube ou o jogador correspondente.

* **Campos ausentes e nulos**: funções auxiliares centralizam essa lógica
  — `clean_text` converte `None`/ausência em string vazia e nunca produz
  os textos `"None"`, `"null"` ou `"undefined"`; `clean_numeric` faz o
  mesmo para campos numéricos, mas preserva explicitamente o valor `0`
  (idade, gols, número da camisa), tratando apenas `None` ou tipos não
  numéricos como campo vazio.

* **Normalização do campeonato**: ver seção "Assunções" abaixo.

* **Descarte isolado de registros problemáticos**: o laço principal nunca
  interrompe a execução por causa de uma linha ou de um jogador
  problemático — cada nível (linha, clube, jogador) tem seu próprio
  critério de validade e seu próprio contador de descarte, permitindo que
  o restante do arquivo seja processado normalmente.

## 7. Assunções

* **Normalização de campeonato**: o valor de `championship` é convertido
  para string, tem espaços nas extremidades removidos, tem os acentos
  removidos (via `unicodedata.normalize("NFKD", ...)`), é colocado em
  maiúsculas e tem espaços internos múltiplos colapsados em um único
  espaço. O resultado é comparado contra o conjunto `{"SERIE A", "SERIE
  B"}`. Isso aceita variações como `SERIE A`, `SÉRIE A`, `Serie A`,
  `série a` e até `sErIe   a` (com espaçamento irregular), mas **rejeita**
  abreviações ou termos diferentes (`SÉRIE-A`, `SÉRIE A1`, `A`), que são
  tratados como campeonato não permitido.
* **`players` com tipo inválido**: se o campo `players` existir mas não for
  uma lista (ex.: string, número, objeto), ele é tratado como se o clube
  não tivesse jogadores — nenhuma linha é gerada em `players.csv` para
  esse clube, mas o clube em si não é descartado por causa disso.
* **Elementos inválidos em `colors`**: apenas uma lista é aceita como valor
  de `colors`. Qualquer outro tipo (string, número, objeto, `null`) resulta
  em campo vazio. Dentro da lista, elementos `null` são ignorados
  silenciosamente; os demais elementos são convertidos para texto de forma
  segura antes de serem unidos com `|`.
* **Jogadores parcialmente preenchidos**: um jogador é considerado
  estruturalmente válido quando é um objeto JSON e possui um `player_id`
  não vazio (é o identificador que liga o jogador ao clube — sem ele, a
  linha não tem utilidade prática). Os demais campos do jogador podem
  estar ausentes ou nulos sem invalidar o registro: eles simplesmente
  aparecem como campos vazios no CSV.
* **Codificação**: todos os arquivos (entrada e saída) são lidos/escritos
  em UTF-8, o que cobre corretamente os caracteres acentuados do
  português (ex.: "São Paulo", "Estádio", "Cruzeiro").

## 8. Estrutura do projeto

```text
desafio-batch/
├── main.py
├── processor.py
├── tests/
│   ├── __init__.py
│   └── test_processor.py
├── output/
│   ├── clubs.csv
│   └── players.csv
├── sample_clubes.jsonl
├── README.md
├── .gitignore
└── requirements.txt
```
