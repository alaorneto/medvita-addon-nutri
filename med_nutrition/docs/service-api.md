# API de serviços: Nutrição clínica (`med_nutrition`)

## Visão geral

`NutritionService` dá a outras apps (o portal, as mensagens e os indicadores do Business) o espaço da nutrição clínica, o perfil nutricional do paciente e o escopo do que o ator pode prescrever. Todo método clínico exige o espaço **e** o prontuário legível (ou alterável), lido pelo serviço do Medvita Core.

## Dependência

`app_id`: `io.medvita.nutrition`. Declare em `dependencies` a faixa da linha minor instalada (`">=0.1.0,<0.2.0"` a partir da primeira release) e importe só `applications.med_nutrition.service_api`. O contrato geral é o do núcleo: <https://github.com/alaorneto/skeleton/blob/v0.43.0/docs/service-api.md>.

## Serviços

### `NutritionService`

| Método | O que faz |
|---|---|
| `setup(*, actor, member_group_ids=(), idempotency_key)` | Cria o espaço único e o compartilha com os grupos (capacidade `access.manage`); `Conflict("already_set_up")` com outra chave |
| `access_groups(*, actor)` | Desde 0.4.0. Os grupos com que o espaço está compartilhado (capacidade `access.manage`) |
| `set_access_groups(*, actor, group_ids, expected_group_ids)` | Desde 0.4.0. Compartilha o espaço com exatamente estes grupos: concede aos novos e revoga dos retirados; `Conflict("stale_revision")` quando os grupos mudaram desde `expected_group_ids` |
| `workspace(*, actor)`, `is_set_up(*, actor)` | O espaço, com `writable`; sim ou não para a lista de configuração |
| `pending_work(*, actor)` | Desde 0.4.0. O que espera a própria pessoa: os planos e avaliações que ela deixou em rascunho e os planos finalizados dela que vencem de hoje a sete dias, no dia da clínica, sem outro mais novo no prontuário; até cinco de cada, em três consultas. Só código, paciente e datas; `NotFound` sem espaço legível |
| `patient_status(*, actor, patient_id)` | Desde 0.2.0. O que as páginas do paciente mostram: as cinco avaliações finalizadas mais novas, a gestação ativa e o plano vigente, em todos os prontuários legíveis, com um número de consultas que não cresce com os prontuários nem com o histórico. Paciente sem prontuário legível recebe o estado vazio; não grava leitura na trilha. Lido uma vez por requisição (`request_memo` do núcleo, guardado só para a mesma pessoa, organização e tipo de contexto); um registro gravado na requisição faz a próxima chamada ler de novo |
| `profile(*, actor, chart_id)` | O perfil nutricional do prontuário, ou `None` |
| `update_profile(*, actor, chart_id, data, expected_revision=None)` | Cria (`None`) ou altera com CAS; `Forbidden("chart_read_only")` para prontuário só legível |
| `my_scope(*, actor)` | O `CouncilScope` do ator: CRM ativo tudo, CRN ativo a seleção, o resto nada |
| `can_configure_scope(*, actor)` | `apps.manage` **e** CRN ativo **e** espaço alterável |
| `scope_items(*, actor)`, `scope_version(*, actor)` | A lista corrente com o que está liberado; o estado da seleção (`token`, contagem, quem decidiu e quando) |
| `set_scope(*, actor, enabled, expected_token, note="")` | Troca a seleção inteira, com CAS pelo `token`; aceita os códigos da lista do pacote e os itens próprios ativos |
| `add_scope_item(*, actor, data, idempotency_key)` | Desde 0.2.0. Acrescenta um item próprio (`ScopeItemInput`) à lista, com código `org.<nome>`, desmarcado; mesma autorização de `set_scope` |
| `set_scope_item_active(*, actor, item_id, active, expected_revision)` | Desde 0.2.0. Desativa (e tira da seleção) ou reativa um item próprio |
| `can_validate(*, actor)` | Desde 0.2.0. `apps.manage` **e** ficha ativa com CRN ou CRM **e** espaço alterável |
| `validation_items(*, actor)` | Desde 0.2.0. Cada versão de fórmula, arquivo de referência do pacote e tabela de alimentos carregada, com a validação viva da organização ou `None` |
| `validation_status(*, actor)` | Desde 0.2.0. As validações vivas cuja impressão digital confere com o conteúdo atual, por `(kind, code, version)`; lido uma vez por requisição. Sem espaço legível, vazio |
| `validate(*, actor, kind, code, version, fingerprint, note="")` | Desde 0.2.0. Registra a validação daquela versão exata, com nome e conselho da ficha; `InvalidInput` se o conteúdo mudou, `Conflict("already_validated")` se já há uma viva |
| `revoke_validation(*, actor, validation_id, expected_revision)` | Desde 0.2.0. Marca `revoked_at` (nada é apagado); o item volta a "Não validado pela clínica" |
| `create_templates(*, actor, archive_id=None, idempotency_key)` | Modelos de atendimento de nutrologia e nutrição no arquivo clínico, pelo serviço do prontuário |

