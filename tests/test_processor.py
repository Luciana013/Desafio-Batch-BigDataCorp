"""Testes automatizados para `processor.py`.

Cada teste escreve um JSONL temporário, executa `processor.run` e lê os
CSVs resultantes com o próprio módulo `csv`, para validar tanto o conteúdo
quanto o correto escaping RFC 4180.
"""

from __future__ import annotations

import csv
import os
import tempfile
import unittest
from typing import Any

from processor import (
    CLUBS_HEADER,
    PLAYERS_HEADER,
    ProcessingSummary,
    run,
)


def _run(jsonl_content: str) -> tuple[list[dict[str, str]], list[dict[str, str]], ProcessingSummary]:
    """Escreve `jsonl_content` em um arquivo temporário, processa e retorna
    (linhas_de_clubs, linhas_de_players, resumo)."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        input_path = os.path.join(tmp_dir, "input.jsonl")
        clubs_path = os.path.join(tmp_dir, "clubs.csv")
        players_path = os.path.join(tmp_dir, "players.csv")

        with open(input_path, "w", encoding="utf-8") as f:
            f.write(jsonl_content)

        summary = run(input_path, clubs_path, players_path)

        with open(clubs_path, "r", encoding="utf-8", newline="") as f:
            clubs_rows = list(csv.DictReader(f))

        with open(players_path, "r", encoding="utf-8", newline="") as f:
            players_rows = list(csv.DictReader(f))

        return clubs_rows, players_rows, summary


BASE_CLUB: dict[str, Any] = {
    "club_id": "CLB",
    "name": "Clube Teste",
    "championship": "SERIE A",
    "founding_date": "2000-01-01",
    "city": "Cidade",
    "state": "UF",
    "country": "Brasil",
    "stadium": "Estádio",
    "president": "Presidente",
    "nickname": "Apelido",
    "colors": ["preto", "branco"],
    "players": [],
}


def _club_line(**overrides: Any) -> str:
    """Monta uma linha JSONL de clube a partir de `BASE_CLUB` com overrides."""
    import json

    club = dict(BASE_CLUB)
    club.update(overrides)
    return json.dumps(club, ensure_ascii=False)


class FileGenerationTests(unittest.TestCase):
    """1. Geração dos dois arquivos e cabeçalhos."""

    def test_generates_both_files_with_expected_columns(self) -> None:
        clubs_rows, players_rows, _ = _run(_club_line() + "\n")
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(list(clubs_rows[0].keys()), CLUBS_HEADER)

    def test_headers_exact_order_and_spelling(self) -> None:
        clubs_rows, players_rows, _ = _run(
            _club_line(players=[{
                "player_id": "P1", "name": "Jogador", "age": 20, "goals": 1,
                "debut_date": "2020-01-01", "position": "Meia", "shirt_number": 7,
            }]) + "\n"
        )
        self.assertEqual(list(clubs_rows[0].keys()), CLUBS_HEADER)
        self.assertEqual(list(players_rows[0].keys()), PLAYERS_HEADER)


class ChampionshipFilterTests(unittest.TestCase):
    """3-6. Filtro de campeonato e normalização."""

    def test_serie_a_is_accepted(self) -> None:
        clubs_rows, _, _ = _run(_club_line(championship="SERIE A") + "\n")
        self.assertEqual(len(clubs_rows), 1)

    def test_serie_b_is_accepted(self) -> None:
        clubs_rows, _, _ = _run(_club_line(club_id="X", championship="SERIE B") + "\n")
        self.assertEqual(len(clubs_rows), 1)

    def test_other_championship_is_discarded(self) -> None:
        clubs_rows, players_rows, summary = _run(
            _club_line(championship="SERIE C", players=[{
                "player_id": "P1", "name": "J", "age": 20, "goals": 1,
                "debut_date": "2020-01-01", "position": "Meia", "shirt_number": 7,
            }]) + "\n"
        )
        self.assertEqual(clubs_rows, [])
        self.assertEqual(players_rows, [])
        self.assertEqual(summary.clubs_discarded_by_championship, 1)

    def test_championship_normalization_accents_and_case(self) -> None:
        variants = ["SERIE A", "SÉRIE A", "Serie A", "série a", "  sErIe   a  "]
        lines = "".join(
            _club_line(club_id=f"C{i}", championship=v) + "\n"
            for i, v in enumerate(variants)
        )
        clubs_rows, _, _ = _run(lines)
        self.assertEqual(len(clubs_rows), len(variants))

    def test_missing_championship_is_discarded(self) -> None:
        line = _club_line()
        import json
        obj = json.loads(line)
        del obj["championship"]
        clubs_rows, _, summary = _run(json.dumps(obj, ensure_ascii=False) + "\n")
        self.assertEqual(clubs_rows, [])
        self.assertEqual(summary.clubs_discarded_by_championship, 1)


class ClubPlayerRelationshipTests(unittest.TestCase):
    """7-9. Relação clube/jogadores."""

    def test_club_without_players_still_exported(self) -> None:
        clubs_rows, players_rows, _ = _run(_club_line(players=[]) + "\n")
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(players_rows, [])

    def test_players_field_absent(self) -> None:
        line = _club_line()
        import json
        obj = json.loads(line)
        del obj["players"]
        clubs_rows, players_rows, _ = _run(json.dumps(obj, ensure_ascii=False) + "\n")
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(players_rows, [])

    def test_players_field_null(self) -> None:
        clubs_rows, players_rows, _ = _run(_club_line(players=None) + "\n")
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(players_rows, [])

    def test_players_field_not_a_list(self) -> None:
        clubs_rows, players_rows, _ = _run(_club_line(players="não é lista") + "\n")
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(players_rows, [])

    def test_invalid_player_element_in_list_is_discarded(self) -> None:
        clubs_rows, players_rows, summary = _run(
            _club_line(players=[
                "isso não é um objeto",
                {"player_id": "P1", "name": "Válido", "age": 20, "goals": 1,
                 "debut_date": "2020-01-01", "position": "Meia", "shirt_number": 7},
                {"name": "Sem player_id"},
            ]) + "\n"
        )
        self.assertEqual(len(players_rows), 1)
        self.assertEqual(players_rows[0]["Id do Jogador"], "P1")
        self.assertEqual(summary.invalid_players_discarded, 2)


class ColorsTests(unittest.TestCase):
    """10-12. Tratamento do campo `colors`."""

    def test_colors_joined_with_pipe(self) -> None:
        clubs_rows, _, _ = _run(_club_line(colors=["preto", "branco"]) + "\n")
        self.assertEqual(clubs_rows[0]["Cores"], "preto|branco")

    def test_colors_empty_list(self) -> None:
        clubs_rows, _, _ = _run(_club_line(colors=[]) + "\n")
        self.assertEqual(clubs_rows[0]["Cores"], "")

    def test_colors_absent(self) -> None:
        line = _club_line()
        import json
        obj = json.loads(line)
        del obj["colors"]
        clubs_rows, _, _ = _run(json.dumps(obj, ensure_ascii=False) + "\n")
        self.assertEqual(clubs_rows[0]["Cores"], "")

    def test_colors_with_null_elements_are_ignored(self) -> None:
        clubs_rows, _, _ = _run(_club_line(colors=["preto", None, "branco"]) + "\n")
        self.assertEqual(clubs_rows[0]["Cores"], "preto|branco")


class MissingAndNullFieldsTests(unittest.TestCase):
    """13-15. Campos nulos/ausentes e preservação do zero."""

    def test_nickname_absent_becomes_empty(self) -> None:
        line = _club_line()
        import json
        obj = json.loads(line)
        del obj["nickname"]
        clubs_rows, _, _ = _run(json.dumps(obj, ensure_ascii=False) + "\n")
        self.assertEqual(clubs_rows[0]["Apelido"], "")

    def test_null_fields_become_empty_strings(self) -> None:
        clubs_rows, _, _ = _run(_club_line(nickname=None, president=None) + "\n")
        self.assertEqual(clubs_rows[0]["Apelido"], "")
        self.assertEqual(clubs_rows[0]["Presidente"], "")
        self.assertNotIn("None", clubs_rows[0]["Apelido"])

    def test_zero_values_are_preserved(self) -> None:
        _, players_rows, _ = _run(
            _club_line(players=[{
                "player_id": "P1", "name": "Zero", "age": 0, "goals": 0,
                "debut_date": "2020-01-01", "position": "Goleiro", "shirt_number": 0,
            }]) + "\n"
        )
        self.assertEqual(players_rows[0]["Idade"], "0")
        self.assertEqual(players_rows[0]["Gols"], "0")
        self.assertEqual(players_rows[0]["Número da Camisa"], "0")


class DateTests(unittest.TestCase):
    """16-17. Validação de datas."""

    def test_valid_date_is_kept(self) -> None:
        clubs_rows, _, _ = _run(_club_line(founding_date="2024-01-18") + "\n")
        self.assertEqual(clubs_rows[0]["Data de Fundação"], "2024-01-18")

    def test_impossible_date_becomes_empty_without_discarding_row(self) -> None:
        clubs_rows, _, _ = _run(_club_line(founding_date="2024-02-30") + "\n")
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(clubs_rows[0]["Data de Fundação"], "")

    def test_various_invalid_date_formats(self) -> None:
        for bad_date in ["2024-13-01", "31/12/2024", "texto", "", None]:
            clubs_rows, _, _ = _run(_club_line(founding_date=bad_date) + "\n")
            self.assertEqual(clubs_rows[0]["Data de Fundação"], "")


class RobustnessTests(unittest.TestCase):
    """18-19, 24. Robustez contra JSON malformado e linhas vazias."""

    def test_malformed_json_line_is_skipped(self) -> None:
        content = "{isso não é json válido\n" + _club_line() + "\n"
        clubs_rows, _, summary = _run(content)
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(summary.invalid_json_lines, 1)

    def test_empty_lines_are_skipped_without_counting_as_invalid(self) -> None:
        content = "\n\n" + _club_line() + "\n\n"
        clubs_rows, _, summary = _run(content)
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(summary.invalid_json_lines, 0)

    def test_json_value_that_is_not_an_object(self) -> None:
        content = "[1, 2, 3]\n" + '"apenas uma string"\n' + _club_line() + "\n"
        clubs_rows, _, summary = _run(content)
        self.assertEqual(len(clubs_rows), 1)
        self.assertEqual(summary.invalid_json_lines, 2)

    def test_processing_continues_after_invalid_line(self) -> None:
        content = (
            "linha quebrada {{{\n"
            + _club_line(club_id="A") + "\n"
            + "outra linha quebrada ]]]\n"
            + _club_line(club_id="B") + "\n"
        )
        clubs_rows, _, summary = _run(content)
        self.assertEqual(len(clubs_rows), 2)
        self.assertEqual(summary.invalid_json_lines, 2)


class CsvEscapingTests(unittest.TestCase):
    """20-23. Escaping RFC 4180 e caracteres acentuados."""

    def test_field_with_comma_is_escaped(self) -> None:
        clubs_rows, _, _ = _run(_club_line(president="Pedro Lourenço, Filho") + "\n")
        self.assertEqual(clubs_rows[0]["Presidente"], "Pedro Lourenço, Filho")

    def test_field_with_quotes_is_escaped(self) -> None:
        clubs_rows, _, _ = _run(_club_line(name='Clube "Apelidado"') + "\n")
        self.assertEqual(clubs_rows[0]["Nome"], 'Clube "Apelidado"')

    def test_field_with_newline_is_escaped(self) -> None:
        clubs_rows, _, _ = _run(_club_line(president="Linha 1\nLinha 2") + "\n")
        self.assertEqual(clubs_rows[0]["Presidente"], "Linha 1\nLinha 2")

    def test_accented_characters_are_preserved_in_utf8(self) -> None:
        clubs_rows, _, _ = _run(_club_line(city="São Paulo", stadium="Estádio Municipal") + "\n")
        self.assertEqual(clubs_rows[0]["Cidade"], "São Paulo")
        self.assertEqual(clubs_rows[0]["Estádio"], "Estádio Municipal")


class SummaryCountersTests(unittest.TestCase):
    """25. Contadores finais do processamento."""

    def test_final_counters_are_correct(self) -> None:
        content = (
            "linha inválida {{{\n"
            + "\n"
            + _club_line(club_id="A", championship="SERIE A", players=[
                {"player_id": "P1", "name": "J1", "age": 20, "goals": 1,
                 "debut_date": "2020-01-01", "position": "Meia", "shirt_number": 7},
                "jogador inválido",
            ]) + "\n"
            + _club_line(club_id="B", championship="SERIE C", players=[]) + "\n"
        )
        _, _, summary = _run(content)
        self.assertEqual(summary.lines_read, 4)
        self.assertEqual(summary.invalid_json_lines, 1)
        self.assertEqual(summary.clubs_discarded_by_championship, 1)
        self.assertEqual(summary.clubs_exported, 1)
        self.assertEqual(summary.players_exported, 1)
        self.assertEqual(summary.invalid_players_discarded, 1)


if __name__ == "__main__":
    unittest.main()
