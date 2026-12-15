# Evidência de testes

Só testes realmente executados, com comando, ambiente e resultado. Serviço indisponível é bloqueio de verificação, nunca aprovação por inferência. Cada epic acrescenta uma seção no formato abaixo; o teste de usabilidade do plano alimentar (RNF-15) e a revisão profissional dos casos de referência das fórmulas (gate G1) também entram aqui, com quem fez e quando.

```markdown
## Epic <nome> (#<número>, <data>)

Ambiente: <sistema>, Python <versão>, núcleo <tag>, Medvita Core <tag>, PostgreSQL <origem>, asserções na role runtime.

- `<comando>` → <resultado>.
- CI do PR <link>: <jobs e situação>.
```

## Fase 1 (epics #2 a #43, 2026-12-01)

Ambiente: Windows 11, Python 3.14, núcleo `v0.15.0`, Medvita Core `v0.4.0`, PostgreSQL 16 descartável deste repositório (`var/pgroot`), asserções na role runtime.

- `python -m pytest -q -n 7` → ver a última linha do PR do epic #43 (a suíte inteira roda em cada PR; cada PR registra o número dele).
- `python -m pytest -m performance tests/test_performance_budget.py -s` → incluir um alimento num plano de 6 refeições × 8 itens e recalcular os totais: mediana 191 ms, máximo 219 ms em 20 execuções (orçamento de 300 ms do RNF-12).
- `tests/test_isolation_matrix.py` → 80 casos: recepção, financeiro, profissional do arquivo compartilhado e do pessoal, administrador e organização B, para perfil, avaliação, inquérito, plano e gestação; quem não lê recebe o mesmo `NotFound` de um registro inexistente.
- `tests/test_end_to_end_consultation.py` → consulta chegou → avaliação pela consulta → gasto energético → resumo no atendimento → plano com as metas do gasto → substituição → plano emitido → atendimento assinado → selos do atendimento, do documento, do plano e da avaliação verificados; dados de demonstração fictícios e idempotentes.
- `med_nutrition/tests/test_trail.py` → leituras de avaliação, inquérito, plano, prescrição, gestação, evolução, aba Nutrição e do destaque do cabeçalho na trilha do prontuário, com a origem; leitura negada não grava.
- `tests/test_policies_conjunction.py` → nenhum `authorized_queryset` fora de `policies.py`; 12 métodos com prontuário × 3 casos incompletos → `NotFound`.
- `tests/test_derived_contracts.py` → o contrato de derivação do núcleo (`assert_derived_access_contract`) passa para plano, refeição, item da refeição (a tabela de 3 saltos), substituto, item do inquérito e item da prescrição.
- `tests/test_docs_links.py` → todo link relativo e âncora dos arquivos Markdown existe.
- `python -m django check --fail-level WARNING`, `makemigrations --check`, `ruff check .`, `ruff format --check .` e `python -m skeleton.system.packages doctor` das duas apps → limpos.
- CI: PRs #53 a #60 verdes (`lint`, `test` em 3.12 e 3.14, `packages`, `performance`, Verificação do PR); #61 e o do epic #43, conforme o CI deles.

**Não executado nesta fase** (cada um fica nas pendências do G1 abaixo): o JavaScript do editor do plano num navegador; o teste de usabilidade com profissionais; a conferência das fórmulas e tabelas contra as fontes primárias; a construção assinada pelo publicador `katua-tech` e a instalação numa homologação.

## Pendências do gate G1

Itens que só uma pessoa qualificada fecha; cada um entra aqui com quem fez, quando e o resultado.

