"""Protótipo (linha de comando) do painel de alerta precoce.
Uso: python -m src.app <comando> [opções] [--json]   (veja --help)"""
import argparse
import json
import sys

import psycopg

from . import funcoes as f
from .db import conectar


def _fmt(v):
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "sim" if v else "não"
    return str(v)


def tabela(linhas):
    if not linhas:
        print("(nenhum resultado)")
        return
    cols = list(linhas[0])
    larg = [max(len(c), *(len(_fmt(r[c])) for r in linhas)) for c in cols]
    print(" | ".join(c.ljust(w) for c, w in zip(cols, larg)))
    print("-+-".join("-" * w for w in larg))
    for r in linhas:
        print(" | ".join(_fmt(r[c]).ljust(w) for c, w in zip(cols, larg)))
    print(f"({len(linhas)} linha{'s' if len(linhas) != 1 else ''})")


def sn(v):
    if v.lower() in ("sim", "s", "yes", "true"):
        return True
    if v.lower() in ("nao", "não", "n", "no", "false"):
        return False
    raise argparse.ArgumentTypeError("use sim ou nao")


def boletim_texto(b):
    a = b["aluno"]
    print(f"Aluno {a['id_aluno']} | {a['nome_escola']} ({a['id_escola']}) | sexo {a['sexo']}, "
          f"{a['idade']} anos | motivo da escola: {a['motivo_escola']}"
          + ("  [EM REVISÃO: chave ambígua, R8]" if a["flag_revisao_ambiguidade"] else ""))
    print(f"Apoio escolar: {_fmt(a['apoio_escolar'])} | apoio familiar: {_fmt(a['apoio_familiar'])} "
          f"| tempo de estudo: {a['tempo_estudo']}")
    print("\nResponsáveis:")
    tabela(b["responsaveis"])
    print("\nBoletim por disciplina:")
    tabela(b["disciplinas"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m src.app", description=__doc__)
    ap.add_argument("--json", action="store_true", help="saída em JSON")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("risco", help="listar_alunos_em_risco (Spec 1)")
    p.add_argument("--escola", required=True, choices=["GP", "MS"])
    p.add_argument("--disciplina", choices=["MAT", "POR"])
    p.add_argument("--limiar", type=float, default=10.0)
    p.add_argument("--limite", type=int, default=20)
    p = sub.add_parser("boletim", help="consultar_boletim_aluno (Spec 2)")
    p.add_argument("--id", type=int, required=True)
    p = sub.add_parser("resumo", help="resumo_desempenho_por_escola (Spec 3)")
    p.add_argument("--escola", choices=["GP", "MS"])
    p = sub.add_parser("revisao", help="listar_pares_ambiguos_revisao (Spec 4)")
    p.add_argument("--todos", action="store_true", help="inclui alunos não marcados")
    p = sub.add_parser("registrar-notas", help="registrar_notas_faltas_periodo (Spec 6)")
    p.add_argument("--id", type=int, required=True)
    p.add_argument("--disciplina", required=True, choices=["MAT", "POR"])
    for c in ("g1", "g2", "g3", "faltas"):
        p.add_argument(f"--{c}", type=int)
    p = sub.add_parser("atualizar-apoio", help="atualizar_perfil_apoio_aluno (Spec 7)")
    p.add_argument("--id", type=int, required=True)
    p.add_argument("--apoio-escolar", type=sn, required=True)
    p.add_argument("--apoio-familiar", type=sn, required=True)
    p.add_argument("--tempo-estudo", type=int, required=True)
    a = ap.parse_args(argv)

    try:
        with conectar() as conn:
            if a.cmd == "risco":
                res = f.listar_alunos_em_risco(conn, a.escola, a.disciplina, a.limiar, a.limite)
            elif a.cmd == "boletim":
                res = f.consultar_boletim_aluno(conn, a.id)
            elif a.cmd == "resumo":
                res = f.resumo_desempenho_por_escola(conn, a.escola)
            elif a.cmd == "revisao":
                res = f.listar_pares_ambiguos_revisao(conn, not a.todos)
            elif a.cmd == "registrar-notas":
                res = f.registrar_notas_faltas_periodo(conn, a.id, a.disciplina, a.g1, a.g2,
                                                       a.g3, a.faltas)
            else:
                res = f.atualizar_perfil_apoio_aluno(conn, a.id, a.apoio_escolar,
                                                     a.apoio_familiar, a.tempo_estudo)
    except (f.ErroDominio, f.NaoEncontrado) as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 2
    except psycopg.OperationalError as e:
        print(f"ERRO: não foi possível conectar ao banco ({e}). "
              f"O contêiner está de pé? (docker compose up -d)", file=sys.stderr)
        return 1

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    elif a.cmd == "boletim":
        boletim_texto(res)
    elif isinstance(res, list):
        tabela(res)
    else:
        tabela([res])
    return 0


if __name__ == "__main__":
    sys.exit(main())
