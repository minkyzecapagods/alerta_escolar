"""API web (FastAPI). Reaproveita src/funcoes.py; a segregação por perfil (LGPD) é aplicada AQUI,
no servidor: o navegador nunca recebe colunas que o perfil não pode ver.
Login simulado por cabeçalhos: X-Perfil, X-Escola, X-Disc, X-Aluno."""
from pathlib import Path

from fastapi import Depends, FastAPI, Header
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import funcoes as f
from .db import conectar

app = FastAPI(title="Alerta Escolar")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "web" / "static"), name="static")
PEDAG = ["tempo_estudo", "apoio_escolar", "atividades_extra"]
FAMILIA = ["sexo", "idade", "endereco", "motivo_escola", "tempo_deslocamento", "internet",
           "tamanho_familia", "status_pais", "apoio_familiar"]
PSICO = ["qualidade_familia", "saude", "tempo_livre", "sair_com_amigos", "dalc", "walc",
         "relacionamento", "quer_ensino_superior"]
COLUNAS = {"professor": PEDAG, "aluno": PEDAG, "coordenador": PEDAG + FAMILIA, "psicologo": PSICO}


class PermissaoNegada(Exception):
    pass


class Ctx:
    def __init__(self, perfil, escola, disc, aluno):
        if perfil not in COLUNAS:
            raise PermissaoNegada("perfil inválido ou ausente")
        self.perfil, self.disc = perfil, (disc or None)  # cabeçalho vazio = sem filtro (corrige gráfico vazio)
        self.escola = None if escola in (None, "", "ALL") else escola
        self.aluno = int(aluno) if aluno and aluno.isdigit() else None

    def exige(self, *perfis):
        if self.perfil not in perfis:
            raise PermissaoNegada(f"o perfil '{self.perfil}' não tem acesso a este recurso")


def ctx(x_perfil: str = Header(None), x_escola: str = Header(None), x_disc: str = Header(None),
        x_aluno: str = Header(None)):
    return Ctx(x_perfil, x_escola, x_disc, x_aluno)


def db():
    with conectar() as conn:
        yield conn


@app.exception_handler(f.ErroDominio)
async def _e422(_, e): return JSONResponse({"erro": str(e)}, 422)
@app.exception_handler(f.NaoEncontrado)
async def _e404(_, e): return JSONResponse({"erro": str(e)}, 404)
@app.exception_handler(PermissaoNegada)
async def _e403(_, e): return JSONResponse({"erro": str(e)}, 403)


def escopo(conn, c, id_aluno):
    """Aluno só acessa a si mesmo; os demais perfis ficam restritos à escola escolhida."""
    if c.perfil == "aluno" and id_aluno != c.aluno:
        raise PermissaoNegada("aluno só acessa o próprio registro")
    if c.escola and c.perfil != "aluno":
        r = conn.execute("SELECT id_escola FROM aluno WHERE id_aluno=%s", (id_aluno,)).fetchone()
        if r and r["id_escola"] != c.escola:
            raise PermissaoNegada("aluno de outra escola")


@app.get("/")
def home(): return FileResponse(Path(__file__).parent / "web" / "index.html")


@app.get("/api/kpis")
def kpis(conn=Depends(db)):
    r = f.resumo_desempenho_por_escola(conn)
    tot = sum(x["total_matriculas"] for x in r); risco = sum(x["qtd_em_risco"] for x in r)
    return {"matriculas": tot, "em_risco": risco, "pct": round(100 * risco / tot, 1),
            "alunos": conn.execute("SELECT count(*) n FROM aluno").fetchone()["n"]}


@app.get("/api/turma")
def turma(c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("professor")
    return f.listar_turma_professor(conn, c.escola, c.disc)


@app.get("/api/resumo")
def resumo(c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("coordenador")
    return f.resumo_desempenho_por_escola(conn, c.escola)


@app.get("/api/atencao")
def atencao(c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("coordenador", "psicologo")
    return f.alunos_em_atencao(conn, c.escola)


@app.get("/api/revisao")
def revisao(c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("coordenador")
    return f.listar_pares_ambiguos_revisao(conn)


@app.get("/api/panorama")
def panorama(c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("professor", "coordenador", "psicologo")  # agregados; nunca expõe um aluno
    cols = {"professor": None, "coordenador": ("estudo","deslocamento","moradia","internet",
            "apoio_escolar","apoio_familiar","atividades","pais"), "psicologo": ("familia","saude",
            "tempo_livre","saidas","dalc","walc","namoro","superior")}[c.perfil]
    r = f.panorama(conn, c.escola, c.disc)
    return [x for x in r if cols is None or x["var"] in cols]


@app.get("/api/aluno/{id_aluno}")
def aluno(id_aluno: int, c: Ctx = Depends(ctx), conn=Depends(db)):
    escopo(conn, c, id_aluno)
    b = f.consultar_boletim_aluno(conn, id_aluno); a = b["aluno"]
    out = {"id_aluno": id_aluno, "escola": a["nome_escola"], "id_escola": a["id_escola"],
           **{k: a[k] for k in COLUNAS[c.perfil]}, "disciplinas": b["disciplinas"],
           "responsaveis": b["responsaveis"] if c.perfil == "coordenador" else []}
    if c.perfil == "coordenador":
        out["em_revisao"] = a["flag_revisao_ambiguidade"]
    return out


@app.get("/api/radar/{id_aluno}")
def radar(id_aluno: int, c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("coordenador", "psicologo", "aluno")  # professor não vê saúde nem família
    escopo(conn, c, id_aluno)
    return f.radar_aluno(conn, id_aluno, c.perfil in ("coordenador", "psicologo"))


class Notas(BaseModel):
    id_aluno: int; disc: str; g1: int | None = None; g2: int | None = None
    g3: int | None = None; faltas: int | None = None


class Apoio(BaseModel):
    id_aluno: int; apoio_escolar: bool; apoio_familiar: bool; tempo_estudo: int


@app.post("/api/notas")
def notas(n: Notas, c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("professor"); escopo(conn, c, n.id_aluno)
    return f.registrar_notas_faltas_periodo(conn, n.id_aluno, n.disc, n.g1, n.g2, n.g3, n.faltas)


@app.post("/api/apoio")
def apoio(n: Apoio, c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("coordenador"); escopo(conn, c, n.id_aluno)
    return f.atualizar_perfil_apoio_aluno(conn, n.id_aluno, n.apoio_escolar, n.apoio_familiar,
                                          n.tempo_estudo)


@app.post("/api/solicitar-apoio")
def solicitar(c: Ctx = Depends(ctx), conn=Depends(db)):
    c.exige("aluno")
    return f.solicitar_apoio_escolar(conn, c.aluno)
