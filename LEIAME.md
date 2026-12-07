# Monitoramento e Alerta Precoce de Baixo Rendimento Escolar — protótipo

IMD0401 · Banco de Dados · UFRN · 2026.2 · Entrega 3
Autores: Fábio Augusto Vieira de Sales Vila (20240010214) e Yasmin Giordano (20240012578)

Protótipo em linha de comando sobre **PostgreSQL 16** (Docker) com a base pública
*Student Performance* (CORTEZ, 2014; UCI, id 320; licença CC BY 4.0). **A base não está neste
.zip**: a carga a baixa da UCI na primeira execução.

## O que há no .zip

```
docker-compose.yml        PostgreSQL 16; executa sql/01_ddl.sql na primeira subida
sql/01_ddl.sql            DDL completo (tabelas, colunas geradas, restrições adiadas, índices)
src/carga.py              ETL: baixa da UCI, valida, pareia alunos (R8) e carrega em 1 transação
src/funcoes.py            as funções da Etapa 3 (Specs 1 a 4, 6 e 7)
src/app.py                interface de linha de comando (usa funcoes.py)
src/db.py                 conexão (variável DATABASE_URL opcional)
scripts/demo.sh           roteiro de demonstração das funções principais
scripts/teste_concorrencia.py   cenário da Spec 6 (perda de atualização x bloqueio)
requirements.txt          dependência Python: psycopg 3
data/                     cache dos CSV (vazia; preenchida pela carga)
```

## Requisitos

Docker com Compose v2, Python 3.10 ou superior e acesso à internet na primeira carga
(para baixar o ZIP da UCI, ~20 KB, e instalar o psycopg).

## Passo a passo (máquina limpa)

```bash
# 1. Banco de dados (cria e inicializa o esquema automaticamente)
docker compose up -d
docker compose ps          # aguarde o estado "healthy" (cerca de 10 s)

# 2. Ambiente Python
python3 -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Carga dos dados públicos (baixa da UCI, valida, pareia e grava em uma transação)
python -m src.carga
```

Saída esperada da carga: `alunos_inseridos=686  matriculas_cursa=1044  responsaveis=1372
pares_ambiguos_marcados=28  linhas_rejeitadas=0`.

```bash
# 4. Usar as funções
python -m src.app risco --escola GP --limite 5        # listar_alunos_em_risco
python -m src.app boletim --id 1                      # consultar_boletim_aluno
python -m src.app resumo                              # resumo_desempenho_por_escola
python -m src.app revisao                             # listar_pares_ambiguos_revisao
python -m src.app registrar-notas --id 1 --disciplina MAT --g2 8 --faltas 7
python -m src.app atualizar-apoio --id 1 --apoio-escolar sim --apoio-familiar sim --tempo-estudo 3
python -m src.app --help                              # todas as opções (--json para saída JSON)

# 5. Roteiro completo de demonstração (Linux/macOS/WSL; no Windows, rode os comandos acima)
bash scripts/demo.sh
```

O roteiro grava G2=8 e faltas=7 no aluno 1 (MAT) e altera seu perfil de apoio. Para voltar ao
estado original da fonte: `python -m src.carga --recriar`.

## Opções da carga

| Comando | Efeito |
|---|---|
| `python -m src.carga` | Carga inicial. Recusa se o banco já tiver alunos |
| `python -m src.carga --recriar` | Substitui a carga anterior (tudo em uma transação; se falhar, a carga antiga permanece) |
| `python -m src.carga --baixar` | Força novo download da UCI |
| `python -m src.carga --dir CAMINHO` | Usa `student-mat.csv` e `student-por.csv` de uma pasta local |

Sem internet: copie `student-mat.csv` e `student-por.csv` (do ZIP da UCI) para `data/` e rode a carga.

## Solução de problemas

- *"não foi possível conectar ao banco"*: confira `docker compose ps`. A porta 5432 pode estar
  ocupada; altere o mapeamento no compose e defina `DATABASE_URL=postgresql://app:app@localhost:PORTA/alerta_escolar`.
- *Esquema desatualizado* (o `sql/01_ddl.sql` só roda na primeira subida do volume):
  `docker compose down -v && docker compose up -d`.
- *"Cabeçalho inesperado"*: o CSV mudou de layout; a carga aborta antes de gravar qualquer coisa.

## Observações

- Os atributos comportamentais e socioeconômicos (álcool, relacionamento, ocupação dos pais)
  servem só ao apoio pedagógico; o uso real exigiria adequação à LGPD (Lei 13.709/2018).
- Credenciais `app/app` são apenas para desenvolvimento local.
