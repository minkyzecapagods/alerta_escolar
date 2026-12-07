#!/usr/bin/env bash
# Roteiro de demonstração (uso na apresentação): executa as funções principais da Etapa 3.
# Pré-requisito: banco no ar e carga feita (veja o LEIAME).
set -e
cd "$(dirname "$0")/.."
t() { echo; echo "================ $1"; }
t "1. listar_alunos_em_risco  (Gabriel Pereira, G2 < 10, 5 primeiros)"
python -m src.app risco --escola GP --limite 5
t "2. consultar_boletim_aluno (aluno 1: mesmo aluno em MAT e POR, R8)"
python -m src.app boletim --id 1
t "3. resumo_desempenho_por_escola"
python -m src.app resumo
t "4. listar_pares_ambiguos_revisao (R8)"
python -m src.app revisao | head -6
t "5. registrar_notas_faltas_periodo (aluno 1, MAT: G2=8, faltas=7) -> derivados recalculados"
python -m src.app registrar-notas --id 1 --disciplina MAT --g2 8 --faltas 7
t "6. atualizar_perfil_apoio_aluno (aluno 1)"
python -m src.app atualizar-apoio --id 1 --apoio-escolar sim --apoio-familiar sim --tempo-estudo 3
t "7. Concorrência: perda de atualização x função com bloqueio"
python -m scripts.teste_concorrencia
