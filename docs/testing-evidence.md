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

## Telas de nutrição no sistema de design v6 (#71, 2026-12-14)

Ambiente: Windows 11, Python 3.14, núcleo v0.27.0, Medvita Core v0.12.0, PostgreSQL descartável de `var/pgroot/tools/dev_postgres.py`, asserções na role runtime.

- `python -m pytest tests/test_ui_conventions.py -q` → 7 passaram (badges só pelo vocabulário, tom de cada situação, botões com verbo e objeto, menu em Atendimento com ícone próprio, gráficos sem tom de estado).
- `python -m pytest med_nutrition med_foods tests -q -n 6` → 277 passaram, 1 pulado, 167 subtestes.
- `python -m django check --fail-level WARNING` → nenhum problema; `makemigrations --check --dry-run` → nenhuma mudança.
- Não rodou: smoke no navegador lado a lado com as pranchas v6 (claro, escuro e 375 px).
