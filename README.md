# Alerta Escolar — protótipo com interface web

IMD0401 · Banco de Dados · UFRN · 2026.2. Autores: Fábio Augusto Vieira de Sales Vila (20240010214) e Yasmin Giordano (20240012578).
Base pública: *Student Performance* (UCI, id 320, CC BY 4.0). Esquema, ETL e CLI: veja também o `LEIAME.md`.

## Como rodar (máquina limpa)

```bash
docker compose up -d                                   # PostgreSQL 16 + esquema (sql/01_ddl.sql)
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m src.carga                                    # baixa a base da UCI: 686 alunos, 1.044 matrículas
uvicorn src.api:app --port 8000                        # abra http://localhost:8000
```

A CLI continua funcionando (`python -m src.app --help`). Fontes e Chart.js vão **dentro do projeto** (`src/web/static/`): o site funciona sem internet.

## Arquitetura e justificativas

| Camada | Escolha | Por quê |
|---|---|---|
| Interface | (v2: estética inspirada na referência enviada) Um único `src/web/index.html` (HTML + JS puro + Chart.js), servido pela API | Sem etapa de build: nada a instalar além do Python. CSS próprio com tokens (`--p`, `--a`…) no lugar do Tailwind, pois as regras de geometria (raio 0, sem sombra, bordas de 1px) são mais simples e verificáveis em poucas linhas de CSS |
| API | FastAPI (`src/api.py`) chamando `src/funcoes.py` | A regra de negócio e as validações continuam num só lugar. A API traduz HTTP, aplica o perfil e devolve JSON. `ErroDominio`, `NaoEncontrado` e `PermissaoNegada` viram 422, 404 e 403 e aparecem como banner laranja |
| Banco | Sem mudança de esquema | `apoio_escolar` já atende o botão do aluno (a spec admitia uma coluna `apoio_solicitado`). Uma segunda coluna duplicaria a informação e enfraqueceria a demonstração de 3FN da Etapa B |

### Mudanças no backend (`src/funcoes.py`)

| Função nova | Por quê |
|---|---|
| `listar_turma_professor` | Os filtros ao vivo (limiar, "abaixo da média", "só apoio") precisam da turma inteira, sem o `LIMIT` da Spec 1. A `media_turma` vem do PostgreSQL por `AVG() OVER (PARTITION BY escola, disciplina)`. Seleciona só colunas pedagógicas |
| `solicitar_apoio_escolar` | `UPDATE … SET apoio_escolar = TRUE` de **uma** coluna. Reusar `atualizar_perfil_apoio_aluno` exigiria ler `apoio_familiar` e `tempo_estudo` e regravá-los, o que poderia desfazer uma intervenção simultânea do coordenador (a mesma perda de atualização da Spec 6) |
| `radar_aluno` | Os 6 eixos e a média da escola saem de uma única consulta com CTE (Seção 5 da especificação). O eixo "Equilíbrio" usa álcool só na visão psicossocial; o aluno vê `tempo_livre` |
| `insight_tempo_estudo` | Agregação do insight 6.2 (`GROUP BY` + `COUNT FILTER`) |

### Controle de acesso (LGPD)

O login é simulado (4 perfis, sem senha), enviado nos cabeçalhos `X-Perfil`, `X-Escola`, `X-Disc` e `X-Aluno`.
**A restrição é aplicada no servidor** (`COLUNAS` em `src/api.py`): esconder campos na tela não protege nada,
porque o JSON já teria chegado ao navegador.

| Perfil | Colunas do aluno | Escopo |
|---|---|---|
| Professor | tempo_estudo, apoio_escolar, atividades_extra + notas | escola e disciplina escolhidas; sem radar |
| Coordenador | pedagógicas + família/infraestrutura + responsáveis | escola ou rede; edita apoio e tempo de estudo |
| Psicólogo | comportamentais (famrel, saúde, álcool, relacionamento, aspiração) | escola ou rede |
| Aluno | pedagógicas, só o próprio registro | próprio id; pode solicitar apoio |

Verificado por teste automatizado contra o banco real: o JSON do professor não contém `dalc`, `walc`, `saude`,
`qualidade_familia` nem `relacionamento`; aluno lendo outro aluno recebe 403; professor lendo aluno de outra escola recebe 403.

## Implementado e pendente

**Implementado:** landing com KPIs e seletor de perfil; professor (KPIs, filtros e ordenação ao vivo, histograma
G1/G2/G3, dispersão faltas × G3, prontuário, lançamento de notas mostrando o recálculo do `RETURNING`); coordenador
(comparativo MAT × POR e GP × MS, prontuário familiar, radar, intervenção, auditoria R8); psicólogo (prontuário
psicossocial e radar); aluno (boletim, alerta, evolução G1→G3, radar, "Requisitar apoio"); insight tempo de estudo × G3.

**Pendente:** insights 6.1, 6.3, 6.4 e 6.5 da especificação. Cada insight é uma agregação SQL em `funcoes.py`
mais um gráfico, no mesmo padrão de `insight_tempo_estudo`.

## Limitações

- O RBAC é uma simulação didática: sem senha, quem altera os cabeçalhos assume outro perfil. Produção exigiria autenticação real (OAuth/JWT).
- A interface foi conferida em Chromium (desktop 1366×850 e celular 390×844), mas não em Safari/Firefox.
- O radar usa a primeira disciplina do aluno.

## Revisão 2 — mudanças pedidas e justificativas

