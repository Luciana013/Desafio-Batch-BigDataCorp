"""Processamento em lote de arquivos JSONL de clubes de futebol.

Este módulo lê um arquivo JSONL linha por linha (streaming), aplica as
regras de negócio do desafio e escreve dois arquivos CSV:

* ``clubs.csv``   -- uma linha por clube aprovado no filtro de campeonato.
* ``players.csv`` -- uma linha por jogador válido de um clube aprovado.

A leitura e a escrita são feitas em streaming (uma linha de cada vez), sem
acumular clubes ou jogadores em listas, para suportar arquivos de entrada
com milhões de registros usando memória constante.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, TextIO

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

CLUBS_HEADER: list[str] = [
    "Id do Clube",
    "Nome",
    "Campeonato",
    "Data de Fundação",
    "Cidade",
    "Estado",
    "País",
    "Estádio",
    "Presidente",
    "Apelido",
    "Cores",
]

PLAYERS_HEADER: list[str] = [
    "Id do Clube",
    "Id do Jogador",
    "Nome",
    "Idade",
    "Gols",
    "Data de Estreia",
    "Posição",
    "Número da Camisa",
]

# Campeonatos aceitos, já normalizados (sem acento, maiúsculas, sem espaços
# extras). Ver `_normalize_championship` para o processo de normalização.
ALLOWED_CHAMPIONSHIPS: set[str] = {"SERIE A", "SERIE B"}

DATE_FORMAT = "%Y-%m-%d"


@dataclass
class ProcessingSummary:
    """Contadores acumulados durante o processamento de um arquivo JSONL."""

    lines_read: int = 0
    invalid_json_lines: int = 0
    clubs_discarded_by_championship: int = 0
    clubs_exported: int = 0
    players_exported: int = 0
    invalid_players_discarded: int = 0

    def as_text(self) -> str:
        """Formata o resumo para exibição no terminal."""
        return (
            "Processamento concluído.\n"
            f"Linhas lidas: {self.lines_read}\n"
            f"Clubes exportados: {self.clubs_exported}\n"
            f"Jogadores exportados: {self.players_exported}\n"
            f"Linhas JSON inválidas: {self.invalid_json_lines}\n"
            f"Clubes descartados pelo campeonato: {self.clubs_discarded_by_championship}\n"
            f"Jogadores inválidos descartados: {self.invalid_players_discarded}"
        )


# ---------------------------------------------------------------------------
# Funções auxiliares de normalização de valores
# ---------------------------------------------------------------------------


def _strip_accents(text: str) -> str:
    """Remove acentos (diacríticos) de uma string.

    Implementado sem dependências externas usando `unicodedata`, que faz
    parte da standard library.
    """
    import unicodedata

    normalized = unicodedata.normalize("NFKD", text)
    return "".join(char for char in normalized if not unicodedata.combining(char))


def _normalize_championship(value: Any) -> str | None:
    """Normaliza o valor de campeonato para comparação com `ALLOWED_CHAMPIONSHIPS`.

    A normalização consiste em:
    1. Garantir que o valor é uma string (caso contrário, é inválido).
    2. Remover espaços nas extremidades.
    3. Remover acentos (ex.: "SÉRIE" -> "SERIE").
    4. Converter para maiúsculas.
    5. Colapsar espaços internos múltiplos em um único espaço.

    Retorna a string normalizada, ou None se o valor não puder ser
    interpretado como texto.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    text = _strip_accents(text).upper()
    text = " ".join(text.split())
    return text


def _is_allowed_championship(value: Any) -> bool:
    """Indica se o campeonato do clube passa no filtro Série A / Série B."""
    normalized = _normalize_championship(value)
    return normalized in ALLOWED_CHAMPIONSHIPS


def clean_text(value: Any) -> str:
    """Converte um valor arbitrário do JSON em texto seguro para o CSV.

    Regras:
    * `None` ou valor ausente -> string vazia.
    * `str` -> retornada como está (sem alterações de conteúdo).
    * outros tipos primitivos (int, float, bool) -> convertidos com `str()`.
    * qualquer valor que resulte nas strings literais "none", "null" ou
      "undefined" (case-insensitive) após a conversão é tratado como vazio,
      para evitar que esses textos indesejados apareçam no CSV.
    """
    if value is None:
        return ""
    text = str(value)
    if text.strip().lower() in {"none", "null", "undefined"}:
        return ""
    return text


