# API de serviços: Nutrição clínica (`med_nutrition`)

## Visão geral

`NutritionService` dá a outras apps (o portal do Business, os lembretes do Pro, os indicadores) o espaço da nutrição clínica, o perfil nutricional do paciente e o escopo do que o ator pode prescrever. Todo método clínico exige o espaço **e** o prontuário legível (ou alterável), lido pelo serviço do Medvita Core.

## Dependência

`app_id`: `io.medvita.nutrition`. Declare em `dependencies` a faixa da linha minor instalada (`">=0.1.0,<0.2.0"` a partir da primeira release) e importe só `applications.med_nutrition.service_api`. O contrato geral é o do núcleo: <https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/service-api.md>.

## Serviços

### `NutritionService`

| Método | O que faz |
|---|---|
| `setup(*, actor, member_group_ids=(), idempotency_key)` | Cria o espaço único e o compartilha com os grupos (capacidade `access.manage`); `Conflict("already_set_up")` com outra chave |
| `workspace(*, actor)`, `is_set_up(*, actor)` | O espaço, com `writable`; sim ou não para a lista de configuração |
| `profile(*, actor, chart_id)` | O perfil nutricional do prontuário, ou `None` |
| `update_profile(*, actor, chart_id, data, expected_revision=None)` | Cria (`None`) ou altera com CAS; `Forbidden("chart_read_only")` para prontuário só legível |
| `my_scope(*, actor)` | O `CouncilScope` do ator: CRM ativo tudo, CRN ativo a seleção, o resto nada |
| `can_configure_scope(*, actor)` | `apps.manage` **e** CRN ativo **e** espaço alterável |
| `scope_items(*, actor)`, `scope_version(*, actor)` | A lista corrente com o que está liberado; o estado da seleção (`token`, contagem, quem decidiu e quando) |
| `set_scope(*, actor, enabled, expected_token, note="")` | Troca a seleção inteira, com CAS pelo `token` |
| `create_templates(*, actor, archive_id=None, idempotency_key)` | Modelos de atendimento de nutrologia e nutrição no arquivo clínico, pelo serviço do prontuário |

As docstrings trazem autorização, erros e efeitos de cada método.

### `AssessmentService`

| Método | O que faz |
|---|---|
| `start(*, actor, chart_id, encounter_id=None, idempotency_key)` | Rascunho de avaliação, com sexo e idade fotografados |
| `assessment(*, actor, assessment_id)`, `assessments(*, actor, chart_id)` | Uma avaliação (leitura na trilha) e a lista do prontuário |
| `protocols(*, actor, assessment_id)` | Protocolos de composição, aplicáveis ou com o motivo |
| `set_measures(*, actor, assessment_id, measures, expected_revision)` | Troca as medidas do rascunho (faixas válidas); limpa os resultados |
| `compute(*, actor, assessment_id, protocols=(), expected_revision)` | IMC, indicadores da OMS e os protocolos escolhidos |
| `finalize(*, actor, assessment_id, expected_revision)` | Sela, publica o evento e grava o resumo no atendimento em rascunho do autor |
| `supersede(*, actor, assessment_id, idempotency_key)` | Rascunho novo que corrige uma avaliação finalizada |
| `energy_formulas(*, actor, assessment_id, pa_level="")` | Fórmulas de TMB aplicáveis, com o motivo das outras |
| `set_energy(*, actor, assessment_id, bmr_formula, activity_factor, activities=(), clinical_adjustments=(), target_kcal=None, target_macros=(), pa_level="", expected_revision)` | Gasto energético do rascunho, com a fórmula, a versão e as quatro parcelas |

### `PregnancyService`

| Método | O que faz |
|---|---|
| `start(*, actor, chart_id, data, idempotency_key)` | Inicia o acompanhamento; calcula o IMC pré-gestacional; uma ativa por prontuário |
| `active(*, actor, chart_id)` | A gestação ativa, com idade gestacional, trimestre e faixa do IOM |
| `update(*, actor, pregnancy_id, data, expected_revision)`, `end(*, actor, pregnancy_id, ended_on, expected_revision)` | Corrige ou encerra, com CAS |

