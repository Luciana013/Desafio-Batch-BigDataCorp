"""CLI para converter um arquivo JSONL de clubes em `clubs.csv` e `players.csv`.

Uso:
    python main.py sample_clubes.jsonl
    python main.py sample_clubes.jsonl --output-dir output
"""

from __future__ import annotations

import argparse
import os
import sys

from processor import run


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Define e interpreta os argumentos de linha de comando."""
    parser = argparse.ArgumentParser(
        description=(
            "Processa um arquivo JSONL de clubes de futebol e gera "
            "clubs.csv e players.csv."
        )
    )
    parser.add_argument(
        "input_path",
        help="Caminho do arquivo JSONL de entrada.",
    )
    parser.add_argument(
        "--output-dir",
        default=".",
        help="Diretório onde clubs.csv e players.csv serão gerados (padrão: diretório atual).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada do programa. Retorna o código de saída do processo."""
    args = parse_args(argv)

    if not os.path.exists(args.input_path):
        print(f"Erro: o arquivo de entrada não existe: {args.input_path}", file=sys.stderr)
        return 1

    if not os.path.isfile(args.input_path):
        print(f"Erro: o caminho informado não é um arquivo: {args.input_path}", file=sys.stderr)
        return 1

    try:
        os.makedirs(args.output_dir, exist_ok=True)
    except OSError as exc:
        print(f"Erro ao criar diretório de saída '{args.output_dir}': {exc}", file=sys.stderr)
        return 1

    clubs_csv_path = os.path.join(args.output_dir, "clubs.csv")
    players_csv_path = os.path.join(args.output_dir, "players.csv")

    try:
        summary = run(args.input_path, clubs_csv_path, players_csv_path)
    except OSError as exc:
        print(f"Erro de E/S durante o processamento: {exc}", file=sys.stderr)
        return 1

    print(summary.as_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
