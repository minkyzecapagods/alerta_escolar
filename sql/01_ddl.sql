-- =====================================================================
-- Monitoramento e Alerta Precoce de Baixo Rendimento Escolar
-- Esquema lógico (PostgreSQL 16) derivado do ERD de Chen (Etapa 2)
-- =====================================================================

-- 1. ESCOLA (entidade forte) ------------------------------------------
CREATE TABLE escola (
    id_escola  CHAR(2) PRIMARY KEY,                     -- R1
    nome       TEXT    NOT NULL CHECK (btrim(nome) <> '') -- R1
);

-- 2. DISCIPLINA (entidade forte) --------------------------------------
CREATE TABLE disciplina (
    codigo  CHAR(3) PRIMARY KEY,
    nome    TEXT    NOT NULL CHECK (btrim(nome) <> '')
);

-- 3. ALUNO (entidade forte) + relacionamento ESTUDA_EM (1:N) ----------
CREATE TABLE aluno (
    id_aluno             INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_escola            CHAR(2)  NOT NULL                          -- R2: FK de ESTUDA_EM
                         REFERENCES escola (id_escola)
                         ON UPDATE CASCADE ON DELETE RESTRICT,
    motivo_escola        TEXT     NOT NULL                          -- atributo de ESTUDA_EM (reason)
                         CHECK (motivo_escola IN ('home','reputation','course','other')),
    sexo                 CHAR(1)  NOT NULL CHECK (sexo IN ('F','M')),
    idade                SMALLINT NOT NULL CHECK (idade BETWEEN 15 AND 22),
    endereco             CHAR(1)  NOT NULL CHECK (endereco IN ('U','R')),
    tamanho_familia      CHAR(3)  NOT NULL CHECK (tamanho_familia IN ('LE3','GT3')),
    status_pais          CHAR(1)  NOT NULL CHECK (status_pais IN ('T','A')),
    tempo_deslocamento   SMALLINT NOT NULL CHECK (tempo_deslocamento BETWEEN 1 AND 4),
    tempo_estudo         SMALLINT NOT NULL CHECK (tempo_estudo BETWEEN 1 AND 4),
    apoio_escolar        BOOLEAN  NOT NULL,
    apoio_familiar       BOOLEAN  NOT NULL,
    atividades_extra     BOOLEAN  NOT NULL,
    creche               BOOLEAN  NOT NULL,
    quer_ensino_superior BOOLEAN  NOT NULL,
    internet             BOOLEAN  NOT NULL,
    relacionamento       BOOLEAN  NOT NULL,
    qualidade_familia    SMALLINT NOT NULL CHECK (qualidade_familia BETWEEN 1 AND 5),
    tempo_livre          SMALLINT NOT NULL CHECK (tempo_livre BETWEEN 1 AND 5),
    sair_com_amigos      SMALLINT NOT NULL CHECK (sair_com_amigos BETWEEN 1 AND 5),
    saude                SMALLINT NOT NULL CHECK (saude BETWEEN 1 AND 5),
    tutor                TEXT     NOT NULL CHECK (tutor IN ('mother','father','other')),
    dalc                 SMALLINT NOT NULL CHECK (dalc BETWEEN 1 AND 5),  -- componente de consumo_alcool
    walc                 SMALLINT NOT NULL CHECK (walc BETWEEN 1 AND 5),  -- componente de consumo_alcool
    flag_revisao_ambiguidade BOOLEAN NOT NULL DEFAULT FALSE               -- R8
);

-- 4. RESPONSAVEL (entidade fraca) + TEM_RESPONSAVEL (identificação) ----
CREATE TABLE responsavel (
    id_aluno     INTEGER  NOT NULL
                 REFERENCES aluno (id_aluno)
                 ON UPDATE CASCADE ON DELETE CASCADE,        -- fraca: morre com o aluno
    parentesco   TEXT     NOT NULL CHECK (parentesco IN ('MAE','PAI')),
    escolaridade SMALLINT NOT NULL CHECK (escolaridade BETWEEN 0 AND 4),
    ocupacao     TEXT     NOT NULL
                 CHECK (ocupacao IN ('teacher','health','services','at_home','other')),
    PRIMARY KEY (id_aluno, parentesco)                       -- R3: no máximo 1 mãe e 1 pai
);