As docstrings trazem autorização, erros e efeitos de cada método.

### `AssessmentService`

| Método | O que faz |
|---|---|
| `import_bioimpedance(*, actor, assessment_id, content, expected_revision)` | Desde 0.2.0. Importa o CSV canônico de bioimpedância no rascunho do autor (ADR-006); devolve `BioimpedanceImport` com a linha usada e as recusadas (#94) |
| `start(*, actor, chart_id, encounter_id=None, idempotency_key)` | Rascunho de avaliação, com sexo e idade fotografados |
| `assessment(*, actor, assessment_id)`, `assessments(*, actor, chart_id)` | Uma avaliação (leitura na trilha) e a lista do prontuário |
| `of_encounter(*, actor, chart_id, encounter_id)` | Desde 0.4.0. A avaliação mais nova iniciada a partir de um atendimento do prontuário, em rascunho ou finalizada, ou `None` |
| `previous(*, actor, assessment_id)` | Desde 0.4.0. A avaliação finalizada anterior no prontuário, com o último valor de cada medida, a composição e a meta, ou `None`; corrigida fica de fora; grava a leitura dela na trilha |
| `growth(*, actor, assessment_id, indicator)` | Desde 0.4.0. Os pontos de um indicador da OMS nas avaliações finalizadas e nesta, por idade, com escore-z e percentil |
| `preview(*, actor, assessment_id, measures, protocols=())` | Desde 0.4.0. O que as medidas digitadas dão, sem gravar, pelo mesmo código de `set_measures` e `compute`; valor inválido fica de fora |
| `protocols(*, actor, assessment_id)` | Protocolos de composição, aplicáveis ou com o motivo |
| `set_measures(*, actor, assessment_id, measures, expected_revision)` | Troca as medidas do rascunho (faixas válidas); limpa os resultados |
| `compute(*, actor, assessment_id, protocols=(), expected_revision)` | IMC, indicadores da OMS e os protocolos escolhidos |
| `finalize(*, actor, assessment_id, expected_revision)` | Sela, publica o evento e grava o resumo no atendimento em rascunho do autor |
| `supersede(*, actor, assessment_id, idempotency_key)` | Rascunho novo que corrige uma avaliação finalizada |
| `energy_formulas(*, actor, assessment_id, pa_level="")` | Fórmulas de TMB aplicáveis, com o motivo das outras |
| `set_energy(*, actor, assessment_id, bmr_formula, activity_factor, activities=(), clinical_adjustments=(), target_kcal=None, target_macros=(), pa_level="", expected_revision)` | Gasto energético do rascunho, com a fórmula, a versão e as quatro parcelas |
| `energy_preview(*, actor, assessment_id, …)` | Desde 0.4.0. O gasto energético com os mesmos argumentos de `set_energy`, sem gravar e sem `expected_revision` |

### `PregnancyService`

| Método | O que faz |
|---|---|
| `start(*, actor, chart_id, data, idempotency_key)` | Inicia o acompanhamento; calcula o IMC pré-gestacional; uma ativa por prontuário |
| `weighings(*, actor, pregnancy_id)` | Desde 0.4.0. As pesagens da gestação (finalizadas e rascunho), com o ganho e a situação contra a faixa do IOM: `below`, `within`, `above` |
| `active(*, actor, chart_id)` | A gestação ativa, com idade gestacional, trimestre e faixa do IOM |
| `update(*, actor, pregnancy_id, data, expected_revision)`, `end(*, actor, pregnancy_id, ended_on, expected_revision)` | Corrige ou encerra, com CAS |

### `PhotoService`

Desde 0.2.0 (#93).

| Método | O que faz |
|---|---|
| `add_photo(*, actor, chart_id, pose, taken_on, stream, assessment_id=None, note="", idempotency_key)` | Anexa a foto ao prontuário pelo Core e guarda a referência, a pose e a data; só JPEG ou PNG; erros em `pose`, `taken_on`, `assessment_id`, `note` ou `file` |
| `photos(*, actor, chart_id, include_inactive=False)` | As fotos do prontuário, da data mais nova para a mais antiga |
| `photo_url(*, actor, photo_id)` | O endereço autorizado do arquivo; grava a leitura na trilha |
| `withdraw_photo(*, actor, photo_id, expected_revision)` | Retira da comparação, com CAS; o anexo continua no prontuário |

### `PeriodizationService`

Desde 0.2.0 (#95). A revisão da periodização é o CAS de toda mudança, inclusive das fases.

| Método | O que faz |
|---|---|
| `create(*, actor, chart_id, title, notes="", idempotency_key)`, `update(*, actor, periodization_id, title, notes="", expected_revision)`, `set_active(*, actor, periodization_id, active, expected_revision)` | Cria, altera e encerra |
| `periodizations(*, actor, chart_id)`, `periodization(*, actor, periodization_id)` | Lista do prontuário e leitura (com trilha) |
| `add_phase(*, actor, periodization_id, data, expected_revision)`, `update_phase(..., phase_id, data, ...)`, `remove_phase(..., phase_id, ...)` | Fases (`PhaseInput`); datas que cruzam outra fase dão erro em `starts_on`; até 24 fases |
| `phase_targets(*, actor, phase_id, chart_id)` | As metas da fase em gramas e kcal pelo peso da última avaliação finalizada (`PhaseTargets`, ou `None` sem peso) |

### `SurveyService`

| Método | O que faz |
|---|---|
| `start(*, actor, chart_id, kind, reference_date=None, encounter_id=None, lactating=False, idempotency_key)` | Rascunho de inquérito; fotografa sexo, idade e fase (gestação ativa ou lactante) |
| `survey(*, actor, survey_id)` | O inquérito com itens e totais; grava a leitura na trilha do prontuário |
| `surveys(*, actor, chart_id)` | Os inquéritos do prontuário, com a energia do dia |
| `add_item(*, actor, survey_id, data, expected_revision)` | Inclui um alimento, fotografado da biblioteca, e recalcula os totais |
| `update_item(*, actor, survey_id, item_id, data, expected_revision)` | Muda quantidade, medida, refeição ou frequência; o alimento fica |
| `remove_item(*, actor, survey_id, item_id, expected_revision)` | Retira o item (exclusão lógica) e recalcula |
| `update_details(*, actor, survey_id, kind, reference_date, lactating=False, expected_revision)` | Desde 0.4.0. Muda o tipo, o dia e a lactação do rascunho; com alimentos, o tipo não passa a frequência alimentar nem sai dela |
| `finalize(*, actor, survey_id, note="", expected_revision)` | Sela o inquérito com os itens; `Conflict("empty")` sem itens |
| `adequacy(*, actor, survey_id)` | A comparação dos totais com a DRI do perfil fotografado |

O `expected_revision` dos itens é o do inquérito: toda mudança de item move a revisão dele.

### `PlanService`

Toda mudança usa a revisão do **plano** como CAS, inclusive a de uma refeição, de um item ou de um substituto.

| Método | O que faz |
|---|---|
| `draft(*, actor, chart_id, kind="calculated", title="", food_source="", energy_assessment_id=None, target_kcal=None, target_macros=(), starts_on=None, ends_on=None, template_id=None, training_phase_id=None, from_plan_id=None, idempotency_key)` | Rascunho; metas do gasto energético de uma avaliação do prontuário ou digitadas; de um modelo ou de um plano finalizado do mesmo prontuário (`from_plan_id`, desde 0.4.0), refeições e alimentos fotografados de novo. `from_plan_id` não substitui o plano de origem |
| `plan(*, actor, plan_id)`, `plans(*, actor, chart_id)` | Leitura (com trilha) e lista do prontuário |
| `use(*, actor, plan_id)` | Desde 0.4.0. Como o plano está entre os do prontuário (`PlanUseInfo`): vigente, a começar, vencido, substituído e por qual; no rascunho, o que acontece ao finalizar |
| `shopping_list(*, actor, plan_id, days=7)` | Desde 0.2.0. Lista de compras do plano finalizado para 1 a 31 dias, com as receitas abertas nos ingredientes e agrupada por grupo (com trilha); `Conflict("draft")` para rascunho, `InvalidInput` em `days` (#92) |
| `set_details(...)`, `set_targets(...)` | Título, vigência, nota interna e orientações; metas |
| `add_meal`, `update_meal`, `remove_meal`, `copy_meal` | Refeições (`time` em `"HH:MM"`) |
| `add_item`, `update_item`, `remove_item`, `move_item(direction="up"/"down" ou meal_id=...)` | Itens fotografados; o alimento é da tabela do plano ou da clínica |
| `replace_item(*, actor, plan_id, item_id, data, expected_revision)` | Desde 0.4.0. Outro alimento no lugar de um item, na mesma posição; as opções do que sai são retiradas |
| `totals(*, actor, plan_id)` | Totais por refeição e no dia, % das metas, energia por macronutriente e DRI |
| `alerts(*, actor, plan_id)` | Alergias do prontuário, intolerâncias e restrições do perfil contra os alimentos; `kind` diz qual delas |
| `finalize(*, actor, plan_id, acknowledge_alerts=False, expected_revision)` | Sela; `Conflict("alerts")` com alerta grave sem ciência; publica `plan_finalized` |
| `supersede(*, actor, plan_id, idempotency_key)`, `archive(*, actor, plan_id, expected_revision)` | Plano novo a partir de um final; arquivar |
| `change_food_source(*, actor, plan_id, food_source, confirm=False, expected_revision)` | Relatório da troca de tabela; grava só com `confirm` |
| `suggest_substitutes(*, actor, plan_id, item_id, basis="group", query="")`, `add_substitute`, `remove_substitute` | Substituições por grupo ou por calorias |
| `substitute_search(*, actor, plan_id, item_id, basis="group", query="")` | Desde 0.4.0. As mesmas sugestões com o aviso do que o paciente evita: por grupo ficam de fora e contadas em `hidden`; na busca por nome vêm com `alert` |
| `issue_document(*, actor, plan_id, confirm_allergies=False)` | Emite o plano final como documento do prontuário (idempotente); alergia registrada depois da finalização pede `confirm_allergies` (desde 0.4.0) |
| `deliver(*, actor, plan_id, channel, confirm_allergies=False, expected_revision)` | Desde 0.4.0. Entrega ao paciente: `portal` emite o documento e pede o PDF; `print` só registra, e não muda uma entrega pelo portal; a última vez fica em `PlanHeader.delivered_at` e `delivered_via` |
| `portal_plans(*, actor)` | Desde 0.4.0, só no portal (`allow_external`). Os planos que a pessoa externa lê: finalizados, vigentes e entregues pelo portal, dos pacientes ligados a ela com o escopo `documents` |
| `portal_plan(*, actor, plan_id)` | Desde 0.4.0, só no portal. O plano como o paciente lê: refeições, medidas, trocas e orientações; `NotFound` para todo outro plano |
| `portal_shopping(*, actor, plan_id, days=7)` | Desde 0.4.0, só no portal. A lista de compras com as receitas como estavam na entrega; `NotFound` para plano livre |
| `portal_plan_pdf_url(*, actor, plan_id)` | Desde 0.4.0, só no portal. O endereço do PDF do documento, registrado na trilha pelo Core; `""` enquanto o PDF não está pronto |

`plan_of_document(*, actor, document_id)` (função do módulo) diz de que plano veio um documento, para quem lê o plano.

### `TemplateService`

| Método | O que faz |
|---|---|
| `templates(*, actor, include_inactive=False)` | Os da clínica e os pessoais do ator |
| `create_from_plan(*, actor, plan_id, name, tags=(), personal=False, idempotency_key)` | Modelo a partir de um plano, sem dado do paciente |
| `update(*, actor, template_id, name, tags=(), is_active=True, expected_revision)` | Renomear, etiquetar, desativar |
| `details(*, actor, include_inactive=False)`, `template(*, actor, template_id)` | Desde 0.4.0. Os modelos com refeições, alimentos e energia (`TemplateDetail`), com custo constante de consultas |

### `ProductService`

| Método | O que faz |
|---|---|
| `ingredients(*, actor)` | Os ingredientes do catálogo do pacote, com o que o ator pode prescrever |
| `products(*, actor, include_inactive=False)` | O catálogo da clínica, cada produto com `allowed` para o ator |
| `create(*, actor, data, idempotency_key)`, `update(*, actor, product_id, data, is_active=True, expected_revision)` | Cadastro e alteração (ingrediente fora do catálogo, categoria ausente recusados) |

### `PrescriptionService`

| Método | O que faz |
|---|---|
| `draft(*, actor, chart_id, encounter_id=None, template_id=None, idempotency_key)` | Rascunho, em branco ou de um modelo (os itens fora do escopo ficam de fora, contados em `skipped`) |
| `prescription(*, actor, prescription_id)`, `prescriptions(*, actor, chart_id)` | Leitura (com trilha), cada item com `allowed`; lista do prontuário |
| `add_item`, `update_item`, `remove_item`, `set_guidance` | Itens (produto ou fórmula) e orientações; `Forbidden("council_scope")` fora do escopo |
| `issue(*, actor, prescription_id, acknowledge_alerts=False, expected_revision)` | Emite como documento do prontuário e sela; `Conflict("dose_alerts")` sem ciência |
| `apply_template(*, actor, prescription_id, template_id, expected_revision)` | Desde 0.4.0. Põe os itens de um modelo no rascunho, depois dos que já tem; os fora do escopo ficam de fora (`skipped`); `Conflict("full")` acima de 30 |
| `supersede(*, actor, prescription_id, idempotency_key)` | Nova a partir de uma emitida |
| `templates(*, actor, include_inactive=False)`, `create_template(*, actor, prescription_id, name, protocol="other", personal=False, idempotency_key)` | Modelos por protocolo |

## DTOs

| DTO | Campos |
|---|---|
| `WorkspaceInfo` | `sysid`, `name`, `is_default`, `revision`, `writable` |
| `ProfileInput` | `dietary_pattern`, `restrictions` (códigos), `intolerances`, `preferences`, `goal`, `target_weight_kg` |
| `ProfileInfo` | `sysid`, `chart_id`, `patient_id`, `dietary_pattern`, `restrictions`, `intolerances`, `preferences`, `goal`, `target_weight_kg`, `last_entry_at`, `revision` |
| `CouncilScope` | `council`, `council_label`, `active`, `allowed` (pares tipo, códigos; `None` = todos), `injectables`; `codes(kind)`, `allows(kind, code)`, `empty` |
| `ScopeItemInfo` | `kind`, `code`, `label`, `group`, `reference`, `enabled`; nos itens próprios (`custom`), também `sysid`, `category`, `unit`, `daily_min`, `daily_max`, `is_active`, `revision` |
| `ScopeItemInput` | `kind` (`supplement_category`, `ingredient`, `phytotherapic`), `label`, `group`, `reference`, `category`, `unit`, `daily_min`, `daily_max` |
| `ScopeVersion` | `token`, `enabled_count`, `decided_by_council_label`, `decided_at` |
| `ValidationInfo` | `sysid`, `kind`, `code`, `version`, `validated_by_name`, `validated_by_council_label`, `validated_at`, `note`, `revision` |
| `ValidationItemInfo` | `kind` (`formula`, `refdata`, `food_source`), `code`, `version`, `fingerprint`, `label`, `group`, `citation`, `validation` (`ValidationInfo` ou `None`) |
| `ValidationStatus` | `validations`; `get(kind, code, version)` devolve a `ValidationInfo` ou `None` |
| `PendingWork` | `drafts` (`DraftWork`: `kind` `plan` ou `assessment`, `sysid`, `code`, `chart_id`, `patient_id`, `created_at`), `ending_plans` (`PlanHeader`) |
| `PatientNutritionStatus` | `assessments` (`AssessmentHeader`, até cinco), `pregnancy` (`PregnancyInfo` ou `None`), `plan` (`PlanHeader` ou `None`) |
| `AssessmentHeader` | `sysid`, `code`, `chart_id`, `patient_id`, `assessed_at`, `status`, `author_id`, `weight_kg`, `bmi`, `bmi_class`, `revision`, `waist_cm`, `fat_percent`, `fat_protocol`, `target_kcal`, `bmi_zscore`, `age_days`, `age_months`, `supersedes_id` |
| `PreviousAssessment` | `header`, `measures` (`PreviousMeasure`: `code`, `value`, `assessed_at`), `compositions`, `target_kcal`, `target_at` |
| `AssessmentPreview` | `bmi`, `bmi_class`, `bmi_zscore`, `compositions`, `protocols`, `refused` (medida e motivo) |
| `GrowthPoint` | `assessment_id`, `assessed_at`, `age_days`, `age_months`, `value`, `zscore`, `percentile` |
| `PregnancyWeighing` | `assessment_id`, `status`, `weighed_on`, `gestational_days`, `weight_kg`, `gain_kg`, `expected_low_kg`, `expected_high_kg`, `situation` |
| `AssessmentInfo` | `header`, `encounter_id`, `supersedes_id`, `sex`, `age_days`, `age_months`, `bmi_zscore`, `note`, `measures`, `compositions`, `growth`, `sealed`, `seal_digest`, `writable` |
| `ProductInput`, `ProductInfo`, `IngredientInfo`, `PrescriptionItemInput`, `PrescriptionItemInfo`, `PrescriptionHeader`, `PrescriptionInfo`, `DoseAlertInfo`, `PrescriptionTemplateInfo` | O catálogo, a prescrição com os itens (`allowed`), os alertas de dose (`DoseAlertInfo.kind`: `ul`, `above_range`, `below_range`) e os modelos |
| `PlanItemInput`, `PlanHeader`, `PlanInfo`, `MealInfo`, `PlanItemInfo`, `SubstituteInfo`, `PlanTotalsInfo`, `MealTotalsInfo`, `PlanAlertInfo`, `SourceChangeReport`, `SourceChangeItem`, `SubstituteOption`, `TemplateInfo` | O plano com refeições, itens fotografados e substitutos; os totais (sem arredondar, com % já arredondados); os alertas; o relatório da troca de tabela; as sugestões de substituto; o modelo |
| `PlanUseInfo` | `state` (código de `med_nutrition.plan_use`), `current`, `replaced_by`; no rascunho, `becomes` e `leaving` (`PlanHeader`) |
| `SubstituteSearch` | `options` (`SubstituteOption`, com `alert`), `hidden` |
| `TemplateDetail` | `info` (`TemplateInfo`), `meals` (`TemplateMealInfo`: `label`, `time`, `free_text`, `foods` de `TemplateFoodInfo`: `ref`, `name`, `amount`, `energy_kcal`), `energy_kcal`, `missing` (alimentos que não abrem mais) |
| `ShoppingListInfo` | `header` (`PlanHeader`), `days`, `groups` (`ShoppingGroupInfo`: `code`, `name`, `lines`), `missing_recipes`, `changed_recipes`; `ShoppingLineInfo`: `ref`, `name`, `grams` (arredondado para cima), `measure_label`, `measure_count` (meias medidas, ou `None`), `from_recipe` |
| `PortalPlanSummary` | `sysid`, `patient_name` (só para quem lê o plano de mais de um paciente), `author`, `ends_on`, `has_foods` |
| `PortalPlanInfo` | `header` (`PortalPlanSummary`), `meals` (`PortalMealInfo`: `label`, `time`, `free_text`, `items`), `guidance`; cada `PortalPlanItemInfo` traz `food_name`, `amount`, `note` e `swaps` (alimento, quantidade) |
| `PortalShoppingInfo` | `header`, `days`, `groups` |
| `PhotoInfo` | `sysid`, `chart_id`, `attachment_id`, `pose`, `taken_on`, `assessment_id`, `note`, `author_id`, `is_active`, `revision` |
| `BioimpedanceImport` | `info` (`AssessmentInfo`), `used_line` (`None` quando nada foi gravado), `valid_lines`, `refused` (`BioimpedanceRefusal`: `line`, `column`, `reason`) |
| `PhaseInput`, `PhaseInfo` (com `current`), `PeriodizationInfo` (com `writable` e `phases`), `PhaseTargets` (`weight_kg`, `macros`, `macro_kcal`, `target_kcal`) | Periodização (#95) |
| `SurveyItemInput`, `SurveyItemInfo`, `SurveyHeader`, `SurveyInfo`, `DriComparisonInfo` | O item a incluir (`food_ref`, `quantity`, `measure` `""`/`"serving"`/sysid, `meal`, `times`, `period`), o item fotografado com as gramas por dia, o inquérito com os totais sem arredondar e `incomplete`, e cada nutriente contra a DRI (`status`, `percent`, `checked`) |
| `EnergyInfo`, `EnergyOption`, `PregnancyInput`, `PregnancyInfo` | O gasto energético da avaliação, as fórmulas aplicáveis e a gestação |
| `CompositionInfo`, `GrowthInfo`, `ProtocolOption`, `FinalizeResult` | Resultados de composição (com protocolo, versão e `checked`), indicadores da OMS, protocolos aplicáveis e o resultado da finalização (`summary_saved`, `summary_reason`) |

## Eventos publicados

`med_nutrition.assessment_finalized` e `med_nutrition.plan_finalized` (`code`, `chart`, `patient`, `status`); `med_nutrition.prescription_issued` (os mesmos e `document`).

Tipos de documento do prontuário: `med_nutrition.meal_plan` (o plano emitido) e `med_nutrition.supplement_prescription`. Regra dos pedidos de exame do Core: `med_nutrition.council`.

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
| 0.2.0 | `NutritionService.patient_status` e o DTO `PatientNutritionStatus` (#69). Validação pela organização: `can_validate`, `validation_items`, `validation_status`, `validate`, `revoke_validation` e os DTOs `ValidationInfo`, `ValidationItemInfo`, `ValidationStatus` (#88). Itens próprios da lista: `add_scope_item`, `set_scope_item_active`, o DTO `ScopeItemInput`, os campos novos de `ScopeItemInfo` e `DoseAlertInfo.kind` (#89). Lista de compras: `PlanService.shopping_list` e os DTOs `ShoppingListInfo`, `ShoppingGroupInfo`, `ShoppingLineInfo` (#92). Fotos de evolução: `PhotoService` e o DTO `PhotoInfo` (#93). Bioimpedância: `AssessmentService.import_bioimpedance`, os DTOs `BioimpedanceImport` e `BioimpedanceRefusal` e os campos novos `source`, `device` e `measured_on` de `CompositionInfo` (#94). Periodização: `PeriodizationService`, os DTOs `PhaseInput`, `PhaseInfo`, `PeriodizationInfo` e `PhaseTargets`, o argumento `training_phase_id` de `PlanService.draft` e `PrescriptionService.draft` e o campo `training_phase_id` de `PlanInfo` e `PrescriptionInfo` (#95) |
| 0.4.0 | Evolução e comparação (#104): `AssessmentService.previous`, `of_encounter` (#105), `growth`, `preview` e `energy_preview`, `PregnancyService.weighings`, `SurveyService.update_details` e os DTOs `PreviousAssessment`, `PreviousMeasure`, `AssessmentPreview`, `GrowthPoint` e `PregnancyWeighing`; os campos novos de `AssessmentHeader`, `PlanHeader` (`target_kcal`, `supersedes_id`, `document_id`), `PrescriptionHeader.item_names`, `ProtocolOption.missing_skinfolds`, `EnergyOption.kcal`, `EnergyInfo.outdated` e `target_weight_kg` do perfil. Acesso depois da configuração: `NutritionService.access_groups` e `set_access_groups`. O Início: `NutritionService.pending_work` e os DTOs `PendingWork` e `DraftWork`. As datas seguem o dia da clínica. Plano e prescrição (#105): `PlanService.use`, `replace_item`, `substitute_search`, `deliver`, `from_plan_id` em `draft` e `confirm_allergies` em `issue_document`, `TemplateService.details` e `template`, `PrescriptionService.apply_template`, os DTOs `PlanUseInfo`, `SubstituteSearch`, `TemplateDetail`, `TemplateMealInfo` e `TemplateFoodInfo`, `delivered_at` e `delivered_via` de `PlanHeader`, `kcal_before` e `kcal_after` de `SourceChangeReport` e os alertas de intolerância; o documento do plano sai sem termo técnico O plano no portal do paciente (#105): `PlanService.portal_plans`, `portal_plan`, `portal_shopping`, `portal_plan_pdf_url` e os DTOs `PortalPlanSummary`, `PortalPlanInfo`, `PortalMealInfo`, `PortalPlanItemInfo` e `PortalShoppingInfo` |
