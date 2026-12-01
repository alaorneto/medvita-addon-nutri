# Especificação: Nutrição clínica (`med_nutrition`)

`io.medvita.nutrition`. A nutrição clínica dos pacientes de uma clínica, plugada no prontuário do Medvita Core sem mudar as telas dele. Depende de Pacientes, Agenda médica e Prontuário (do Core) e de Alimentos (`med_foods`). Esta especificação cresce a cada epic; hoje cobre a fundação (epic #13): o espaço, o perfil nutricional, o acesso em conjunção, o que o nutricionista pode prescrever, as seções do prontuário, os encaixes e os perfis.

## Contract

### Modelo de dados

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `NutritionWorkspace` | contêiner (`SecuredRecord`, exposto) | `name`, `is_default` | Um por organização; quem o lê usa o módulo |
| `NutritionProfile` | derivada (`workspace`), clínica | `workspace`, `chart`, `archive`, `patient` (imutáveis, `PROTECT`), `dietary_pattern`, `restrictions` (códigos), `intolerances`, `preferences`, `goal`, `last_entry_at` | Um vivo por prontuário. Alergias ficam na lista do prontuário (Core). Conteúdo em `sensitive_fields` |
| `ScopeCatalogItem` | global | `kind`, `code`, `label`, `group`, `reference`, `catalog_version`, `is_current` | A lista do pacote (`refdata/scope_catalog_v1.csv`), escrita só por `load_scope_catalog`. Não libera nada |
| `NutritionistScopeSelection` | derivada (`workspace`) | `kind`, `item_code`, `enabled`, `decided_by`, `decided_by_council_label`, `decided_at`, `note` | O que a organização liberou ao nutricionista; um vivo por item |

As referências `chart` (`med_records.PatientChart`), `archive` (`med_records.Archive`) e `patient` (`med_patients.Patient`) são integridade: o dado dessas apps é lido só pelos serviços delas.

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