-- 5. CURSA (relacionamento N:M com atributos) -------------------------
CREATE TABLE cursa (
    id_aluno               INTEGER  NOT NULL
                           REFERENCES aluno (id_aluno)
                           ON UPDATE CASCADE ON DELETE CASCADE,
    codigo_disciplina      CHAR(3)  NOT NULL
                           REFERENCES disciplina (codigo)
                           ON UPDATE CASCADE ON DELETE RESTRICT,
    g1                     SMALLINT NOT NULL CHECK (g1 BETWEEN 0 AND 20),  -- R5
    g2                     SMALLINT NOT NULL CHECK (g2 BETWEEN 0 AND 20),  -- R5
    g3                     SMALLINT          CHECK (g3 BETWEEN 0 AND 20),  -- R5 (NULL até o fim do ano)
    faltas                 SMALLINT NOT NULL CHECK (faltas >= 0),          -- R6
    reprovacoes_anteriores SMALLINT NOT NULL CHECK (reprovacoes_anteriores BETWEEN 0 AND 4), -- R6
    aulas_pagas            BOOLEAN  NOT NULL,                              -- R6
    -- Atributos derivados (R7): calculados pelo SGBD, nunca digitados
    media_periodos  NUMERIC(4,2) GENERATED ALWAYS AS
                    (round((g1 + g2 + g3)::numeric / 3, 2)) STORED,
    em_risco        BOOLEAN GENERATED ALWAYS AS (g2 < 10) STORED,
    situacao_final  TEXT GENERATED ALWAYS AS
                    (CASE WHEN g3 IS NULL THEN NULL
                          WHEN g3 >= 10   THEN 'APROVADO'
                          ELSE 'REPROVADO' END) STORED,
    variacao_g1_g3  SMALLINT GENERATED ALWAYS AS (g3 - g1) STORED,
    PRIMARY KEY (id_aluno, codigo_disciplina)
);

-- 6. Participações totais (R3 e R4): restrições adiadas até o COMMIT ---
CREATE FUNCTION fn_verifica_participacao_total() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_id INTEGER := CASE WHEN TG_OP = 'DELETE' THEN OLD.id_aluno ELSE NEW.id_aluno END;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM aluno WHERE id_aluno = v_id) THEN
        RETURN NULL;  -- aluno removido (cascata): nada a verificar
    END IF;
    IF (SELECT count(*) FROM responsavel WHERE id_aluno = v_id) <> 2 THEN
        RAISE EXCEPTION 'R3 violada: aluno % deve ter exatamente 2 responsaveis (mae e pai)', v_id
              USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM cursa WHERE id_aluno = v_id) THEN
        RAISE EXCEPTION 'R4 violada: aluno % deve cursar ao menos uma disciplina', v_id
              USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER ct_aluno_total
    AFTER INSERT ON aluno
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fn_verifica_participacao_total();

CREATE CONSTRAINT TRIGGER ct_responsavel_total
    AFTER DELETE OR UPDATE OF id_aluno, parentesco ON responsavel
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fn_verifica_participacao_total();

CREATE CONSTRAINT TRIGGER ct_cursa_total
    AFTER DELETE OR UPDATE OF id_aluno ON cursa
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION fn_verifica_participacao_total();

-- 7. Índices de desempenho --------------------------------------------
-- Chaves primárias já criam: aluno(id_aluno), responsavel(id_aluno, parentesco),
-- cursa(id_aluno, codigo_disciplina), escola(id_escola), disciplina(codigo).

-- listar_alunos_em_risco (Spec 1): filtro por G2 variável + ordenação
CREATE INDEX idx_cursa_g2_faltas ON cursa (g2, faltas DESC);
-- listar_alunos_em_risco e resumo_desempenho_por_escola: junção/filtro por escola
CREATE INDEX idx_aluno_escola ON aluno (id_escola);
-- resumo_desempenho_por_escola (Spec 3) e FK de disciplina
CREATE INDEX idx_cursa_disciplina_risco ON cursa (codigo_disciplina, em_risco);
-- listar_pares_ambiguos_revisao (Spec 4): índice parcial
CREATE INDEX idx_aluno_revisao ON aluno (id_aluno) WHERE flag_revisao_ambiguidade;