- **Fórmulas de composição corporal** (JP3, JP7, Durnin-Womersley, Faulkner, Petroski, Siri, Brozek) e **classes do SISVAN**: implementadas a partir da literatura secundária (decisão de 2026-12-01), com `checked=False`. Conferir cada coeficiente contra a publicação citada no `FormulaSpec` e acrescentar a `tests/unit/calc_cases` ao menos cinco casos da literatura e três conferidos por profissional; uma correção é uma versão nova da fórmula.
- **Fórmulas de TMB, faixas do IOM, acréscimo por trimestre e METs** (`calc/energy.py`, `calc/pregnancy.py`, `refdata/mets_v1.csv`): mesma situação das de composição corporal; conferir contra as publicações citadas.
- **DRI** (`med_nutrition/refdata/dri_v1.csv`, `calc/dri.py`): valores das tabelas-resumo do IOM e das Academias Nacionais tirados da literatura secundária; conferir cada linha contra as publicações citadas na coluna `source` (versão nova do arquivo se algo mudar).
- **Sinônimos de alérgenos** (`med_nutrition/refdata/allergen_synonyms_v1.csv`): revisão de um nutricionista dos termos de cada grupo (falso negativo é o risco).
- **Teste de usabilidade do editor do plano (RNF-15)**: 3 profissionais montam um plano de 6 refeições; meta de até 10 minutos na média. Roteiro: abrir o paciente, "Novo plano" com metas do gasto energético, 6 refeições com 4 a 6 alimentos cada, uma substituição, finalizar, emitir e imprimir. Registrar aqui os tempos e as observações.
- **UL dos ingredientes de suplemento** (`med_nutrition/refdata/supplement_ingredients_v1.csv`): da literatura secundária; conferir cada faixa contra as publicações do IOM citadas.
- **Tabelas TACO e POF**: converter as planilhas oficiais e conferir a carga (as amostras dos testes são só de formato).
- **Lista do que o nutricionista pode usar** e **grupos de substituição**: revisão de um nutricionista e conferência jurídica das referências.
- **Pacotes da release 0.1.0** (#47): `package build` das duas apps assinado pelo publicador `katua-tech` (a chave é do dono), instalação numa homologação com o núcleo `v0.15.0` e o Core `v0.4.0`, ativação `med_foods` → `med_nutrition`, carga da TACO e da POF oficiais e do catálogo de escopo, recusa de pacote adulterado pela instância, e o fluxo do zero até um plano emitido pela clínica de demonstração (`tools/demo_data.py`).
- **Editor do plano no navegador**: troca ao vivo dos totais e atalhos (`/`, `Enter`, `Ctrl+↑/↓`, `Ctrl+D`) em navegador atual, com leitor de tela nas páginas novas.

## Orçamento das páginas do paciente com o add-on (#68, 2026-12-13)

Ambiente: Windows 11, Python 3.14, núcleo v0.15.0, Medvita Core v0.4.0, PostgreSQL descartável de `var/pgroot/tools/dev_postgres.py`, asserções na role runtime.

- `python -m pytest tests/test_page_budget.py -q -s -m performance` → 1 passou em 12 min 54 s, com 310 páginas (rota × pessoa). Rotas alcançadas: `med_patients` 13, `med_scheduling` 8, `med_records` 8, `med_finance` 2, `med_nutrition` 19, `med_foods` 6.
- O job `performance` do CI excedeu o limite de 20 minutos com esse teste, sem nenhuma falha. Para caber, o nutrólogo saiu do percurso (lê como o médico e o nutricionista) e a primeira abertura de cada URL passou a servir de aquecimento. O limite do job subiu para 35 minutos. Depois disso, `python -m pytest -q -m performance` → 2 passaram em 9 min 30 s, com 251 páginas e as mesmas rotas alcançadas.
- O job `performance` do PR #75 reprovou duas páginas que ficam perto do limite: o plano novo (`med_nutrition:plan_new`, 100 instruções) e as listas do prontuário (`med_records:lists`, 104 instruções), entre 301 e 331 ms. Localmente elas mediam 291 ms e 257 ms. A causa era o próprio teste: ele cronometrava cada abertura com a captura de SQL ligada, e capturar custa tempo em cada instrução. O Medvita Core cronometra sem captura. Agora as instruções são contadas numa abertura à parte, antes das cronometradas. Com isso, `python -m pytest tests/test_page_budget.py -q -s -m performance` → 1 passou em 15 min 20 s, com 251 páginas e as mesmas rotas alcançadas. O plano novo do nutricionista caiu de 291 para 256 ms, as listas do prontuário mediram 251 ms, e só essas duas páginas fora de `KNOWN_OVER` passaram de 240 ms. A abertura a mais por URL alonga o teste; o limite de 35 minutos do job continua com folga.
- A primeira execução reprovou porque o financeiro do Core alcançou só 2 telas e a assertiva exigia 5. Isso mostra que a assertiva de percurso reprova em vez de passar vazia. Agora ela exige que cada app do Core seja alcançada, que cada app do add-on tenha 3 rotas e que a aba do paciente do Nutri seja medida.

Páginas do paciente com o add-on ligado e desligado (mediana de 3, instruções SQL da segunda abertura):

| Paciente | Pessoa | Página | Ligado | Desligado |
|---|---|---|---|---|
| Cinco prontuários | médico | ficha (`med_patients:detail`) | 1359 ms, 832 | 510 ms, 341 |
| Cinco prontuários | nutricionista | aba Nutrição | 981 ms, 579 | — |
| Cinco prontuários | recepção | ficha | 299 ms, 225 | 277 ms, 201 |
| Gestante, várias avaliações | médico | ficha | 681 ms, 455 | 319 ms, 237 |
| Gestante, várias avaliações | nutricionista | aba Nutrição | 672 ms, 406 | — |
| Gestante, várias avaliações | recepção | ficha | 303 ms, 225 | 279 ms, 201 |

O destaque de nutrição no cabeçalho de toda página do paciente custa, para quem lê os prontuários, de 200 a 490 instruções por página, conforme o número de prontuários. Por isso todas as abas do paciente estão em `KNOWN_OVER`, ligadas à #69. Parte do custo é do Medvita Core v0.4.0: com o add-on desligado, a ficha do paciente com cinco prontuários ainda passa de 300 ms para o médico.

## Núcleo v0.27.0 e Medvita Core v0.12.0 (#76, 2026-12-14)

Ambiente: Windows 11, Python 3.14, núcleo `v0.27.0` (wheels da release, `tools/install_core.py`), Medvita Core `v0.12.0`, PostgreSQL descartável de `var/pgroot/tools/dev_postgres.py`, asserções na role runtime. A máquina dividia a CPU com a suíte de outro repositório durante as execuções.

- `python -m django check --fail-level WARNING` e `python -m django makemigrations --check --dry-run` → limpos (depois das migrations de infraestrutura do `W074` e da estrutura de tabelas do `W069`).
- `python -m pytest -q -n 8` → 274 passaram, 1 pulado, 172 subtestes.
- `python -m skeleton.system.packages doctor med_foods --git-ref HEAD` e o mesmo para `med_nutrition` → `ok`, sem problemas.
- `python -m pytest tests/test_page_budget.py -q -s -m performance` → 1 passou em 4 min 47 s. Com o add-on desligado, toda página do paciente fica dentro de 300 ms para todas as pessoas (a ficha com cinco prontuários: 114 ms e 58 instruções para o médico, contra 510 ms e 341 no Core v0.4.0). Com o add-on ligado, ainda sem a #69:

| Paciente | Pessoa | Página | Ligado | Desligado |
|---|---|---|---|---|
| Cinco prontuários | médico | ficha (`med_patients:detail`) | 657 ms, 162 | 114 ms, 58 |
| Cinco prontuários | médico | prontuário (`med_records:patient_section`) | 624 ms, 147 | 240 ms, 66 |
| Cinco prontuários | nutricionista | aba Nutrição | 444 ms, 145 | — |
| Gestante | médico | ficha | 246 ms, 108 | 89 ms, 58 |
| Cinco prontuários | recepção | ficha | 129 ms, 68 | 116 ms, 56 |

`KNOWN_OVER` perdeu as rotas que voltaram ao orçamento para todos (`med_patients:consents`, `coverages`, `guardians` e `privacy`); as outras sete continuam acima com o add-on ligado e ficam com a #69.

## Estado nutricional do paciente numa leitura (#69, 2026-12-13)

Ambiente: Windows 11, Python 3.14, núcleo v0.15.0, Medvita Core v0.4.0, PostgreSQL descartável de `var/pgroot/tools/dev_postgres.py`, asserções na role runtime.

- `python -m pytest med_nutrition/tests/test_patient_status.py -q` → passou. Instruções SQL da segunda chamada de cada contribuição, com paciente de 1 prontuário e 2 avaliações contra paciente de 5 prontuários e 12 avaliações:

| Contribuição | Antes (1 / 5 prontuários) | Depois (1 / 5 prontuários) |
|---|---|---|
| Destaque do cabeçalho (`med_nutrition.status`) | 119 / 379 | 49 / 49 |
| Painel do Resumo (`med_nutrition.latest_panel`) | 52 / 152 | 42 / 42 |

- `python -m pytest -q -n 8` → 278 passaram.
- `python -m pytest tests/test_page_budget.py -q -s -m performance` (seis pessoas, antes da correção do CI do #74) → 1 passou em 11 min 3 s. Instruções SQL das páginas do paciente com cinco prontuários, add-on ligado:

| Pessoa | Página | #68 | #69 | Add-on desligado |
|---|---|---|---|---|
| nutricionista | ficha | 829 | 469 | 341 |
| nutricionista | aba Nutrição | 579 | 329 | — |
| nutricionista | cadastro | 423 | 176 | 100 |
| médico | ficha | 832 | 469 | 344 |

Os tempos dessa execução variaram mais que os da #68: a mesma página com o add-on desligado mediu de 510 a 796 ms para o médico. Por isso a comparação usa as instruções SQL. Todas as rotas da lista `KNOWN_OVER` continuam acima de 300 ms para alguém, também com o add-on desligado, por causa do Medvita Core v0.4.0. A lista não muda.

### Depois do núcleo v0.27.0 e do Medvita Core v0.12.0 (2026-12-14)

Com o painel de resumo adiado (`SlotContribution(deferred=True)`), o estado lido uma vez por requisição (`request_memo` em `NutritionService.patient_status`) e, nas políticas, o espaço, a escrita no espaço, o prontuário e os prontuários do paciente guardados pela requisição (o `visible` da aba, o destaque e os painéis de uma página perguntavam cada um de novo).

- `python -m pytest med_nutrition med_foods tests -q -n 6` → 277 passaram, 1 pulado, 181 subtestes.
- Instruções SQL da aba Prontuário e da aba Nutrição, nutricionista, gestante com várias avaliações (contadas por um teste de sonda descartável, que atribui cada instrução ao código que a fez):

| Página | Desligado | Ligado, antes | Ligado, depois |
|---|---|---|---|
| aba Prontuário (`med_records:patient_section`) | 64 | 97 | 88 |
| aba Nutrição (`med_nutrition:patient_section`) | — | 95 | 76 |

Das 24 instruções a mais na aba Prontuário, 8 vêm do núcleo ao rodar as contribuições e o `visible` da aba (cada um num ponto de salvamento próprio), 6 são o registro das leituras na trilha (perfil e avaliação mostrados), 4 são o estado (uma por tipo, para todos os prontuários), e o resto é o espaço, os prontuários e o perfil, uma vez cada.

- `python -m pytest tests/test_page_budget.py -q -s -m performance` com `KNOWN_OVER` vazio, antes da memória das políticas → 1 falhou: a ficha, o cadastro, a linha do tempo e a aba Agenda voltaram para dentro do orçamento; a aba Prontuário (342 a 433 ms) e a aba Nutrição (344 a 386 ms) ainda passavam de 300 ms. A máquina estava ocupada por outra suíte, e a mesma aba Prontuário com o add-on desligado mediu de 241 a 337 ms. O job `performance` do CI decide a lista.

- Job `performance` do PR #75, com `KNOWN_OVER` vazio: a ficha, o cadastro, a linha do tempo e a aba Agenda ficaram dentro do orçamento nas duas execuções. Na primeira, só a aba Prontuário passou (321 a 331 ms, 88 a 93 instruções, contra 239 a 241 ms e 66 com o add-on desligado). Com o painel do prontuário também adiado e o peso lido junto com as avaliações, a segunda execução caiu para 83 a 85 instruções, mas o executor estava cerca de 30 % mais lento: a aba Prontuário mediu 320 ms **com o add-on desligado** (394 a 413 ligado), e os exames (303 a 310 ms) e a aba Nutrição (316 a 337 ms) também passaram.
- As três rotas entraram em `KNOWN_OVER` com a #81, que traz de volta o que é do add-on e abre no Medvita Core o custo base da aba Prontuário. O que o add-on ainda acrescenta, cerca de 15 instruções por página, está detalhado lá.

## Telas de nutrição no sistema de design v6 (#71, 2026-12-14)

Ambiente: Windows 11, Python 3.14, núcleo v0.27.0, Medvita Core v0.12.0, PostgreSQL descartável de `var/pgroot/tools/dev_postgres.py`, asserções na role runtime.

- `python -m pytest tests/test_ui_conventions.py -q` → 7 passaram (badges só pelo vocabulário, tom de cada situação, botões com verbo e objeto, menu em Atendimento com ícone próprio, gráficos sem tom de estado).
- `python -m pytest med_nutrition med_foods tests -q -n 6` → 277 passaram, 1 pulado, 167 subtestes.
- `python -m django check --fail-level WARNING` → nenhum problema; `makemigrations --check --dry-run` → nenhuma mudança.
- Não rodou: smoke no navegador lado a lado com as pranchas v6 (claro, escuro e 375 px).

## Abas do paciente com o add-on de volta ao orçamento, primeira parte (#81, 2026-12-14)

Sonda temporária (não versionada) que conta as instruções SQL de cada aba por origem, com o add-on ligado e desligado, na paciente gestante do cenário do teste de orçamento:

| Aba | Antes (ligado / desligado) | Depois (ligado / desligado) |
|---|---|---|
| Prontuário (`med_records:patient_section`) | 83 / 64 | 83 / 64 |
| Exames (`med_records:patient_labs`) | 66 / 50 | 66 / 50 |
| Nutrição (`med_nutrition:patient_section`) | 75 / — | 69 / — |

O que mudou na aba Nutrição:

- `trail.record` é o único caminho das leituras do Nutri para a trilha do prontuário e guarda, pela requisição, o alvo já registrado: o Core grava uma linha por pessoa, ação, alvo e origem em 5 minutos, qualquer que seja o `via`, e a segunda chamada só custava a conferência. A avaliação mais recente, registrada pelo destaque do cabeçalho e de novo pela lista da aba, passa a custar uma vez.
- A aba lê os prontuários do paciente por `policies.patient_charts`, a mesma leitura guardada do destaque e do `visible` da aba, e cada prontuário lido fica guardado para `clinical_chart`: o perfil e as listas não leem o prontuário de novo.

O que sobra nas abas Prontuário e Exames não é leitura do Nutri que dê para tirar daqui:

- 6 instruções das três leituras registradas pelo destaque (avaliação, gestação e plano): o `record_read` do Core carrega o prontuário e confere a deduplicação a cada alvo.
- 2 instruções de ponto de salvamento por contribuição de encaixe, que o núcleo abre em volta de cada `context`.
- 3 consultas do casco a mais na primeira resposta quando a aba tem um painel adiado, que somem com o painel desenhado na hora (o painel, porém, custa 5).

Elas ficam em issues do Medvita Core e do núcleo, e as três abas seguem em `KNOWN_OVER` até lá.

- `python -m pytest med_nutrition med_foods tests -q -n 6` — 284 passaram, 1 pulado, 181 subtestes (antes do teste novo da trilha)
- `python -m pytest med_nutrition/tests/test_trail.py` — 2 passaram
- `python -m pytest tests/test_page_budget.py -m performance` — passou, com as três abas em `KNOWN_OVER`

## Núcleo v0.29.0 e Medvita Core v0.15.0, abas do paciente de volta ao orçamento (#86 e #81, 2026-12-15)

Ambiente: Windows 11, Python 3.14, núcleo `v0.29.0` (wheels da release, `tools/install_core.py`), Medvita Core `v0.15.0`, PostgreSQL descartável de `var/pgroot/tools/dev_postgres.py`, asserções na role runtime.

- `python -m django check --fail-level WARNING` e `python -m django makemigrations --check --dry-run` → limpos, sem migration nova.
- `ruff check .` e `ruff format --check .` → limpos.
- `python -m pytest -q -n 4` → 289 passaram, 1 pulado, 186 subtestes, em 16 min 4 s.
- `python -m pytest tests/test_page_budget.py -q -s -m performance`, com `KNOWN_OVER` vazio → 1 passou em 5 min 22 s, com 306 páginas (rota × pessoa). Nenhuma passou de 80 % do orçamento (240 ms). Rotas alcançadas: `med_patients` 17, `med_scheduling` 18, `med_records` 28, `med_finance` 1, `med_nutrition` 18, `med_foods` 6.

As três abas que estavam em `KNOWN_OVER` (mediana de 3 e instruções SQL da segunda abertura, médico e nutricionista, nos dois pacientes do cenário):

| Aba | Ligado | Desligado | Antes, ligado (núcleo v0.27.0, Core v0.12.0) |
|---|---|---|---|
| Prontuário (`med_records:patient_section`) | 98 a 127 ms, 63 a 64 | 79 a 91 ms, 55 | 321 a 413 ms, 83 a 85 |
| Exames (`med_records:patient_labs`) | 88 a 117 ms, 56 a 57 | 68 a 94 ms, 48 | 243 a 310 ms, 66 a 71 |
| Nutrição (`med_nutrition:patient_section`) | 93 a 125 ms, 60 a 61 | — | 250 a 337 ms, 76 a 78 |

O tempo caiu mais que as instruções. Antes, na aba Nutrição, só cerca de 80 ms eram banco; o resto era montar os querysets de autorização do núcleo, 41 vezes por requisição. Na v0.29.0 eles são montados uma vez por requisição (alaorneto/skeleton#1343). A aba Prontuário do Core também ficou mais barata (alaorneto/medvita-core#364 e #372). `KNOWN_OVER` fica vazio.
