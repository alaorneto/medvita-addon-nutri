# Pontos de extensão

O que as apps do Medvita Nutri oferecem a outras apps e onde elas se plugam nas telas e nos registries de outros pacotes. O mecanismo de cada ponto é o do núcleo e o do Medvita Core ([pontos de extensão do Core](https://github.com/alaorneto/medvita-core/blob/v0.4.0/docs/extension-points.md)); aqui fica só a lista do Nutri. Cada epic atualiza a linha do que entregou: uma linha marcada "planejado" ainda não existe no código.

## API de serviços

Cada app publica as classes do `service_api.py` dela, declaradas em `runtime.service_api` e documentadas em `docs/service-api.md` da app. Uma app de outro pacote que dependa do Nutri importa só esse módulo e declara a dependência com faixa de versão.

| App | Classes | Situação |
|---|---|---|
| `med_foods` | `FoodService` (busca, vetores de nutrientes, medidas, fontes, alimentos próprios, configuração) e a soma pura `compute.sum_items` ([referência](../med_foods/docs/service-api.md)) | entregue (epic #8) |
| `med_nutrition` | `NutritionService`, `AssessmentService`, `PregnancyService`, `SurveyService`, `PlanService`, `TemplateService`, `ProductService`, `PrescriptionService` | planejado (epics #13 a #39) |

## Eventos de domínio

Publicados pelos serviços, na mesma transação da escrita. O payload leva só `code`, `chart`, `patient`, `status` e, nos emitidos, `document` (`sysid`s, código comercial e situação), nunca conteúdo clínico. É deles que o Pro (lembretes) e o Business (portal, indicadores) partem.

| Evento | Quando | Situação |
|---|---|---|
| `med_nutrition.assessment_finalized` | Avaliação nutricional finalizada (selada) | planejado (epic #19) |
| `med_nutrition.plan_finalized` | Plano alimentar finalizado | planejado (epic #32) |
| `med_nutrition.plan_published` | Plano publicado ao paciente | planejado (fase 2, epic #48) |
| `med_nutrition.plan_withdrawn` | Publicação retirada | planejado (fase 2, epic #48) |
| `med_nutrition.prescription_issued` | Prescrição de suplementos emitida como documento do prontuário | planejado (epic #39) |

Pedido e resultado de exame são do Medvita Core (`med_records`): os eventos deles são de lá.

## Encaixes de interface onde o Nutri contribui

Por nome, com `skeleton.system.slots.contribute` no `ready()` de `med_nutrition`. A contribuição só aparece para quem lê o prontuário e o contêiner do Nutri (a recepção nunca vê), autoriza pelo serviço da própria app e grava na trilha do prontuário a leitura de conteúdo clínico. Contribuição para encaixe de pacote que a clínica não tem fica inerte, sem dependência declarada.

| Encaixe (dono) | Contribuição | O que mostra | Situação |
|---|---|---|---|
| `med_patients.header_highlights` (Core) | `med_nutrition.status` | Último peso e IMC com classificação (escore-z abaixo de 19 anos); "Gestante · N semanas"; plano vigente | planejado (epic #13) |
| `med_records.clinical_highlights` (Core) | `med_nutrition.clinical` | Restrições e intolerâncias do perfil; gestação; meta energética vigente | planejado (epic #13) |
| `med_patients.notices` (Core) | `med_nutrition.notices` | "Plano alimentar vence em N dias"; "Avaliação há mais de 90 dias" | planejado (epic #13) |
| `med_patients.summary` (Core) | `med_nutrition.latest_panel` | Mini evolução de peso e o plano vigente | planejado (epic #13) |
| `med_patients.tabs` (Core) | `med_nutrition.nutrition_tab` | Aba Nutrição | planejado (epic #13) |
| `med_records.chart_overview` (Core) | `med_nutrition.overview` | Avaliações, planos e prescrições do prontuário | planejado (epic #13) |
| `med_records.encounter_draft_actions` (Core) | `med_nutrition.assess`, `med_nutrition.plan` | "Avaliação nutricional desta consulta", "Plano alimentar" | planejado (epic #13) |
| `med_scheduling.appointment_actions` (Core) | `med_nutrition.assess` | "Avaliação nutricional" | planejado (epic #13) |
| `med_records.document_panels` (Core) | `med_nutrition.source` | "Ver plano com tabelas" | planejado (epic #32) |
| `med_portal.patient_home` (Business) | `med_nutrition.published_plan` | O plano publicado ao paciente (RN-15) | pendente até o portal do Business existir (epic #48) |
| `med_portal.patient_menu` (Business) | `med_nutrition.plan_tab` | "Meu plano alimentar" | pendente até o portal do Business existir (epic #48) |

## Registries de regra do Core

| Registry (app dona) | Código | Para quê | Situação |
|---|---|---|---|
| `register_section_type` (`med_records`) | `med_nutrition.nutrition_anamnesis`, `med_nutrition.assessment_summary` | Anamnese nutricional e resumo da avaliação como seções do atendimento | planejado (epic #13) |
| `register_document_kind` (`med_records`) | `med_nutrition.meal_plan`, `med_nutrition.supplement_prescription`, `med_nutrition.nutrition_report` | Documentos emitidos pelo prontuário, assináveis pelo Pro | planejado (epics #32 e #39) |
| `register_timeline_provider` (`med_patients`) | `med_nutrition.timeline` | Avaliações, planos e prescrições na linha do tempo, sem conteúdo | planejado (epic #13) |
| `register_patient_data_provider` (`med_patients`) | `med_nutrition.data` | Datas e códigos no relatório do titular (LGPD) | planejado (epic #13) |
| `register_retention_guard` (`med_patients`) | `med_nutrition.retention` | Veta anonimizar paciente com registro do Nutri nos últimos 20 anos | planejado (epic #13) |
| `register_setup_step` (`med_patients`) | `med_foods.setup`, `med_nutrition.setup` | Passos "Tabela de alimentos" (entregue, epic #8) e "Configurar nutrição" (planejado, epic #13) | parcial |
| `register_consent_purpose` (`med_patients`) | `med_nutrition.patient_app` | Finalidade do envio do plano ao paciente | planejado (fase 2, epic #48) |
| Escopo de exames por conselho (`med_records`) | `med_nutrition.council` | O que o nutricionista pode pedir, pela seleção da organização | planejado (epic #39) |

## Perfis de acesso

`med_foods` contribui com leitura e alteração da biblioteca de alimentos (`med_foods.foodlibrary`) para os perfis Profissional de saúde e Médico do Core (entregue, epic #8). `med_nutrition` declara os perfis Nutricionista (`med_nutrition.nutritionist`) e Nutrólogo (`med_nutrition.nutrologist`) e contribui para o perfil Profissional de saúde do Core (`med_patients.health_professional`) com as tabelas de `med_foods` e `med_nutrition` (planejado, epic #13). Perfil diz o que a pessoa acessa; o que ela pode prescrever vem do conselho na ficha do profissional.
