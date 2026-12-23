# Pontos de extensão

O que as apps do Medvita Nutri oferecem a outras apps e onde elas se plugam nas telas e nos registries de outros pacotes. O mecanismo de cada ponto é o do núcleo e o do Medvita Core ([pontos de extensão do Core](https://github.com/alaorneto/medvita-core/blob/v0.32.0/docs/extension-points.md)); aqui fica só a lista do Nutri. Cada epic atualiza a linha do que entregou: uma linha marcada "planejado" ainda não existe no código.

## API de serviços

Cada app publica as classes do `service_api.py` dela, declaradas em `runtime.service_api` e documentadas em `docs/service-api.md` da app. Uma app de outro pacote que dependa do Nutri importa só esse módulo e declara a dependência com faixa de versão.

| App | Classes | Situação |
|---|---|---|
| `med_foods` | `FoodService` (busca, vetores de nutrientes, medidas, fontes, alimentos próprios, configuração) e a soma pura `compute.sum_items` ([referência](../med_foods/docs/service-api.md)) | entregue (epic #8) |
| `med_nutrition` | `NutritionService` (espaço, perfil nutricional, escopo do conselho, seleção do nutricionista, modelos de atendimento; [referência](../med_nutrition/docs/service-api.md)) | entregue (epic #13) |
| `med_nutrition` | `AssessmentService` (avaliação antropométrica, composição corporal, curvas da OMS) | entregue (epic #19) |
| `med_nutrition` | `PregnancyService` e o gasto energético no `AssessmentService` | entregue (epic #25) |
| `med_nutrition` | `SurveyService` | entregue (epic #28) |
| `med_nutrition` | `PlanService`, `TemplateService` | entregue (epic #32) |
| `med_nutrition` | `ProductService`, `PrescriptionService` | entregue (epic #39) |

## Eventos de domínio

Publicados pelos serviços, na mesma transação da escrita. O payload leva só `code`, `chart`, `patient`, `status` e, nos emitidos, `document` (`sysid`s, código comercial e situação), nunca conteúdo clínico. É deles que o Business (mensagens, portal, indicadores) parte.

| Evento | Quando | Situação |
|---|---|---|
| `med_nutrition.assessment_finalized` | Avaliação nutricional finalizada (selada) | entregue (epic #19) |
| `med_nutrition.plan_finalized` | Plano alimentar finalizado | planejado (epic #32) |
| `med_nutrition.plan_published` | Plano publicado ao paciente | planejado (fase 2, epic #48) |
| `med_nutrition.plan_withdrawn` | Publicação retirada | planejado (fase 2, epic #48) |
| `med_nutrition.prescription_issued` | Prescrição de suplementos emitida como documento do prontuário | planejado (epic #39) |

Pedido e resultado de exame são do Medvita Core (`med_records`): os eventos deles são de lá.

## Encaixes de interface onde o Nutri contribui

Por nome, com `skeleton.system.slots.contribute` no `ready()` de `med_nutrition`. A contribuição só aparece para quem lê o prontuário e o contêiner do Nutri (a recepção nunca vê), autoriza pelo serviço da própria app e grava na trilha do prontuário a leitura de conteúdo clínico. Contribuição para encaixe de pacote que a clínica não tem fica inerte, sem dependência declarada. Na **v6** (`E2`), painéis de extensão usam o cartão padrão da base com o nome do aplicativo e uma ação secundária, **sem selo de suíte ou add-on**, e estados usam sempre os cinco tons fixos da base via `status_badge`/`marker`.

| Encaixe (dono) | Contribuição | O que mostra | Situação |
|---|---|---|---|
| `med_patients.header_highlights` (Core) | `med_nutrition.status` | Último peso e IMC com a classe (epic #19), "Gestante · N semanas" (epic #25) e o plano vigente (epic #32), até três | entregue |
| `med_records.clinical_highlights` (Core) | `med_nutrition.clinical` | Padrão alimentar e restrições do perfil (entregue, epic #13); gestação e meta energética (planejado, epics #25 e #32) | parcial |
| `med_patients.notices` (Core) | `med_nutrition.notices` | "Plano alimentar vence em N dias"; "Avaliação há mais de 90 dias" | planejado (epics #19 e #32) |
| `med_patients.summary` (Core) | `med_nutrition.latest_panel` | Últimas cinco avaliações (entregue, epic #19); plano vigente (planejado, epic #32) | parcial |
| `med_patients.tabs` (Core) | `med_nutrition.nutrition_tab` | Aba Nutrição | entregue (epic #13) |
| `med_records.chart_overview` (Core) | `med_nutrition.overview` | Perfil nutricional do prontuário (entregue, epic #13); avaliações, planos e prescrições (planejado) | parcial |
| `med_records.encounter_draft_panels` (Core) | `med_nutrition.draft_card` | Ao lado do atendimento em rascunho: a avaliação desta consulta (Começar, Continuar ou Abrir), a última medida e o plano em uso. As medidas são digitadas só na avaliação. Substitui o botão de `encounter_draft_actions` (#105) | entregue |
| `med_records.chart_actions` (Core) | `med_nutrition.new_plan` | "Novo plano alimentar" no cabeçalho do prontuário, para quem escreve nele e no espaço (#105) | entregue |
| `med_scheduling.appointment_actions` (Core) | `med_nutrition.assess` | "Avaliação nutricional" na consulta que chegou ou está em atendimento | entregue (epic #13) |
| `med_scheduling.turn_highlights` (Core) | `med_nutrition.turn` | Início, Dia e página da consulta de quem atende: o peso anterior, com a data da avaliação, e o plano vigente que vence em até 14 dias; os dois levam à aba Nutrição (#104, #105) | entregue |
| `med_scheduling.appointment_actions` (Core) | `med_nutrition.evolution` | "Ver evolução" (16) na consulta que chegou ou está em atendimento, quando há avaliação finalizada (#104) | entregue |
| `med_patients.home_to_finish` (Core) | `med_nutrition.home_to_finish` | Início, "Para resolver" (40): rascunhos da própria pessoa e planos dela que vencem em até 7 dias (#104) | entregue |
| `med_records.document_panels` (Core) | `med_nutrition.source` | "Ver plano com tabelas" no documento emitido de um plano | entregue (epic #32) |
| `med_portal.home_links` (Business, externo) | `med_nutrition.portal_plan` | Início do portal do paciente: "Meu plano alimentar" e "Lista de compras" (50), que abrem as páginas do próprio Nutri em `runtime.portal_urls`, enquanto houver um plano vigente entregue pelo portal (RN-15, #105). Só pelo nome: sem a app do portal, a contribuição fica inerte | entregue |

## Pontos que o Nutri oferece às telas dele

| Ponto (app dona) | Tipo | Para quê |
|---|---|---|
| `med_nutrition.plan_delivery` | encaixe `notice`, sujeito `patient_id`, até 1 | Na entrega do plano: o que a app do portal sabe do acesso do paciente (tem acesso, ainda não tem). Sem contribuição, a tela não afirma nada sobre o portal (#105) |
| `register_library_tab` (`med_foods`) | registry (`LibraryTab`) | Uma aba na linha da área de alimentos, ao lado de Alimentos e Receitas. `med_nutrition` registra `med_nutrition.templates` e `med_nutrition.products` (#105) |

## Registries de regra do Core

| Registry (app dona) | Código | Para quê | Situação |
|---|---|---|---|
| `register_section_type` (`med_records`) | `med_nutrition.nutrition_anamnesis`, `med_nutrition.assessment_summary` | Anamnese nutricional e resumo da avaliação como seções do atendimento | entregue (epic #13) |
| `register_document_kind` (`med_records`) | `med_nutrition.meal_plan`, `med_nutrition.supplement_prescription`, `med_nutrition.nutrition_report` | Documentos emitidos pelo prontuário, assináveis pela Assinatura digital (Business) | planejado (epics #32 e #39) |
| `register_timeline_provider` (`med_patients`) | `med_nutrition.timeline` | Perfil nutricional (entregue, epic #13); avaliações, planos e prescrições, sem conteúdo (planejado) | parcial |
| `register_patient_data_provider` (`med_patients`) | `med_nutrition.data` | Contagens e datas no relatório do titular (LGPD) | entregue (epic #13) |
| `register_retention_guard` (`med_patients`) | `med_nutrition.retention` | Veta anonimizar paciente com registro do Nutri nos últimos 20 anos | entregue (epic #13) |
| `register_setup_step` (`med_patients`) | `med_foods.setup`, `med_nutrition.setup` | Passos "Tabela de alimentos" (epic #8) e "Nutrição clínica" (epic #13) | entregue |
| `register_consent_purpose` (`med_patients`) | `med_nutrition.patient_app` | Finalidade do envio do plano ao paciente (registrada no epic #13, usada na fase 2, epic #48) | entregue |
| `register_pregnancy_status_provider` (`med_records`) | `med_nutrition.pregnancy` | O trimestre da gestação ativa, fotografado nos resultados de exame | entregue (epic #25) |
| Escopo de exames por conselho (`med_records`) | `med_nutrition.council` | O que o nutricionista pode pedir, pela seleção da organização (CRM tudo, CRN a seleção, outro nada) | entregue (epic #39) |

## Perfis de acesso

`med_nutrition` declara os perfis Nutricionista (`med_nutrition.nutritionist`) e Nutrólogo (`med_nutrition.nutrologist`), com leitura e alteração do espaço da nutrição clínica, e contribui com o mesmo para Profissional de saúde e Médico do Core; `med_foods` contribui com a biblioteca de alimentos para esses quatro perfis (entregue, epics #8 e #13). Perfil diz o que a pessoa acessa; o que ela pode prescrever vem do conselho na ficha do profissional e, para o nutricionista, da seleção da organização.
