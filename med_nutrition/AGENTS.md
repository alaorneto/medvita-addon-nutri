# med_nutrition

Regras do núcleo, da suíte e do repositório: [`AGENTS.md` da raiz](../AGENTS.md), que aponta para os do Skeleton e do Medvita Core e vale integralmente aqui (inclusive o acesso em conjunção e o motor de cálculo).

## Propósito e limites

Nutrição clínica: perfil nutricional, avaliação, gasto energético, inquérito, plano alimentar, prescrição de suplementos e gestação dos pacientes cujos prontuários o profissional lê. Os pacientes, o prontuário, a agenda e os exames são do Medvita Core e só são lidos pelos serviços dele; os alimentos são do `med_foods`.

## Tabelas

- Contêiner `NutritionWorkspace` (um por organização). Toda outra tabela deriva dele.
- Clínicas (base abstrata `ClinicalRecord`): `workspace`, `chart`, `archive`, `patient` imutáveis; o conteúdo em `sensitive_fields`. Hoje: `NutritionProfile` (um vivo por prontuário), `Assessment`, `DietarySurvey` e `MealPlan` (selados ao finalizar, com as filhas por `seal_parent`; no plano, a revisão dele é o CAS de toda mudança dos filhos) e `PregnancyFollowUp` (uma ativa por prontuário).
- Global `ScopeCatalogItem` (lista do pacote, só por `load_scope_catalog`) e derivada `NutritionistScopeSelection` (o que a organização liberou; `decided_by_council_label` em `personal_fields`).

## Invariantes

- Todo acesso clínico passa por `policies.py`; `authorized_queryset(` em outro módulo derruba `tests/test_policies_conjunction.py`, que também prova a negação nos três casos incompletos para todo método com `chart_id`.
- O que se prescreve vem de `council.council_scope`: CRM ativo tudo; CRN ativo só a seleção; o resto nada. Um item de prescrição passa por `council.item_allowed` (categoria, tipo e cada ingrediente) no acréscimo e na emissão; o pedido de exame do Core, por `council.lab_scope`.
- `last_entry_at` do perfil e as datas das avaliações e dos inquéritos alimentam a guarda de retenção de 20 anos (`integration.py`).
- Um item de inquérito ou de plano fotografa o alimento (nome, versão da tabela, nutrientes): os totais nunca releem a base.
- Dados de referência lidos em memória (`refdata/*.csv`) têm o SHA-256 em `refdata/SHA256SUMS`, conferido por teste.
- Leitura de conteúdo clínico (página e encaixes) grava a trilha do prontuário com `RecordsService.record_read`.

## Testes e documentação

`python -m pytest med_nutrition/tests tests/test_policies_conjunction.py -q -n auto`. A especificação está em `docs/` desta app.
