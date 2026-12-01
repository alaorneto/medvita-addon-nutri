# Especificação: Nutrição clínica (`med_nutrition`)

`io.medvita.nutrition`. A nutrição clínica dos pacientes de uma clínica, plugada no prontuário do Medvita Core sem mudar as telas dele. Depende de Pacientes, Agenda médica e Prontuário (do Core) e de Alimentos (`med_foods`). Esta especificação cresce a cada epic; hoje cobre a fundação (epic #13), a avaliação antropométrica (epic #19) e o gasto energético e a gestação (epic #25).

## Contract

### Modelo de dados

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `NutritionWorkspace` | contêiner (`SecuredRecord`, exposto) | `name`, `is_default` | Um por organização; quem o lê usa o módulo |
| `NutritionProfile` | derivada (`workspace`), clínica | `workspace`, `chart`, `archive`, `patient` (imutáveis, `PROTECT`), `dietary_pattern`, `restrictions` (códigos), `intolerances`, `preferences`, `goal`, `last_entry_at` | Um vivo por prontuário. Alergias ficam na lista do prontuário (Core). Conteúdo em `sensitive_fields` |
| `ScopeCatalogItem` | global | `kind`, `code`, `label`, `group`, `reference`, `catalog_version`, `is_current` | A lista do pacote (`refdata/scope_catalog_v1.csv`), escrita só por `load_scope_catalog`. Não libera nada |
| `NutritionistScopeSelection` | derivada (`workspace`) | `kind`, `item_code`, `enabled`, `decided_by`, `decided_by_council_label`, `decided_at`, `note` | O que a organização liberou ao nutricionista; um vivo por item |

As referências `chart` (`med_records.PatientChart`), `archive` (`med_records.Archive`) e `patient` (`med_patients.Patient`) são integridade: o dado dessas apps é lido só pelos serviços delas.

### Avaliação nutricional (epic #19)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `Assessment` | derivada (`workspace`), clínica, selável | `code` (`A` + 8 dígitos, sequência `med_nutrition.assessment`), `assessed_at`, `author`, `encounter` (opcional), `supersedes`, `sex`, `age_days` e `age_months` (fotografias), `status` (`draft`, `final`), `bmi`, `bmi_class`, `bmi_zscore`, `bmi_formula_version`, `note` | Finalizar sela (medidas e resultados entram no selo); correção é uma avaliação nova com `supersedes` |
| `AnthropometricMeasure` | derivada (`assessment`), `seal_parent` | `measure`, `value` | Códigos e faixas válidas em `calc/anthropometry.py` |
| `BodyCompositionResult` | derivada (`assessment`), `seal_parent` | `protocol_code`, `protocol_version`, `fat_formula`, `fat_formula_version`, `inputs`, `body_density`, `fat_percent`, `fat_mass_kg`, `lean_mass_kg`, `checked`, `source` | Um por protocolo calculado (RN-06) |
| `GrowthAssessment` | derivada (`assessment`), `seal_parent` | `indicator`, `reference` (`who2006`, `who2007`), `formula_version`, `value`, `zscore`, `percentile`, `classification` | Só abaixo de 19 anos |

**Motor de cálculo** (`calc/`, puro, `Decimal`): registro de fórmulas versionadas com impressões digitais congeladas (`tests/formula_fingerprints.json`); IMC e classes de adulto da OMS; composição corporal por JP3 (homens e mulheres), JP7, Durnin-Womersley, Faulkner e Petroski (homens e mulheres), com Siri e Brozek; escore-z e percentil pelas tabelas LMS oficiais da OMS (`refdata/who_growth`, conferidas pelo SHA-256), com a restrição da OMS além de ±3 nos indicadores de peso e as classes do SISVAN. RN-01: abaixo de 228 meses o IMC é classificado pelo escore-z; a partir daí, pelas faixas de adulto.

**Fórmulas não conferidas.** Por decisão de 2026-12-01, os coeficientes das equações de composição corporal (e as faixas do SISVAN) vêm da literatura secundária: cada `FormulaSpec` tem `checked=False`, as telas mostram "Fórmula não conferida contra a publicação original" e os casos de referência de `tests/unit/calc_cases` são um cálculo independente da mesma equação. A conferência contra a publicação original, por um profissional, é item do gate G1 (`docs/testing-evidence.md`). As tabelas da OMS são os arquivos oficiais (`checked=True`), e 108 valores de desvio-padrão publicados nas planilhas da OMS reproduzem o escore-z com duas casas.

**Serviço** `AssessmentService`: `start` (fotografa sexo e idade do paciente), `assessment` (grava a leitura na trilha), `assessments`, `protocols` (aplicáveis e o motivo dos outros), `set_measures` (faixas válidas; limpa os resultados), `compute` (IMC, indicadores da OMS para a idade e os protocolos escolhidos, cada um com código e versão), `finalize` (sela, publica `med_nutrition.assessment_finalized` com código, prontuário, paciente e situação, e grava a seção `assessment_summary` no atendimento em rascunho do mesmo autor; a recusa do Core não desfaz a finalização) e `supersede`. Só o autor altera o rascunho.

**Telas**: aba Nutrição com as avaliações e "Nova avaliação"; `assessment_edit` (medidas em grade, protocolos aplicáveis, resultados), `assessment_finalize` (página de confirmação), `assessment` e a impressão, `evolution_chart` (peso e IMC das avaliações finalizadas) e `growth_chart` (curvas da OMS de z −3 a +3 com os pontos), em SVG desenhado no servidor (`charts.py`, sem `style=` nem script) com tabela alternativa. As entradas pela consulta e pelo rascunho do atendimento são POST: a da consulta abre o prontuário e o atendimento pelo serviço do Core, como "Atender".

**Encaixes**: `med_nutrition.status` no cabeçalho do paciente (último peso e IMC com a classe) e `med_nutrition.latest_panel` no Resumo (últimas cinco avaliações), a partir da primeira avaliação finalizada; a leitura vai para a trilha.

### Gasto energético e gestação (epic #25)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `EnergyAssessment` | derivada (`assessment`), `seal_parent` | `bmr_formula`, `bmr_formula_version`, `bmr_kcal`, `activity_factor`, `activities` (código, rótulo, MET, minutos, dias), `activities_kcal`, `clinical_adjustments` (código, kcal, motivo), `adjustments_kcal`, `tee_kcal`, `target_kcal`, `target_macros`, `checked` | Um por avaliação; selado com ela |
| `PregnancyFollowUp` | derivada (`workspace`), clínica | `lmp_date`, `ultrasound_date`, `ultrasound_weeks`, `pre_pregnancy_weight_kg`, `height_cm`, `pre_pregnancy_bmi` (calculado), `twins`, `status`, `ended_on`, `started_by` | Uma ativa por prontuário; a avaliação feita com ela ativa guarda `pregnancy` |

- **TMB** (`calc/energy.py`): Harris-Benedict 1919 e revisada (1984), Mifflin-St Jeor, Cunningham e Katch-McArdle (só com massa magra calculada), FAO/OMS/UNU 2001 por faixa etária e EER do IOM 2005 (que já inclui a atividade: o fator vira 1). Nenhuma fórmula vem escondida (RN-02). Atividades em METs pelo catálogo `refdata/mets_v1.csv`; o GET soma TMB × fator, atividades e ajustes clínicos, e a tela e o documento mostram as quatro parcelas (RN-03).
- **Gestação** (`calc/pregnancy.py`): idade gestacional pela DUM ou pelo ultrassom; faixas de ganho do IOM 2009 pelo IMC pré-gestacional (obrigatório, RN-04), inclusive gemelar; acréscimo energético do 2º e do 3º trimestre, que entra no GET como ajuste clínico identificado. Página `pregnancy` com o ganho de cada avaliação contra a faixa esperada; o cabeçalho do paciente mostra "Gestante · N semanas".
- Os exames do Core fotografam o trimestre pelo provedor `med_nutrition.pregnancy` (`register_pregnancy_status_provider`).
- Como as de composição corporal, as fórmulas de TMB, as faixas do IOM, o acréscimo por trimestre e os METs vêm da literatura secundária (`checked=False`), com a conferência no gate G1.

### Acesso em conjunção

Ler ou escrever conteúdo clínico exige **as duas** coisas: a ação no `NutritionWorkspace` (serviços de acesso do núcleo) e o prontuário do paciente legível — `RecordsService().chart`; para escrever, `ChartInfo.writable`. Tudo passa por `policies.py`:

| Função | O que faz |
|---|---|
| `workspace(actor, write=False)` | O espaço padrão; `NotFound` ilegível, `Forbidden` só leitura |
| `clinical_chart(*, actor, chart_id, write=False)` | O prontuário pelo serviço do Core; `NotFound` ilegível; `Forbidden("chart_read_only")` |
| `clinical_queryset(model, *, actor, action, chart_id=None)` | Linhas autorizadas no espaço **e** do prontuário (ou dos arquivos legíveis) |
| `clinical_row(...)`, `require_clinical_create(...)` | Uma linha e a criação, com as duas condições |
| `workspace_queryset(...)`, `require_workspace_create(...)` | Tabelas do espaço sem paciente (seleção, e depois modelos e produtos) |

A recepção não recebe concessão no espaço; num consultório com arquivo por profissional, a separação do arquivo vale para o Nutri. A organização B e a app desativada respondem como inexistente.

### O que o nutricionista pode prescrever e pedir

- `council.council_scope(actor)` lê a ficha ativa do profissional na agenda (`SchedulingService.my_professional`): **CRM ativo** pode tudo, inclusive injetáveis (o ato médico não depende da lista); **CRN ativo** pode só o que a organização liberou; sem ficha, ficha inativa ou outro conselho, nada (falha fechada).
- A lista do pacote (`ScopeCatalogItem`) traz categorias de suplemento, tipos de produto, ingredientes, fitoterápicos, exames e painéis (os dois últimos com os códigos do catálogo de exames do Core). Só oferece opções.
- A seleção (`set_scope`) exige `apps.manage` **e** ficha ativa com CRN **e** alteração no espaço, conferidos no serviço e na página; troca a seleção inteira com CAS por um `token` do estado e registra quem decidiu, com o conselho, e quando. `scope_version` expõe esse estado para ser fotografado na prescrição e no pedido de exame. Desmarcar não altera documento já emitido.
- A tela é declarada em `administration.screens` (Configurações → Apps). O núcleo guarda a rota com `apps.manage` (403 para quem não tem); um administrador sem CRN vê a lista só para leitura, com o motivo. Sem seleção, a tela inicial avisa quem pode configurar.

### Seções do prontuário

Registradas no Core por `register_section_type` (validadas, gravadas e seladas por ele):

| Código | Campos |
|---|---|
| `med_nutrition.nutrition_anamnesis` (v1) | hábito intestinal, ingestão hídrica (0–10.000 ml/dia), apetite, mastigação, histórico de dietas, atividade física, sono (0–24 h), uso de suplementos, álcool, tabagismo; texto livre |
| `med_nutrition.assessment_summary` (v1) | peso, estatura, IMC, classificação, % de gordura e protocolo, TMB e fórmula, GET, meta energética; texto livre |

`create_templates` cria no arquivo clínico os modelos "Consulta de nutrologia" e "Consulta de nutrição" com as duas seções.

### Encaixes e registries do Core

| Onde | Contribuição | Mostra |
|---|---|---|
| `med_patients.tabs` | `med_nutrition.nutrition_tab` | Aba "Nutrição" (perfil nutricional, edição) |
| `med_records.clinical_highlights` | `med_nutrition.clinical` | Padrão alimentar e restrições na faixa clínica |
| `med_records.chart_overview` | `med_nutrition.overview` | O perfil do prontuário, com o link para a aba |
| `med_scheduling.appointment_actions` | `med_nutrition.assess` | "Avaliação nutricional" na consulta que chegou ou está em atendimento (leva à aba até a avaliação existir) |
| `med_records.encounter_draft_actions` | `med_nutrition.assess_draft` | "Avaliação nutricional desta consulta" no editor do rascunho |

Cada contribuição reautoriza pelo serviço da app; a que mostra conteúdo clínico grava a trilha do prontuário (`record_read`, `via` com o nome do encaixe). Os destaques do cabeçalho, os avisos e o painel do Resumo chegam com a avaliação e o plano.

Registries: linha do tempo (`med_nutrition.timeline`, só títulos), relatório do titular (`med_nutrition.data`, contagens e datas), guarda de retenção (`med_nutrition.retention`: veta anonimizar paciente com registro do Nutri nos últimos 20 anos), passo de configuração (`med_nutrition.setup`) e finalidade de consentimento (`med_nutrition.patient_app`, para a publicação do plano na fase 2).

### Perfis de acesso

O manifesto declara **Nutricionista** (`med_nutrition.nutritionist`) e **Nutrólogo** (`med_nutrition.nutrologist`), com leitura e alteração do espaço, e contribui com o mesmo para Profissional de saúde e Médico do Core; `med_foods` contribui com a biblioteca de alimentos para os dois perfis. Perfil nunca dá capacidade: o que a pessoa prescreve vem do conselho na ficha. A página do `setup` vem com os grupos desses perfis marcados.

### Telas

| Rota | Página |
|---|---|
| `home` | Conselho do ator e o que ele prescreve; aviso da lista pendente; criação dos modelos de atendimento |
| `setup`, `screen_setup` | Configuração do espaço |
| `settings_scope` | O que o nutricionista pode prescrever |
| `patient_section` | Aba Nutrição do paciente: perfil nutricional por arquivo clínico, com edição (CAS); `no-store`, sem o nome do paciente no título |
| `appointment_assess`, `draft_assess` | Entradas pela consulta e pelo rascunho do atendimento |

## Acceptance

- Recepção, profissional de outro arquivo pessoal e organização B não leem o perfil; o administrador lê; com a app desativada, `Unavailable`.
- Escrita exige alteração no espaço **e** prontuário alterável; senão `NotFound`, `Forbidden` ou `Forbidden("chart_read_only")`; todo método com `chart_id` nega nos três casos incompletos (teste por introspecção).
- Nenhum módulo da app chama `authorized_queryset` fora de `policies.py` (teste com `ast`).
- Sem seleção, um nutricionista não pode nada; CRM ativo pode tudo; a seleção só muda por quem tem `apps.manage` e CRN ativo, com CAS e registro de quem decidiu.
- As seções são validadas e seladas pelo Core; o selo confere depois da assinatura.
- Cada contribuição passa no contrato de encaixes do núcleo (`assert_slot_contract`).
- A guarda veta anonimizar dentro de 20 anos do último registro e libera depois.
