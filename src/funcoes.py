"""Funções da Etapa 3 (catálogo e specs) sobre o PostgreSQL.
Cada função recebe uma conexão psycopg (autocommit) e abre transação explícita
quando a spec exige atomicidade/isolamento."""


class ErroDominio(ValueError):
    """Entrada fora do domínio especificado (validação da spec)."""


class NaoEncontrado(LookupError):
    """Aluno/matrícula inexistente."""


def _inteiro(nome, v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ErroDominio(f"{nome} deve ser inteiro de {lo} a {hi} (recebido: {v!r})")
    return v


def _exige_escola(conn, id_escola):
    if not conn.execute("SELECT 1 FROM escola WHERE id_escola = %s", (id_escola,)).fetchone():
        raise ErroDominio(f"id_escola inválido: {id_escola!r} (valores: GP ou MS)")


# ------------------------------------------------------------------ Consultas
SQL_RISCO = """
SELECT a.id_aluno, e.nome AS escola, d.nome AS disciplina,
       c.g1, c.g2, c.faltas, c.reprovacoes_anteriores, a.apoio_escolar, c.em_risco
  FROM cursa c
  JOIN aluno a      ON a.id_aluno = c.id_aluno
  JOIN escola e     ON e.id_escola = a.id_escola
  JOIN disciplina d ON d.codigo = c.codigo_disciplina
 WHERE a.id_escola = %(escola)s
   AND c.g2 < %(limiar)s
   AND (%(disc)s::text IS NULL OR c.codigo_disciplina = %(disc)s)
 ORDER BY c.g2 ASC, c.faltas DESC, a.id_aluno
 LIMIT %(limite)s"""


def listar_alunos_em_risco(conn, id_escola, codigo_disciplina=None, limiar_nota=10.0, limite=20):
    """Spec 1 (R2, R5, R6, R7). Somente leitura; omite atributos comportamentais sensíveis."""
    _exige_escola(conn, id_escola)
    if codigo_disciplina is not None and codigo_disciplina not in ("MAT", "POR"):
        raise ErroDominio("codigo_disciplina deve ser MAT ou POR")
    if not 0 <= float(limiar_nota) <= 20:
        raise ErroDominio("limiar_nota deve estar entre 0 e 20")
    _inteiro("limite", limite, 1, 100)
    return conn.execute(SQL_RISCO, {"escola": id_escola, "limiar": limiar_nota,
                                    "disc": codigo_disciplina, "limite": limite}).fetchall()


def consultar_boletim_aluno(conn, id_aluno):
    """Spec 2 (R2, R3, R4, R5, R6, R7, R8). As 3 leituras rodam em UMA transação
    REPEATABLE READ somente leitura: o boletim sai de um único retrato consistente."""
    _inteiro("id_aluno", id_aluno, 1, 2**31 - 1)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        aluno = conn.execute(
            """SELECT a.*, e.nome AS nome_escola FROM aluno a
                 JOIN escola e ON e.id_escola = a.id_escola WHERE a.id_aluno = %s""",
            (id_aluno,)).fetchone()
        if aluno is None:
            raise NaoEncontrado(f"aluno {id_aluno} não existe")
        resp = conn.execute("""SELECT parentesco, escolaridade, ocupacao FROM responsavel
                                WHERE id_aluno = %s ORDER BY parentesco""", (id_aluno,)).fetchall()
        disc = conn.execute(
            """SELECT d.codigo, d.nome, c.g1, c.g2, c.g3, c.faltas, c.reprovacoes_anteriores,
                      c.aulas_pagas, c.media_periodos, c.situacao_final, c.em_risco, c.variacao_g1_g3
                 FROM cursa c JOIN disciplina d ON d.codigo = c.codigo_disciplina
                WHERE c.id_aluno = %s ORDER BY d.codigo""", (id_aluno,)).fetchall()
    return {"aluno": aluno, "responsaveis": resp, "disciplinas": disc}


SQL_RESUMO = """
SELECT e.id_escola, e.nome AS escola, d.codigo AS cod_disc, d.nome AS disciplina,
       count(*)                                         AS total_matriculas,
       count(*) FILTER (WHERE c.em_risco)               AS qtd_em_risco,
       round(100.0 * count(*) FILTER (WHERE c.em_risco) / count(*), 1) AS pct_em_risco,
       round(avg(c.g2), 2)                              AS media_g2,
       round(avg(c.g3), 2)                              AS media_g3,
       round(avg(c.faltas), 2)                          AS media_faltas,
       round(100.0 * count(*) FILTER (WHERE c.situacao_final = 'APROVADO')
             / NULLIF(count(c.g3), 0), 1)               AS taxa_aprovacao
  FROM cursa c
  JOIN aluno a      ON a.id_aluno = c.id_aluno
  JOIN escola e     ON e.id_escola = a.id_escola
  JOIN disciplina d ON d.codigo = c.codigo_disciplina
 WHERE (%(escola)s::text IS NULL OR a.id_escola = %(escola)s)
 GROUP BY e.id_escola, e.nome, d.codigo, d.nome
 ORDER BY e.id_escola, d.codigo"""


def resumo_desempenho_por_escola(conn, id_escola=None):
    """Spec 3 (R1, R2, R4, R5, R6, R7): agregados por escola e disciplina."""
    if id_escola is not None:
        _exige_escola(conn, id_escola)
    return conn.execute(SQL_RESUMO, {"escola": id_escola}).fetchall()


def listar_pares_ambiguos_revisao(conn, apenas_pendentes=True):
    """Spec 4 (R2, R8): alunos marcados na carga por chave repetida entre os CSV."""
    return conn.execute(
        """SELECT a.id_aluno, e.nome AS escola, a.sexo, a.idade, a.endereco,
                  string_agg(c.codigo_disciplina, ',' ORDER BY c.codigo_disciplina) AS disciplinas,
                  a.flag_revisao_ambiguidade AS em_revisao
             FROM aluno a
             JOIN escola e ON e.id_escola = a.id_escola
             JOIN cursa c  ON c.id_aluno = a.id_aluno
            WHERE (NOT %s OR a.flag_revisao_ambiguidade)
            GROUP BY a.id_aluno, e.nome
            ORDER BY a.sexo, a.idade, a.id_aluno""", (apenas_pendentes,)).fetchall()


# ------------------------------------------------------------------- Escritas
def registrar_notas_faltas_periodo(conn, id_aluno, codigo_disciplina, g1=None, g2=None,
                                   g3=None, faltas=None):
    """Spec 6 (R4, R5, R6, R7). Atualiza apenas os campos informados (None = manter).
    Trava a linha com SELECT ... FOR UPDATE e grava na mesma transação; os derivados
    (media_periodos, em_risco, situacao_final, variacao_g1_g3) são recalculados pelo SGBD."""
    _inteiro("id_aluno", id_aluno, 1, 2**31 - 1)
    if codigo_disciplina not in ("MAT", "POR"):
        raise ErroDominio("codigo_disciplina deve ser MAT ou POR")
    for nome, v in (("g1", g1), ("g2", g2), ("g3", g3)):
        if v is not None:
            _inteiro(nome, v, 0, 20)
    if faltas is not None:
        _inteiro("faltas", faltas, 0, 32767)
    if all(v is None for v in (g1, g2, g3, faltas)):
        raise ErroDominio("informe ao menos um entre g1, g2, g3 e faltas")
    with conn.transaction():
        if conn.execute("""SELECT 1 FROM cursa WHERE id_aluno = %s AND codigo_disciplina = %s
                           FOR UPDATE""", (id_aluno, codigo_disciplina)).fetchone() is None:
            raise NaoEncontrado(f"aluno {id_aluno} não cursa {codigo_disciplina} (R4)")
        return conn.execute(
            """UPDATE cursa SET g1 = COALESCE(%s, g1), g2 = COALESCE(%s, g2),
                                g3 = COALESCE(%s, g3), faltas = COALESCE(%s, faltas)
                WHERE id_aluno = %s AND codigo_disciplina = %s
            RETURNING id_aluno, codigo_disciplina, g1, g2, g3, faltas,
                      media_periodos, em_risco, situacao_final, variacao_g1_g3""",
            (g1, g2, g3, faltas, id_aluno, codigo_disciplina)).fetchone()


def atualizar_perfil_apoio_aluno(conn, id_aluno, apoio_escolar, apoio_familiar, tempo_estudo):
    """Spec 7 (R2, R8): atualização atômica de 3 atributos do aluno (Read Committed;
    o UPDATE já trava a linha)."""
    _inteiro("id_aluno", id_aluno, 1, 2**31 - 1)
    _inteiro("tempo_estudo", tempo_estudo, 1, 4)
    if not (isinstance(apoio_escolar, bool) and isinstance(apoio_familiar, bool)):
        raise ErroDominio("apoio_escolar e apoio_familiar devem ser booleanos")
    with conn.transaction():
        r = conn.execute(
            """UPDATE aluno SET apoio_escolar = %s, apoio_familiar = %s, tempo_estudo = %s
                WHERE id_aluno = %s
            RETURNING id_aluno, apoio_escolar, apoio_familiar, tempo_estudo""",
            (apoio_escolar, apoio_familiar, tempo_estudo, id_aluno)).fetchone()
    if r is None:
        raise NaoEncontrado(f"aluno {id_aluno} não existe")
    return r


# ------------------------------------------------- Extensões para a interface web
SQL_TURMA = """
SELECT c.id_aluno, c.g1, c.g2, c.g3, c.faltas, c.reprovacoes_anteriores, c.aulas_pagas,
       c.media_periodos, c.situacao_final, c.em_risco, a.apoio_escolar, a.tempo_estudo,
       COALESCE(c.media_periodos, round((c.g1 + c.g2) / 2.0, 2)) AS nota_media,
       round(avg(COALESCE(c.media_periodos, (c.g1 + c.g2) / 2.0)) OVER (PARTITION BY a.id_escola, c.codigo_disciplina), 2) AS media_turma
  FROM cursa c JOIN aluno a ON a.id_aluno = c.id_aluno
 WHERE a.id_escola = %s AND c.codigo_disciplina = %s
 ORDER BY c.id_aluno"""


def listar_turma_professor(conn, id_escola, codigo_disciplina):
    """Turma completa (sem LIMIT) com media_turma calculada pelo SGBD (função de janela).
    Projeta só colunas pedagógicas: nenhum atributo psicossocial sai do banco."""
    _exige_escola(conn, id_escola)
    if codigo_disciplina not in ("MAT", "POR"):
        raise ErroDominio("codigo_disciplina deve ser MAT ou POR")
    return conn.execute(SQL_TURMA, (id_escola, codigo_disciplina)).fetchall()


def solicitar_apoio_escolar(conn, id_aluno):
    """Ação do aluno: UPDATE de UMA coluna, atômico. Evita ler-e-regravar apoio_familiar e
    tempo_estudo (o que poderia sobrescrever uma intervenção concorrente do coordenador)."""
    _inteiro("id_aluno", id_aluno, 1, 2**31 - 1)
    with conn.transaction():
        r = conn.execute("""UPDATE aluno SET apoio_escolar = TRUE WHERE id_aluno = %s
                            RETURNING id_aluno, apoio_escolar, apoio_familiar, tempo_estudo""",
                         (id_aluno,)).fetchone()
    if r is None:
        raise NaoEncontrado(f"aluno {id_aluno} não existe")
    return r


SQL_PANORAMA = """
WITH al AS (   -- uma linha por aluno: média das disciplinas cursadas (dentro do escopo)
  SELECT a.*, avg(COALESCE(c.media_periodos, (c.g1 + c.g2) / 2.0)) AS media,
         bool_or(c.em_risco) AS risco, avg(c.faltas) AS faltas
    FROM aluno a JOIN cursa c ON c.id_aluno = a.id_aluno
   WHERE (%(e)s::text IS NULL OR a.id_escola = %(e)s)
     AND (%(d)s::text IS NULL OR c.codigo_disciplina = %(d)s)
   GROUP BY a.id_aluno)
SELECT v.var, v.nivel, count(*) AS n, round(avg(media), 2) AS media,
       round(100.0 * count(*) FILTER (WHERE risco) / count(*), 1) AS pct_risco,
       round(avg(faltas), 2) AS faltas
  FROM al CROSS JOIN LATERAL (VALUES
    ('estudo', tempo_estudo::text), ('deslocamento', tempo_deslocamento::text),
    ('moradia', endereco), ('internet', internet::text), ('apoio_escolar', apoio_escolar::text),
    ('apoio_familiar', apoio_familiar::text), ('atividades', atividades_extra::text),
    ('pais', status_pais), ('familia', qualidade_familia::text), ('saude', saude::text),
    ('tempo_livre', tempo_livre::text), ('saidas', sair_com_amigos::text), ('dalc', dalc::text),
    ('walc', walc::text), ('namoro', relacionamento::text), ('superior', quer_ensino_superior::text)
  ) AS v(var, nivel)
 GROUP BY v.var, v.nivel
HAVING count(*) >= 5          -- k-anonimato: grupos com menos de 5 alunos não são exibidos
 ORDER BY v.var, v.nivel"""


def panorama(conn, id_escola=None, codigo_disciplina=None):
    """Visão geral agregada: para cada atributo e nível, nº de alunos, nota média (média das
    disciplinas cursadas), % em risco e faltas médias. Só agregados (LGPD): nunca um aluno."""
    return conn.execute(SQL_PANORAMA, {"e": id_escola, "d": codigo_disciplina}).fetchall()


def radar_aluno(conn, id_aluno, visao_psicossocial=False):
    """Seção 5: 6 eixos (0 a 5) do aluno x média da escola. Para quem cursa as duas disciplinas,
    faltas e rendimento são a MÉDIA das disciplinas (um valor por aluno)."""
    equil = "6 - ((a.dalc + a.walc) / 2.0)" if visao_psicossocial else "a.tempo_livre"
    return conn.execute(f"""
        WITH base AS (
          SELECT a.id_aluno, a.tempo_estudo * 1.25 AS dedicacao,
                 GREATEST(0, 5 - avg(c.faltas) * 0.25) AS assiduidade,
                 avg(COALESCE(c.media_periodos, c.g2)) / 4.0 AS rendimento,
                 a.qualidade_familia AS suporte, a.saude AS bem_estar, {equil} AS equilibrio
            FROM aluno a JOIN cursa c ON c.id_aluno = a.id_aluno
           WHERE a.id_escola = (SELECT id_escola FROM aluno WHERE id_aluno = %(i)s)
           GROUP BY a.id_aluno)
        SELECT 'aluno' AS serie, dedicacao, assiduidade, rendimento, suporte, bem_estar, equilibrio
          FROM base WHERE id_aluno = %(i)s
        UNION ALL
        SELECT 'escola', avg(dedicacao), avg(assiduidade), avg(rendimento), avg(suporte),
               avg(bem_estar), avg(equilibrio) FROM base""",
        {"i": id_aluno}).fetchall()


def alunos_em_atencao(conn, id_escola=None, limite=15):
    """Triagem: alunos com ao menos uma disciplina em risco, das menores médias para as maiores.
    Evita que o usuário precise saber de cabeça o número de um aluno (reconhecer > lembrar)."""
    if id_escola is not None:
        _exige_escola(conn, id_escola)
    _inteiro("limite", limite, 1, 100)
    return conn.execute("""
        SELECT a.id_aluno, e.nome AS escola,
               round(avg(COALESCE(c.media_periodos, (c.g1 + c.g2) / 2.0)), 2) AS nota_media,
               round(avg(c.faltas), 1) AS faltas,
               string_agg(c.codigo_disciplina, ',' ORDER BY c.codigo_disciplina)
                   FILTER (WHERE c.em_risco) AS disciplinas
          FROM aluno a JOIN escola e ON e.id_escola = a.id_escola
          JOIN cursa c ON c.id_aluno = a.id_aluno
         WHERE (%(e)s::text IS NULL OR a.id_escola = %(e)s)
         GROUP BY a.id_aluno, e.nome HAVING bool_or(c.em_risco)
         ORDER BY nota_media ASC, faltas DESC, a.id_aluno LIMIT %(l)s""",
        {"e": id_escola, "l": limite}).fetchall()
