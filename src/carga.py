"""ETL da base Student Performance (UCI, id 320) para o PostgreSQL.

Implementa a função `importar_lote_csv_publico` (Spec 5):
  Extração   -> baixa o ZIP oficial da UCI (ou reutiliza data/) e localiza os 2 CSV;
  Transformação -> valida cabeçalho e domínios (R1, R5), pareia alunos (R8), desdobra
                responsáveis (R3) e marca pares ambíguos (flag_revisao_ambiguidade);
  Carga      -> UMA transação atômica (BEGIN ... COMMIT); qualquer falha = ROLLBACK.

Uso:  python -m src.carga [--dir DIR] [--baixar] [--recriar]
"""
import argparse
import csv
import io
import sys
import urllib.error
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from .db import conectar

URL_UCI = "https://archive.ics.uci.edu/static/public/320/student+performance.zip"
ARQ = {"MAT": "student-mat.csv", "POR": "student-por.csv"}
DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# Cabeçalho oficial (student.txt): 33 colunas, nesta ordem.
CABECALHO = ("school sex age address famsize Pstatus Medu Fedu Mjob Fjob reason guardian "
             "traveltime studytime failures schoolsup famsup paid activities nursery higher "
             "internet romantic famrel freetime goout Dalc Walc health absences G1 G2 G3").split()
# Os 13 atributos de identificação do script student-merge.R (base do pareamento, R8).
CHAVE13 = ("school sex age address famsize Pstatus Medu Fedu Mjob Fjob reason nursery "
           "internet").split()
# Atributos do ALUNO que não estão na chave: podem divergir entre as duas disciplinas.
ATRIB_ALUNO_LIVRES = ("guardian traveltime studytime schoolsup famsup activities higher "
                      "romantic famrel freetime goout Dalc Walc health").split()
ESCOLAS = {"GP": "Gabriel Pereira", "MS": "Mousinho da Silveira"}
DISCIPLINAS = {"MAT": "Matemática", "POR": "Língua Portuguesa"}

_n = lambda a, b: {str(i) for i in range(a, b + 1)}
_yn = {"yes", "no"}
OCUP = {"teacher", "health", "services", "at_home", "other"}
DOMINIO = {  # validação de domínio por campo (catálogo student.txt) -> R1, R5
    "school": set(ESCOLAS), "sex": {"F", "M"}, "age": _n(15, 22), "address": {"U", "R"},
    "famsize": {"LE3", "GT3"}, "Pstatus": {"T", "A"}, "Medu": _n(0, 4), "Fedu": _n(0, 4),
    "Mjob": OCUP, "Fjob": OCUP, "reason": {"home", "reputation", "course", "other"},
    "guardian": {"mother", "father", "other"}, "traveltime": _n(1, 4), "studytime": _n(1, 4),
    "failures": _n(0, 4), "schoolsup": _yn, "famsup": _yn, "paid": _yn, "activities": _yn,
    "nursery": _yn, "higher": _yn, "internet": _yn, "romantic": _yn, "famrel": _n(1, 5),
    "freetime": _n(1, 5), "goout": _n(1, 5), "Dalc": _n(1, 5), "Walc": _n(1, 5),
    "health": _n(1, 5), "G1": _n(0, 20), "G2": _n(0, 20), "G3": _n(0, 20) | {""},
}


class ErroCarga(Exception):
    pass


# ----------------------------------------------------------------- Extração
def _extrair_zip(origem, destino, achados):
    """Procura os CSV dentro do ZIP, inclusive em ZIPs aninhados (a UCI entrega
    student+performance.zip contendo student.zip). Só grava nomes da lista
    permitida, evitando caminhos arbitrários do arquivo (zip-slip)."""
    with zipfile.ZipFile(origem) as z:
        for nome in z.namelist():
            base = Path(nome).name
            if base in ARQ.values():
                (destino / base).write_bytes(z.read(nome))
                achados.add(base)
            elif base.lower().endswith(".zip"):
                _extrair_zip(io.BytesIO(z.read(nome)), destino, achados)