| Pedido | O que foi feito e por quê |
|---|---|
| Alunos só de Português; média das duas disciplinas | A base UCI tem 395 matrículas em Matemática e 649 em Português; só parte dos alunos aparece nos dois arquivos, então é natural haver alunos de uma disciplina só. O radar usava só a 1ª disciplina (erro). Agora `radar_aluno` usa a **média das disciplinas cursadas** (rendimento e faltas) |
| Gráfico "tempo de estudo" vazio no coordenador | Bug real: o cabeçalho `X-Disc` vazio chegava como `''` e filtrava tudo. `Ctx` agora trata vazio como "sem filtro" |
| Média em vez de G3 | Gráficos de estudo e faltas usam a **média por aluno** (`media_periodos`, ou média de G1 e G2 se não houver G3). A turma ganhou `nota_media`, e a `media_turma` (função de janela) também é de médias |
| Visão geral para psicólogo, coordenador e professor | Nova função `panorama` (uma consulta com `LATERAL (VALUES …)` que desdobra 16 atributos em níveis): nº de alunos, nota média, % em risco e faltas por nível. A API entrega a cada perfil só as variáveis permitidas (coordenador: rendimento/infraestrutura; psicólogo: bem-estar; professor: todas, **agregadas pela turma**) |
| Dados pessoais agregados no professor | Aceitável pela LGPD por serem coletivos; reforçamos com **k-anonimato**: grupos com menos de 5 alunos não são exibidos (`HAVING count(*) >= 5`) |
| Psicólogo filtra escolas | Se o login for "Todas as escolas", aparece um seletor GP / MS / todas na própria página |
| Estética | Faixa bege + barra azul + banner com ilustração SVG; cards brancos com borda clara (sem borda escura); cantoneira em "L" no topo; KPIs em blocos de cor |
| Elementos fora da tela | Prontuário agora é **pop-up centralizado** com rolagem interna (`max-height: 88vh`), fecha com Esc, clique fora ou botão |
| Campos colados | Cada campo tem **rótulo acima** (`.fld`) e espaçamento de 22 a 28 px entre eles |
| Nomes legíveis | Dicionários `NOME` e `VAL` no `index.html` traduzem colunas e valores (ex.: `tempo_estudo=3` → "5-10h"; `U` → "Urbana"). O banco mantém os nomes técnicos |

**Não feito nesta revisão:** boxplot (o Chart.js não o traz nativamente; ficou o gráfico de barras por nível) e os insights 6.1, 6.3, 6.4 e 6.5 da especificação.

## Revisão 3 — site pronto, testado e verificado visualmente

### Como testar tudo

```bash
python -m scripts.testar_tudo        # 43 testes do backend e da API (banco carregado)
python -m scripts.teste_concorrencia # perda de atualização x bloqueio (Spec 6)
# Navegador (opcional): pip install playwright && playwright install chromium
uvicorn src.api:app --port 8000 &    # e, em outro terminal:
python scripts/teste_visual.py 1366 850 d   # percorre todos os perfis; capturas em /tmp/shots
python scripts/teste_visual.py 390 844 m    # o mesmo em tamanho de celular
```

`testar_tudo` cobre: contagens da carga; as Specs 1, 2, 3, 4, 6 e 7 (inclusive erros de domínio); R3/R4 no `COMMIT`;
panorama com k-anonimato; triagem; radar; matriz de permissões por perfil (15 combinações) e a ausência de colunas
proibidas em cada JSON (LGPD). O roteiro de navegador falha se houver erro de console, erro de JavaScript ou
requisição com status 4xx/5xx.

### O que foi corrigido ao olhar o site de verdade e por quê (princípios de IHC)

| Problema encontrado | Correção | Princípio |
|---|---|---|
| Lista da turma despejava 349 linhas na página | Tabela com rolagem interna e cabeçalho fixo | Controle do usuário; eficiência |
| Tabela de disciplinas cortada no pop-up | Cabeçalhos curtos e quebra de linha nos pop-ups | Visibilidade da informação |
| Salvar notas não atualizava a tabela acima | Atualiza lista, KPIs e pop-up **sem perder os filtros**, com confirmação "✔ Gravado…" | Feedback; consistência |
| Ninguém sabe o número de um aluno | Lista "Alunos que precisam de atenção" (`alunos_em_atencao`), clicável | Reconhecer em vez de lembrar |
| Não se via quem estava logado | Barra superior: "Perfil: Professor · GP · Matemática"; logo volta ao início | Visibilidade do estado do sistema |
| Alerta "Peça apoio!" com apoio já ativo | Mensagem condicional ao estado | Consistência / sem mensagens contraditórias |
| Escalas 1–5 sem significado | "1 · muito baixo … 5 · muito alto" | Linguagem do usuário |
| Números com ponto decimal | Vírgula e milhar à brasileira (`1.044`, `27,9%`) | Convenções do usuário |
| Legendas redundantes em gráficos de uma série | Legenda só com 2+ séries | Minimalismo |
| Quebrava no celular | Layout responsivo (≤700 px empilha tudo) | Flexibilidade |
| Faltava foco visível e papel do pop-up | `:focus-visible`, `role="dialog"`, foco no botão Fechar, Esc | Acessibilidade |
| Fontes e gráficos dependiam da internet | Chart.js e fontes servidos de `/static` | Confiabilidade |
| "Matematica"/"Lingua Portuguesa" sem acento | Nomes corrigidos na carga (`ON CONFLICT … DO UPDATE`) | Qualidade dos dados |
| "ALL" aparecendo na tela | Texto "todas as escolas" | Linguagem do usuário |

### Mudanças de backend nesta revisão

- `alunos_em_atencao` + `GET /api/atencao` (coordenador e psicólogo): triagem por menor média entre alunos em risco.
- Disciplinas recarregadas com `ON CONFLICT (codigo) DO UPDATE`, para que `--recriar` corrija nomes antigos.
- `scripts/testar_tudo.py` e `scripts/teste_visual.py` (novos).
