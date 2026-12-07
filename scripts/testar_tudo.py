"""Bateria de testes do backend (precisa do banco carregado: python -m src.carga).
Uso: python -m scripts.testar_tudo      Saída: PASSOU/FALHOU por teste; código 1 se algo falhar."""
import sys
import psycopg
from fastapi.testclient import TestClient
from src import funcoes as f
from src.api import app
from src.db import conectar

ok, bad = 0, []


def t(nome, cond):
    global ok
    if cond:
        ok += 1
    else:
        bad.append(nome)
    print(("PASSOU " if cond else "FALHOU ") + nome)


def lanca(fn, exc, *a, **k):
    try:
        fn(*a, **k)
    except exc:
        return True
    return False


with conectar() as c:
    q = lambda sql: c.execute(sql).fetchone()["n"]
    t("carga: 686 alunos, 1.044 matrículas, 1.372 responsáveis, 28 marcados",
      (q("select count(*) n from aluno"), q("select count(*) n from cursa"), q("select count(*) n from responsavel"),
       q("select count(*) n from aluno where flag_revisao_ambiguidade")) == (686, 1044, 1372, 28))
    t("disciplinas com acento", q("select count(*) n from disciplina where nome in ('Matemática','Língua Portuguesa')") == 2)
    # Spec 1
    r = f.listar_alunos_em_risco(c, "GP", limite=5)
    t("Spec1: 5 linhas, todas G2<10", len(r) == 5 and all(x["g2"] < 10 for x in r))
    t("Spec1: limiar menor devolve subconjunto", all(x["g2"] < 8 for x in f.listar_alunos_em_risco(c, "MS", "MAT", 8, 50)))
    t("Spec1: escola inválida -> ErroDominio", lanca(f.listar_alunos_em_risco, f.ErroDominio, c, "XX"))
    # Spec 2
    b = f.consultar_boletim_aluno(c, 1)
    t("Spec2: aluno 1 tem 2 disciplinas e 2 responsáveis", len(b["disciplinas"]) == 2 and len(b["responsaveis"]) == 2)
    t("Spec2: aluno inexistente -> NaoEncontrado", lanca(f.consultar_boletim_aluno, f.NaoEncontrado, c, 99999))
    # Spec 3
    rs = f.resumo_desempenho_por_escola(c)
    tot = {}
    for x in rs:
        tot[x["cod_disc"]] = (tot.get(x["cod_disc"], (0, 0))[0] + x["total_matriculas"], tot.get(x["cod_disc"], (0, 0))[1] + x["qtd_em_risco"])
    t("Spec3: MAT 395 (146 em risco) e POR 649 (145)", tot == {"MAT": (395, 146), "POR": (649, 145)})
    # Spec 4
    t("Spec4: 28 pares ambíguos", len(f.listar_pares_ambiguos_revisao(c)) == 28)
    # Spec 6 (atualização parcial, derivados recalculados, restauração)
    o = c.execute("select g1,g2,g3,faltas from cursa where id_aluno=1 and codigo_disciplina='MAT'").fetchone()
    n = f.registrar_notas_faltas_periodo(c, 1, "MAT", g2=9, faltas=11)
    t("Spec6: atualiza só G2 e faltas, mantém G1/G3", (n["g1"], n["g3"], n["g2"], n["faltas"]) == (o["g1"], o["g3"], 9, 11))
    t("Spec6: média recalculada pelo banco", float(n["media_periodos"]) == round((o["g1"] + 9 + o["g3"]) / 3, 2))
    f.registrar_notas_faltas_periodo(c, 1, "MAT", **o)
    t("Spec6: G3=25 rejeitado", lanca(f.registrar_notas_faltas_periodo, f.ErroDominio, c, 1, "MAT", g3=25))
    t("Spec6: aluno que não cursa a disciplina (R4)", lanca(f.registrar_notas_faltas_periodo, f.NaoEncontrado, c, 343, "MAT", g2=10))
    # Spec 7 e solicitar apoio
    a0 = c.execute("select apoio_escolar, apoio_familiar, tempo_estudo from aluno where id_aluno=2").fetchone()
    t("Spec7: atualiza perfil", f.atualizar_perfil_apoio_aluno(c, 2, True, True, 4)["tempo_estudo"] == 4)
    f.atualizar_perfil_apoio_aluno(c, 2, a0["apoio_escolar"], a0["apoio_familiar"], a0["tempo_estudo"])
    t("Spec7: tempo_estudo=9 rejeitado", lanca(f.atualizar_perfil_apoio_aluno, f.ErroDominio, c, 2, True, True, 9))
    s0 = c.execute("select apoio_escolar from aluno where id_aluno=3").fetchone()["apoio_escolar"]
    sol = f.solicitar_apoio_escolar(c, 3)
    t("solicitar_apoio: liga só apoio_escolar", sol["apoio_escolar"] is True)
    c.execute("update aluno set apoio_escolar=%s where id_aluno=3", (s0,))
    # extensões
    pan = f.panorama(c)
    t("panorama: 16 atributos e k-anonimato (n>=5)", len({x["var"] for x in pan}) == 16 and min(x["n"] for x in pan) >= 5)
    at = f.alunos_em_atencao(c, limite=15)
    t("atenção: 15 alunos em ordem crescente de média", len(at) == 15 and [x["nota_media"] for x in at] == sorted(x["nota_media"] for x in at))
    ra = f.radar_aluno(c, 1)
    t("radar: 2 séries e rendimento = média das disciplinas", len(ra) == 2 and abs(float(ra[0]["rendimento"]) - sum(float(d["media_periodos"]) for d in b["disciplinas"]) / 2 / 4) < 0.01)
    # regras do banco (R3 e R4 no COMMIT)
    try:
        with c.transaction():
            c.execute("""insert into aluno (id_escola,motivo_escola,sexo,idade,endereco,tamanho_familia,status_pais,tempo_deslocamento,tempo_estudo,apoio_escolar,apoio_familiar,atividades_extra,creche,quer_ensino_superior,internet,relacionamento,qualidade_familia,tempo_livre,sair_com_amigos,saude,tutor,dalc,walc)
                         values ('GP','home','F',16,'U','GT3','T',1,1,false,false,false,false,true,true,false,3,3,3,3,'mother',1,1)""")
        t("R3/R4: aluno sem responsáveis e sem matrícula é recusado no COMMIT", False)
    except psycopg.errors.CheckViolation:
        t("R3/R4: aluno sem responsáveis e sem matrícula é recusado no COMMIT", True)