def clean_numeric(value: Any) -> str:
    """Converte um valor numérico (idade, gols, número da camisa) para texto.

    Preserva explicitamente o valor `0`, que é um valor de negócio válido e
    não deve ser confundido com "campo ausente". Apenas `None`/ausência
    resultam em campo vazio. Valores não numéricos (ex.: texto) também são
    tratados como ausentes, para não gravar lixo nas colunas numéricas.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        # bool é subtipo de int em Python; não faz sentido como campo numérico.
        return ""
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    return ""


def format_colors(value: Any) -> str:
    """Une a lista de cores em uma única string separada por `|`.

    Regras:
    * lista ausente, `None` ou tipo diferente de lista -> campo vazio.
    * lista vazia -> campo vazio.
    * elementos `None` dentro da lista são ignorados.
    * elementos não vazios são convertidos para texto de forma segura.
    """
    if not isinstance(value, list):
        return ""
    parts: list[str] = []
    for item in value:
        if item is None:
            continue
        text = clean_text(item)
        if text != "":
            parts.append(text)
    return "|".join(parts)


def format_date(value: Any) -> str:
    """Valida e formata uma data para o padrão `yyyy-MM-dd`.

    A validação é feita com `datetime.strptime`, que rejeita datas
    calendarialmente inválidas (ex.: 2024-02-30) além de formatos incorretos.
    Qualquer valor inválido (tipo errado, formato errado, data inexistente,
    string vazia) resulta em campo vazio -- o registro correspondente não é
    descartado por causa disso.
    """
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text:
        return ""
    try:
        parsed = datetime.strptime(text, DATE_FORMAT)
    except ValueError:
        return ""
    # `strptime` com "%Y-%m-%d" já exige exatamente esse formato de entrada,
    # então basta reformatar para garantir zero-padding consistente.
    return parsed.strftime(DATE_FORMAT)


# ---------------------------------------------------------------------------
# Parsing e validação de registros
# ---------------------------------------------------------------------------


def parse_json_line(line: str) -> Any | None:
    """Tenta converter uma linha de texto em um objeto JSON.

    Retorna `None` se a linha estiver em branco (após strip) ou se não for
    um JSON válido. Não levanta exceção -- linhas problemáticas devem ser
    apenas ignoradas pelo chamador.
    """
    stripped = line.strip()
    if not stripped:
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def build_club_row(club: dict[str, Any]) -> dict[str, str]:
    """Monta o dicionário de uma linha de `clubs.csv` a partir de um clube."""
    return {
        "Id do Clube": clean_text(club.get("club_id")),
        "Nome": clean_text(club.get("name")),
        "Campeonato": clean_text(club.get("championship")),
        "Data de Fundação": format_date(club.get("founding_date")),
        "Cidade": clean_text(club.get("city")),
        "Estado": clean_text(club.get("state")),
        "País": clean_text(club.get("country")),
        "Estádio": clean_text(club.get("stadium")),
        "Presidente": clean_text(club.get("president")),
        "Apelido": clean_text(club.get("nickname")),
        "Cores": format_colors(club.get("colors")),
    }


def build_player_row(club_id: Any, player: dict[str, Any]) -> dict[str, str]:
    """Monta o dicionário de uma linha de `players.csv` a partir de um jogador."""
    return {
        "Id do Clube": clean_text(club_id),
        "Id do Jogador": clean_text(player.get("player_id")),
        "Nome": clean_text(player.get("name")),
        "Idade": clean_numeric(player.get("age")),
        "Gols": clean_numeric(player.get("goals")),
        "Data de Estreia": format_date(player.get("debut_date")),
        "Posição": clean_text(player.get("position")),
        "Número da Camisa": clean_numeric(player.get("shirt_number")),
    }


def iter_valid_players(players_field: Any) -> Iterable[dict[str, Any]]:
    """Itera sobre os elementos válidos (objetos) do campo `players`.

    Trata de forma robusta os casos em que `players`:
    * está ausente (não é chamado, tratado pelo chamador);
    * é `None`;
    * não é uma lista;
    * é uma lista contendo elementos que não são objetos JSON (dict).

    Elementos que não são `dict` são simplesmente ignorados (o chamador é
    responsável por contabilizá-los como descartados).
    """
    if players_field is None:
        return
    if not isinstance(players_field, list):
        return
    for item in players_field:
        if isinstance(item, dict):
            yield item
        # Elementos que não são objetos (str, número, lista, etc.) são
        # silenciosamente ignorados aqui; a contagem de descarte é feita no
        # laço principal de `process_jsonl`, que tem acesso ao contador.


# ---------------------------------------------------------------------------
# Orquestração do processamento em streaming
# ---------------------------------------------------------------------------


def process_jsonl(input_stream: TextIO, clubs_writer: "csv.DictWriter[str]",
                   players_writer: "csv.DictWriter[str]") -> ProcessingSummary:
    """Processa um arquivo JSONL (já aberto) e escreve os CSVs em streaming.

    Parameters
    ----------
    input_stream:
        Arquivo de entrada já aberto para leitura em modo texto. É iterado
        linha por linha (streaming), nunca lido inteiro na memória.
    clubs_writer, players_writer:
        `csv.DictWriter` já configurados com o cabeçalho apropriado.

    Returns
    -------
    ProcessingSummary
        Contadores finais do processamento.

    Complexidade
    ------------
    Tempo:  O(L + P), onde L é o número de linhas do arquivo e P é o número
            total de jogadores em clubes aprovados -- cada linha e cada
            jogador são visitados uma única vez.
    Memória adicional: O(1) em relação ao tamanho do arquivo -- apenas o
            objeto JSON da linha atual (e seus jogadores, um de cada vez)
            ficam em memória; nenhuma lista acumulativa de clubes ou
            jogadores é mantida.
    """
    summary = ProcessingSummary()

    for raw_line in input_stream:
        summary.lines_read += 1

        record = parse_json_line(raw_line)
        if record is None:
            if raw_line.strip():
                summary.invalid_json_lines += 1
            continue

        if not isinstance(record, dict):
            # JSON válido, mas não é um objeto (ex.: lista, número, string).
            summary.invalid_json_lines += 1
            continue

        if not _is_allowed_championship(record.get("championship")):
            summary.clubs_discarded_by_championship += 1
            continue

        club_id = record.get("club_id")
        clubs_writer.writerow(build_club_row(record))
        summary.clubs_exported += 1

        players_field = record.get("players")
        if players_field is not None and not isinstance(players_field, list):
            # `players` presente mas com tipo inválido: todo o campo é
            # descartado (tratado como se não houvesse jogadores).
            pass
        elif isinstance(players_field, list):
            for item in players_field:
                if not isinstance(item, dict):
                    summary.invalid_players_discarded += 1
                    continue
                if not _is_valid_player(item):
                    summary.invalid_players_discarded += 1
                    continue
                players_writer.writerow(build_player_row(club_id, item))
                summary.players_exported += 1

    return summary


def _is_valid_player(player: dict[str, Any]) -> bool:
    """Define o critério mínimo para um jogador ser considerado válido.

    Um jogador é considerado estruturalmente válido quando é um objeto JSON
    (já garantido pelo chamador) e possui um `player_id` não vazio -- esse é
    o identificador que liga o jogador ao clube e não faz sentido exportar
    uma linha sem ele. Os demais campos podem estar ausentes ou nulos: eles
    simplesmente viram campos vazios no CSV (ver `build_player_row`).
    """
    player_id = player.get("player_id")
    return isinstance(player_id, str) and player_id.strip() != ""


def run(input_path: str, clubs_csv_path: str, players_csv_path: str) -> ProcessingSummary:
    """Abre os arquivos de entrada/saída e executa o processamento completo."""
    with open(input_path, "r", encoding="utf-8") as input_stream, \
            open(clubs_csv_path, "w", newline="", encoding="utf-8") as clubs_file, \
            open(players_csv_path, "w", newline="", encoding="utf-8") as players_file:

        clubs_writer = csv.DictWriter(clubs_file, fieldnames=CLUBS_HEADER)
        players_writer = csv.DictWriter(players_file, fieldnames=PLAYERS_HEADER)

        clubs_writer.writeheader()
        players_writer.writeheader()

        return process_jsonl(input_stream, clubs_writer, players_writer)