def obter_csvs(pasta: Path, baixar: bool):
    pasta.mkdir(parents=True, exist_ok=True)
    faltam = [f for f in ARQ.values() if not (pasta / f).exists()]
    if baixar or faltam:
        print(f"[E] Baixando {URL_UCI}")
        try:
            req = urllib.request.Request(URL_UCI, headers={"User-Agent": "alerta-escolar/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                conteudo = r.read()
        except (urllib.error.URLError, TimeoutError) as e:
            raise ErroCarga(f"Falha no download ({e}). Sem rede? Copie student-mat.csv e "
                            f"student-por.csv para {pasta} e rode de novo.")
        achados = set()
        _extrair_zip(io.BytesIO(conteudo), pasta, achados)
        if achados != set(ARQ.values()):
            raise ErroCarga(f"ZIP da UCI sem os arquivos esperados (achei: {sorted(achados)})")
    else:
        print(f"[E] Usando CSVs já presentes em {pasta}")
    return {d: pasta / f for d, f in ARQ.items()}


def ler_csv(caminho: Path):
    with open(caminho, newline="", encoding="utf-8") as fh:
        leitor = csv.reader(fh, delimiter=";")
        cab = next(leitor)
        if cab != CABECALHO:  # falha ANTES de abrir qualquer transação
            raise ErroCarga(f"Cabeçalho inesperado em {caminho.name}: {cab}")
        return [dict(zip(cab, linha)) for linha in leitor if linha]


# ------------------------------------------------------------ Transformação
def validar(r):
    erros = [f"{c}={r[c]!r} fora do domínio" for c, dom in DOMINIO.items() if r[c] not in dom]
    if not r["absences"].isdigit():
        erros.append(f"absences={r['absences']!r} inválido")
    return erros


def _yn_bool(v):
    return v == "yes"


def parear(linhas_por_disc):
    """R8: une MAT e POR pelos 13 atributos de identificação.
       - chave com exatamente 1 linha em cada arquivo -> UM aluno, duas matrículas;
       - chave nos dois arquivos mas sem correspondência 1:1 -> cada linha vira um
         aluno próprio, com flag_revisao_ambiguidade = TRUE;
       - chave em um só arquivo -> um aluno por linha, sem flag."""
    grupos = defaultdict(lambda: {"MAT": [], "POR": []})
    for disc, linhas in linhas_por_disc.items():
        for r in linhas:
            grupos[tuple(r[k] for k in CHAVE13)][disc].append(r)
    alunos, diverg, tipos = [], Counter(), Counter()
    for g in grupos.values():
        m, p = g["MAT"], g["POR"]
        if len(m) == 1 and len(p) == 1:
            for a in ATRIB_ALUNO_LIVRES:
                diverg[a] += m[0][a] != p[0][a]
            alunos.append({"perfil": m[0], "cursos": [("MAT", m[0]), ("POR", p[0])], "flag": False})
            tipos["pareados"] += 1
            continue
        ambiguo = bool(m) and bool(p)
        for disc, rs in (("MAT", m), ("POR", p)):
            for r in rs:
                alunos.append({"perfil": r, "cursos": [(disc, r)], "flag": ambiguo})
                tipos["ambiguos" if ambiguo else f"so_{disc}"] += 1
    return alunos, diverg, tipos


# -------------------------------------------------------------------- Carga
SQL_ALUNO = """
INSERT INTO aluno (id_escola, motivo_escola, sexo, idade, endereco, tamanho_familia,
  status_pais, tempo_deslocamento, tempo_estudo, apoio_escolar, apoio_familiar,
  atividades_extra, creche, quer_ensino_superior, internet, relacionamento,
  qualidade_familia, tempo_livre, sair_com_amigos, saude, tutor, dalc, walc,
  flag_revisao_ambiguidade)
VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
RETURNING id_aluno"""
SQL_RESP = "INSERT INTO responsavel (id_aluno, parentesco, escolaridade, ocupacao) VALUES (%s,%s,%s,%s)"
SQL_CURSA = """INSERT INTO cursa (id_aluno, codigo_disciplina, g1, g2, g3, faltas,
  reprovacoes_anteriores, aulas_pagas) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)"""


def _params_aluno(a):
    r = a["perfil"]
    return (r["school"], r["reason"], r["sex"], int(r["age"]), r["address"], r["famsize"],
            r["Pstatus"], int(r["traveltime"]), int(r["studytime"]), _yn_bool(r["schoolsup"]),
            _yn_bool(r["famsup"]), _yn_bool(r["activities"]), _yn_bool(r["nursery"]),
            _yn_bool(r["higher"]), _yn_bool(r["internet"]), _yn_bool(r["romantic"]),
            int(r["famrel"]), int(r["freetime"]), int(r["goout"]), int(r["health"]),
            r["guardian"], int(r["Dalc"]), int(r["Walc"]), a["flag"])


def carregar(conn, alunos, recriar):
    n_cursa = sum(len(a["cursos"]) for a in alunos)
    with conn.transaction():  # BEGIN ... COMMIT (ROLLBACK automático em qualquer exceção)
        if conn.execute("SELECT count(*) AS n FROM aluno").fetchone()["n"] > 0:
            if not recriar:
                raise ErroCarga("O banco já tem alunos. Use --recriar para substituir a carga.")
            conn.execute("TRUNCATE aluno RESTART IDENTITY CASCADE")
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO escola VALUES (%s,%s) ON CONFLICT DO NOTHING",
                            list(ESCOLAS.items()))
            cur.executemany("INSERT INTO disciplina VALUES (%s,%s) ON CONFLICT (codigo) DO UPDATE SET nome = EXCLUDED.nome",
                            list(DISCIPLINAS.items()))
            resp, cursos = [], []
            for a in alunos:
                cur.execute(SQL_ALUNO, _params_aluno(a))
                ida, r = cur.fetchone()["id_aluno"], a["perfil"]
                resp += [(ida, "MAE", int(r["Medu"]), r["Mjob"]),   # R3: sempre mãe e pai
                         (ida, "PAI", int(r["Fedu"]), r["Fjob"])]
                for disc, c in a["cursos"]:                        # R4/R5/R6
                    g3 = int(c["G3"]) if c["G3"] != "" else None
                    cursos.append((ida, disc, int(c["G1"]), int(c["G2"]), g3, int(c["absences"]),
                                   int(c["failures"]), _yn_bool(c["paid"])))
            cur.executemany(SQL_RESP, resp)
            cur.executemany(SQL_CURSA, cursos)
        # Conferência dentro da transação: se divergir, aborta (ROLLBACK).
        n = conn.execute("""SELECT (SELECT count(*) FROM aluno) a, (SELECT count(*) FROM responsavel) r,
                                   (SELECT count(*) FROM cursa) c,
                                   (SELECT count(*) FROM aluno WHERE flag_revisao_ambiguidade) f""").fetchone()
        esperado = (len(alunos), 2 * len(alunos), n_cursa, sum(a["flag"] for a in alunos))
        if (n["a"], n["r"], n["c"], n["f"]) != esperado:
            raise ErroCarga(f"Conferência falhou: banco={tuple(n.values())} esperado={esperado}")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description="Carga ETL da base Student Performance (UCI 320)")
    ap.add_argument("--dir", type=Path, default=DATA_DIR, help="pasta de cache dos CSV (padrão: data/)")
    ap.add_argument("--baixar", action="store_true", help="força novo download da UCI")
    ap.add_argument("--recriar", action="store_true", help="apaga alunos existentes e recarrega")
    args = ap.parse_args(argv)
    try:
        arquivos = obter_csvs(args.dir, args.baixar)
        brutas = {d: ler_csv(p) for d, p in arquivos.items()}
        print(f"[E] Linhas lidas: MAT={len(brutas['MAT'])}  POR={len(brutas['POR'])}")
        validas, rejeitadas = {}, []
        for d, linhas in brutas.items():
            validas[d] = []
            for i, r in enumerate(linhas, start=2):
                e = validar(r)
                (rejeitadas.append((ARQ[d], i, e)) if e else validas[d].append(r))
        for arq, i, e in rejeitadas:
            print(f"[T] REJEITADA {arq} linha {i}: {'; '.join(e)}")
        alunos, diverg, tipos = parear(validas)
        print(f"[T] Pareamento (R8): {dict(tipos)}  -> {len(alunos)} alunos")
        print(f"[T] Divergências nos pares em atributos do aluno: {dict(diverg)}")
        with conectar() as conn:
            n = carregar(conn, alunos, args.recriar)
        print("[L] COMMIT efetuado.")
        print(f"    alunos_inseridos={n['a']}  matriculas_cursa={n['c']}  responsaveis={n['r']}  "
              f"pares_ambiguos_marcados={n['f']}  linhas_rejeitadas={len(rejeitadas)}")
    except ErroCarga as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