### `SurveyService`

| Método | O que faz |
|---|---|
| `start(*, actor, chart_id, kind, reference_date=None, encounter_id=None, lactating=False, idempotency_key)` | Rascunho de inquérito; fotografa sexo, idade e fase (gestação ativa ou lactante) |
| `survey(*, actor, survey_id)` | O inquérito com itens e totais; grava a leitura na trilha do prontuário |
| `surveys(*, actor, chart_id)` | Os inquéritos do prontuário, com a energia do dia |
| `add_item(*, actor, survey_id, data, expected_revision)` | Inclui um alimento, fotografado da biblioteca, e recalcula os totais |
| `update_item(*, actor, survey_id, item_id, data, expected_revision)` | Muda quantidade, medida, refeição ou frequência; o alimento fica |
| `remove_item(*, actor, survey_id, item_id, expected_revision)` | Retira o item (exclusão lógica) e recalcula |
| `finalize(*, actor, survey_id, note="", expected_revision)` | Sela o inquérito com os itens; `Conflict("empty")` sem itens |
| `adequacy(*, actor, survey_id)` | A comparação dos totais com a DRI do perfil fotografado |

O `expected_revision` dos itens é o do inquérito: toda mudança de item move a revisão dele.

## DTOs

| DTO | Campos |
|---|---|
| `WorkspaceInfo` | `sysid`, `name`, `is_default`, `revision`, `writable` |
| `ProfileInput` | `dietary_pattern`, `restrictions` (códigos), `intolerances`, `preferences`, `goal` |
| `ProfileInfo` | `sysid`, `chart_id`, `patient_id`, `dietary_pattern`, `restrictions`, `intolerances`, `preferences`, `goal`, `last_entry_at`, `revision` |
| `CouncilScope` | `council`, `council_label`, `active`, `allowed` (pares tipo, códigos; `None` = todos), `injectables`; `codes(kind)`, `allows(kind, code)`, `empty` |
| `ScopeItemInfo` | `kind`, `code`, `label`, `group`, `reference`, `enabled` |
| `ScopeVersion` | `token`, `enabled_count`, `decided_by_council_label`, `decided_at` |
| `AssessmentHeader` | `sysid`, `code`, `chart_id`, `patient_id`, `assessed_at`, `status`, `author_id`, `weight_kg`, `bmi`, `bmi_class`, `revision` |
| `AssessmentInfo` | `header`, `encounter_id`, `supersedes_id`, `sex`, `age_days`, `age_months`, `bmi_zscore`, `note`, `measures`, `compositions`, `growth`, `sealed`, `seal_digest`, `writable` |
| `SurveyItemInput`, `SurveyItemInfo`, `SurveyHeader`, `SurveyInfo`, `DriComparisonInfo` | O item a incluir (`food_ref`, `quantity`, `measure` `""`/`"serving"`/sysid, `meal`, `times`, `period`), o item fotografado com as gramas por dia, o inquérito com os totais sem arredondar e `incomplete`, e cada nutriente contra a DRI (`status`, `percent`, `checked`) |
| `EnergyInfo`, `EnergyOption`, `PregnancyInput`, `PregnancyInfo` | O gasto energético da avaliação, as fórmulas aplicáveis e a gestação |
| `CompositionInfo`, `GrowthInfo`, `ProtocolOption`, `FinalizeResult` | Resultados de composição (com protocolo, versão e `checked`), indicadores da OMS, protocolos aplicáveis e o resultado da finalização (`summary_saved`, `summary_reason`) |

## Eventos publicados

`med_nutrition.assessment_finalized` (`code`, `chart`, `patient`, `status`). O plano e a prescrição publicam os deles nos epics seguintes.

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
