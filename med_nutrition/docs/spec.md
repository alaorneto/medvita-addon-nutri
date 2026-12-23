# Especificação: Nutrição clínica (`med_nutrition`)

`io.medvita.nutrition`. A nutrição clínica dos pacientes de uma clínica, plugada no prontuário do Medvita Core sem mudar as telas dele. Depende de Pacientes, Agenda médica e Prontuário (do Core) e de Alimentos (`med_foods`). Cobre a fase 1: a fundação (epic #13), a avaliação antropométrica (#19), o gasto energético e a gestação (#25), o inquérito alimentar com a DRI (#28), o plano alimentar (#32), a prescrição de suplementos com o escopo dos exames (#39) e a integração com a trilha do prontuário (#43). A publicação ao paciente é da fase 2.

## Contract

### Modelo de dados

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `NutritionWorkspace` | contêiner (`SecuredRecord`, exposto) | `name`, `is_default` | Um por organização; quem o lê usa o módulo |
| `NutritionProfile` | derivada (`workspace`), clínica | `workspace`, `chart`, `archive`, `patient` (imutáveis, `PROTECT`), `dietary_pattern`, `restrictions` (códigos), `intolerances`, `preferences`, `goal`, `target_weight_kg` (o peso que a pessoa quer, nunca uma meta calculada), `last_entry_at` | Um vivo por prontuário. Alergias ficam na lista do prontuário (Core). Conteúdo em `sensitive_fields` |
| `ScopeCatalogItem` | global | `kind`, `code`, `label`, `group`, `reference`, `catalog_version`, `is_current` | A lista do pacote (`refdata/scope_catalog_v1.csv`), escrita só por `load_scope_catalog`. Não libera nada |
| `NutritionistScopeSelection` | derivada (`workspace`) | `kind`, `item_code`, `enabled`, `decided_by`, `decided_by_council_label`, `decided_at`, `note` | O que a organização liberou ao nutricionista; um vivo por item |
| `ScopeCustomItem` | derivada (`workspace`) | `kind` (`supplement_category`, `ingredient`, `phytotherapic`), `code` (`org.<nome>`), `label`, `group`, `reference`, `category`, `unit`, `daily_min`, `daily_max`, `author`, `author_council_label`, `is_active` | Itens que a organização acrescenta à lista (#89); um vivo por código; desativar marca, nunca apaga |
| `ReferenceValidation` | derivada (`workspace`) | `kind`, `code`, `version`, `fingerprint`, `validated_by`, `validated_by_name`, `validated_by_council_label`, `validated_at`, `note`, `revoked_at`, `revoked_by` | Quem da organização validou cada versão de fórmula, arquivo de referência e tabela; uma viva por versão e impressão digital; revogar marca, nunca apaga |

As referências `chart` (`med_records.PatientChart`), `archive` (`med_records.Archive`) e `patient` (`med_patients.Patient`) são integridade: o dado dessas apps é lido só pelos serviços delas.

### Avaliação nutricional (epic #19)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `Assessment` | derivada (`workspace`), clínica, selável | `code` (`A` + 8 dígitos, sequência `med_nutrition.assessment`), `assessed_at`, `author`, `encounter` (opcional), `supersedes`, `sex`, `age_days` e `age_months` (fotografias), `status` (`draft`, `final`), `bmi`, `bmi_class`, `bmi_zscore`, `bmi_formula_version`, `note` | Finalizar sela (medidas e resultados entram no selo); correção é uma avaliação nova com `supersedes` |
| `AnthropometricMeasure` | derivada (`assessment`), `seal_parent` | `measure`, `value` | Códigos e faixas válidas em `calc/anthropometry.py` |
| `BodyCompositionResult` | derivada (`assessment`), `seal_parent` | `protocol_code`, `protocol_version`, `fat_formula`, `fat_formula_version`, `inputs`, `body_density`, `fat_percent`, `fat_mass_kg`, `lean_mass_kg`, `checked`, `source` | Um por protocolo calculado (RN-06) |
| `GrowthAssessment` | derivada (`assessment`), `seal_parent` | `indicator`, `reference` (`who2006`, `who2007`), `formula_version`, `value`, `zscore`, `percentile`, `classification` | Só abaixo de 19 anos |

**Motor de cálculo** (`calc/`, puro, `Decimal`): registro de fórmulas versionadas com impressões digitais congeladas (`tests/formula_fingerprints.json`); IMC e classes de adulto da OMS; composição corporal por JP3 (homens e mulheres), JP7, Durnin-Womersley, Faulkner e Petroski (homens e mulheres), com Siri e Brozek; escore-z e percentil pelas tabelas LMS oficiais da OMS (`refdata/who_growth`, conferidas pelo SHA-256), com a restrição da OMS além de ±3 nos indicadores de peso e as classes do SISVAN. RN-01: abaixo de 228 meses o IMC é classificado pelo escore-z; a partir daí, pelas faixas de adulto.

**Bioimpedância (RF-12, #94, ADR-006).** `assessment_bioimpedance` importa o CSV canônico (`calc/bioimpedance.py`) no rascunho do autor (`AssessmentService.import_bioimpedance`). Entra a medição mais recente dos 7 dias até a data da avaliação, como `BodyCompositionResult` de origem `bioimpedance` (protocolo `bia`), com o aparelho e a data em `inputs`. A importação nova substitui a anterior, e o recálculo das dobras não a apaga. A página mostra as linhas recusadas por número, coluna e motivo, sem valor. O arquivo não é guardado.

**Fórmulas não conferidas.** Por decisão de 2026-12-01, os coeficientes das equações de composição corporal (e as faixas do SISVAN) vêm da literatura secundária: cada `FormulaSpec` tem `checked=False`, as telas mostram "Fórmula não conferida contra a publicação original" e os casos de referência de `tests/unit/calc_cases` são um cálculo independente da mesma equação. A conferência contra a publicação original, por um profissional, é item do gate G1 (`docs/testing-evidence.md`). As tabelas da OMS são os arquivos oficiais (`checked=True`), e 108 valores de desvio-padrão publicados nas planilhas da OMS reproduzem o escore-z com duas casas.

**Serviço** `AssessmentService`: `start` (fotografa sexo e idade do paciente), `assessment` (grava a leitura na trilha), `assessments`, `protocols` (aplicáveis e o motivo dos outros), `set_measures` (faixas válidas; limpa os resultados), `compute` (IMC, indicadores da OMS para a idade e os protocolos escolhidos, cada um com código e versão), `finalize` (sela, publica `med_nutrition.assessment_finalized` com código, prontuário, paciente e situação, e grava a seção `assessment_summary` no atendimento em rascunho do mesmo autor; a recusa do Core não desfaz a finalização) e `supersede`. Só o autor altera o rascunho.

**Telas**: aba Nutrição com as avaliações e "Nova avaliação"; `assessment_edit` (cada medida com o valor anterior embaixo, a estatura do adulto preenchida com a última, os protocolos com o que falta e, ao lado, o que as medidas já dão), `assessment_finalize` (confirmação com a mudança desde a anterior; o botão "Finalizar avaliação" do editor salva, calcula e abre esta página, nunca sela), `assessment` e a impressão (cada medida com a anterior e a diferença), `evolution_chart` (peso, IMC, cintura e gordura das avaliações finalizadas, com uma tabela só) e `growth_chart` (curvas da OMS de z −3 a +3 com os pontos, a idade em anos e meses e a classificação), em SVG desenhado no servidor (`charts.py`, sem `style=` nem script) com tabela alternativa. As entradas pela consulta e pelo rascunho do atendimento são POST: a da consulta abre o prontuário e o atendimento pelo serviço do Core, como "Atender".

**Comparação (#104).** A anterior é a última avaliação finalizada antes desta no prontuário; a corrigida por outra fica de fora. A diferença de gordura só aparece entre avaliações do mesmo protocolo. O que se vê enquanto digita vem do servidor (`preview`, `energy_preview`), pelo mesmo código que grava: `static/med_nutrition/live_form.js` só troca as regiões da página e não calcula nada. Medida mudada depois do gasto calculado marca o gasto como desatualizado (`EnergyInfo.outdated`), e as páginas pedem para calcular de novo.

**Encaixes**: `med_nutrition.status` no cabeçalho do paciente (último peso e IMC com a classe) e `med_nutrition.latest_panel` no Resumo (últimas cinco avaliações), a partir da primeira avaliação finalizada; a leitura vai para a trilha. Os dois leem o estado por `NutritionService.patient_status`, uma consulta por tipo para todos os prontuários do paciente (#69): o custo não cresce com os prontuários nem com o histórico.

### Gasto energético e gestação (epic #25)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `EnergyAssessment` | derivada (`assessment`), `seal_parent` | `bmr_formula`, `bmr_formula_version`, `bmr_kcal`, `activity_factor`, `activities` (código, rótulo, MET, minutos, dias), `activities_kcal`, `clinical_adjustments` (código, kcal, motivo), `adjustments_kcal`, `tee_kcal`, `target_kcal`, `target_macros`, `checked` | Um por avaliação; selado com ela |
| `PregnancyFollowUp` | derivada (`workspace`), clínica | `lmp_date`, `ultrasound_date`, `ultrasound_weeks`, `pre_pregnancy_weight_kg`, `height_cm`, `pre_pregnancy_bmi` (calculado), `twins`, `status`, `ended_on`, `started_by` | Uma ativa por prontuário; a avaliação feita com ela ativa guarda `pregnancy` |

- **TMB** (`calc/energy.py`): Harris-Benedict 1919 e revisada (1984), Mifflin-St Jeor, Cunningham e Katch-McArdle (só com massa magra calculada), FAO/OMS/UNU 2001 por faixa etária e EER do IOM 2005 (que já inclui a atividade: o fator vira 1). Nenhuma fórmula vem escondida (RN-02). Atividades em METs pelo catálogo `refdata/mets_v1.csv`; o GET soma TMB × fator, atividades e ajustes clínicos, e a tela e o documento mostram as quatro parcelas (RN-03).
- **Gestação** (`calc/pregnancy.py`): idade gestacional pela DUM ou pelo ultrassom; faixas de ganho do IOM 2009 pelo IMC pré-gestacional (obrigatório, RN-04), inclusive gemelar; acréscimo energético do 2º e do 3º trimestre, que entra no GET como ajuste clínico identificado. Página `pregnancy` com o ganho de cada pesagem contra a faixa esperada, em palavras, e `pregnancy_end`, que pede a data do fim e diz o que muda; o cabeçalho do paciente mostra "Gestante · N semanas".
- Os exames do Core fotografam o trimestre pelo provedor `med_nutrition.pregnancy` (`register_pregnancy_status_provider`).
- Como as de composição corporal, as fórmulas de TMB, as faixas do IOM, o acréscimo por trimestre e os METs vêm da literatura secundária (`checked=False`), com a conferência no gate G1.

### Fotos de evolução (#93)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `EvolutionPhoto` | derivada (`workspace`), clínica | `attachment_id` (o anexo do prontuário no Core), `pose` (`front`, `side`, `back`), `taken_on`, `assessment` (opcional, do mesmo prontuário), `note`, `author`, `is_active` | Um anexo por linha; retirar só marca a linha |

- **Arquivo (RF-13).** A foto é anexo do prontuário (`RecordsService.attach_to_chart`). O Nutri guarda só a referência e confere os primeiros bytes (JPEG ou PNG); o Core confere de novo o tipo e o tamanho (até 20 MB). O nome do arquivo é feito aqui (`evolucao-<pose>.<ext>`).
- **Comparação.** A página `photos` do prontuário mostra lado a lado duas datas da mesma pose, por padrão a mais antiga e a mais nova, com as medidas da avaliação mais próxima de cada uma. O envio aceita as três poses de uma vez: ou todas entram, ou nenhuma. Pede o endereço do arquivo (`PhotoService.photo_url`) só das duas fotos mostradas, e cada uma grava a leitura na trilha. A lista de fotos não carrega imagem.
- **Limite.** O `attachment_url` do Core procura o anexo entre os 100 primeiros do prontuário; uma foto fora deles aparece como "Arquivo indisponível".

### Periodização do treino (#95)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `TrainingPeriodization` | derivada (`workspace`), clínica | `title`, `notes`, `author`, `is_active` | Encerrar só marca a linha |
| `TrainingPhase` | derivada (`periodization`) | `label`, `kind` (`preparation`, `specific`, `competition`, `transition`, `other`), `starts_on`, `ends_on`, `target_kcal`, `protein_g_per_kg`, `carbohydrate_g_per_kg`, `lipid_g_per_kg`, `notes` | As datas de duas fases não se cruzam; a revisão da periodização é o CAS das fases |

- **Metas (RF-34).** As metas são do profissional; nenhum coeficiente de esporte vem do pacote. `calc/periodization.py` só multiplica o g/kg pelo peso e soma a energia dos macronutrientes pelos fatores de Atwater do plano. As faixas aceitas pegam erro de digitação: até 6 g/kg de proteína e de lipídio, até 20 g/kg de carboidrato, de 300 a 10.000 kcal.
- **Plano e prescrição.** `plan_new?phase=<sysid>` preenche as metas da fase. Os gramas vêm do peso da última avaliação finalizada; sem ela, entra só a energia da fase. O plano guarda a ligação (`MealPlan.training_phase`). A prescrição nasce ligada à fase escolhida na linha ou à fase vigente (`SupplementPrescription.training_phase`). A ligação é imutável e fica fora do selo.
- **Telas.** `periodizations` lista os ciclos do prontuário com a fase vigente e cria um novo. `periodization` diz onde o ciclo está e qual é a próxima fase, com "Novo plano da fase …" como ação principal; a tabela das fases traz as metas por quilo e a situação (Vigente, A seguir, Concluída), e cada linha abre plano ou prescrição e retira a fase. Encerrar pede confirmação e pode ser desfeito. A leitura vai para a trilha (`page_med_nutrition_periodization`).

### Inquérito alimentar e DRI (epic #28)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `DietarySurvey` | derivada (`workspace`), clínica, selável | `code` (sequência `med_nutrition.survey`, `I00000001`), `kind` (`recall_24h`, `habitual_day`, `ffq`), `surveyed_at`, `reference_date`, `author`, `encounter`, `sex`, `age_months`, `life_stage` (`""`, `pregnancy`, `lactation`), `status`, `totals`, `incomplete`, `note` | Rascunho do autor até a finalização, que sela o inquérito com os itens |
| `DietarySurveyItem` | derivada (`survey`), `seal_parent` | `position`, `meal`, `food_ref`, `food_name`, `source_code`, `source_version`, `nutrients_per_100g`, `measure_key`, `measure_label`, `measure_grams`, `quantity`, `grams` (exato), `times`, `period` | Fotografia do alimento no momento da inclusão |

- **Fotografia (RN-05, RN-06).** O item guarda o nome, a tabela e a versão, os nutrientes por 100 g e a medida lidos de `FoodService.food_vectors`. Os totais do dia são recalculados a cada mudança só a partir das fotografias (`sum_items` do `med_foods`): uma versão nova da tabela ou um alimento da clínica alterado não muda um inquérito já registrado. Trocar o alimento de um item é retirá-lo e incluir outro.
- **Totais incompletos.** Um nutriente que algum item não tem marca o total como incompleto, e a tela diz isso ao lado do valor.
- **Frequência alimentar.** No questionário de frequência, cada item tem `times` por dia, semana ou mês; a média diária é `gramas × vezes ÷ dias do período` (semana 7, mês 30; `calc/intake.py`). No recordatório e no dia habitual a frequência é sempre 1 por dia.
- **DRI (RF-08, `calc/dri.py`, `refdata/dri_v1.csv`).** Referência pelo sexo, pela idade e pela fase fotografados no início (gestação ativa no prontuário, ou "lactante" marcado pelo profissional). Abaixo da EAR: "provável inadequação"; entre a EAR e a RDA: "atenção"; acima do UL: "acima do limite"; sódio acima da CDRR: "acima do recomendado para reduzir risco"; só com AI, a comparação diz se atingiu, sem diagnóstico. Nutriente desconhecido ou incompleto nunca aparece como déficit (só um total incompleto que já passa do UL aparece acima dele). Faixa sem referência (grávida abaixo de 14 anos, adulto sem sexo registrado) diz "sem referência". Os valores vêm da literatura secundária (`CHECKED = False`), com a conferência no gate G1.

**Telas**: aba Nutrição com os inquéritos e "Novo recordatório", que abre o rascunho no dia de ontem (`survey_new`); `survey_edit` (tipo, dia e lactante no rascunho; busca de alimento por POST, escolha, a medida caseira primeiro, a refeição que fica para o próximo alimento; retirar item; alimentos por refeição e totais; o que a busca não acha é cadastrado e incluído ali mesmo, `quick_food.py`), `survey_finalize` (confirmação com observação) e `survey` (alimentos, totais e a comparação com a DRI). Tudo funciona sem JavaScript; o termo de busca nunca vai para a URL; as páginas respondem `no-store` e a leitura vai para a trilha do prontuário.

### Plano alimentar (epic #32)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `MealPlan` | derivada (`workspace`), clínica, selável | `code` (sequência `med_nutrition.plan`, `P00000001`), `title`, `kind` (`calculated`, `free`), `food_source_code` e `_version`, `target_kcal`, `target_macros`, `energy_assessment`, `starts_on`, `ends_on`, `author`, `status` (`draft`, `final`, `published`, `archived`), `supersedes`, `template`, `internal_note`, `patient_guidance`, `origin`, `approved_by`, `sex`, `age_months`, `life_stage`, `acknowledged_alerts`, `document`, `delivered_at`, `delivered_via` (`portal`, `print`), `delivery_content` (sensível: quem fez o plano, as receitas abertas e os nomes dos grupos, como estavam na entrega pelo portal) | `status`, `document` e a entrega ficam fora do selo: o plano final é arquivado, emitido e entregue sem mudar o conteúdo |
| `Meal` | derivada (`plan`), `seal_parent` | `label`, `time`, `position`, `free_text` | Plano livre: só o texto |
| `MealItem` | derivada (`meal`, 3 saltos), `seal_parent` `plan` | fotografia do alimento (como o item do inquérito), `group_code`, `position`, `note`, `source_mismatch` | A tabela de 3 saltos (espaço → plano → refeição → item) |
| `MealItemSubstitute` | derivada (`plan`), `seal_parent` | `item`, fotografia, `basis` (`group`, `kcal`) | Deriva do plano: o núcleo aceita até 3 saltos e o item já é o terceiro |
| `PlanTemplate` | derivada (`workspace`) | `name`, `tags`, `author` (preenchido = pessoal), `kind`, `content`, `food_source_code` e `_version`, `is_active` | Sem dado de paciente |

- **CAS do documento.** Toda mudança do plano ou de um filho (refeição, item, substituto) usa a revisão do plano: duas edições com a mesma revisão, uma vence. A finalização sela o plano com refeições, itens e substitutos no selo; o SQL direto é recusado nas três tabelas e no modelo.
- **Tabela do plano (RN-05).** O plano guarda a tabela escolhida (`taco`, `pof` ou qualquer); um item de outra tabela é recusado (os alimentos da clínica valem sempre). Trocar a tabela mostra antes o relatório (itens com equivalente pelo nome normalizado, sem equivalente, inalterados) e só grava com a confirmação: os com equivalente recebem a fotografia nova com as mesmas gramas, os sem equivalente ficam marcados.
- **Totais (RF-16, RNF-12).** `calc/meals.py::plan_totals` soma por refeição e no dia a partir do retrato em memória, com % das metas, a divisão da energia entre proteína, carboidrato e lipídio (Atwater) e a DRI do perfil fotografado. Incluir um alimento lê só o vetor daquele alimento; o orçamento de 300 ms (mediana de 20) é o teste `tests/test_performance_budget.py`.
- **Substituições (RF-18, `calc/substitutions.py`).** Por grupo: mesmo grupo, energia dentro de ±10 % depois de arredondar à medida caseira (meias unidades) ou a 5 g; por calorias: entre os alimentos buscados, com a diferença em kcal. `replace_item` troca o alimento no lugar (mesma posição e observação), e as opções dele saem; `substitute_search` devolve de uma vez as opções e o que a busca achou mas não serve, com o motivo.
- **Alertas (RF-23, `calc/meals.py::alerts`, `refdata/allergen_synonyms_v1.csv`).** As alergias ativas do prontuário (pelo `RecordsService`) e as restrições `lactose` e `gluten` do perfil casam por termos normalizados com o nome do alimento, e também as intolerâncias escritas no perfil (`intolerance`, nunca grave). Cada alerta diz a causa e se é alergia, intolerância ou restrição. Alergia grave ou de gravidade não informada é grave: finalizar exige "ciente", e os alertas reconhecidos ficam no plano. O alerta não leva nome do paciente e não vai a log.
- **Documento (RF-37).** `PlanService.issue_document` cria e emite pelo Core um documento do tipo `med_nutrition.meal_plan` com o texto canônico de `plans.meal_plan_text` (o mesmo plano final dá o mesmo texto, byte a byte): só o que comer, quando e quanto, com as opções e as orientações; nunca metas, nutrientes, a tabela de origem nem a nota interna. O documento é selado pelo Core e verificável por `verify_document`; o painel `med_nutrition.source` do documento leva ao plano com as tabelas.
- **Entrega (#105).** `PlanService.deliver` entrega um plano finalizado: pelo portal emite o documento (se ainda não há) e pede o PDF, que é o que o paciente abre; no papel só registra que a folha foi entregue. Uma alergia registrada depois da finalização pede confirmação de novo. Se o paciente já abriu, só o portal sabe: a app do portal pode dizer isso no encaixe `med_nutrition.plan_delivery`. A folha impressa depois da entrega pelo portal não muda o registro: o plano continua no portal.
- **O plano no portal do paciente (#105, `portal.py`).** A pessoa externa lê só o plano finalizado, vigente e entregue pelo portal, dos pacientes que a app do portal liga a ela com o escopo `documents` (`PatientService.portal_patients`): o próprio paciente, o representante legal e o acompanhante com documentos. Paciente com o tratamento restrito e consentimento retirado da finalidade `med_nutrition.patient_app` fecham o plano; o acompanhante depende só do escopo, que o paciente dá e tira. Rascunho, arquivado, substituído, vencido, ainda não iniciado, não entregue pelo portal, de outro paciente ou inexistente respondem o mesmo 404, e a página sem endereço de plano diz só que não há plano. Mostra refeições, medidas, trocas e orientações; nunca título, código, metas, energia, nutrientes, alertas, selo ou nota interna. A pessoa não lê a biblioteca de alimentos nem a agenda: o que a página precisa delas foi gravado na entrega.
- **Lista de compras no portal.** Para 3, 7 ou 14 dias, com as receitas como estavam na entrega. As marcas ficam só no aparelho (`portal_shopping.js`, `localStorage`, por plano e número de dias, até 60 dias sem uso) e a página funciona sem o script. Um plano livre não tem lista.
- **Trilha.** O PDF baixado no portal grava a impressão na trilha do prontuário, pelo Core. A leitura da página não entra na trilha: `RecordsService.record_read` só aceita membro.
- **Contato da clínica.** O pé de cada página do plano no portal é o do Medvita Core (`med_scheduling/_clinic_contact.html`): nome, telefone e "Como chegar".
- **Modelos (RF-20).** Um modelo nasce de um plano (refeições, horários, alimentos, medidas, quantidades e observações; nada do paciente) e vira rascunho novo com os alimentos fotografados de novo. O pessoal só o autor vê.
- **Lista de compras (RF-22, #92, `calc/shopping.py`).** Do plano finalizado, para 1 a 31 dias (a página oferece 1, 3, 7, 14, 15 e 30): o plano é um dia, cada alimento é multiplicado pelos dias, a receita (`r:`) é aberta nos ingredientes na proporção da porção usada (gramas do item ÷ rendimento) e o mesmo alimento em várias refeições ou receitas vira uma linha. Os gramas sobem ao grama inteiro e a medida caseira (quando todo uso do alimento tem a mesma) à meia medida: a lista nunca pede menos do que o plano usa. Agrupada pelo grupo do alimento, na ordem do catálogo, os sem grupo por último. A receita é aberta como está hoje; a que mudou depois de entrar no plano é avisada, e a que não abre mais fica numa linha pelo nome. A leitura vai para a trilha (`page_med_nutrition_shopping`); o endereço leva só o número de dias.

**Telas**: aba Nutrição com os planos e "Novo plano"; `plan_new` (de onde partir: último plano, modelo ou em branco; de onde vêm as metas: fase do treino, gasto da última avaliação, plano anterior ou digitadas), `plan_edit` (a refeição aberta por vez, com a busca por POST dentro dela, a medida caseira primeiro e o cadastro do que a busca não acha; quantidades na tabela, com o total do dia e o que falta para a meta ao lado; alertas com "Trocar alimento" na linha), `plan_swap` (trocar um alimento, com o que muda na energia e desfazer), `plan_substitutes` (as opções que o paciente pode escolher), `plan_source` (relatório e confirmação da troca de tabela), `plan_finalize` (alertas, "ciente" e o que acontece com o plano em uso), `plan` (leitura, com a entrega como ação principal), `plan_deliver`, `plan_template` (salvar como modelo), `plan_archive` (confirmação), `plan_shopping` (a lista de compras para impressão, com a escolha dos dias) e a folha do paciente (`?print=1`, com o timbre do consultório do Core e o nome e o conselho do autor, sem termo técnico). `templates` e `template_edit` ficam nas abas da área de alimentos. Com `static/med_nutrition/med_nutrition.js` (opcional): os totais trocam ao vivo (o mesmo POST com `X-Requested-With` responde só as partes marcadas com `data-live`, trocadas por `DOMParser`) e há atalhos, cada um com o botão equivalente: `/` busca, `Enter` envia a busca, `Ctrl+↑/↓` move o item, `Ctrl+D` duplica a refeição.

### Suplementos, prescrição e exames (epic #39)

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `SupplementProduct` | derivada (`workspace`) | `name`, `kind` (`commercial`, `compounded`), `category` (do catálogo do pacote, ou `injectable`), `ingredients` (código, quantidade por unidade, unidade), `unit_label`, `default_route`, `is_active` | Catálogo da clínica |
| `PrescriptionTemplate` | derivada (`workspace`) | `name`, `protocol` (`hypertrophy`, `pregnancy`, `bariatric`, `other`), `items`, `author` (pessoal), `is_active` | Sem dado de paciente |
| `SupplementPrescription` | derivada (`workspace`), clínica, selável | `code` (sequência `med_nutrition.prescription`, `S00000001`), `author`, `encounter`, `issued_at`, `status`, `document`, `protocol`, `supersedes`, `patient_guidance`, `age_months`, `council`, `council_label`, `scope_token`, `acknowledged_alerts` | Emitir sela, com o documento e a versão da seleção |
| `PrescriptionItem` | derivada (`prescription`), `seal_parent` | `category`, `kind`, `product_ref`, `display_name`, `formula`, `quantity`, `unit_label`, `times_per_day`, `duration_days`, `route`, `instructions` | O produto é fotografado |

- **Ingredientes (`refdata/supplement_ingredients_v1.csv`, `calc/supplements.py`).** Os mesmos códigos dos `ingredient` da lista do pacote, com a unidade e a UL para suplemento por faixa de idade; ingrediente fora do catálogo, unidade errada ou repetido são recusados.
- **Escopo do conselho (RN-07, RN-08, `council.item_allowed`).** Um item precisa da categoria, do tipo de produto e de cada ingrediente dentro do escopo do ator: CRM ativo tudo, inclusive `injectable`; CRN ativo só a seleção da organização; o resto nada. O serviço recusa com `Forbidden("council_scope")` no acréscimo e de novo na emissão; a tela nem oferece o que está fora. Um item que sai da seleção depois fica marcado no rascunho e a emissão é recusada; o que já foi emitido não muda.
- **Dose (RF-27).** A soma diária de cada ingrediente (quantidade por unidade × unidades por tomada × tomadas ao dia, somando os itens) acima da UL da idade gera alerta; emitir exige "ciente".
- **Emissão (RN-09).** O texto canônico (`prescriptions.prescription_text`) traz o nome e o conselho com a UF do autor; vira um documento do prontuário do tipo `med_nutrition.supplement_prescription`, emitido pelo Core; a prescrição grava a versão da seleção (`scope_token`), é selada e publica `med_nutrition.prescription_issued`. Sem ficha ativa com conselho, `Conflict("professional_required")`.
- **Exames (#42).** `register_lab_scope("med_nutrition.council", council.lab_scope)`: CRM pede tudo; CRN só os marcadores e painéis selecionados (um painel precisa também dos marcadores dele); outro conselho, nada. Com o Nutri desativado, o Core deixa de aplicar a regra.

**Telas**: `products` (catálogo da clínica nas abas da área de alimentos, com o que o ator pode prescrever marcado), `prescription_new` (só POST: abre o rascunho na hora, com a fase vigente), `prescription_edit` (produto do catálogo ou fórmula manipulada num bloco só, com o que o ator pode prescrever; corrigir a dose na linha; aplicar um modelo ao rascunho; orientações; a dose do dia contra o limite da idade; emitir com "ciente"), `prescription` (leitura, nova a partir desta), `prescription_template` (salvar como modelo) e a impressão (`?print=1`, com o timbre do consultório e o conselho do autor). A vitamina D aparece em mcg com o equivalente em UI (1 mcg = 40 UI); o que é gravado e comparado continua em mcg.

### Trilha de leitura (epic #43)

Toda leitura de conteúdo clínico do Nutri vai para a trilha do prontuário do Core (`RecordsService.record_read`, pelo `trail.record` desta app) depois de autorizada: as páginas de avaliação, evolução, gestação, inquérito, plano (inclusive impressão e lista de compras), fotos de evolução e prescrição, a aba Nutrição (uma linha por lista, pela linha mais nova) e os encaixes (`slot_med_nutrition_*`). A linha leva app, tabela, `sysid`, ação, origem e hora, nunca o conteúdo; leitura negada não grava. O Core guarda uma linha por pessoa, ação, alvo e origem da requisição a cada 5 minutos (o `via` não entra na chave).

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
- Itens próprios (#89, decisão de 2026-12-15): quem configura a seleção também cadastra categorias, ingredientes e fitoterápicos que a lista do pacote não traz (`add_scope_item`), com código `org.<nome>`. O ingrediente e o fitoterápico têm categoria e unidade, e podem ter uma faixa de dose diária. O item chega desmarcado. Desativá-lo (`set_scope_item_active`) o tira da seleção. `council.ingredient_catalog` junta os ingredientes do pacote aos próprios ativos, para o catálogo de produtos, as fórmulas, os alertas e o texto da prescrição. Um fitoterápico próprio liberado vale como ingrediente de fórmula.
- Alertas de dose (RF-27): acima do UL da idade (`kind="ul"`), e acima ou abaixo da faixa diária da organização (`above_range`, `below_range`). Todos pedem ciência na emissão e nenhum bloqueia.
- A tela é declarada em `administration.screens` (Configurações → Apps). O núcleo guarda a rota com `apps.manage` (403 para quem não tem); um administrador sem CRN vê a lista só para leitura, com o motivo. Sem seleção, a tela inicial avisa quem pode configurar.

### Validação pela clínica (#88)

Decisão de 2026-12-15 (gate G1): as fórmulas e os dados de referência são confirmados por um profissional cadastrado na organização; até lá, telas e documentos mostram **"Não validado pela clínica"**.

- O catálogo do que se valida sai do código (`validation.py`): cada versão registrada de fórmula, com a impressão digital de `registry.fingerprint`; os arquivos de `refdata/` (DRI, METs, UL dos ingredientes, sinônimos de alérgenos e curvas da OMS, pelo SHA-256 do arquivo); as tabelas de alimentos correntes e os grupos de substituição, pelo `FoodService`. A lista do pacote do que o nutricionista pode prescrever não entra: a seleção da organização já é a decisão sobre ela.
- Valida quem tem `apps.manage` **e** ficha ativa na agenda com CRN ou CRM **e** alteração no espaço, conferidos no serviço e na página (`settings_validation`, declarada em `administration.screens`). A linha guarda nome e conselho da ficha, data e observação.
- A chave é a versão **e** a impressão digital: versão nova de fórmula ou arquivo com outro SHA-256 chega sem validação. Revogar marca `revoked_at`; validar de novo cria outra linha.
- O selo vem de `{% validation_badge kind code version %}` (`templatetags/nutrition_validation.py`), com o vocabulário `med_nutrition.validation` (sucesso e atenção), lido uma vez por requisição: nos protocolos e no gasto energético da avaliação (também na impressão), nas curvas da OMS, nos METs, na comparação com a DRI, no alerta de UL da prescrição e na tabela do plano. `FormulaSpec.checked` continua sendo o selo do publicador, separado deste.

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
| `med_patients.tabs` | `med_nutrition.nutrition_tab` | Aba "Nutrição" |
| `med_records.clinical_highlights` | `med_nutrition.clinical` | Padrão alimentar e restrições na faixa clínica |
| `med_records.chart_overview` | `med_nutrition.overview` | O perfil do prontuário, com o link para a aba; painel adiado, fora da primeira resposta (#69) |
| `med_scheduling.appointment_actions` | `med_nutrition.assess` | "Avaliação nutricional" na consulta que chegou ou está em atendimento (leva à aba até a avaliação existir) |
| `med_records.encounter_draft_panels` | `med_nutrition.draft_card` | Ao lado do rascunho: a avaliação desta consulta, a última medida e o plano em uso, cada um com a ação que o abre |
| `med_records.chart_actions` | `med_nutrition.new_plan` | "Novo plano alimentar" no cabeçalho do prontuário |
| `med_scheduling.turn_highlights` | `med_nutrition.turn` | Início, Dia e página da consulta de quem atende: o peso anterior, com a data da avaliação, e o plano vigente que vence em até 14 dias |
| `med_portal.home_links` (externo) | `med_nutrition.portal_plan` | Início do portal do paciente: "Meu plano alimentar" e "Lista de compras" (50), só com plano a ler |
| `med_scheduling.appointment_actions` | `med_nutrition.evolution` | "Ver evolução" (16), ao lado de "Atender" no paciente da vez, quando o paciente tem avaliação finalizada; `appointment_evolution` leva à evolução do prontuário da mais nova |
| `med_patients.home_to_finish` | `med_nutrition.home_to_finish` | Início, "Para resolver" (40): os planos e avaliações em rascunho da própria pessoa e os planos dela que vencem em até 7 dias, até cinco de cada |

Cada contribuição reautoriza pelo serviço da app; a que mostra conteúdo clínico grava a trilha do prontuário (`record_read`, `via` com o nome do encaixe). Os destaques do cabeçalho, os avisos e o painel do Resumo chegam com a avaliação e o plano.

Registries: linha do tempo (`med_nutrition.timeline`, só títulos), relatório do titular (`med_nutrition.data`, contagens e datas), guarda de retenção (`med_nutrition.retention`: veta anonimizar paciente com registro do Nutri nos últimos 20 anos), passo de configuração (`med_nutrition.setup`) e finalidade de consentimento (`med_nutrition.patient_app`, para a publicação do plano na fase 2).

### Perfis de acesso

O manifesto declara **Nutricionista** (`med_nutrition.nutritionist`) e **Nutrólogo** (`med_nutrition.nutrologist`), com leitura e alteração do espaço, e contribui com o mesmo para Profissional de saúde e Médico do Core; `med_foods` contribui com a biblioteca de alimentos para os dois perfis. Perfil nunca dá capacidade: o que a pessoa prescreve vem do conselho na ficha. A página de acesso (`settings_access`) vem com os grupos desses perfis marcados na primeira vez; depois, mostra e muda os grupos que têm o acesso.

### Telas

| Rota | Página |
|---|---|
| `home` | A entrada "Nutrição" do menu: leva aos modelos de plano ou, sem o espaço, à configuração |
| `settings` | Configuração > Nutrição, "Visão geral": o que falta definir e o que está pronto; cria os modelos de atendimento |
| `settings_scope` | "Lista do nutricionista": o que ele pode prescrever, com busca que não desmarca nada, e os itens próprios |
| `settings_validation` | "Validação": abre no que falta validar; `?show=all` mostra tudo |
| `settings_access` | "Quem usa": os grupos que registram nutrição; a primeira vez cria o espaço |
| `setup`, `screen_setup` | Endereços antigos, que redirecionam |
| `patient_section` | Aba Nutrição do paciente: a situação atual com o próximo passo, planos, avaliações, inquéritos e prescrições; na primeira consulta, só o perfil; `no-store`, sem o nome do paciente no título |
| `profile` | Perfil nutricional (CAS), ao lado das alergias do prontuário |
| `appointment_assess`, `draft_assess`, `appointment_evolution` | Entradas pela consulta e pelo rascunho do atendimento; a última leva à evolução (404 sem avaliação finalizada) |
| `assessment_new`, `assessment_edit`, `assessment_finalize`, `assessment`, `assessment_supersede`, `assessment_energy`, `evolution_chart`, `growth_chart` | Avaliação, gasto energético e gráficos (epics #19 e #25) |
| `pregnancy`, `pregnancy_end` | Acompanhamento da gestação e o encerramento (epic #25) |
| `photos`, `photo_withdraw` | Fotos de evolução (#93) |
| `survey_new` (só `POST`: abre o recordatório de ontem; o `GET` antigo volta à aba), `survey_edit`, `survey_finalize`, `survey` | Inquérito alimentar com a DRI (epic #28) |
| `products`, `product_toggle`, `prescription_new`, `prescription_edit`, `prescription`, `prescription_template`, `prescription_command` | Catálogo de suplementos e prescrição (epic #39) |
| `plano/`, `compras/` e `plano/<id>/pdf/` em `/portal/<org>/apps/med_nutrition/` (`runtime.portal_urls`) | "Meu plano alimentar", a lista de compras e o PDF, para a pessoa externa (#105) |
| `plan_new`, `plan_edit`, `plan_swap`, `plan_substitutes`, `plan_source`, `plan_finalize`, `plan`, `plan_deliver`, `plan_shopping`, `plan_template`, `plan_archive`, `plan_command`, `templates`, `template_edit` | Plano alimentar, entrega e modelos (epic #32, #105) |

As telas seguem o sistema de design v6 (#71): a entrada "Nutrição" fica no grupo **Atendimento** do menu, com o ícone de traço de `icons/menu.svg`. A situação de avaliação, plano, prescrição, inquérito e adequação à DRI sai de `status_badge` sobre os domínios de `vocabulary.py` (`med_nutrition.assessment`, `.plan`, `.prescription`, `.survey`, `.dri`, `.gain`, `.plan_use`, `.setting`, `.validation`), e os alertas de item e o "fora do que você pode prescrever", de `marker` (`med_nutrition.alert`, `.scope`); rascunho é neutro e finalizado é sucesso. Cada tela tem um botão principal, que diz o resultado ("Editar o plano", "Finalizar o inquérito"); nos formulários ele fica na barra de ações, e os de item ficam secundários. A lista vazia diz o próximo passo a quem pode dá-lo. No gráfico de crescimento, a série do paciente é da cor de ação e as curvas de referência são ardósia, diferentes só pelo traço. `tests/test_ui_conventions.py` confere essas regras.

## Acceptance

- Recepção, profissional de outro arquivo pessoal e organização B não leem o perfil; o administrador da organização também não, sem uma concessão do arquivo (regra do Medvita Core desde a v0.6, medvita-core#218); com a app desativada, `Unavailable`.
- Escrita exige alteração no espaço **e** prontuário alterável; senão `NotFound`, `Forbidden` ou `Forbidden("chart_read_only")`; todo método com `chart_id` nega nos três casos incompletos (teste por introspecção).
- A lista de compras de um plano finalizado para 7 dias soma o mesmo alimento das refeições e das receitas abertas em ingredientes, agrupa por grupo e grava a leitura na trilha; rascunho é recusado, e recepção e organização B recebem `NotFound`.
- O CSV canônico de bioimpedância entra só no rascunho do autor, com a medição dos 7 dias até a avaliação e o relatório por linha; coluna ausente ou desconhecida recusa o arquivo; avaliação finalizada recusa a importação (`Conflict("final")`).
- A periodização tem fases sem datas cruzadas e com as metas do profissional; o novo plano a partir de uma fase leva os gramas do g/kg pelo peso da última avaliação finalizada; plano e prescrição guardam a ligação; recepção e organização B recebem `NotFound`.
- A foto de evolução fica como anexo do prontuário, com nome sem dado pessoal; o Nutri guarda só a referência e a pose; arquivo que não é JPEG nem PNG é recusado sem anexar nada; recepção e organização B recebem `NotFound`; retirar não apaga o anexo.
- Nenhum módulo da app chama `authorized_queryset` fora de `policies.py` (teste com `ast`).
- Sem seleção, um nutricionista não pode nada; CRM ativo pode tudo; a seleção só muda por quem tem `apps.manage` e CRN ativo, com CAS e registro de quem decidiu.
- As seções são validadas e seladas pelo Core; o selo confere depois da assinatura.
- Cada contribuição passa no contrato de encaixes do núcleo (`assert_slot_contract`).
- A guarda veta anonimizar dentro de 20 anos do último registro e libera depois.