# API: matriz de permissões (perfil, caminho, status esperado)
cl = TestClient(app)
H = lambda p, e="ALL", d="", a="": {"X-Perfil": p, "X-Escola": e, "X-Disc": d, "X-Aluno": a}
casos = [("professor", "/api/turma", 200, dict(e="GP", d="MAT")), ("coordenador", "/api/turma", 403, {}),
         ("coordenador", "/api/resumo", 200, {}), ("professor", "/api/resumo", 403, dict(e="GP", d="MAT")),
         ("psicologo", "/api/atencao", 200, {}), ("professor", "/api/atencao", 403, dict(e="GP", d="MAT")),
         ("aluno", "/api/panorama", 403, dict(a="1")), ("professor", "/api/radar/1", 403, dict(e="GP", d="MAT")),
         ("aluno", "/api/aluno/2", 403, dict(a="1")), ("aluno", "/api/aluno/1", 200, dict(a="1")),
         ("professor", "/api/aluno/388", 403, dict(e="GP", d="MAT")), ("coordenador", "/api/revisao", 200, {}),
         ("psicologo", "/api/revisao", 403, {}), ("aluno", "/api/resumo", 403, dict(a="1")), ("xx", "/api/kpis", 200, {})]
for p, path, esp, kw in casos:
    t(f"API {p:11s} {path:16s} -> {esp}", cl.get(path, headers=H(p, **kw)).status_code == esp)
t("API sem perfil -> 403", cl.get("/api/turma").status_code == 403)
pj = cl.get("/api/aluno/1", headers=H("professor", "GP", "MAT")).json()
t("LGPD: professor não recebe colunas psicossociais", not {"dalc", "walc", "saude", "qualidade_familia", "relacionamento"} & set(pj))
cj = cl.get("/api/aluno/1", headers=H("coordenador")).json()
t("LGPD: coordenador não recebe álcool/saúde", not {"dalc", "walc", "saude"} & set(cj) and len(cj["responsaveis"]) == 2)
pj = cl.get("/api/aluno/1", headers=H("psicologo")).json()
t("LGPD: psicólogo recebe só colunas psicossociais", {"dalc", "saude"} <= set(pj) and "apoio_familiar" not in pj)
t("API: nota 25 -> 422", cl.post("/api/notas", json={"id_aluno": 1, "disc": "MAT", "g2": 25}, headers=H("professor", "GP", "MAT")).status_code == 422)
t("API: aluno inexistente -> 404", cl.get("/api/aluno/99999", headers=H("coordenador")).status_code == 404)
t("API: panorama do coordenador não expõe álcool", not any(x["var"] in ("dalc", "walc") for x in cl.get("/api/panorama", headers=H("coordenador")).json()))
t("API: página e arquivos estáticos", cl.get("/").status_code == 200 and cl.get("/static/chart.umd.js").status_code == 200 and cl.get("/static/fonts.css").status_code == 200)

print(f"\n{ok} passaram, {len(bad)} falharam" + (": " + "; ".join(bad) if bad else ""))
sys.exit(1 if bad else 0)
