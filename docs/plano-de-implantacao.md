# Plano de implantação: Medvita Nutri (suíte de nutrologia e nutrição clínica)

Escrito em 2026-11-30. As issues e os epics foram criados no mesmo dia (seção 23); a implementação começou em 2026-12-01 pelo epic de fundação (#2).

**Atualização de 2026-12-01.** O plano foi escrito contra o Skeleton `v0.12.0` e o Medvita Core `v0.3.0`. Os pré-requisitos foram entregues depois: os encaixes de interface e os perfis declarados por apps no Skeleton `v0.15.0` (alaorneto/skeleton#1050, alaorneto/skeleton#1057) e, no Medvita Core `v0.4.0`, os encaixes da suíte, os perfis, a trilha de leitura para outras apps (L-01, `RecordsService.record_read`) e os exames laboratoriais dentro de `med_records` (L-11, alaorneto/medvita-core#184). O repositório nasce nessas versões (`SKELETON_REF: v0.15.0`, `MEDVITA_CORE_REF: v0.4.0`); onde o texto abaixo cita `v0.12.0`, `v0.3.0` ou `med_labs`, valem as versões e o `med_records` de hoje.

**Atualização de 2026-12-24.** Por decisão do dono, as apps do Nutri passam a ser uma suíte do núcleo, `io.medvita.nutri` (#116): instaladas, contratadas e ativadas juntas, com as duas como membros obrigatórios. Onde o texto abaixo diz "add-on" ou trata cada app como contratada sozinha, vale a suíte ([arquitetura](architecture.md)).

**Fonte.** [Documento de Requisitos — App de Nutrição Clínica](https://claude.ai/artifact/EiqbbeAgrzW343a9oG3Knb), revisão 8, lido por inteiro: 52 requisitos funcionais (RF-01 a RF-52, 26 Must), 19 regras de negócio (RN-01 a RN-19), 17 requisitos não funcionais (RNF-01 a RNF-17), 12 integrações, roadmap em três fases, riscos e quatro questões em aberto.

**Referências do código lidas para este plano.** Skeleton `v0.12.0` (`AGENTS.md`, `docs/access-control.md`, `docs/authentication-sso.md`); Medvita Core `v0.3.0` em `origin/main` (`AGENTS.md`, `PRODUCT.md`, `docs/architecture.md`, `docs/extension-points.md`, `docs/access-model.md`, `med_records/docs/spec.md`, `med_records/docs/service-api.md`, trechos das specs de `med_scheduling`, `med_finance` e `med_patients`); Medvita Pro e Medvita Business (`README.md`, `AGENTS.md`, `docs/architecture.md`, issues #3, #4, #5 e #34 do Pro).

## 0. Resumo

O documento descreve um produto inteiro (prontuário, agenda, financeiro, teleconsulta, app do paciente e o núcleo clínico de nutrição). A suíte Medvita já tem, ou já planejou em outra camada, quase tudo que não é nutrição. Este repositório entrega **só a especialidade**, plugada no Medvita Core pelos pontos de extensão, sem mudar as telas das apps de baixo:

| Camada | O que dela atende o documento |
|---|---|
| Skeleton `v0.12.0` | Organizações, MFA obrigatório por organização, auditoria imutável de escrita, RLS, arquivos privados, jobs, notificações, cobrança e limites, exportação CSV |
| Medvita Core `v0.3.0` | Cadastro com responsável e consentimento LGPD, importação CSV, prontuário com atendimento selado e adendo, trilha de leitura, alergias, documentos simples, guarda de 20 anos, agenda por profissional e por sala com encaixe, caixa e recibos |
| Medvita Business | Assinatura ICP-Brasil (PAdES), receita de medicamentos, mensagens e lembretes por WhatsApp/SMS/e-mail, pagamento online por Pix e cartão, teleconsulta, portal do paciente com agendamento online e pré-consulta, estoque com lote e validade, pacotes de sessões, NFS-e, indicadores, interoperabilidade FHIR e laboratórios, assistente de IA |
| **Medvita Nutri (este repositório)** | Avaliação antropométrica e composição corporal, gasto energético, inquérito alimentar, bases de alimentos, plano alimentar calculado e livre, substituições, receitas, prescrição de suplementos e fórmulas, módulos gestante, pediátrico, esportivo e de doenças crônicas, permissões por conselho, documentos da especialidade e a publicação do plano ao paciente |

> **Atualização de 2026-12-16.** O Medvita Pro deixou de existir: as apps dele (`med_signature`, `med_prescription`, `med_online_payments` e os lembretes, hoje `med_messages`) passaram para o Medvita Business. Este plano fala só em Business; as menções ao Pro que restam são histórico do E0.

São duas apps neste repositório, num só trem de versão, como o Business:

| Pacote e label | `app_id` | Nome exibido | Para quê |
|---|---|---|---|
| `med_foods` | `io.medvita.foods` | Alimentos | Tabelas de composição (TACO e POF/IBGE; TBCA fora por decisão), medidas caseiras, grupos de substituição, alimentos e receitas da clínica; o cálculo de nutrientes de uma lista de itens |
| `med_nutrition` | `io.medvita.nutrition` | Nutrição clínica | Avaliação, gasto energético, inquérito, plano alimentar, prescrição de suplementos, módulos especiais, regras por conselho, documentos e publicação ao paciente |

Na fase 2 entra ainda `med_nutrition_import` (importador Nutro 3.0 e Dietbox), descrita na seção 6. O que o Nutri mostra em telas de outros pacotes (Core, Business) entra por **encaixes de interface** (seção 21): a contribuição para um pacote que a clínica não tem fica pendente, inerte, sem dependência declarada.

**Exames laboratoriais vão para o Medvita Core (decidido em 2026-11-30, D-03).** Pedido por painel, resultados com valores de referência e gráfico por marcador (RF-29, RF-30, RF-32) servem a qualquer especialidade. O desenho dos exames continua neste plano (seção 8.2 e epic E2) como proposta entregue ao Core pela lacuna L-11; as issues são abertas em `alaorneto/medvita-core`, e o Nutri só consome o `service_api` dos exames e registra nele a regra de conselho e a gestação.

O MVP (fase 1) cobre os 26 Must que cabem à especialidade ou que o Core já cumpre; os Must que dependem de app do Business ou de app móvel ficam listados na seção 3 com a camada e a condição.

## 1. Como ler este plano

- As seções 2 a 5 mapeiam cada requisito do documento para a camada que o atende. Quem só quer saber "isso vai existir?" lê a seção 3.
- As seções 6 a 14 são a arquitetura do add-on: apps, acesso, modelo de dados, motor de cálculo, dados de referência, integração com o Core, telas, regras por conselho e cobrança.
- A seção 15 lista o que precisa mudar fora deste repositório (Medvita Core, Business, Skeleton). Cada item vira issue no repositório dono, nunca contorno aqui.
- As seções 16 a 19 são fases, testes, riscos e decisões em aberto.
- A seção 20 ("Itens do GitHub") tem os epics e as issues, com arquivos, critérios de aceite, plano de testes e comandos, para que um agente implemente sem reabrir o desenho.

Convenções herdadas, que este plano não repete em cada issue: o `AGENTS.md` do Skeleton na tag instalada, o do Medvita Core na tag instalada e o deste repositório (issue E0-2) valem integralmente. Identificadores, modelos, campos e métodos em inglês; texto visível por gettext com msgid em pt-BR; dinheiro em inteiros da menor unidade; datas com fuso e DTO em UTC; nada apagado fisicamente; nenhum dado pessoal ou de saúde em payload de evento, snapshot de notificação, log, URL, título de página ou nome de arquivo.

## 2. Lugar na suíte

```text
Medvita Nutri       (suíte de especialidade: este repositório)
        ▲
Medvita Business    (clínica, assinatura, prescrição, mensagens)   ← nenhuma dependência: o Nutri contribui nos encaixes (seção 21), e a assinatura se pluga sozinha
        ▲
Medvita Core        (pacientes, agenda, prontuário, financeiro)   ← dependência obrigatória
        ▲
Skeleton            (núcleo)
```

O Skeleton não tem dependência opcional entre apps: tudo em `dependencies` do manifesto é obrigatório. Por isso as duas apps do MVP dependem **só** do Medvita Core (inclusive dos exames, que passam a ser dele) e entre si. O que o Business acrescenta (assinatura ICP-Brasil, envio por WhatsApp, receita de medicamento) chega sem dependência, porque o Business se pluga nos pontos de extensão do Core: o documento que este add-on emite é um `ClinicalDocument` do prontuário, e a assinatura do Business assina qualquer documento emitido pelo `seal_digest` publicado em `med_records.document_issued`. O que aparece nas telas do Business (portal do paciente) entra pelos encaixes de interface do núcleo (seção 21), sem dependência: sem o Business, a contribuição fica pendente.

## 3. Requisitos funcionais: onde cada um é atendido

Legenda da coluna Onde: **Nutri** = este repositório (app entre parênteses); **Core** = já existe no Medvita Core `v0.3.0`; **Business** = app daquele pacote (issue citada quando existe); **Skeleton** = núcleo; **Fora** = fora do escopo do add-on, com o motivo. Fase: 1 = MVP, 2, 3 (seção 16).

| ID | Pri. | Requisito (resumo) | Onde | Fase | Observação |
|---|---|---|---|---|---|
| RF-01 | Must | Cadastro com responsável legal e consentimento LGPD | Core (`med_patients`) | 1 | Já existe. Nutri registra a finalidade de consentimento `med_nutrition.patient_app` ("Envio do plano alimentar e orientações pelo app ou portal") por `register_consent_purpose` |
| RF-02 | Should | Importar de planilha, Nutro 3.0 e Dietbox | Core (CSV de pacientes) + Nutri (`med_nutrition_import`) | 2 | Planilha já existe em `med_patients:imports`. Nutro/Dietbox dependem do formato de exportação deles (D-09) |
| RF-03 | Must | Anamnese clínica e nutricional com modelos por especialidade | Core + Nutri (`med_nutrition`) | 1 | Tipo de seção `med_nutrition.nutrition_anamnesis` e modelos `EntryTemplate` de especialidade criados no setup |
| RF-04 | Must | Linha do tempo com consultas, medidas, exames e prescrições | Core + Nutri | 1 | Core já mostra consultas e atendimentos; Nutri registra `register_timeline_provider` para avaliações, planos, prescrições e resultados de exame |
| RF-05 | Must | Evolução assinada não muda; correção por adendo | Core | 1 | Selo do `Encounter` e `add_addendum` já existem. As tabelas definitivas do Nutri usam `SealableMixin` (seção 8) |
| RF-06 | Should | Questionário pré-consulta pelo app | Business (`med_portal`) + Nutri | 2 | Nutri registra os questionários dele se o portal oferecer registry de formulários (lacuna L-05) |
| RF-07 | Must | Recordatório 24 h, QFA e dia habitual com cálculo de macro e micro | Nutri (`med_nutrition` + `med_foods`) | 1 | |
| RF-08 | Should | Comparar ingestão com DRI e destacar déficit/excesso | Nutri | 1 | No MVP porque reaproveita o motor de RF-07 e a tabela de DRI de RF-16 |
| RF-09 | Must | Peso, altura, circunferências, dobras e diâmetros | Nutri | 1 | |
| RF-10 | Must | Composição corporal por JP3, JP7, Durnin-Womersley, Faulkner, Petroski | Nutri | 1 | |
| RF-11 | Must | Gráficos de evolução e curvas OMS 0–19 anos | Nutri | 1 | |
| RF-12 | Should | Importar bioimpedância | Nutri | 2 | CSV primeiro; API de fabricante depois de ADR |
| RF-13 | Could | Fotos frente, perfil e costas com comparação | Nutri (anexo do prontuário) | 2 | A foto é anexo do prontuário (`attach_to_chart`), nunca arquivo do Nutri; o Nutri guarda só a referência e a pose |
| RF-14 | Must | TMB e GET por fórmula selecionável | Nutri | 1 | |
| RF-15 | Must | Gasto por atividade com tabela de METs | Nutri | 1 | |
| RF-16 | Must | Plano calculado por refeição com somatório e % da meta em tempo real | Nutri | 1 | RNF-12: 300 ms |
| RF-17 | Must | Plano livre, qualitativo | Nutri | 1 | |
| RF-18 | Must | Substituições por grupo e por equivalência calórica | Nutri (`med_foods` + `med_nutrition`) | 1 | |
| RF-19 | Must | Bases TACO, TBCA, POF/IBGE, rótulos e alimentos próprios | Nutri (`med_foods`) | 1 | TACO e POF. **TBCA fora nesta versão** (decidido em 2026-11-30, D-04). Rótulo = alimento da clínica com a tabela nutricional digitada |
| RF-20 | Should | Biblioteca de modelos de plano | Nutri | 1 | Barato sobre o modelo de dados do plano |
| RF-21 | Should | Receitas com cálculo por porção | Nutri (`med_foods`) | 2 | |
| RF-22 | Could | Lista de compras a partir do plano | Nutri | 2 | |
| RF-23 | Must | Alerta de alergia, intolerância e restrição ao inserir alimento | Nutri + Core | 1 | Alergias do prontuário (`RecordsService.allergies`, categoria alimento) mais restrições próprias do Nutri (intolerância, padrão alimentar) |
| RF-24 | Could | Sugestão de plano por IA | Nutri + Business (`med_assistant`) | 3 | Sempre rascunho (RN-16) |
| RF-25 | Must | Suplementos e fórmulas manipuladas com posologia | Nutri | 1 | Filtrado pela regra do conselho (RN-08) |
| RF-26 | Should | Medicamentos e injetáveis só para médico | Business (`med_prescription`) + Nutri | 2 | Medicamento é do Business. Terapia injetável de nutrologia entra no Nutri como item de categoria `injectable`, só para CRM ativo |
| RF-27 | Should | Alerta de interação e dose fora da faixa | Nutri | 2 | Faixa (UL) do catálogo de suplementos; interação só com base licenciada (D-06) |
| RF-28 | Should | Modelos de prescrição por protocolo | Nutri | 1 | Mesma forma dos modelos de plano |
| RF-29 | Must | Pedido de exames por painéis | Core (exames, novo: L-11) | 1 | O Nutri registra a regra de conselho (RN-08) |
| RF-30 | Must | Resultados comparados com referência por sexo, idade e gestação | Core (exames, novo: L-11) | 1 | O Nutri informa a gestação ativa |
| RF-31 | Could | OCR de laudo PDF | Nutri + Business (`med_assistant`) | 3 | |
| RF-32 | Should | Gráfico por marcador | Core (exames, novo: L-11) | 1 | |
| RF-33 | Must | Gestante: IG, ganho pelo IOM, necessidades por trimestre | Nutri | 1 | |
| RF-34 | Should | Esportivo: periodização e suplementação | Nutri | 2 | |
| RF-35 | Should | Pediátrico: curvas OMS e cálculo por faixa | Nutri | 1 | As curvas já são de RF-11; a faixa etária é parte do motor de RF-14 |
| RF-36 | Could | Bariátrico e doenças crônicas | Nutri | 3 | |
| RF-37 | Must | PDF de plano, prescrição, pedido, atestado e relatório com logo e assinatura | Nutri + Core + Business | 1 | Nutri emite `ClinicalDocument`; impressão HTML com timbre no MVP; PDF/PAdES do Business (`med_signature`). Atestado já existe no Core |
| RF-38 | Must | Enviar documento por app, e-mail ou WhatsApp | Business (`med_messages`, `med_portal`) | 2 | Fora do Nutri. No MVP: impresso ou PDF baixado |
| RF-39 | Must | Agenda por profissional e sala, bloqueio e encaixe | Core (`med_scheduling`) | 1 | Já existe |
| RF-40 | Must | Agendamento online e lembretes | Business (`med_portal`, `med_messages`) | 2 | Fora do Nutri |
| RF-41 | Should | Google Agenda e Outlook | Skeleton (assinatura `.ics`) | 1 | Só leitura, já existe; dois sentidos fica fora |
| RF-42 | Should | Teleconsulta | Business (`med_telehealth`) | 2 | Fora do Nutri |
| RF-43 | Must | Contas a receber e a pagar, recibos, relatórios | Core (`med_finance`) + Skeleton (`skeleton_ledger`) | 1 | Já existe |
| RF-44 | Should | Pacotes, Pix e cartão | Business (`med_packages`, `med_online_payments`) | 2 | Fora do Nutri |
| RF-45 | Could | NFS-e | Business (`med_nfse`) | 3 | Fora do Nutri |
| RF-46 | Could | Estoque de suplementos e injetáveis com baixa | Business (`med_inventory`) | 3 | Baixa pelo `register_consumable_provider` do Core |
| RF-47 | Must | App do paciente: plano, substituições, receitas, lista offline | Nutri (páginas próprias em `runtime.portal_urls` e contribuição em `med_portal.home_links`, seção 21) + Business (`med_portal`) + app móvel | 2 | Não há app móvel na suíte (D-01). O plano entregue pelo portal e a lista de compras aparecem no portal web (#105) |
| RF-48 | Must | Lembretes de refeição, água e suplementos | Business (`med_messages`) ou app móvel | 2/3 | Depende de D-01 |
| RF-49 | Should | Diário alimentar com foto | app móvel ou portal + Nutri | 3 | |
| RF-50 | Should | Chat com horário configurável | Business (portal) | 3 | Fora do Nutri |
| RF-51 | Could | Apple Saúde e Health Connect | app móvel | 3 | Fora do Nutri |
| RF-52 | Should | Painel da clínica | Business (`med_insights`) | 2 | Fora do Nutri |

**Os 26 Must.** Já existem ou entram no MVP deste repositório: RF-01, 03, 04, 05, 07, 09, 10, 11, 14, 15, 16, 17, 18, 19, 23, 25, 29, 30, 33, 37 (impressão), 39, 43 (22 itens). Dependem de outra camada ou de app móvel: RF-38, 40, 47, 48 (4 itens). A decisão D-01 diz se o lançamento espera esses quatro.

## 4. Regras de negócio: onde cada uma é garantida

"Garantida" quer dizer: por qual código e por qual teste. Toda regra do Nutri tem um teste com o ID da regra no nome (`test_rn01_...`).

| ID | Regra (resumo) | Onde | Como |
|---|---|---|---|
| RN-01 | IMC; OMS para adulto; escore-z de IMC/idade abaixo de 19 anos | `med_nutrition/calc/anthropometry.py` | `bmi()` e `bmi_classification(age_months, sex, bmi)`: com idade < 228 meses usa o LMS de IMC/idade da OMS (`med_nutrition/refdata/who_growth`) e devolve escore-z e categoria; com 228 meses ou mais, as faixas de adulto da OMS. Nenhuma tela classifica IMC sem passar por aqui |
| RN-02 | Profissional escolhe a fórmula de TMB; grava a fórmula com o resultado | `EnergyAssessment` | Colunas `bmr_formula` e `bmr_formula_version` obrigatórias; o formulário não tem fórmula padrão escondida (a última usada pelo profissional vem marcada, mas visível) |
| RN-03 | GET = TMB × FA + METs + ajustes clínicos | `med_nutrition/calc/energy.py` | `total_energy_expenditure()` devolve um `EnergyBreakdown` com as quatro parcelas; a tela e o documento mostram as quatro, nunca só o total |
| RN-04 | Gestação: meta a partir do IMC pré-gestacional, faixas do IOM | `med_nutrition/calc/pregnancy.py` | `gestational_weight_gain_target(pre_pregnancy_bmi, gestational_weeks, twins=False)`; IMC pré-gestacional obrigatório no `PregnancyFollowUp` |
| RN-05 | Valor do alimento vem da base escolhida no plano; trocar exige recálculo e aviso | `MealPlan.food_source` + `med_foods` | O plano guarda a base (`FoodSource`) e a versão; `change_food_source` recalcula e devolve a lista de alimentos sem equivalente na base nova; a tela mostra o aviso antes de confirmar |
| RN-06 | Fórmulas versionadas; mudar não altera o gravado | `med_nutrition/calc/registry.py` | Toda fórmula é um `FormulaSpec(code, version, ...)` registrado em código; resultado grava `formula_code`, `formula_version`, entradas e saída. Uma versão publicada nunca muda: correção = versão nova. Teste de "versão congelada" compara o hash do código-fonte de cada versão publicada com `tests/formula_fingerprints.json` |
| RN-07 | Medicamento e injetável só para CRM ativo | `med_nutrition/council.py` | `council_scope(actor)` lê a ficha do profissional pela agenda (`SchedulingService`) e só libera `injectable` com `council == "crm"` e profissional ativo; serviço recusa com `Forbidden("council_scope")`, a tela nem mostra a categoria. Medicamento é do Business (`med_prescription`) |
| RN-08 | Nutricionista: lista permitida de suplementos, fitoterápicos e exames configurável | `ScopeCatalogItem` (global) + `NutritionistScopeSelection` (organização) | Lista pré-preenchida no pacote; um nutricionista com CRN ativo e `apps.manage` marca o que vale na organização; sem seleção, nada liberado (seção 22.5) |
| RN-09 | Conselho e UF obrigatórios e em todo documento | Core (`author_council` no documento) + Nutri | O Core já recusa emitir sem ficha com conselho (`Conflict("professional_required")`); o Nutri usa o mesmo caminho e mostra o conselho na impressão própria |
| RN-10 | Recepção nunca vê conteúdo clínico | Core + Nutri | Os contêineres do Nutri seguem o arquivo clínico (seção 7): a recepção não recebe concessão; teste de matriz de isolamento estendido |
| RN-11 | Cada profissional vê só seus pacientes, salvo compartilhamento | Core (`setup(mode="per_professional")`) + Nutri | O contêiner do Nutri é por arquivo clínico, então herda a separação |
| RN-12 | Assinado não muda; adendo com data, hora e autor | Core + Nutri | Encontro do prontuário selado pelo Core; tabelas definitivas do Nutri com `SealableMixin` e correção por nova versão que aponta para a anterior (`supersedes`) |
| RN-13 | Guarda de 20 anos após o último registro | Core + Nutri | O Nutri registra `register_retention_guard("med_nutrition.retention", ...)` com a mesma constante de 20 anos e mantém `last_entry_at` próprio; exportação na seção 15 (L-07) |
| RN-14 | Sem medicamento controlado | Business (`med_prescription`) | O Nutri não tem categoria de controlado; o Business decide |
| RN-15 | Paciente só vê o publicado; notas internas nunca | Nutri | Só o plano finalizado, vigente e entregue pelo portal (`PlanService.deliver`, #105); os métodos `allow_external` devolvem um DTO sem nenhum campo interno |
| RN-16 | IA sempre rascunho até aprovar | Nutri (fase 3) | `origin="assistant"` impede `finalize` sem `approved_by` |
| RN-17 | Sem conflito de horário | Core | Já existe (`book` com trava) |
| RN-18 | Lembrete 24 h, "não confirmado" | Business (`med_messages`) | Fora do Nutri |
| RN-19 | Pacote consome sessão | Business (`med_packages`) | Fora do Nutri |

## 5. Requisitos não funcionais

| ID | Requisito | Onde | Situação e o que o Nutri faz |
|---|---|---|---|
| RNF-01 | SBIS-CFM NGS2 (certificação na fase 2) | Skeleton + Core + Business + Nutri | Auditoria de escrita por trigger, trilha de leitura do prontuário, selo e assinatura ICP. O Nutri grava a leitura de conteúdo clínico dele na trilha do prontuário (lacuna L-01) e publica o checklist NGS2 do pacote em `docs/compliance.md` |
| RNF-02 | Assinatura ICP-Brasil em evolução, prescrição e atestado | Business (`med_signature`) | O Nutri emite tudo como `ClinicalDocument` ou como seção de atendimento, assináveis pelo Business sem código no Nutri |
| RNF-03 | 20 anos | Core + Nutri | RN-13 |
| RNF-04 | LGPD: consentimento, finalidade, DPO, direitos do titular | Core + Skeleton + Nutri | Nutri: `personal_fields`/`sensitive_fields`, `register_patient_data_provider` (relatório do titular), finalidade de consentimento, nada pessoal em evento. DPO é dado da organização (fora do código) |
| RNF-05 | TLS e AES-256 com KMS | Implantação | Fora do código; registrar em `docs/compliance.md` que é responsabilidade do deployment (guia do Core) |
| RNF-06 | MFA obrigatório para profissionais; sessão expira | Skeleton | A organização liga "exigir MFA de todos os membros" (`docs/authentication-sso.md` do Skeleton); o passo de configuração do Nutri (`register_setup_step`) mostra se está ligado |
| RNF-07 | Auditoria imutável de quem leu, criou ou alterou, com IP | Skeleton (escrita) + Core (leitura) | O IP não está na trilha de leitura do Core hoje (lacuna L-02, issue no Core) |
| RNF-08 | Pentest anual e análise de vulnerabilidades | Processo | CI do repositório roda `ruff` com regras `S` e o `dependabot`; pentest é do operador |
| RNF-09 | 99,5% | Implantação | Fora do código |
| RNF-10 | Backup diário, RPO 24 h, RTO 4 h | Skeleton (`docs/backup-recovery.md`) | Fora do código; o manifesto declara `lifecycle.backup: true` |
| RNF-11 | Data center no Brasil | Implantação | Fora do código |
| RNF-12 | Recalcular o plano em < 300 ms | Nutri | Seção 9.4: cálculo em memória sobre vetores de nutrientes pré-carregados; teste de orçamento com plano de 6 refeições × 8 itens |
| RNF-13 | Navegadores atuais; iOS 16+ e Android 10+ | Nutri (web) / app móvel | Web: páginas SSR do Skeleton. Apps: D-01 |
| RNF-14 | Offline | app móvel | D-01. A página do plano publicado tem versão de impressão |
| RNF-15 | Plano de 6 refeições em 10 min | Nutri | Atalhos de teclado no editor, busca de alimento por prefixo e por apelido, "copiar refeição", modelos; teste de usabilidade registrado em `docs/testing-evidence.md` |
| RNF-16 | WCAG 2.1 AA | Nutri | Componentes do núcleo; gráficos com tabela alternativa; o Core já mira WCAG 2.2 AA |
| RNF-17 | Exportar o prontuário em PDF e FHIR | Business (`med_interop`) + Nutri | O Nutri oferece o próprio conteúdo ao exportador pelo `register_patient_data_provider` e, quando o Business tiver o registry FHIR, um mapeamento de `Observation` (lacuna L-06) |

## 6. Arquitetura do add-on

### 6.1 Apps e identidade

| Pacote e label | `app_id` | Nome exibido | `dependencies` (faixas da primeira linha) | Fase |
|---|---|---|---|---|
| `med_foods` | `io.medvita.foods` | Alimentos | `io.medvita.patients >=0.3.0,<0.4.0` (só para o passo de configuração) | 1 |
| `med_nutrition` | `io.medvita.nutrition` | Nutrição clínica | `io.medvita.patients`, `io.medvita.scheduling`, `io.medvita.records` e a app de exames do Core (a faixa da release do Core que trouxer L-11), `io.medvita.foods` (a própria versão, `>=0.1.0,<0.2.0`) | 1 |
| `med_nutrition_import` | `io.medvita.nutrition_import` | Importar de outros sistemas | `io.medvita.nutrition`, `io.medvita.patients`, `io.medvita.records` | 2 |

Comum aos manifestos, como no Medvita Core: `manifest_version: 2`, `kind: "app"`, `publisher: "katua-tech"`, `app_config: "applications.<pacote>.apps.<Classe>Config"`, `compatibility.skeleton: ">=0.12.0,<0.13.0"`, `compatibility.django` e `compatibility.python` iguais aos do Medvita Core `v0.3.0`, `lifecycle` com `data_retention: "retain"`, `maintenance: true`, `backup: true`, `runtime.default_enabled: false`, `runtime.documentation_root: "docs"`, `runtime.service_api` declarado, `migrations.labels` com o próprio label. A versão começa em `0.1.0` e anda num só trem (dev-workflow, `[[versioning.files]]` com os manifestos).

**Por que duas apps e não uma.** `med_foods` não é clínico: a base de alimentos e as receitas servem a outra especialidade (endocrinologia, pediatria) sem trazer o resto. Exames, que também são genéricos, ficaram no Medvita Core (D-03).

**Onde os exames entram no Core (decisão do Core, proposta deste plano).** Melhor dentro de `med_records` do que numa app nova: lá, pedido e resultado derivam direto do `Archive`/`PatientChart`, sem a regra em conjunção da seção 7, e a leitura já vai para a trilha do prontuário. Numa app nova (`med_labs`, `io.medvita.labs`), vale o desenho da seção 8.2 com a conjunção. Nos dois casos os nomes de serviço da seção 8.2 servem; abaixo, "exames do Core" quer dizer o que for escolhido.

### 6.2 Árvore do repositório

```text
medvita-addon-nutri/                 <- raiz do repositório git; não é pacote Python
  AGENTS.md  LICENSE  README.md  pyproject.toml  conftest.py  CHANGELOG.md (automação)
  .github/                           <- dev-workflow, CI (SKELETON_REF=v0.12.0, MEDVITA_CORE_REF=v0.3.0), modelos
  .claude/skills/dev-workflow/       <- cópia instalada pelo bootstrap do dev-workflow
  docs/                              <- architecture.md, development.md, compliance.md, extension-points.md,
                                        testing-evidence.md, plano-de-implantacao.md (este arquivo)
  tools/                             <- devenv.py, demo_data.py, conversores de tabelas (nunca empacotados)
  tests/                             <- cenários que cruzam as apps e as do Medvita Core
  med_foods/
    AGENTS.md  .gitattributes  LICENSE  manifest.json
    apps.py registration.py models.py policies.py services.py service_api.py extension.py
    nutrients.py                     <- registro de nutrientes (código, unidade, nome)
    compute.py                       <- soma de nutrientes de itens (puro, sem ORM)
    forms.py views.py urls.py api_urls.py
    management/commands/load_food_table.py
    migrations/ templates/med_foods/ static/med_foods/ docs/{spec,adr,service-api}.md tests/
  med_nutrition/
    (mesma forma)
    calc/                            <- motor de cálculo puro: registry.py anthropometry.py body_composition.py
                                        energy.py growth.py pregnancy.py dri.py meals.py substitutions.py
    refdata/                         <- who_growth/*.csv, dri_v1.csv, mets_v1.csv, iom_gwg_v1.csv,
                                        supplement_ingredients_v1.csv, council_scope_v1.csv (com README de origem)
    council.py                       <- regras por conselho (RN-07, RN-08)
    documents.py                     <- texto canônico dos documentos emitidos
    sections.py                      <- tipos de seção registrados no prontuário
    management/commands/load_council_rules.py
    static/med_nutrition/med_nutrition.js   <- único script, opcional (recálculo ao vivo)
```

Cada pacote tem `.gitattributes` com `AGENTS.md export-ignore`, `tests/ export-ignore` e `docs/` incluído (é `documentation_root`). Nada de `config/` nem cópia do núcleo ou do Core entra no repositório.

### 6.3 Dependências e integração

```text
Medvita Core:   med_patients ◄── med_scheduling ◄── med_records ◄── exames (L-11)
                     ▲                ▲                  ▲              ▲
                     │                │                  │              │
Medvita Nutri:       └──── med_foods ◄┴── med_nutrition ─┴──────────────┘
```

A seta aponta para quem se depende. No sentido da seta: `service_api`. No sentido contrário: eventos de domínio e registries. O que o Nutri usa de cada app de baixo está na seção 11.

## 7. Modelo de acesso

**Problema.** No Skeleton, uma tabela derivada só deriva de um contêiner **da mesma app** (regra 3 de `docs/access-control.md`). O dado clínico de nutrição não pode derivar do `Archive` do prontuário. Ele precisa respeitar a mesma separação (RN-10, RN-11): a recepção não vê; num consultório com arquivo por profissional, cada um vê só os pacientes do próprio arquivo.

**Regra adotada: acesso em conjunção (E).** Cada app do Nutri tem **um** contêiner por organização, que diz *quem usa o módulo*; o arquivo clínico do prontuário diz *de quais pacientes*. Ler ou escrever um dado clínico do Nutri exige as duas coisas:

1. `read` (ou `update`) no contêiner do Nutri, por `authorized_queryset` / `require_record_action` / `require_parent_action`, como manda o núcleo;
2. leitura (ou `writable`) do prontuário daquele paciente, pelo serviço do prontuário: `RecordsService().chart(actor=..., chart_id=...)` devolve `NotFound` a quem não lê e `ChartInfo.writable` diz se altera.

A segunda condição só restringe (a regra do Core: "regra de serviço além do contêiner só restringe"). Se o acesso de um lado mudar e o do outro não, o efeito é negar, nunca abrir. Nenhum espelhamento de concessões é preciso.

| App | Contêiner (`SecuredRecord`, `expose_api=True`) | O que representa | Quem recebe `read` | Quem recebe `update` |
|---|---|---|---|---|
| `med_foods` | `FoodLibrary` | A biblioteca de alimentos próprios, medidas e receitas da clínica | Profissionais de saúde | Profissionais de saúde |
| `med_nutrition` | `NutritionWorkspace` | A nutrição clínica da clínica: avaliações, planos, prescrições, modelos | Profissionais de saúde | Profissionais de saúde |

O `setup` de cada app (capacidade `access.manage`) cria o contêiner único (`is_default=True`, privado, dono = quem configura), concede `read`/`update` aos grupos escolhidos (o formulário sugere "Profissionais de saúde") e dá ao papel `member` a permissão de tabela do contêiner (`AccessService.grant_member_table_access`), como os `setup` do Core.

**Consequências que os serviços implementam:**

- Toda linha clínica do Nutri tem quatro referências imutáveis: `workspace` (FK do próprio app, `access_parent`), `chart` (`"med_records.PatientChart"`, `PROTECT`), `archive` (`"med_records.Archive"`, `PROTECT`, copiada do `ChartInfo.archive_id` na criação) e `patient` (`"med_patients.Patient"`, `PROTECT`). As FKs para outras apps são integridade, nunca caminho de leitura.
- Consulta de um paciente: `chart = RecordsService().chart(actor, chart_id)`, depois `authorized_queryset(Model, user=actor, action="read").filter(chart_id=chart.sysid)`.
- Consulta transversal (por exemplo "meus planos em rascunho"): `archive_ids = [a.sysid for a in RecordsService().archives(actor=actor)]`, depois `.filter(archive_id__in=archive_ids)`. Nunca listar sem esse filtro.
- Escrita: `require_parent_action(Model, workspace, user=actor, action="create")` **e** `chart.writable`; sem isso, `NotFound` (prontuário ilegível) ou `Forbidden("chart_read_only")`.
- Tabelas derivadas nunca entram no gateway genérico, OpenAPI, CSV, busca global, interface declarativa nem fluxos (regra do núcleo): por isso o acesso amplo do contêiner não vaza pelas superfícies genéricas. Os contêineres não têm conteúdo clínico.
- A trilha de leitura do prontuário recebe as leituras de conteúdo clínico do Nutri (lacuna L-01 no Core). Até L-01 existir, o Nutri **não** lança a fase 1 em produção (gate G1, seção 16).
- `med_foods` não tem dado de paciente: `FoodLibrary` basta, sem a segunda condição.

**Alternativa registrada (D-02).** Pedir ao Skeleton derivação entre apps declarada por dependência (o filho de uma app deriva do contêiner de outra app de que ela depende). Resolve o mesmo problema no núcleo, mas mexe na regra de derivação, no check `E042` e nas superfícies genéricas. Fica como evolução, não como pré-requisito.

**Matriz conferida em teste** (`tests/test_isolation_matrix.py`, estendendo a do Core): recepção não lê nenhuma linha clínica do Nutri; profissional A (arquivo pessoal) não lê avaliação do paciente do arquivo de B; financeiro não lê; administrador lê; organização B não lê nada da A; com a app desativada, tudo responde como inexistente.

## 8. Modelo de dados

Notação: **C** = contêiner (`SecuredRecord`, exposto); **D** = derivada (`OrganizationRecord`, `access_parent`, não exposta); **G** = global (`SystemRecord`, `TableSpec(scope="global")`, escrita só por comando com `command_context`); **S** = selável (`SealableMixin`, `seal_fields` congelados). Toda linha clínica D leva as quatro referências da seção 7 (abreviadas "refs clínicas"). Campos clínicos em `sensitive_fields`; nomes e documentos em `personal_fields`. Toda tabela segue o checklist do `AGENTS.md` do Skeleton (UUID, `TableSpec` com `read_fields`/`write_fields`/`sensitive_fields` explícitos, `InstallRecordInfrastructure` na migration, `PROTECT`, sem `bulk_update`).

### 8.1 `med_foods`

| Modelo | Tipo | Campos (além de `sysid`, revisão e sistema) | Notas |
|---|---|---|---|
| `FoodSource` | G | `code` (`taco`, `pof`; o código `tbca` fica reservado), `version` (texto, como `taco-4ed`), `name`, `citation`, `license_note`, `loaded_at`, `is_current` | Uma linha por versão carregada. Carregar versão nova cria linhas novas e marca a anterior `is_current=False`; nada é alterado nas antigas (RN-05, RN-06) |
| `Food` | G | `source` (FK `FoodSource`, `PROTECT`), `source_code`, `name`, `search_text` (normalizado, sem acento), `group_code`, `nutrients` (JSON `{código: valor por 100 g}`, só códigos de `nutrients.py`), `edible_fraction` | Único por (`source`, `source_code`). `nutrients` é vetor fixo para o cálculo em memória |
| `HouseholdMeasure` | G | `food` (FK), `label` ("colher de sopa cheia"), `grams` | Da tabela da POF/IBGE quando houver |
| `FoodGroup` | G | `code`, `name`, `exchange_basis_kcal` | Grupos para substituição (cereais, leguminosas, frutas, hortaliças, carnes, laticínios, óleos, açúcares), carregados de `refdata` do pacote |
| `FoodLibrary` | C | `name`, `is_default` | Um por organização |
| `CustomFood` | D (`library`) | `library`, `name`, `brand`, `group_code`, `serving_grams`, `serving_label`, `nutrients` (JSON por 100 g), `label_source` (`label`, `manual`, `recipe`), `is_active`, `search_text` | Rótulo de industrializado = `label_source="label"`. Sem dado de paciente |
| `CustomMeasure` | D (`library`) | `library`, `food_ref`, `label`, `grams` | Medida própria para alimento global ou próprio |
| `Recipe` | D (`library`) | `library`, `name`, `servings`, `yield_grams`, `instructions` (texto), `is_active` | Fase 2 (RF-21) |
| `RecipeItem` | D (`recipe`, 2 saltos) | `recipe`, `food_ref`, `food_name` (fotografia), `grams`, `position` | |

`food_ref` é texto opaco: `g:<sysid de Food>` ou `c:<sysid de CustomFood>`. Quem guarda item de alimento guarda também a **fotografia** (`food_name`, `nutrients` por 100 g, `source_version`), para que o cálculo antigo continue reproduzível (RN-06) sem ler a base de novo.

`nutrients.py` registra os nutrientes em código: `energy_kcal`, `protein_g`, `carbohydrate_g`, `lipid_g`, `fiber_g`, `saturated_g`, `monounsaturated_g`, `polyunsaturated_g`, `trans_g`, `cholesterol_mg`, `calcium_mg`, `iron_mg`, `magnesium_mg`, `phosphorus_mg`, `potassium_mg`, `sodium_mg`, `zinc_mg`, `copper_mg`, `manganese_mg`, `selenium_mcg`, `vitamin_a_rae_mcg`, `thiamin_mg`, `riboflavin_mg`, `niacin_mg`, `pyridoxine_mg`, `folate_dfe_mcg`, `cobalamin_mcg`, `vitamin_c_mg`, `vitamin_d_mcg`, `vitamin_e_mg`, `added_sugar_g`. Ausente na base = `None` (desconhecido), nunca zero; a soma marca "incompleto" quando algum item não tem o nutriente.

### 8.2 Exames (proposta para o Medvita Core, L-11)

Esta tabela é o desenho entregue ao Core, escrito como app `med_labs`. Se o Core puser os exames dentro de `med_records` (recomendado na seção 6.1), `LabWorkspace` e `CustomPanel.workspace` desaparecem: as tabelas derivam do `Archive` (catálogo próprio e painéis) e do `PatientChart` (pedidos e resultados), e os prefixos `med_labs.` viram `med_records.`. Também são do Core as linhas de `med_labs` nas seções 10, 11.2 e 12.

| Modelo | Tipo | Campos | Notas |
|---|---|---|---|
| `Marker` | G | `code` (`glucose_fasting`), `name`, `unit`, `loinc` (opcional), `category` (`biochemistry`, `hematology`, `hormones`, `vitamins`, `minerals`, ...), `decimals`, `catalog_version` | Carregado de `refdata/lab_catalog_v1.csv` pelo comando |
| `ReferenceRange` | G | `marker`, `sex` (`female`, `male`, `any`), `age_min_months`, `age_max_months`, `pregnancy` (`none`, `t1`, `t2`, `t3`, `any`), `low`, `high`, `label` ("desejável", "limítrofe"), `source`, `catalog_version` | Várias faixas por marcador |
| `Panel` | G | `code`, `name`, `markers` (lista ordenada de códigos) | Painéis pré-definidos (RF-29): "rotina de nutrologia", "anemia", "perfil lipídico", "tireoide", "gestante 1º trimestre" |
| `LabWorkspace` | C | `name`, `is_default` | |
| `CustomMarker` | D | `workspace`, `code`, `name`, `unit`, `category`, `decimals` | Marcador que o catálogo não tem |
| `CustomRange` | D (`workspace`) | `workspace`, `marker_ref`, as colunas de `ReferenceRange`, `lab_name` | Faixa do laboratório que a clínica usa; vence a do catálogo quando escolhida |
| `CustomPanel` | D | `workspace`, `name`, `markers`, `author` (preenchido = pessoal) | |
| `LabOrder` | D, S | refs clínicas, `code` (`E` + 8 dígitos, sequência `med_labs.order`), `requested_at`, `author`, `clinical_indication` (sensível), `encounter` (opcional, `"med_records.Encounter"`), `status` (`draft`, `issued`), `document` (`"med_records.ClinicalDocument"`, preenchido na emissão) | Emitir = gerar o `ClinicalDocument` de tipo `med_labs.lab_order` e selar. Itens filtrados por RN-08 |
| `LabOrderItem` | D (`order`), `seal_parent` | `order`, `marker_ref`, `marker_name` (fotografia), `position` | |
| `LabResultSet` | D, S | refs clínicas, `collected_on`, `lab_name`, `order` (opcional), `attachment_ref` (anexo do prontuário, opcional), `pregnancy_status` (fotografia), `age_months` (fotografia), `sex` (fotografia), `status` (`draft`, `confirmed`), `source` (`manual`, `import`, `ocr`) | Confirmar sela (resultado lançado não muda; correção = novo conjunto com `supersedes`) |
| `LabResult` | D (`result_set`), `seal_parent` | `result_set`, `marker_ref`, `marker_name`, `unit`, `value` (decimal como texto canônico), `value_text` (para qualitativo), `range_low`, `range_high`, `range_label`, `range_source`, `flag` (`low`, `normal`, `high`, `unknown`) | A faixa é fotografada no lançamento (RF-30) |

### 8.3 `med_nutrition`

| Modelo | Tipo | Campos | Notas |
|---|---|---|---|
| `NutritionWorkspace` | C | `name`, `is_default` | |
| `NutritionProfile` | D | refs clínicas (um vivo por prontuário), `dietary_pattern` (`omnivore`, `vegetarian`, `vegan`, `other`), `restrictions` (lista de códigos: `lactose`, `gluten`, `fodmap`, `religious`, ...), `intolerances` (texto, sensível), `preferences` (texto, sensível), `goal` (texto, sensível), `last_entry_at` | Intolerâncias e restrições do RF-23 que não são alergia. Alergia fica no prontuário |
| `Assessment` | D, S | refs clínicas, `code` (`A` + 8 dígitos), `assessed_at`, `author`, `encounter` (opcional), `sex` e `age_months` (fotografias), `pregnancy` (opcional, FK `PregnancyFollowUp`), `status` (`draft`, `final`), `supersedes` | Uma avaliação por consulta. Finalizar sela e escreve a seção-resumo no atendimento em rascunho (seção 11) |
| `AnthropometricMeasure` | D (`assessment`), `seal_parent` | `assessment`, `measure` (código: `weight_kg`, `height_cm`, `waist_cm`, `hip_cm`, `arm_cm`, `calf_cm`, `neck_cm`, `skinfold_triceps_mm`, `skinfold_biceps_mm`, `skinfold_subscapular_mm`, `skinfold_suprailiac_mm`, `skinfold_abdominal_mm`, `skinfold_thigh_mm`, `skinfold_chest_mm`, `skinfold_midaxillary_mm`, `skinfold_calf_mm`, `diameter_humerus_cm`, `diameter_femur_cm`, `diameter_wrist_cm`), `value` (decimal), `repetitions` (lista, opcional) | Faixas válidas em `calc/anthropometry.py` (peso 0,3–500 kg; altura 20–260 cm; dobra 1–80 mm) |
| `BodyCompositionResult` | D (`assessment`), `seal_parent` | `assessment`, `protocol_code`, `protocol_version`, `inputs` (JSON), `body_density`, `fat_percent`, `fat_mass_kg`, `lean_mass_kg`, `source` (`calculated`, `bioimpedance`) | Um por protocolo calculado (RF-10). Bioimpedância (fase 2) grava aqui com `source="bioimpedance"` |
| `EnergyAssessment` | D (`assessment`), `seal_parent` | `assessment`, `bmr_formula`, `bmr_formula_version`, `bmr_kcal`, `activity_factor`, `activities` (JSON: código MET, minutos/dia, dias/semana), `activities_kcal`, `clinical_adjustments` (JSON: código, kcal, motivo), `tee_kcal`, `target_kcal`, `target_macros` (JSON: g e % de proteína, carboidrato e lipídio) | RN-02, RN-03 |
| `GrowthAssessment` | D (`assessment`), `seal_parent` | `assessment`, `indicator` (`weight_for_age`, `height_for_age`, `bmi_for_age`, `weight_for_height`, `head_circumference_for_age`), `reference` (`who2006`, `who2007`), `zscore`, `percentile`, `classification` | Só para < 19 anos (RN-01, RF-11, RF-35) |
| `PregnancyFollowUp` | D | refs clínicas, `last_menstrual_period` ou `ultrasound_date` + `ultrasound_weeks`, `pre_pregnancy_weight_kg`, `height_cm`, `pre_pregnancy_bmi` (calculado e gravado), `twins`, `status` (`active`, `ended`), `ended_on` | Um ativo por prontuário (RF-33, RN-04) |
| `DietarySurvey` | D, S | refs clínicas, `code`, `kind` (`recall_24h`, `habitual_day`, `ffq`), `reference_date`, `author`, `assessment` (opcional), `food_source_version`, `totals` (JSON por nutriente), `dri_comparison` (JSON), `status`, `supersedes` | RF-07, RF-08 |
| `DietarySurveyItem` | D (`survey`), `seal_parent` | `survey`, `meal_label`, `time`, `food_ref`, `food_name`, `nutrients_per_100g` (fotografia), `measure_label`, `quantity`, `grams`, `frequency` (só QFA: `per_day`, `per_week`, `per_month` + vezes) | |
| `MealPlan` | D, S | refs clínicas, `code` (`P` + 8 dígitos), `title` (sensível), `kind` (`calculated`, `free`), `food_source` (código e versão), `target_kcal` e `target_macros` (copiados de uma `EnergyAssessment` ou digitados), `energy_assessment` (opcional), `starts_on`, `ends_on`, `author`, `status` (`draft`, `final`, `published`, `archived`), `supersedes`, `template` (opcional), `internal_note` (sensível, nunca publicado), `patient_guidance` (texto ao paciente, sensível), `origin` (`manual`, `template`, `assistant`), `approved_by` | Finalizar sela; publicar exige final. Plano novo a partir de um antigo cria outra linha com `supersedes` |
| `Meal` | D (`plan`), `seal_parent` | `plan`, `label` ("Café da manhã"), `time`, `position`, `free_text` (sensível; plano livre) | |
| `MealItem` | D (`meal`, 2 saltos), `seal_parent` | `meal`, `food_ref`, `food_name`, `nutrients_per_100g`, `measure_label`, `quantity`, `grams`, `position`, `note` | |
| `MealItemSubstitute` | D (`item`, 3 saltos), `seal_parent` | `item`, `food_ref`, `food_name`, `nutrients_per_100g`, `measure_label`, `quantity`, `grams`, `basis` (`group`, `kcal`) | RF-18 |
| `PlanTemplate` | D | `workspace`, `name`, `tags`, `author` (preenchido = pessoal), `content` (JSON: refeições e itens com `food_ref` e quantidades), `food_source_version`, `is_active` | RF-20. Sem dado de paciente |
| `SupplementProduct` | D | `workspace`, `name`, `kind` (`commercial`, `compounded`), `category` (de `council_scope`), `ingredients` (JSON: código do ingrediente, dose, unidade), `default_route`, `is_active` | Catálogo da clínica; ingredientes de `refdata/supplement_ingredients_v1.csv` |
| `SupplementPrescription` | D, S | refs clínicas, `code` (`S` + 8 dígitos), `author`, `encounter` (opcional), `issued_at`, `status` (`draft`, `issued`), `document` (`"med_records.ClinicalDocument"`), `protocol` (opcional, `PrescriptionTemplate`), `supersedes`, `patient_guidance` (sensível) | RF-25, RF-28 |
| `PrescriptionItem` | D (`prescription`), `seal_parent` | `prescription`, `category`, `product_ref` ou `formula` (JSON de ingredientes), `display_name`, `dose`, `unit`, `route`, `frequency`, `duration_days`, `instructions` (sensível), `position` | `category="injectable"` só com CRM ativo (RN-07) |
| `PrescriptionTemplate` | D | `workspace`, `name`, `protocol` (`hypertrophy`, `pregnancy`, `bariatric`, `other`), `items` (JSON), `author`, `is_active` | RF-28 |
| `PlanPublication` | — | não foi criada (#105) | RN-15: a entrega fica no próprio `MealPlan` (`delivered_at`, `delivered_via`, `delivery_content`), que é selado: o que o paciente vê sai do plano finalizado. Um plano novo ou o arquivamento tira o anterior do portal |
| `CouncilScopeRule` | G | `council` (`crn`, `crm`), `kind` (`supplement_category`, `ingredient`, `marker`, `panel`), `code`, `allowed`, `max_dose` (opcional), `rule_version`, `legal_basis` (texto) | RN-08; carregada por `load_council_rules` |

Sequências do núcleo (`skeleton.sequences`): `med_nutrition.assessment`, `med_nutrition.plan`, `med_nutrition.prescription`, `med_nutrition.survey`, `med_labs.order` — códigos sem lacuna por organização, nunca com dado pessoal.

Eventos publicados (payload só com `sysid`, código e situação, nunca conteúdo): `med_nutrition.assessment_finalized`, `med_nutrition.plan_finalized`, `med_nutrition.plan_published`, `med_nutrition.plan_withdrawn`, `med_nutrition.prescription_issued`, `med_labs.order_issued`, `med_labs.results_confirmed`. Campos: `code`, `chart`, `patient`, `status` e, nos emitidos, `document`. É deles que o Business (mensagens, portal, indicadores) parte.

## 9. Motor de cálculo

### 9.1 Regras do motor

- Tudo em `med_nutrition/calc/` e `med_foods/compute.py` é **puro**: recebe valores, devolve DTO congelado; sem ORM, sem Django, sem relógio, sem rede. Testes unitários rodam sem banco (`tests/unit`).
- Números em `decimal.Decimal` com contexto fixo (`prec=28`, `ROUND_HALF_EVEN`), arredondados só na saída (kcal inteiro; g com 1 casa; % com 1 casa; escore-z com 2). Nunca `float` em valor gravado.
- Cada fórmula é um `FormulaSpec` registrado:

```python
# med_nutrition/calc/registry.py
@dataclass(frozen=True)
class FormulaSpec:
    code: str  # "bmr.mifflin_st_jeor"
    version: int  # 1; nunca muda depois de publicada
    label: str  # gettext_lazy("Mifflin-St Jeor (1990)")
    citation: str  # referência bibliográfica completa
    inputs: tuple[str, ...]  # ("weight_kg", "height_cm", "age_years", "sex")
    applies: Callable[[Mapping[str, object]], str | None]  # None = aplicável; senão o motivo
    compute: Callable[[Mapping[str, Decimal | str]], Decimal]


def register(spec: FormulaSpec) -> None: ...  # recusa (code, version) repetido
def get(code: str, version: int | None = None) -> FormulaSpec: ...  # None = a maior
def available(kind: str, inputs: Mapping) -> tuple[FormulaSpec, ...]: ...
```

- **Versão congelada (RN-06).** `tests/unit/test_formula_fingerprints.py` calcula o SHA-256 do código-fonte de `compute` (via `inspect.getsource`) de cada versão publicada e compara com `tests/formula_fingerprints.json`. Mudar uma versão publicada quebra o teste; o caminho certo é registrar `version=2` e deixar a 1. O arquivo de impressões só ganha linhas, nunca muda uma.
- **Casos de referência.** Cada fórmula tem `tests/unit/calc_cases/<code>.csv` com entradas e saída esperada tirados da publicação original ou de calculadora validada, mais três casos validados por profissional (risco "erro de cálculo", seção 18). A origem de cada linha fica numa coluna `source`.

### 9.2 Fórmulas da fase 1

| Grupo | Código | Fórmula | Entradas | Aplicável |
|---|---|---|---|---|
| IMC | `bmi.quetelet` | peso ÷ altura² | peso, altura | sempre |
| Classificação adulto | `bmi.who_adult` | faixas da OMS (< 18,5; 18,5–24,9; 25–29,9; 30–34,9; 35–39,9; ≥ 40) | IMC | idade ≥ 19 anos |
| Classificação 0–19 | `growth.who_zscore` | z = ((X/M)^L − 1)/(L·S), com a correção da OMS para \|z\| > 3 | indicador, idade em dias/meses, sexo, valor | < 19 anos; OMS 2006 até 5 anos, OMS 2007 de 5 a 19 |
| Densidade | `bodycomp.jp3_male`, `bodycomp.jp3_female`, `bodycomp.jp7`, `bodycomp.durnin_womersley`, `bodycomp.faulkner`, `bodycomp.petroski_male`, `bodycomp.petroski_female` | publicações originais | dobras, idade, sexo | faixa etária de cada protocolo |
| % gordura | `fat.siri`, `fat.brozek` | a partir da densidade | densidade | sempre (Faulkner já dá %) |
| TMB | `bmr.harris_benedict_1919`, `bmr.harris_benedict_1984` (Roza-Shizgal), `bmr.mifflin_st_jeor`, `bmr.cunningham`, `bmr.katch_mcardle`, `bmr.fao_who_2001` (por faixa etária e sexo), `bmr.iom_eer_2005` (EER, por faixa e nível de atividade) | publicações originais | peso, altura, idade, sexo, massa magra (Cunningham e Katch-McArdle) | massa magra exige composição corporal; FAO/OMS e IOM têm faixa etária |
| Atividade | `activity.met` | kcal = MET × peso × horas | código MET, minutos, frequência | sempre |
| GET | `tee.sum` | TMB × FA + Σ atividades/7 + Σ ajustes | parcelas | sempre (RN-03) |
| Gestação | `pregnancy.iom_2009` | faixas de ganho por IMC pré-gestacional (baixo 12,5–18; adequado 11,5–16; sobrepeso 7–11,5; obesidade 5–9 kg; gemelar com as faixas próprias) e ganho semanal no 2º/3º trimestre | IMC pré-gestacional, semanas | gestação ativa |
| Gestação | `pregnancy.energy_add` | acréscimo por trimestre (IOM/DRI) | trimestre | gestação ativa |
| Idade gestacional | `pregnancy.gestational_age` | pela DUM ou pelo ultrassom | datas | gestação ativa |
| DRI | `dri.compare` | ingestão vs EAR/RDA/AI/UL por sexo, faixa etária, gestação e lactação | totais, perfil | sempre (RF-08) |

Os valores numéricos de cada fórmula (coeficientes, faixas) entram como constantes no próprio módulo, com a citação no `FormulaSpec`. Nada é digitado a partir da memória: a issue de cada grupo exige anexar a fonte primária (artigo, documento da OMS/IOM) ao PR e as linhas de `calc_cases` com a origem.

### 9.3 Cálculo do plano e das substituições

- `med_foods.compute.sum_items(items) -> NutrientTotals`: soma `nutrients_per_100g × grams / 100` por nutriente; nutriente ausente em qualquer item marca `incomplete` naquele nutriente.
- `med_nutrition.calc.meals.plan_totals(plan_snapshot, targets) -> PlanTotals`: totais por refeição e do dia, % de cada macro sobre a meta, % de cada micronutriente sobre a DRI do perfil.
- `med_nutrition.calc.substitutions.equivalents(item, candidates, basis)`: por grupo (mesmo `group_code`) com a quantidade que iguala a energia do item (arredondada para a medida caseira mais próxima, com a diferença em kcal mostrada) ou por equivalência calórica livre (qualquer grupo, ±10% de kcal).
- `alerts(plan_snapshot, profile, allergies)`: alimento com nome ou grupo que casa com uma alergia ativa de categoria alimento (casamento por termos normalizados do `substance` e por lista de sinônimos em `refdata/allergen_synonyms_v1.csv`: leite, ovo, trigo/glúten, soja, amendoim, castanhas, peixe, crustáceos, gergelim) ou com uma restrição do perfil (lactose, glúten, vegetariano, vegano). O alerta não bloqueia: aparece no item e no topo do editor, e a finalização pede confirmação explícita quando há alerta grave (RF-23).

### 9.4 Desempenho (RNF-12)

- O editor carrega uma vez o **retrato** do plano (refeições, itens com o vetor de nutrientes já fotografado); incluir ou trocar um alimento busca só o vetor daquele alimento (`FoodService.food_vectors(refs)`, uma consulta por chave primária) e recalcula em memória.
- A busca de alimento não usa índice de trigram: o Core proíbe extensão própria do PostgreSQL. Usa `search_text` normalizado com índice B-tree `varchar_pattern_ops` para prefixo e, para termos soltos, o SQL de busca textual do núcleo (`skeleton/common/search_sql.py`) se ele servir a tabelas de app; senão, `icontains` sobre `search_text`, limitado a 50 resultados (até ~6.000 alimentos). A issue decide pela medição.
- Orçamento conferido por teste: plano de 6 refeições × 8 itens, recalcular depois de incluir um item em ≤ 300 ms (mediana de 20 execuções, cronômetro `time.perf_counter`, sem biblioteca nova), em `tests/test_performance_budget.py`, marcado `@pytest.mark.performance` e rodado num job separado do CI.
- Sem JavaScript, o botão "Recalcular" envia o formulário e a página volta com os totais. Com o script opcional `med_nutrition.js`, cada mudança faz `POST` à mesma rota com `X-Requested-With`, recebe o fragmento HTML dos totais e troca pela `DOMParser` (nunca `innerHTML`), como o quadro da recepção do Core.

## 10. Dados de referência

| Dado | Onde fica | Como chega | Licença e pendência |
|---|---|---|---|
| TACO (4ª ed., NEPA/Unicamp) | `med_foods` (G) | O operador baixa a planilha oficial, converte com `tools/convert_taco.py` para o CSV canônico e roda `python -m django load_food_table taco <arquivo.csv> --version taco-4ed --confirm`; a 4ª edição vai convertida no pacote (`load_food_table taco --packaged --confirm`, #90) | Uso livre com citação; vai no pacote (D-04, 2026-12-15) |
| TBCA (USP/FoRC) | — | Não carregada nesta versão | Licença CC BY-NC-ND 4.0; decidido em 2026-11-30 não usar agora (D-04) |
| POF 2008–2009 (IBGE), composição e medidas caseiras | `med_foods` (G) | Mesmo comando, fonte `pof`, e medidas por `load_household_measures`. Vai convertida no pacote (`--packaged`, #90). A POF 2017–2018 não tem tabela própria: a composição dela vem da TBCA (D-04) | Dado público do IBGE, com citação |
| Grupos de substituição | `med_foods/refdata/food_groups_v1.csv` | Comando `load_food_groups` (migration não carrega catálogo) | Classificação própria, revisada por nutricionista |
| Curvas da OMS (2006 e 2007, LMS) | `med_nutrition/refdata/who_growth/` | Arquivos do pacote, lidos em memória e conferidos pelo SHA-256 no teste | Uso livre com citação |
| DRI (IOM/NASEM) | `med_nutrition/refdata/dri_v1.csv` | Arquivo do pacote | Dado público |
| Compêndio de Atividades Físicas (2011/2024) | `med_nutrition/refdata/mets_v1.csv` | Arquivo do pacote | Livre com citação; confirmar termos da edição usada (D-05) |
| Faixas do IOM 2009 para gestação | constantes em `calc/pregnancy.py` | Código | Dado público |
| Ingredientes de suplementos com UL | `med_nutrition/refdata/supplement_ingredients_v1.csv` | Arquivo do pacote, revisado por profissional | Próprio |
| Regras por conselho | `med_nutrition/refdata/council_scope_v1.csv` → `CouncilScopeRule` (G) | `load_council_rules` | Revisão jurídica semestral (RN-08); a lista exata é ponto a confirmar do documento (D-07) |
| Catálogo de marcadores, faixas e painéis | `med_labs/refdata/lab_catalog_v1.csv` → `Marker`, `ReferenceRange`, `Panel` (G) | `load_lab_catalog` | Faixas de fonte citada por linha; revisão por médico (D-08) |

Regras comuns dos comandos de carga, iguais ao `load_icd10` do Core: validam o arquivo inteiro antes de gravar, numa transação, com o número da linha no erro; sem `--confirm` só validam; rodar de novo com a mesma versão é idempotente; versão nova cria linhas novas e nunca altera as antigas; escrevem pelo `command_context(reason=...)` em `management/commands/` (único caminho aceito pelo núcleo para tabela global de app).

## 11. Integração com o Medvita Core

### 11.1 Chamadas ao `service_api` das apps de baixo

| Para quê | Chamada |
|---|---|
| Cabeçalho do paciente nas abas | `PatientService().header(actor=..., patient_id=...)` e o template `med_patients/_patient_header.html` |
| Sexo e nascimento para os cálculos | `PatientService().get(actor=..., patient_id=...)` (só os campos usados entram no DTO do Nutri; nunca guardados além da fotografia `sex` e `age_months` na avaliação) |
| Prontuário e acesso (seção 7) | `RecordsService().charts_for_patient`, `.chart`, `.archives`, `.open_chart` |
| Alergias para RF-23 | `RecordsService().allergies(actor=..., chart_id=...)` (a leitura entra na trilha pelo próprio Core) |
| Registro legal no atendimento | `RecordsService().save_section(actor=..., encounter_id=..., section_type="med_nutrition.assessment_summary", data=..., expected_revision=...)` ao finalizar uma avaliação ligada a um atendimento em rascunho do mesmo autor |
| Documento emitido | `RecordsService().draft_document(kind="med_nutrition.meal_plan", body=<texto canônico>)` e `.issue_document(...)`; o `sysid` do documento volta para o `MealPlan`/`SupplementPrescription`/`LabOrder` |
| Fotos (RF-13) | `RecordsService().attach_to_chart(...)` e `.attachment_url(...)` |
| Conselho do ator (RN-07, RN-08, RN-09) | `SchedulingService().my_professional(actor=...)` → `council`, `council_state`, ativo |

### 11.2 Registries usados no `ready()`

| Registry | Código | O que faz |
|---|---|---|
| `register_patient_section` | `med_nutrition.nutrition` (ordem 32), `med_labs.labs` (ordem 34) | Abas "Nutrição" e "Exames" na página do paciente, `visible` só para quem lê prontuário e o contêiner |
| `register_summary_panel` | `med_nutrition.latest` (ordem 25) | Último peso, IMC com classificação, % de gordura e plano vigente; recepção não vê |
| `register_timeline_provider` | `med_nutrition.timeline`, `med_labs.timeline` | "Avaliação nutricional", "Plano alimentar finalizado/publicado", "Prescrição de suplementos emitida", "Exames pedidos", "Resultados lançados" — sem conteúdo |
| `register_consent_purpose` | `med_nutrition.patient_app` | Finalidade do envio do plano ao paciente (fase 2) |
| `register_retention_guard` | `med_nutrition.retention`, `med_labs.retention` | Veta anonimizar paciente com registro nos últimos 20 anos (RN-13) |
| `register_patient_data_provider` | `med_nutrition.data`, `med_labs.data` | Datas e códigos das avaliações, planos, prescrições e exames no relatório do titular |
| `register_setup_step` | `med_nutrition.setup`, `med_labs.setup`, `med_foods.setup` | Passos "Configurar nutrição", "Configurar exames", "Carregar tabela de alimentos" (este último só lê se há `FoodSource` corrente) |
| `register_appointment_action` | `med_nutrition.assess` | "Avaliação nutricional" na consulta em "chegou" ou "em atendimento", só para quem escreve no prontuário |
| `register_section_type` | `med_nutrition.nutrition_anamnesis` (v1), `med_nutrition.assessment_summary` (v1) | Anamnese nutricional (hábito intestinal, ingestão hídrica, apetite, mastigação, histórico de dietas, atividade física, sono, uso de suplementos) e o resumo da avaliação (peso, altura, IMC, classificação, % gordura e protocolo, TMB e fórmula, GET, meta) |
| `register_document_kind` | `med_nutrition.meal_plan`, `med_nutrition.supplement_prescription`, `med_nutrition.nutrition_report`, `med_labs.lab_order` | Documentos emitidos pelo prontuário, assináveis pelo Business (`med_signature`) |
| `register_document_panel` | `med_nutrition.source`, `med_labs.source` | No documento emitido, o link "Ver plano com tabelas" para a página rica do Nutri |

O texto canônico do documento (`documents.py`) é determinístico: o mesmo plano final gera sempre o mesmo texto (refeições, horários, alimentos, medidas, quantidades, substituições, orientação, totais diários de energia e macronutrientes). É esse texto que o Core sela e o Business assina. A página rica do Nutri é a mesma informação com tabelas, para tela e impressão.

### 11.3 Eventos consumidos

Nenhum na fase 1. O portal do Business lê o plano publicado pela contribuição do Nutri no encaixe dele (seção 21), não por evento.

## 12. Telas

Em `/o/<org>/apps/<label>/`, com os componentes do núcleo, CSS próprio em `static/<label>/<label>.css`, `Cache-Control: no-store` nas páginas clínicas, título `<tela> · {{ site_name }}` sem nome do paciente, endereço só com `sysid`. Toda ação irreversível (finalizar, emitir, publicar, retirar, confirmar resultados) passa pela página de confirmação do núcleo (`skeleton.web.confirm.confirmation_step`).

| App | Nome da rota | Página |
|---|---|---|
| `med_foods` | `home`, `setup` | Bases carregadas (fonte, versão, data), alimentos próprios, receitas; configuração |
| `med_foods` | `food_search` | Busca (POST; o termo não vai à URL) com filtro por base e grupo; mostra nutrientes por 100 g e medidas |
| `med_foods` | `custom_food`, `custom_food_edit` | Alimento próprio e rótulo de industrializado (porção, tabela nutricional) |
| `med_foods` | `recipes`, `recipe`, `recipe_edit` | Receitas com cálculo por porção (fase 2) |
| `med_labs` | `patient_section` | Aba "Exames": pedidos, conjuntos de resultados, tabela de marcadores × datas com seta de tendência, link para o gráfico de cada marcador |
| `med_labs` | `order_new`, `order_edit`, `order`, `order_print` | Pedido por painel ou marcador, indicação clínica, emissão |
| `med_labs` | `results_new`, `results_edit`, `results` | Lançamento por pedido ou livre; faixa sugerida pela idade, sexo e gestação; destaque fora da faixa; confirmação |
| `med_labs` | `marker_chart` | Gráfico SVG gerado no servidor (sem biblioteca JS) com a faixa de referência sombreada e tabela alternativa (RNF-16) |
| `med_labs` | `catalog`, `custom_marker`, `custom_range`, `panels` | Catálogo, marcadores e faixas próprios, painéis |
| `med_nutrition` | `home`, `setup` | "Meus rascunhos", busca de paciente (POST), atalhos; configuração |
| `med_nutrition` | `patient_section` | Aba "Nutrição": perfil (restrições), avaliações (linha por data com peso, IMC, % gordura), gráficos de evolução, planos, inquéritos, prescrições, acompanhamento de gestação |
| `med_nutrition` | `assessment_edit`, `assessment`, `assessment_print` | Avaliação: medidas (grade compacta), protocolos de composição com resultado lado a lado, gasto energético com as quatro parcelas, curvas para < 19 anos, gestação quando ativa; finalizar |
| `med_nutrition` | `growth_chart`, `evolution_chart` | Curvas OMS com os pontos do paciente; evolução de peso, IMC, % gordura e circunferências (SVG do servidor + tabela) |
| `med_nutrition` | `survey_edit`, `survey` | Inquérito (R24h, dia habitual, QFA) com totais e comparação com a DRI |
| `med_nutrition` | `plan_edit` | Editor do plano: refeições, busca de alimento, medida, quantidade, substituições; totais por refeição e do dia, % da meta, alertas; "Recalcular" sem JS, recálculo ao vivo com JS; atalhos de teclado (RNF-15) |
| `med_nutrition` | `plan`, `plan_print`, `plan_finalize`, `plan_publish`, `plan_withdraw`, `plan_from_template`, `plan_copy` | Leitura, impressão com timbre, finalizar, publicar, retirar, criar de modelo ou copiar de plano anterior |
| `med_nutrition` | `templates`, `template_edit` | Modelos de plano e de prescrição |
| `med_nutrition` | `prescription_edit`, `prescription`, `prescription_print` | Prescrição de suplementos e fórmulas, filtrada pelo conselho, com alerta de dose acima da UL |
| `med_nutrition` | `pregnancy` | Acompanhamento: IG, curva de ganho do IOM com os pontos, necessidades do trimestre |
| `med_nutrition` | `products` | Catálogo de suplementos e fórmulas da clínica |

Gráficos: SVG montado no servidor por um módulo próprio `med_nutrition/charts.py` (eixos, faixas, pontos), com classes CSS e sem `style=`; sempre acompanhado da tabela dos valores. O Core não tem componente de gráfico; se o núcleo vier a ter, o módulo é trocado (D-10).

## 13. Regras por conselho (RN-07, RN-08, RN-09)

```python
# med_nutrition/council.py
@dataclass(frozen=True)
class CouncilScope:
    council: str  # "crm" | "crn" | ""
    council_label: str  # "CRN-3 12345"
    active: bool
    supplement_categories: frozenset[str]
    ingredients: frozenset[str] | None  # None = todos os da categoria
    markers: frozenset[str] | None
    panels: frozenset[str] | None
    injectables: bool  # só crm ativo


def council_scope(*, actor) -> CouncilScope: ...
```

- `council_scope` lê `SchedulingService().my_professional(actor=actor)`. Sem ficha, ou ficha sem conselho, ou inativa: escopo vazio; o serviço recusa emitir com `Conflict("professional_required")`, a mesma recusa do Core.
- CRM ativo: tudo, inclusive `injectable`. CRN: o que `CouncilScopeRule` (versão corrente) permite, menos o que a organização travou. Outros conselhos: nada de prescrição nem de pedido (D-07 pode mudar).
- A organização só restringe: trava `med_nutrition.council_scope.crn.<categoria>` pelo serviço de travas do núcleo (`docs/managed-settings.md`), nunca libera o que a regra global nega.
- A checagem é no serviço (`PrescriptionService.add_item`, `issue`; `LabOrderService.add_item`, `issue`), não só na tela; teste negativo para cada caminho (formulário, API REST, serviço).
- A regra vigente na emissão fica fotografada no documento (`rule_version`) para que a auditoria saiba qual lista valia.

## 14. Planos, limites e cobrança

- Cada app é um produto contratável; a ligação contrato → ativação é do núcleo (`BillingService.entitlement`). Sugestão de catálogo (dado da plataforma, nunca código): "Medvita Nutri" = pacote com `med_foods` + `med_labs` + `med_nutrition`; as apps-ponte entram sem preço próprio no plano que já tem o Business.
- Métrica de quota registrada no `ready()` (`register_quota_metric`): `med_nutrition.active_professionals` (profissionais com avaliação ou plano nos últimos 30 dias), só medida no MVP. Nenhuma regra de preço em código.
- Com a cobrança da plataforma desligada (`SKELETON_BILLING_ENABLED`, o padrão), nada muda.

## 15. Lacunas fora deste repositório

Cada uma vira issue no repositório dono, no formato dele. Nada aqui é contornado lendo modelo de outra app. Issues no Skeleton (público) usam texto neutro, sem a especialidade.

| ID | Repositório | O que falta | Por quê | Bloqueia |
|---|---|---|---|---|
| L-01 | medvita-core (`med_records`) | `RecordsService().record_read(*, actor, chart_id, target_app, target_table, target_id, action)`: outra app grava a leitura de conteúdo clínico dela na trilha do prontuário (`AccessLog`), autorizada por leitura do prontuário, com a mesma janela de 5 minutos e a mesma origem da requisição | NGS2 e RNF-07 exigem trilha de leitura de **todo** conteúdo clínico; a trilha é do Core e não tem caminho para outra app | Gate G1 (produção da fase 1) |
| L-02 | medvita-core (`med_records`) | IP (ou prefixo do IP, decisão de LGPD) na linha do `AccessLog` | RNF-07 pede IP; hoje a trilha guarda a origem, não o IP | Certificação (fase 2) |
| L-03 | medvita-core (`med_records`) | Registry de ação no editor do atendimento em rascunho (`register_encounter_draft_action(code, label, url_name, visible)`) | "Abrir avaliação nutricional desta consulta" a partir do editor; hoje só há painel no atendimento assinado | Não bloqueia: a entrada pela consulta (`register_appointment_action`) e pela aba do paciente basta no MVP |
| L-04 | medvita-core (`med_records`) | Documento emitido com corpo estruturado além do texto (tabelas na impressão) | O plano impresso pelo prontuário sai como texto; a página rica do Nutri cobre o MVP | Não bloqueia |
| L-05 | medvita-business (`med_portal`) | Encaixes do portal: entregues como `med_portal.home_links`, `home_tasks` e `home_panels` (`audience="external"`, medvita-business#227). Formulários de pré-consulta registráveis seguem em aberto | RF-06, RF-47, RN-15 na fase 2 | Fase 2 |
| L-06 | medvita-business (`med_interop`) | Registry de mapeamento FHIR por app (`Observation`, `NutritionOrder`) | RNF-17 | Fase 3 |
| L-07 | medvita-core | Plano de exportação e custódia do prontuário completo quando a clínica cancela (RN-13) | A Lei 13.787/2018 pede guarda mesmo após o cancelamento | Decisão do dono; não bloqueia o MVP técnico |
| L-08 | medvita-business (`med_signature`) | Confirmar que a assinatura aceita qualquer `kind` de documento registrado por outra app (não só os do Core) | RNF-02 para plano e prescrição do Nutri | Fase 2 (assinatura) |
| L-09 | skeleton (texto neutro) | Opcional: derivação de acesso entre apps declarada por dependência (seção 7, D-02) | Simplificaria a regra em conjunção | Nada |
| L-11 | medvita-core | Exames laboratoriais: catálogo de marcadores, faixas e painéis, pedido por painel emitido como documento, resultados com a faixa fotografada, gráfico por marcador, e os registries `register_lab_scope` (regra de conselho) e `register_pregnancy_status_provider` (gestação) para o Nutri (briefing no epic E2) | D-03: exames servem a todas as especialidades | E5-2, E8-3 e a release do Nutri |
| L-10 | medvita-business | Atualizar o pin do núcleo e do Core | O Nutri nasce em Skeleton `v0.12.0` e Core `v0.3.0`; uma instalação com Business e Nutri precisa das mesmas faixas | Instalação conjunta |

## 16. Fases e gates

As fases não têm data: dependem do tamanho da equipe (questão em aberto do documento). Cada fase só começa quando a anterior passa no gate.

| Fase | Entrega | Gate de saída |
|---|---|---|
| 0. Fundação | Repositório, dev-workflow, harness de testes com Skeleton `v0.12.0` e Core `v0.3.0`, CI, documentação base (epic E0) | **G0:** CI verde com app de referência; `doctor` limpo; `package build` das apps vazias passa |
| 1. MVP | `med_foods` (bases, busca, alimentos próprios), exames no Medvita Core (L-11: catálogo, pedido, resultados, gráfico), `med_nutrition` (avaliação, composição, gasto energético, curvas OMS, inquérito com DRI, plano calculado e livre, substituições, alertas, modelos, prescrição de suplementos, regras por conselho, gestante, documentos, integração com o prontuário) — epics E1 a E9 | **G1** (redefinido em 2026-12-15, D-13):<br>• todos os casos de referência das fórmulas passam;<br>• a conferência por profissional é feita no produto, por organização, e o que não foi validado aparece "Não validado pela organização" (#88);<br>• matriz de isolamento verde;<br>• L-01 entregue no Core e usado;<br>• orçamento de 300 ms verde;<br>• pacotes `.skapp` assinados;<br>• o teste de usabilidade do plano de 6 refeições (RNF-15) e a homologação ficam com o dono e são registrados em `docs/testing-evidence.md` |
| 2. Engajamento e escala | Contribuição no encaixe do portal (plano entregue pelo portal, #105), `med_nutrition_import` (Nutro 3.0, Dietbox), bioimpedância por arquivo, receitas, lista de compras, fotos, esportivo, injetáveis, faixas de dose e interações, assinatura ICP (do Business) nos documentos do Nutri — epics E10 a E13 | **G2:** L-05 e L-08 entregues; importação de um export real de cada sistema conferida linha a linha; certificação SBIS iniciada |
| 3. Inteligência | Sugestão de plano por IA (rascunho), OCR de laudo, bariátrico e doenças crônicas, FHIR — epic E14 | **G3:** decisão de LGPD do assistente do Business; avaliação de qualidade das sugestões com profissionais |

App do paciente nativa (RF-47 a RF-51 completos, RNF-13 e RNF-14 no celular): fora destas fases até a decisão D-01.

## 17. Testes e verificação

- Mesma base do Medvita Core: PostgreSQL com a role runtime, fixture `skeleton_db`, fixture `clinic` (organizações A e B com recepção, dois profissionais em arquivos pessoais e um em arquivo compartilhado), pré-requisitos de outras apps criados só pelo serviço público delas.
- Cada método de serviço com `assert_service_contract` e o kit `skeleton.testing.service_api`: autorizado, default deny, A/B, app desativada, ator divergente, CAS e idempotência.
- Cada tabela derivada com `skeleton.testing.derived.assert_derived_access_contract`, inclusive a de 3 saltos (`MealItemSubstitute`); cada selável com `skeleton.testing.sealing`.
- Regra em conjunção (seção 7): para cada leitura e escrita, os quatro casos (sem contêiner/sem prontuário, com um só, com os dois).
- Motor de cálculo: unitários sem banco, casos de referência por fórmula, impressões digitais das versões publicadas.
- Regras de negócio: um teste por RN com o ID no nome.
- Desempenho: `tests/test_performance_budget.py` (job separado).
- Acessibilidade: cada página nova passa nos testes de lint de template do núcleo (classes de componente, sem `style=`, sem `on*=`, sem script inline) e os gráficos têm tabela alternativa.
- Comandos padrão de cada issue:

```sh
python -m pytest <app>/tests -q -n auto
python -m pytest -q -n auto
python -m pytest tests/unit -q
ruff check . && ruff format --check .
python -m django check --deploy --fail-level WARNING   # dentro do projeto hospedeiro do harness
python -m django package build --app-root <app> --git-ref HEAD --output dist/   # ensaio do .skapp
```

- Registre em `docs/testing-evidence.md` só o que rodou de fato, com comando e resultado.

## 18. Riscos

| Risco | Impacto | Mitigação neste plano |
|---|---|---|
| Erro de coeficiente ou faixa numa fórmula | Plano ou prescrição inadequados | Fonte primária anexada ao PR, casos de referência, revisão por profissional no gate G1, versão congelada por impressão digital |
| Sem a TBCA (decisão) | Base menor que a do concorrente | TACO + POF, alimentos próprios e rótulos; reavaliar a TBCA depois do lançamento |
| Regra em conjunção deixar passar um caminho sem a segunda condição | Vazamento de dado de saúde entre profissionais | Todo queryset clínico do Nutri passa por um helper único (`policies.clinical_queryset(model, actor, chart_id=None)`); teste que varre os métodos do `service_api` e confere a matriz; tabelas derivadas fora das superfícies genéricas |
| Trilha de leitura sem o conteúdo do Nutri (L-01 atrasar) | NGS2 não atendido | Gate G1 não passa sem L-01 |
| Mudança nas resoluções do CFN ou CFM | Permissão errada | Regra em dados (`council_scope_vN.csv`) com versão e base legal por linha; revisão semestral; trava da organização só restringe |
| Editor de plano lento ou difícil | Adoção baixa (concorrentes são rápidos) | Orçamento de 300 ms em teste; teste de usabilidade no gate; atalhos de teclado; modelos e cópia de plano |
| Apps do Business ainda não implementadas | Must do documento (RF-38, 40, 47, 48) sem entrega | D-01 decide se o lançamento espera; o MVP do Nutri não depende delas |
| Pino de versão divergente entre Business e Nutri | Instalação conjunta impossível | L-10 |

## 19. Decisões em aberto

As do documento de requisitos continuam abertas (assinatura ou licença perpétua; parceria com ABRAN; começar pelos dois públicos ou por um; equipe e prazo). Este plano acrescenta:

| ID | Pergunta | Proposta do plano |
|---|---|---|
| D-01 | Haverá app móvel (profissional e paciente)? Em que repositório e tecnologia? | Fora deste repositório. Fase 2 usa o portal web do Business; app móvel é projeto próprio que consome a API REST das apps (escopos `nutrition:read`, `labs:read`) |
| D-02 | Regra de acesso em conjunção (seção 7) ou pedir derivação entre apps ao Skeleton? | Conjunção agora; L-09 como evolução |
| D-03 | Onde ficam os exames laboratoriais? | **Decidido em 2026-11-30: no Medvita Core** (L-11). Falta o Core decidir entre `med_records` (recomendado) e app nova |
| D-04 | Licença da TBCA e se as tabelas podem ir dentro do pacote | **Decidido em 2026-11-30: sem TBCA nesta versão; TACO e POF.** Contexto: o site da TBCA (USP/FoRC) indica licença CC BY-NC-ND 4.0 (sem uso comercial, sem alteração) e manda contatar os coordenadores para fins comerciais: pedir autorização por escrito já. Até lá, só TACO e POF. **Decidido em 2026-12-15: TACO e POF vão convertidas dentro do pacote** (#90), com a citação e o SHA-256 em `med_foods/refdata/README.md`. A POF é a de 2008–2009, a última com tabela de composição do próprio IBGE |
| D-05 | Edição do Compêndio de Atividades Físicas | A mais recente com termos de uso claros |
| D-06 | Base de interações e de faixas de dose (RF-27) | Só UL das DRI na fase 2; interação depende de base licenciada |
| D-07 | Lista de suplementos, fitoterápicos e exames permitidos ao nutricionista | **Decidido em 2026-11-30:** o Nutri traz a lista pré-preenchida e um nutricionista com conselho ativo e acesso de administração seleciona o que vale na organização (seção 22.5). Base informativa: Lei 8.234/1991, Resoluções CFN 656/2020 e 306/2003. **Em 2026-12-15:** a organização também cadastra itens próprios, com faixa de dose diária (#89, seção 22.5) |
| D-08 | Fonte das faixas de referência laboratorial | Faixas de sociedades brasileiras citadas por linha, revisadas por médico; faixa do laboratório como `CustomRange` |
| D-09 | Formato de exportação do Nutro 3.0 e do Dietbox | Pedir arquivos de exemplo reais (anonimizados) antes do E11 |
| D-10 | Gráficos: SVG próprio no servidor ou pedir componente de gráfico ao núcleo | SVG próprio, trocável |
| D-11 | Nome comercial e `app_id` (`io.medvita.nutrition` etc.) | Os da seção 6.1 |
| D-12 | Fase 1 atende nutrólogos e nutricionistas juntos? | Sim: a diferença está só em `council_scope`, então os dois públicos saem juntos sem custo extra |
| D-13 | Quem confere as fórmulas e os dados de referência, e quando? | **Decidido em 2026-12-15:** um profissional cadastrado na organização (CRN ou CRM com ficha ativa na agenda e acesso de administração) valida cada versão no produto. Até lá, ela aparece como "Não validado pela organização" (#88). O teste de usabilidade e a homologação ficam com o dono, e a assinatura dos pacotes está autorizada. A fase 2 começa pela #50 e pela parte da #51 sem dependência externa |

## 20. Itens do GitHub

Repositório `alaorneto/medvita-addon-nutri`, salvo onde dito. Formato de cada corpo: os modelos do dev-workflow (Contexto, Objetivo, Escopo, Abordagem técnica, Critérios de aceite, Plano de testes, Documentação a atualizar, Segurança e contrato do AGENTS.md, Riscos e dependências, Definição de pronto). Abaixo vai o conteúdo de cada um; quem cria a issue distribui nas seções do modelo e escreve "Não se aplica — motivo" onde não houver conteúdo. Label `security` em toda issue que toca dado de saúde, autorização, auditoria ou segredo (marcado com 🔒 abaixo, só neste plano).

Regras para quem implementa, valendo em todas as issues:

- Ler antes: `AGENTS.md` do Skeleton `v0.12.0`, `AGENTS.md` e `docs/extension-points.md` do Medvita Core `v0.3.0`, o `AGENTS.md` deste repositório e as seções 7 a 13 deste plano.
- Um PR por epic; o epic seguinte parte da branch do anterior enquanto o anterior não está na `main`. Nenhum PR com label `release` até o epic E9 (a primeira release sai com a fase 1 inteira).
- Migrations: `makemigrations <label>`, depois `record_infrastructure <label> --write`, depois atualizar `migrations.leaves` do manifesto. Migration nunca editada depois de publicada.
- Docstring de todo `service_method` com `Autorização:`, `Erros:` e `Efeitos:`; `docs/service-api.md` da app atualizado no mesmo PR (o check `E012` confere).

### Epic E0 — Plano: fundação do repositório (fase 0)

Um PR. Gate G0.

**E0-1 `chore` Inicializar o repositório com a estrutura básica e o dev-workflow**
- Arquivos: `README.md` (o que é o Medvita Nutri, tabela das apps da seção 6.1, "nenhuma app implementada ainda"), `LICENSE` (o mesmo texto proprietário do Medvita Pro), `pyproject.toml` (copiar o do Medvita Pro: só ruff, sem pacote pip), `.gitignore`, `AGENTS.md` (E0-2), `docs/architecture.md` (seções 2, 6 e 7 deste plano resumidas), este plano em `docs/plano-de-implantacao.md`.
- Instalar o dev-workflow pela mesma versão usada no Medvita Pro: `python3 <skill>/scripts/bootstrap.py install` a partir da cópia de `C:\Users\alaor\code\medvita-pro\.claude\skills\dev-workflow` (ver `references/installation.md` do skill); `.github/dev-workflow.toml` com os mesmos tipos e seções do Pro e `[[versioning.files]]` vazio (cada app entra no epic dela).
- Labels: os do dev-workflow mais `security`, `epic`.
- Ruleset da `main` exigindo os checks `CI` e `Verificação do PR` (feito pelo dono no GitHub; a issue registra o pedido).
- Aceite: `python3 .claude/skills/dev-workflow/scripts/bootstrap.py doctor` sem erro; primeiro commit na `main` (o repositório está vazio, então este é o único commit direto, feito pelo dono ou com autorização explícita); hook `commit-msg` instalado.
- Testes: `doctor`; `ruff check .`.

**E0-2 `documentation` Escrever o AGENTS.md do repositório**
- Molde: `medvita-pro/AGENTS.md`, trocando o nome e acrescentando o que é próprio daqui: (a) a regra de acesso em conjunção da seção 7, com o helper obrigatório `policies.clinical_queryset`; (b) motor de cálculo puro, `Decimal`, `FormulaSpec` versionado e impressões digitais; (c) dados de referência só por comando de carga ou arquivo do pacote com origem documentada; (d) regras por conselho só em dados; (e) links para `AGENTS.md` do Skeleton em `blob/v0.12.0` e do Medvita Core em `blob/v0.3.0`.
- Cada app terá o próprio `AGENTS.md` (criado no epic dela) apontando para o da raiz.
- Aceite: o arquivo não repete regra do núcleo nem do Core (só aponta); ordem de leitura inclui este plano.

**E0-3 `chore` Montar o harness de testes com o núcleo e o Medvita Core instalados**
- Molde: alaorneto/medvita-pro#5 e o `conftest.py`, `tools/devenv.py` e `docs/development.md` do Medvita Core.
- Arquivos: `conftest.py` (fixtures `skeleton_db` e `clinic`, esta estendida com um terceiro profissional com CRN e um com CRM, e arquivos clínicos pessoais e compartilhado), `tools/devenv.py` (`SKELETON_DEV_APPS` = as quatro do Core em `MEDVITA_CORE_REF` + as daqui; `SKELETON_BUNDLED_APPS=calendar,ledger`), `pyproject.toml` (`[tool.pytest.ini_options]`, marcador `performance`), `tests/apps/nutri_reference/` (app de referência que cria paciente, abre prontuário e lê `my_professional` só pelo `service_api`), `docs/development.md`.
- Aceite: num ambiente limpo, seguindo o guia, `python -m pytest -q` passa; o banco fora do padrão `*_skeleton_test` é recusado; W019 limpo na app de referência.
- Testes: `python -m pytest -q -n auto`; negativo do nome de banco.

**E0-4 `ci` Rodar os testes, o lint e o ensaio dos pacotes no CI**
- Molde: `.github/workflows/ci.yml` do Medvita Core, com `SKELETON_REF: v0.12.0` e `MEDVITA_CORE_REF: v0.3.0`.
- Jobs: lint (`ruff check`, `ruff format --check`), testes (PostgreSQL de serviço, role runtime, `-n auto`), `performance` (só `-m performance`), pacote (para cada app que existir: `package build` + `package check`/`doctor` do núcleo).
- Aceite: CI verde no PR do epic; job de pacote pula com aviso enquanto não há app.

**E0-5 `documentation` Documentar conformidade e pontos de extensão do pacote**
- Arquivos: `docs/compliance.md` (LGPD, NGS2: o que cada camada cobre, a tabela da seção 5; RNF-05/09/10/11 como responsabilidade do deployment), `docs/extension-points.md` (o que as apps daqui oferecem: eventos da seção 8.3 e, quando existirem, registries), `docs/testing-evidence.md` (vazio, com o formato).
- Aceite: links conferidos; nenhuma promessa de certificação.

### Epic E1 — Plano: app Alimentos (`med_foods`)

Um PR. Depende de E0.

**E1-1 `feature` Criar a app Alimentos com a biblioteca da clínica e as tabelas globais** 🔒
- `python -m django skeleton_startapp med_foods` no projeto hospedeiro do harness, mover para a raiz; `manifest.json` conforme seção 6.1; `[[versioning.files]]` ganha o manifesto.
- Modelos da seção 8.1: `FoodSource`, `Food`, `HouseholdMeasure`, `FoodGroup` (G, `TableSpec(scope="global")`, guard `"writes": "system"`), `FoodLibrary` (C), `CustomFood`, `CustomMeasure` (D, `access_parent="library"`). `Recipe`/`RecipeItem` ficam para o E12.
- `nutrients.py` com o registro da seção 8.1 (código, unidade, rótulo gettext, casas decimais).
- `FoodService.setup(*, actor, member_group_ids, idempotency_key) -> FoodLibraryInfo` (capacidade `access.manage`; contêiner único; `grant_member_table_access`).
- Aceite: migration com `InstallRecordInfrastructure`; tabelas globais recusam escrita fora de `command_context` (modelo e guard); `CustomFood.nutrients` aceita só códigos registrados e valores ≥ 0; checklist de nova tabela do núcleo em cada tabela.
- Testes: contrato de serviço do `setup`; derivadas com `assert_derived_access_contract`; negativo de escrita em global por serviço e por SQL; A/B.

**E1-2 `feature` Carregar TACO e POF por comando versionado**
- `management/commands/load_food_table.py`: `load_food_table <source> <csv> --version <v> [--confirm]`; CSV canônico `source_code;name;group_code;edible_fraction;<nutriente>...` com cabeçalho igual aos códigos de `nutrients.py` (coluna ausente = desconhecido); validação inteira antes de gravar, erro com número da linha; versão nova cria linhas novas e vira `is_current`; mesma versão de novo = sem mudança.
- `load_household_measures` e `load_food_groups` (de `refdata/food_groups_v1.csv`).
- `tools/convert_taco.py`, `tools/convert_pof.py`: da planilha oficial para o CSV canônico (fora do pacote). README em `tools/` com o link oficial de cada fonte e a citação.
- Aceite: carregar uma amostra de 20 alimentos de cada fonte (`med_foods/tests/data/*_sample.csv`, montados à mão a partir das tabelas oficiais, com a origem); recarregar não duplica; versão nova preserva as linhas antigas e muda `is_current`.
- Testes: comando com arquivo inválido (nutriente negativo, código repetido, coluna desconhecida) aborta tudo; idempotência; nenhuma escrita sem `--confirm`.

**E1-3 `feature` Buscar alimentos e calcular nutrientes de uma lista de itens**
- `compute.py` (puro): `NutrientTotals`, `sum_items(items: Iterable[ItemInput]) -> NutrientTotals` com `incomplete` por nutriente.
- `service_api.py`: `FoodService.search(*, actor, query, sources=None, group=None, limit=50) -> tuple[FoodHit, ...]` (globais correntes + próprios legíveis); `FoodService.food_vectors(*, actor, refs) -> Mapping[str, FoodVector]` (vetor + nome + medidas + versão da fonte, para fotografia); `FoodService.measures(*, actor, ref)`; `FoodService.sources(*, actor)`.
- DTOs congelados; `FoodRef` validado (`g:` ou `c:` + UUID).
- Aceite: busca sem acento e por prefixo; ref de alimento próprio de outra organização = mesmo erro de inexistente; `food_vectors` de 50 refs em uma consulta por tipo.
- Testes: unitários de `sum_items` (nutriente ausente, gramas zero recusadas, arredondamento); contrato de serviço; A/B; medição da busca registrada na issue (decide o índice, seção 9.4).

**E1-4 `feature` Páginas de bases, busca e alimentos próprios**
- Rotas da seção 12 para `med_foods` (menos receitas); passo de configuração "Carregar tabela de alimentos" (`register_setup_step`, feito quando há `FoodSource` corrente).
- Formulário do rótulo: porção em g ou ml, medida caseira, os nutrientes obrigatórios da rotulagem brasileira (energia, carboidratos, açúcares totais e adicionados, proteínas, gorduras totais, saturadas e trans, fibra, sódio) por porção, convertidos para 100 g.
- Aceite: busca por POST (termo fora da URL); páginas sem script funcionam; títulos sem dado pessoal.
- Testes: views (200 para quem lê, 404 para quem não lê o contêiner, recepção sem acesso por padrão); conversão porção → 100 g.

### Epic E2 — Exames laboratoriais no Medvita Core (L-11)

**Não é epic deste repositório.** Por D-03, estas issues são abertas em `alaorneto/medvita-core`, no formato de lá, como um epic próprio do Core; o texto abaixo é o briefing. Se o Core escolher `med_records`, troque `med_labs` por `med_records`, tire `LabWorkspace` e a regra em conjunção (as tabelas derivam do `Archive`/`PatientChart`) e o E2-5 vira atualização da spec do prontuário. O Nutri passa a depender da release do Core que trouxer os exames: E5-2 e E8-3 esperam por ela; E3 a E7 não.

**E2-1 `feature` Criar a app Exames com o catálogo de marcadores, faixas e painéis** 🔒
- Modelos de 8.2: `Marker`, `ReferenceRange`, `Panel` (G), `LabWorkspace` (C), `CustomMarker`, `CustomRange`, `CustomPanel` (D).
- `load_lab_catalog <csv> --version <v> [--confirm]`; `refdata/lab_catalog_v1.csv` com os marcadores mais pedidos em nutrologia (glicemia de jejum, hemoglobina glicada, insulina, HOMA-IR calculado, colesterol total e frações, triglicerídeos, TGO, TGP, GGT, ureia, creatinina, TFG calculada, ácido úrico, hemograma (hemoglobina, hematócrito, VCM, HCM, leucócitos, plaquetas), ferritina, ferro sérico, transferrina, saturação de transferrina, vitamina B12, folato, 25-OH vitamina D, PTH, cálcio, magnésio, zinco, TSH, T4 livre, PCR ultrassensível, albumina, proteínas totais, sódio, potássio, testosterona total, estradiol, cortisol), cada faixa com a fonte na coluna `source` (D-08).
- `setup` como o de `med_foods`.
- Aceite: faixa escolhida por sexo, idade em meses e gestação (`t1`/`t2`/`t3`), a mais específica vence; marcador sem faixa aplicável = `flag="unknown"`.
- Testes: escolha da faixa (tabela de casos); carga inválida aborta; contrato do `setup`.

**E2-2 `feature` Pedir exames por painel e emitir o pedido pelo prontuário** 🔒
- `LabOrder` (S), `LabOrderItem` (`seal_parent`); sequência `med_labs.order`; `LabService.draft_order`, `add_items(panel_code | marker_refs)`, `remove_item`, `issue_order` (só o autor). Como `med_labs` não depende de `med_nutrition`, o escopo de exames por conselho vem de um registry: `register_lab_scope(code, scope)` em `med_labs.service_api`, onde `scope(*, actor) -> LabScope(markers: frozenset | None, panels: frozenset | None)`; `med_nutrition` registra o dele no E8. Sem registro, falha fechada: só CRM ativo pede (todo o catálogo); os demais conselhos nada. Com registro, a regra vale no `add_items` e de novo no `issue_order`.
- Emissão: texto canônico (marcadores por painel, indicação clínica), `register_document_kind("med_labs.lab_order")`, `draft_document` + `issue_document` no prontuário; guarda o `document`; sela; publica `med_labs.order_issued`.
- Regra em conjunção (seção 7) em todo método; helper `med_labs/policies.py::clinical_queryset`.
- Aceite: pedido emitido não muda (modelo, `update` e SQL); recepção nunca lê; profissional de outro arquivo não lê; sem ficha com conselho = `Conflict("professional_required")`.
- Testes: contrato completo; selo com `skeleton.testing.sealing`; conjunção (4 casos); A/B; app desativada.

**E2-3 `feature` Lançar resultados com a faixa de referência fotografada** 🔒
- `LabResultSet` (S), `LabResult`; `LabService.draft_results(chart_id, collected_on, lab_name, order_id=None)`, `set_result(marker_ref, value | value_text, range_choice=None)`, `confirm_results` (sela; publica `med_labs.results_confirmed`), `supersede_results`.
- Idade em meses, sexo e gestação lidos na criação (`PatientService().get` e, quando `med_nutrition` registrar, o provedor de gestação `register_pregnancy_status_provider`; sem provedor, o profissional marca o trimestre no formulário) e fotografados.
- Aceite: valor fora da faixa sai com `flag`; mudar a faixa do catálogo depois não muda o resultado confirmado; decimal com vírgula aceito e gravado com ponto.
- Testes: unitários da comparação; selo; conjunção; A/B.

**E2-4 `feature` Aba Exames, evolução por marcador e gráfico**
- Rotas da seção 12 para `med_labs`; `register_patient_section("med_labs.labs", order=34)`; timeline; relatório do titular; guarda de retenção (20 anos desde o último resultado ou pedido).
- `med_labs/charts.py`: SVG no servidor (seção 12), faixa sombreada, pontos com data; tabela alternativa.
- Aceite: tabela marcadores × datas com seta de tendência; gráfico sem script; recepção não vê a aba.
- Testes: views (200/404); SVG sem `style=`; leitura gravada na trilha quando L-01 existir (até lá, teste marcado `xfail(strict=True)` com o motivo "L-01").

**E2-5 `documentation` Documentar a app Exames**
- `med_labs/docs/spec.md`, `docs/service-api.md`, `docs/adr.md` (ADR-001 regra em conjunção; ADR-002 escopo de exames registrável), `med_labs/AGENTS.md`.

### Epic E3 — Plano: fundação da app Nutrição clínica (`med_nutrition`)

Um PR. Depende de E1.

**E3-1 `feature` Criar a app Nutrição clínica com o contêiner, o perfil e o helper de acesso em conjunção** 🔒
- `skeleton_startapp med_nutrition`; manifesto da seção 6.1 (depende de `io.medvita.foods` na própria versão; a dependência dos exames do Core entra no E5-2, quando a release do Core com L-11 existir); `[[versioning.files]]`.
- Modelos: `NutritionWorkspace` (C), `NutritionProfile` (D, refs clínicas, um vivo por prontuário: `UniqueConstraint(fields=["chart"], condition=Q(deleted_at__isnull=True))` no padrão de unicidade viva do núcleo).
- `policies.py`:

```python
def clinical_chart(*, actor, chart_id, write: bool = False) -> ChartInfo:
    """Lê o prontuário pelo serviço do Core; NotFound se ilegível; Forbidden("chart_read_only") se write e não writable."""


def clinical_queryset(model, *, actor, action: str, chart_id=None):
    """authorized_queryset no contêiner E filtro pelo prontuário (chart_id) ou pelos arquivos legíveis (RecordsService.archives)."""


def require_clinical_create(model, *, actor, chart_id) -> tuple[NutritionWorkspace, ChartInfo]:
    """require_parent_action(model, workspace, action="create") E clinical_chart(write=True)."""
```

- `tests/test_policies_conjunction.py`: varre `NutritionService` por introspecção (todos os métodos com `chart_id` ou alvo clínico) e confere que cada um nega nos três casos incompletos.
- `NutritionService.setup`, `profile`, `update_profile` (CAS), com as restrições da seção 8.3.
- Aceite: nenhum queryset clínico fora do helper (teste com `ast` que procura `authorized_queryset(` em `med_nutrition/*.py` fora de `policies.py` e falha); matriz da seção 7.
- Testes: contrato de serviço completo; conjunção; derivadas; A/B; app desativada.

**E3-2 `feature` Carregar as regras por conselho e expor o escopo do ator** 🔒
- `CouncilScopeRule` (G); `load_council_rules <csv> --version <v> [--confirm]`; `refdata/council_scope_v1.csv` **vazio de liberações para CRN** até a revisão jurídica (D-07): só o cabeçalho e as linhas de categorias com `allowed=false`.
- `council.py` (seção 13) e `NutritionService.my_scope(*, actor) -> CouncilScope`.
- Travas da organização: chave `med_nutrition.council_scope.crn.<categoria>` pelo serviço de travas do núcleo; teste de que a trava só restringe.
- Aceite: CRM ativo vê `injectables=True`; CRN vê só o que a regra libera; sem ficha, escopo vazio; a versão da regra é exposta para fotografia.
- Testes: tabela de casos por conselho; trava; profissional inativo.

**E3-3 `feature` Registrar a anamnese nutricional e o resumo da avaliação no prontuário**
- `sections.py`: `register_section_type(SectionType("med_nutrition.nutrition_anamnesis", ...))` com `SectionField`s: `bowel_habit` (choice), `water_intake_ml` (integer, 0–10000), `appetite` (choice), `chewing` (choice), `diet_history` (long_text), `physical_activity` (long_text), `sleep_hours` (decimal, 0–24), `supplement_use` (long_text), `alcohol` (choice), `smoking` (choice); e `med_nutrition.assessment_summary` com `weight_kg`, `height_cm`, `bmi`, `bmi_class` (text), `fat_percent`, `fat_protocol` (text), `bmr_kcal`, `bmr_formula` (text), `tee_kcal`, `target_kcal`.
- Modelos de atendimento no `setup` (`RecordsService().create_template` com `specialty="nutrologia"` e `"nutrição"`), só se o ator escolher criar.
- Aceite: as seções aparecem no editor do Core sem nenhuma mudança no Core; atendimento assinado com a seção tem o selo cobrindo os valores.
- Testes: validação dos campos pelo `validate_section` do Core; assinatura do atendimento com as seções (integração com o Core pelo serviço).

**E3-4 `feature` Aba Nutrição, painel do resumo, linha do tempo e contribuições ao paciente**
- `register_patient_section("med_nutrition.nutrition", order=32, visible=...)`, `register_summary_panel("med_nutrition.latest", order=25)` (vazio até o E4: "Sem avaliação ainda"), `register_timeline_provider`, `register_patient_data_provider`, `register_retention_guard` (20 anos sobre `last_entry_at` do Nutri), `register_setup_step`, `register_appointment_action("med_nutrition.assess")` (leva à avaliação do E4; até lá, à aba).
- `home` com "Meus rascunhos" (consulta transversal pelo helper).
- Aceite: recepção não vê aba, painel nem ação; com a app desativada nada aparece.
- Testes: `visible` por papel; guarda de retenção veta anonimização dentro do prazo e libera depois (relógio injetado).

### Epic E4 — Plano: avaliação antropométrica, composição corporal e curvas

Um PR. Depende de E3.

**E4-1 `feature` Montar o registro de fórmulas versionadas e as impressões digitais**
- `calc/registry.py` (seção 9.1), `tests/formula_fingerprints.json`, `tests/unit/test_formula_fingerprints.py`, `tests/unit/calc_cases/` com leitor comum.
- Aceite: registrar `(code, version)` repetido falha; alterar o código de uma versão listada falha o teste com mensagem que manda criar versão nova; acrescentar versão nova exige acrescentar a impressão.
- Testes: unitários sem banco.

**E4-2 `feature` Calcular IMC, classificação e composição corporal pelos protocolos**
- `calc/anthropometry.py` (faixas válidas, IMC, classificação de adulto), `calc/body_composition.py` (JP3 masculino e feminino, JP7, Durnin-Womersley por faixa etária e sexo, Faulkner, Petroski masculino e feminino; Siri e Brozek), cada um como `FormulaSpec` com citação.
- Fonte primária de cada protocolo anexada ao PR; `calc_cases/<code>.csv` com no mínimo 5 casos de literatura e 3 conferidos por profissional (coluna `source`).
- Aceite: protocolo fora da faixa etária aparece indisponível com o motivo; dobra faltante = protocolo indisponível, nunca zero.
- Testes: casos de referência; limites; `Decimal` em todo o caminho.

**E4-3 `feature` Calcular escore-z e percentil pelas curvas da OMS** 
- `calc/growth.py`; `refdata/who_growth/` com as tabelas LMS oficiais (peso/idade, estatura/idade, IMC/idade, peso/estatura, perímetro cefálico/idade; 0–5 anos OMS 2006 em dias, 5–19 anos OMS 2007 em meses), README com a URL oficial e o SHA-256 de cada arquivo, conferido em teste.
- Correção da OMS para |z| > 3 em peso e IMC; classificação pela tabela do Ministério da Saúde (SISVAN) para cada indicador e faixa.
- RN-01: `bmi_classification` escolhe adulto ou escore-z pela idade em meses (< 228).
- Aceite: os casos publicados pela OMS (exemplos do manual) batem com 2 casas.
- Testes: casos de referência; troca de regime aos 228 meses; arquivo adulterado falha o SHA.

**E4-4 `feature` Registrar a avaliação com medidas, composição e curvas, e finalizar com o resumo no atendimento** 🔒
- Modelos `Assessment` (S), `AnthropometricMeasure`, `BodyCompositionResult`, `GrowthAssessment`; sequência `med_nutrition.assessment`.
- `AssessmentService.start(chart_id, encounter_id=None, idempotency_key)`, `set_measures(assessment_id, measures, expected_revision)`, `compute(assessment_id, protocols, expected_revision)` (grava resultados com código e versão), `finalize(assessment_id, expected_revision)` (sela; se ligada a atendimento em rascunho do mesmo autor, `RecordsService().save_section("med_nutrition.assessment_summary", ...)`; a recusa do Core — atendimento já assinado ou de outro autor — não desfaz a finalização e o retorno diz o que aconteceu; publica `assessment_finalized`), `supersede`.
- Sexo e idade lidos do paciente na criação e fotografados.
- Telas `assessment_edit`, `assessment`, `assessment_print`; ação "Avaliação nutricional" da consulta cria ou retoma a avaliação ligada ao atendimento do Core (abre o prontuário e o rascunho pelo serviço do Core, como a ação "Atender").
- Aceite: finalizada não muda; o resumo aparece no atendimento do Core e é selado na assinatura dele; recepção e outro arquivo não leem.
- Testes: contrato; selo; conjunção; integração avaliação → seção no atendimento → assinatura → `verify_encounter`.

**E4-5 `feature` Mostrar a evolução e as curvas em gráficos do servidor**
- `med_nutrition/charts.py` (SVG; seção 12); páginas `evolution_chart`, `growth_chart`; painel do resumo preenchido (último peso, IMC e classificação, % gordura).
- Aceite: gráfico com tabela alternativa; curva OMS com as linhas de z −3 a +3 e os pontos do paciente; nada de `style=` nem script.
- Testes: SVG gerado para casos de 1, 2 e 20 pontos; página 404 para quem não lê.

### Epic E5 — Plano: gasto energético e gestação

Um PR. Depende de E4.

**E5-1 `feature` Calcular TMB e GET com as fórmulas selecionáveis e as atividades em METs**
- `calc/energy.py` (fórmulas da seção 9.2 como `FormulaSpec`), `refdata/mets_v1.csv` (código, descrição, MET, edição do compêndio; D-05), fatores de atividade com rótulo.
- Modelo `EnergyAssessment`; `AssessmentService.set_energy(assessment_id, bmr_formula, activity_factor, activities, clinical_adjustments, target_kcal, target_macros, expected_revision)`; `available(...)` alimenta o seletor só com as fórmulas aplicáveis (Cunningham e Katch-McArdle só com massa magra calculada).
- RN-02 e RN-03: a tela e o resumo mostram as quatro parcelas.
- Aceite: casos de referência por fórmula; mudar de fórmula recalcula e grava a nova com a versão.
- Testes: casos; aplicabilidade; contrato do método.

**E5-2 `feature` Acompanhar a gestação com idade gestacional, ganho de peso do IOM e necessidades por trimestre** 🔒
- `calc/pregnancy.py`; modelo `PregnancyFollowUp`; `PregnancyService.start`, `update`, `end`; página `pregnancy` com a curva de ganho (faixa do IOM sombreada e os pesos das avaliações).
- A avaliação feita com gestação ativa liga-se a ela; o GET recebe o acréscimo do trimestre como ajuste clínico identificado (RN-03).
- No `ready()`, `med_nutrition` chama `register_pregnancy_status_provider` do `med_labs.service_api` (registry criado no E2-3) para que os resultados fotografem o trimestre da gestação ativa.
- Aceite: RN-04 com IMC pré-gestacional obrigatório; gemelar com faixas próprias; uma gestação ativa por prontuário.
- Testes: casos do IOM; IG pela DUM e pelo ultrassom; conjunção.

### Epic E6 — Plano: inquérito alimentar e comparação com a DRI

Um PR. Depende de E5.

**E6-1 `feature` Registrar recordatório de 24 h, dia habitual e QFA com cálculo** 🔒
- Modelos `DietarySurvey` (S), `DietarySurveyItem`; sequência `med_nutrition.survey`; `SurveyService.start(kind, ...)`, `add_item`, `update_item`, `remove_item`, `finalize`.
- QFA: média diária = quantidade × frequência convertida (por semana ÷ 7, por mês ÷ 30).
- Totais por `FoodService` (vetores fotografados) e `compute.sum_items`.
- Aceite: totais reproduzíveis depois de carregar versão nova da base; item sem nutriente marca o total incompleto.
- Testes: cálculo; selo; conjunção.

**E6-2 `feature` Comparar a ingestão com a DRI e destacar déficit e excesso**
- `calc/dri.py`; `refdata/dri_v1.csv` (nutriente, sexo, faixa etária em meses, gestação, lactação, EAR, RDA, AI, UL, unidade, fonte).
- Regra de exibição: abaixo da EAR = "provável inadequação"; entre EAR e RDA = "atenção"; acima da UL = "acima do limite"; só AI = comparação com AI sem diagnóstico.
- Aceite: perfil gestante muda a referência; nutriente desconhecido nunca aparece como déficit.
- Testes: tabela de casos.

**E6-3 `feature` Telas do inquérito**
- `survey_edit` (mesma busca de alimento do editor do plano), `survey`; aba Nutrição lista inquéritos.
- Testes: views; sem script funciona.

### Epic E7 — Plano: plano alimentar

Um PR. Depende de E6. É o coração do produto: o editor é o critério de usabilidade do gate G1.

**E7-1 `feature` Montar o plano alimentar calculado e livre com refeições e itens** 🔒
- Modelos `MealPlan` (S), `Meal`, `MealItem` (seção 8.3); sequência `med_nutrition.plan`.
- `PlanService.draft(chart_id, kind, food_source, energy_assessment_id=None, template_id=None, copy_from=None, idempotency_key)`, `add_meal`, `update_meal`, `remove_meal`, `add_item`, `update_item`, `remove_item`, `move_item`, `copy_meal`, `set_targets`, `finalize` (sela; publica `plan_finalized`), `supersede`, `archive`. Toda alteração com a revisão do **plano** como CAS (como o atendimento do Core).
- Plano livre: refeições com `free_text`, sem itens nem totais.
- Aceite: finalizado não muda (modelo, `update`, SQL); cópia de plano anterior cria rascunho novo com `supersedes`; plano do arquivo de A invisível a B.
- Testes: contrato completo; CAS com duas revisões iguais (um vencedor); selo em 3 níveis; conjunção.

**E7-2 `feature` Calcular os totais do plano em tempo real dentro do orçamento de 300 ms**
- `calc/meals.py` (`plan_totals`), retrato do plano em memória, `PlanService.totals(plan_id)` e o fragmento HTML dos totais.
- `static/med_nutrition/med_nutrition.js` (opcional; `DOMParser`; mesma origem; sem `innerHTML`).
- `tests/test_performance_budget.py` (seção 9.4).
- Aceite: sem JS, "Recalcular" funciona; com JS, os totais trocam ao vivo; orçamento verde no job `performance`.
- Testes: unitários de `plan_totals`; orçamento.

**E7-3 `feature` Trocar a base de alimentos do plano com recálculo e aviso (RN-05)**
- `PlanService.change_food_source(plan_id, food_source, expected_revision) -> SourceChangeReport` (itens com equivalente por `source_code` ou nome normalizado, itens sem equivalente); página de confirmação mostra o relatório antes.
- Aceite: sem confirmação nada muda; com confirmação, itens com equivalente recebem o vetor novo e os sem equivalente ficam marcados.
- Testes: relatório; CAS.

**E7-4 `feature` Gerar substituições por grupo e por equivalência calórica**
- `calc/substitutions.py`; `MealItemSubstitute`; `PlanService.suggest_substitutes(item_id, basis)`, `add_substitute`, `remove_substitute`.
- Aceite: substituto por grupo tem energia dentro de ±10% do item, arredondado à medida caseira; o plano impresso traz as listas.
- Testes: unitários; tabela 3 saltos com `assert_derived_access_contract`.

**E7-5 `feature` Alertar alergias, intolerâncias e restrições ao inserir alimento (RF-23)** 🔒
- `calc/meals.alerts`, `refdata/allergen_synonyms_v1.csv`; alergias por `RecordsService().allergies` (leitura registrada pelo Core), restrições do `NutritionProfile`.
- Aceite: alimento com leite num paciente com alergia a leite gera alerta no item e no topo; finalizar com alerta grave exige marcar "Ciente do alerta" (gravado no plano); o alerta não usa o nome do paciente nem vai para log.
- Testes: casos de sinônimos; finalizar sem marcar é recusado.

**E7-6 `feature` Editor do plano, impressão, modelos e documento emitido**
- Telas `plan_edit`, `plan`, `plan_print`, `plan_finalize`, `plan_from_template`, `plan_copy`, `templates`, `template_edit`; atalhos (`/` busca, `Enter` inclui, `Ctrl+↑/↓` move, `Ctrl+D` duplica refeição) só com JS, todos com equivalente em botão.
- `PlanTemplate`; `TemplateService` (pessoal quando `author` preenchido).
- `documents.py::meal_plan_text(plan_snapshot) -> str` determinístico; `register_document_kind("med_nutrition.meal_plan")`; `PlanService.issue_document(plan_id)` (final → `ClinicalDocument` emitido; guarda `document`); `register_document_panel("med_nutrition.source")`.
- Teste de usabilidade (RNF-15): roteiro em `docs/testing-evidence.md` (plano de 6 refeições a partir de uma avaliação), com 3 profissionais, tempo medido; meta ≤ 10 min.
- Aceite: mesmo plano → mesmo texto (teste de igualdade byte a byte); impressão com timbre do Core e conselho do autor.
- Testes: texto canônico; views; emissão integra com `verify_document` do Core.

### Epic E8 — Plano: prescrição de suplementos e fórmulas

Um PR. Depende de E7 e da revisão jurídica de D-07 (sem ela, CRN fica sem categorias liberadas e o epic entrega a falha fechada).

**E8-1 `feature` Manter o catálogo de suplementos e fórmulas da clínica**
- `refdata/supplement_ingredients_v1.csv` (código, nome, categoria, unidade, UL por faixa da DRI quando houver); `SupplementProduct`; `ProductService`; tela `products`.
- Aceite: ingrediente fora do catálogo recusado; categoria obrigatória.

**E8-2 `feature` Prescrever suplementos e fórmulas filtrados pelo conselho, com modelos por protocolo** 🔒
- `SupplementPrescription` (S), `PrescriptionItem`, `PrescriptionTemplate`; sequência `med_nutrition.prescription`; `PrescriptionService.draft`, `add_item`, `update_item`, `remove_item`, `issue` (texto canônico → `ClinicalDocument` `med_nutrition.supplement_prescription`; fotografa `rule_version`), `supersede`.
- RN-07/RN-08 no serviço (seção 13): `category="injectable"` só CRM ativo; item fora do escopo = `Forbidden("council_scope")`; conferido de novo na emissão.
- Alerta de dose acima da UL do ingrediente (não bloqueia; exige "Ciente").
- Aceite: nutricionista não vê nem emite o que a regra nega por formulário, serviço ou API; a receita emitida traz conselho e UF do autor.
- Testes: matriz conselho × categoria; CAS; selo; conjunção.

**E8-3 `feature` Aplicar o escopo de conselho aos exames**
- `med_nutrition` registra `register_lab_scope("med_nutrition.council", ...)` com as linhas `marker`/`panel` de `CouncilScopeRule`.
- Aceite: CRN pede só os marcadores liberados; CRM tudo.
- Testes: pedido negado e aceito por conselho.

### Epic E9 — Plano: integração, documentação e primeira release (fase 1)

Um PR com label `release` (primeira versão `0.1.0` das duas apps). Depende de E8 e de L-01 e L-11 no Core.

**E9-1 `feature` Gravar as leituras clínicas do Nutri na trilha do prontuário** 🔒
- Depois de L-01 publicado numa release do Core: subir `MEDVITA_CORE_REF` e as faixas; chamar `RecordsService().record_read` em toda leitura de conteúdo clínico de `med_nutrition`.
- Aceite: cada leitura de avaliação, inquérito, plano e prescrição aparece na trilha com a origem.

**E9-2 `test` Cenários que cruzam as apps e matriz de isolamento**
- `tests/test_isolation_matrix.py` (seção 7), `tests/test_end_to_end_consultation.py`: consulta → chegou → avaliação nutricional → resumo no atendimento → plano a partir do GET → substituições → emitir → assinar o atendimento → verificar selos.
- `tools/demo_data.py`: pacientes fictícios com avaliações, planos e exames (nenhum dado real).

**E9-3 `documentation` Especificações, ADRs e evidências da fase 1**
- `med_foods/docs/*`, `med_nutrition/docs/*` (spec, service-api, adr: ADR-001 conjunção, ADR-002 fórmulas versionadas, ADR-003 documento canônico, ADR-004 regras por conselho em dados), `docs/compliance.md` (checklist NGS2 do pacote), `docs/testing-evidence.md`, `README.md` (apps implementadas).

**E9-4 `chore` Publicar os pacotes .skapp da fase 1**
- `package build` das duas apps, assinatura pelo publicador `katua-tech`, instalação numa instância de homologação com Skeleton `v0.12.0` e o Core da release com L-01 e L-11; ativação na ordem `med_foods`, `med_nutrition`; carga das tabelas (TACO e POF).
- Aceite: gate G1 inteiro (seção 16) registrado nas evidências.

### Epics das fases 2 e 3 (detalhar quando o gate anterior passar)

| Epic | Fase | Issues previstas |
|---|---|---|
| E10 Plano no portal (contribuição no encaixe do Business) | 2 | Entregue com o #105: plano entregue pelo portal (RN-15), contribuição `med_nutrition.portal_plan` em `med_portal.home_links`, páginas "Meu plano alimentar" e "Lista de compras", finalidade de consentimento e métodos `allow_external` que devolvem só o que o paciente lê |
| E11 Importação (`med_nutrition_import`) | 2 | ADR com os formatos reais (D-09); importador Nutro 3.0; importador Dietbox; relatório linha a linha; nunca sobrescrever dado existente |
| E12 Receitas, lista de compras e fotos | 2 | `Recipe`/`RecipeItem` no `med_foods`; receita como item do plano; lista de compras agregada por grupo; fotos por pose como anexo do prontuário com comparação lado a lado |
| E13 Esportivo, injetáveis, bioimpedância e doses | 2 | Periodização por fase de treino; terapia injetável (CRM) com dose, frequência e combinação; importação de bioimpedância por CSV (InBody, Tanita) com ADR; faixas de dose e, com base licenciada, interações (D-06); assinatura ICP do Business nos documentos do Nutri (após L-08) |
| E14 Inteligência e crônicos | 3 | Sugestão de plano por IA como rascunho (RN-16) via assistente do Business; OCR de laudo com confirmação; protocolos bariátrico, diabetes e DRC; mapeamento FHIR (L-06) |

### Issues em outros repositórios

| Repositório | Título sugerido | Tipo | Lacuna |
|---|---|---|---|
| alaorneto/medvita-core | Plano: exames laboratoriais (pedido por painel, resultados com referência, gráfico por marcador), com o briefing do epic E2 deste plano | `epic` + issues `feature`, `security` | L-11 |
| alaorneto/medvita-core | Permitir que outra app grave leituras de conteúdo clínico na trilha do prontuário | `feature`, `security` | L-01 |
| alaorneto/medvita-core | Registrar o endereço de origem na trilha de leitura do prontuário | `feature`, `security` | L-02 |
| alaorneto/medvita-core | Oferecer ações de outras apps no editor do atendimento em rascunho | `enhancement` | L-03 |
| alaorneto/medvita-core | Definir a exportação e a custódia do prontuário quando a clínica cancela | `documentation` | L-07 |
| alaorneto/medvita-business | Oferecer páginas e formulários de outras apps no portal do paciente | `feature`, `security` | L-05 |
| alaorneto/medvita-business | Oferecer mapeamento FHIR por app na interoperabilidade | `feature` | L-06 |
| alaorneto/medvita-business | Confirmar a assinatura de documentos de tipos registrados por outras apps | `enhancement` | L-08 |
| alaorneto/medvita-business | Subir o núcleo para a v0.12.0 e o Medvita Core para a v0.3.0 | `chore` | L-10 |
| alaorneto/skeleton (texto neutro) | Permitir derivação de acesso entre apps ligadas por dependência | `feature`, `security` | L-09 (opcional) |

### Ordem e dependências

```text
E0 ─► E1 ─► E3 ─► E4 ─► E5 ─► E6 ─► E7 ─► E8 ─► E9 (release 0.1.0)
                        ▲                 ▲     ▲
   E2 = L-11 (medvita-core, exames) ──────┴─────┤   (E5-2 e E8-3 usam os exames)
                         L-01 (medvita-core) ───┘
E9 ─► E10 (precisa de L-05) ; E9 ─► E11 ; E9 ─► E12 ; E9 ─► E13 (assinatura precisa de L-08) ; E10..E13 ─► E14
```

Criação no GitHub (quando o plano for aceito): um epic "Plano: Medvita Nutri" com os epics E0 a E14 como itens, cada epic com as issues dele como sub-issues e "blocked by" nativos pela ordem acima (`github_issues.py sync-epic`), corpos gravados em arquivo e criados com `--body-file`, com a seção "Segurança e contrato do AGENTS.md" em todos. As issues dos outros repositórios são criadas lá, citadas aqui pelo número.

## 21. Encaixes de interface: como um add-on põe informação nas telas dos pacotes base

Pedido do dono em 2026-11-30: um add-on precisa pôr dados dele **em destaque** em telas que já existem nos pacotes base (página do paciente, prontuário), em lugares que a tela dona reserva para isso, e pode atender vários pacotes base ao mesmo tempo (Core, Business); o que depende de um pacote que a clínica não tem fica pendente, sem erro.

### 21.1 O que existe hoje

| Onde | Mecanismo | Limite |
|---|---|---|
| Skeleton `v0.12.0` | `skeleton.system.dashboard_widgets` (`DashboardWidget`, `register_dashboard_widget`, `visible_widgets`, `skeleton/web/widgets.py::render_widget`, check `E045`) | Faz exatamente isto, mas para **um** lugar só: o painel inicial da organização |
| Medvita Core `v0.3.0` | `extension.py` em cada app: `Registry`, `_caller_label`, `call_safely`, `isolated_*`, `_Panel` reimplementados quatro vezes; `register_patient_section`, `register_summary_panel`, `register_encounter_panel`, `register_document_panel`, `register_charge_panel`, `register_receipt_panel`, `register_appointment_action` | Código repetido; cada app decide sozinha formato, falha e acessibilidade; **quem contribui precisa importar o `service_api` da app dona**, então precisa declarar dependência dela. Um add-on não consegue aparecer no portal do Business sem depender do Business |
| Faixa clínica do prontuário (`_clinical_strip.html`) | Fixa: identidade do paciente + alergias | Nenhuma app consegue acrescentar um destaque (gestação, restrição alimentar, último IMC) |

### 21.2 Decisão: o protocolo vai para o núcleo

O mecanismo é genérico (não sabe nada de saúde) e o núcleo já tem metade dele no painel. Ele só funciona bem no núcleo por um motivo que nenhum pacote resolve: **o núcleo é a única dependência comum de todos**. Se o encaixe for identificado por nome e registrado no núcleo, a app que contribui não importa a app dona e não precisa depender dela. Se a app dona não estiver instalada ou ativa, o encaixe não existe e a contribuição fica inerte. É isso que permite a um add-on atender Core e Business ao mesmo tempo, com o que depende de cada pacote ficando pendente até ele existir.

O que fica no núcleo: o protocolo (declarar encaixe, contribuir, filtrar, desenhar, isolar falhas, checar, testar). O que fica nos pacotes: quais encaixes cada tela oferece e o que cada add-on põe neles. Os registries de **regra** do Core (guarda de retenção, finalidade de consentimento, provedor da linha do tempo, relatório do titular, tipos de seção e de documento, provedor de itens consumidos, origem de conta) continuam nas apps: não são tela.

### 21.3 Desenho no núcleo (`skeleton.system.slots` + `skeleton/web/slots.py`)

Vocabulário: **encaixe** (`Slot`) é o lugar reservado numa tela, declarado pela app dona da tela; **contribuição** (`SlotContribution`) é o que outra app põe nele.

```python
# skeleton/system/slots.py  (superfície pública para apps)
@dataclass(frozen=True)
class Slot:
    name: str  # "<owner_app>.<slug>", ex.: "orders.customer_highlights"
    owner_app: str
    kind: str  # "highlight" | "notice" | "panel" | "action" | "tab"
    subject: tuple[str, ...]  # parâmetros que a tela passa, sempre sysid: ("customer_id",)
    label: Any  # para documentação e para a página de introspecção
    audience: str = "member"  # "member" | "external" (portal: as contribuições rodam no contexto externo)
    limit: int = 12  # máximo de contribuições desenhadas
    description: str = ""


@dataclass(frozen=True)
class SlotContribution:
    slot: str  # nome do encaixe, só texto: não importa a app dona
    name: str  # "<contrib_app>.<slug>"
    owner_app: str  # a app que contribui
    label: Any
    order: int = 100
    context: Callable[..., Any] | None = None  # (*, request, actor, **subject) -> dados do tipo
    visible: Callable[..., bool] | None = None  # (*, actor, **subject) -> bool; só esconde
    template: str = ""  # só kind="panel"
    url_name: str = ""  # kind="action" e "tab"; recebe org e os sysids do subject
    method: str = "get"  # kind="action": "get" ou "post" (POST sempre com CSRF)
    table_key: str = ""  # portão opcional, como o do DashboardWidget
    action: str = "read"
    capability: str = ""


def declare_slot(slot: Slot) -> Slot: ...  # no ready() da app dona
def contribute(contribution: SlotContribution) -> SlotContribution: ...  # no ready() de quem contribui
def slot_contributions(slot_name: str, *, user) -> tuple[SlotContribution, ...]: ...  # filtradas
```

**Tipos de encaixe e o que a contribuição devolve.** Nos tipos estruturados, a contribuição devolve **dados**, nunca HTML: quem desenha é o núcleo, com os componentes dele. A tela dona fica consistente e acessível, e o add-on não consegue quebrar o layout.

| `kind` | `context` devolve | Desenho do núcleo | Uso típico |
|---|---|---|---|
| `highlight` | `Highlight(label, value, unit="", tone="neutral"|"info"|"success"|"warning"|"danger", detail="", href_name="", href_args=())` ou uma tupla deles (até 3 por contribuição) | Pares rótulo/valor compactos (componente `value-grid`/badge do núcleo); `tone` com texto, nunca só cor | "IMC 31,2 · Obesidade grau I", "Gestante · 24 semanas", "Restrição: sem lactose" |
| `notice` | `Notice(tone, title, text, href_name="", href_args=())` | Aviso do núcleo (componente `alert`), região rotulada | "Plano alimentar vence em 3 dias" |
| `panel` | `Mapping` para o `template` da própria app | Moldura do núcleo (título = `label`, região com `aria-labelledby`), template da app dentro | Hoje: painéis do resumo, do atendimento, do documento, da conta |
| `action` | opcional (`bool` para desabilitar com motivo) | Botão ou link do núcleo; `post` vira formulário com CSRF | "Avaliação nutricional" na consulta |
| `tab` | opcional | Item da faixa de abas da tela dona | Aba "Nutrição" na página do paciente |

**Regras de execução (as mesmas do `DashboardWidget`, generalizadas):**

1. A contribuição só aparece quando: o encaixe está declarado; a app dona e a app que contribui estão **efetivas** na organização; o portão (`table_key`/`action` ou `capability`) passa; `visible` devolve verdadeiro. Estados das apps, permissões de tabela e capacidades são lidos **uma vez por requisição**, qualquer que seja o número de encaixes (memo no `request`).
2. `context` roda no contexto de tenant da requisição (ou no contexto externo, se `audience="external"`), dentro de `transaction.atomic()` (savepoint), nunca em `system_context`. Ele autoriza pelo `service_api` da própria app, com default deny. A tela dona já autorizou o sujeito, mas a contribuição **não confia** nisso: reautoriza.
3. Recusa do serviço (`NotFound`, `Forbidden`, `Unavailable`, `PermissionDenied`) = a contribuição some, sem log. Erro inesperado = some (ou caixa neutra no `panel`), com `log_internal_error(..., reason_code=<nome>)`, nunca 500.
4. O sujeito chega só como `sysid`. Nada do encaixe vai para URL além dos `sysid` do `subject`; título, `label` e `value` são escapados; nenhum `style=`, `on*=` ou script.
5. Contribuição para um encaixe que **não existe** nesta instalação é aceita no registro e fica inerte. É o mecanismo de "pendente até o pacote existir". O aviso `W0xx` só aparece em `--deploy` com `SKELETON_SLOTS_STRICT=1`, para pegar erro de digitação no desenvolvimento.
6. Contribuição de tipo diferente do encaixe é erro (`E0xx`): uma `highlight` não entra num encaixe `panel`.
7. A contribuição só acessa dado pela própria app (e pelos `service_api` das apps de que **declarou** dependência, como já manda `E019`). Contribuir não amplia nenhuma dependência.

**Desenho na tela dona:**

```django
{% load slots %}
{% render_slot "orders.customer_highlights" customer_id=customer.sysid %}
{# ou, quando a tela quer montar o próprio layout: #}
{% slot_items "orders.customer_tabs" customer_id=customer.sysid as tabs %}
```

`render_slot` desenha o tipo inteiro (os templates do núcleo em `skeleton/web/slots/<kind>.html`); `slot_items` devolve os itens já resolvidos (`SlotItem(contribution, data)`) para a tela compor, como faz hoje a faixa de abas do paciente.

**Checks, introspecção e testes:**

- `E0xx` encaixe incoerente (nome fora de `owner_app`, `kind` desconhecido, `subject` vazio ou repetido); `E0yy` contribuição incoerente (nome fora de `owner_app`, tipo incompatível, `template` inexistente, `url_name` que não resolve com os argumentos do `subject`, chamável inválido); `W0zz` encaixe inexistente (só no modo estrito). Os números saem do próximo livre em `docs/checks.md` (o último hoje é `W054`).
- `python -m django skeleton_slots` lista encaixes e contribuições (para quem escreve add-on). A `inspection` da API de serviços passa a listar os encaixes de cada app.
- `skeleton.testing.slots`: `isolated_slots()`, `resolve_slot(slot, actor=..., **subject)` e `assert_slot_contract(contribution, ...)`, que prova: aparece para quem pode; some com a app (dona ou contribuinte) desativada; some para quem não passa o portão; isolamento A/B; erro e recusa não derrubam a página; nada sensível na URL.
- O `DashboardWidget` vira um encaixe do núcleo (`skeleton.dashboard`, `kind="panel"`) por dentro; `register_dashboard_widget` continua funcionando (camada de compatibilidade), sem quebra.

### 21.4 Encaixes que o Medvita Core passa a declarar

| Encaixe | Tipo | Onde aparece | Substitui |
|---|---|---|---|
| `med_patients.header_highlights` | `highlight` | No cabeçalho único do paciente (`_patient_header.html`), em **todas** as abas | novo: é o "destaque na tela do paciente" |
| `med_patients.notices` | `notice` | Abaixo do cabeçalho do paciente | novo |
| `med_patients.summary` | `panel` | Aba Resumo | `register_summary_panel` |
| `med_patients.tabs` | `tab` | Faixa de abas do paciente | `register_patient_section` |
| `med_records.clinical_highlights` | `highlight` | Faixa clínica (`_clinical_strip.html`), ao lado das alergias, no editor e na página do atendimento, no editor de documento e em alergias e medicamentos | novo |
| `med_records.chart_overview` | `panel` | Aba Prontuário, acima da lista de atendimentos | novo |
| `med_records.encounter_draft_actions` | `action` | Editor do atendimento em rascunho | novo (era a lacuna L-03) |
| `med_records.encounter_panels`, `med_records.document_panels` | `panel` | Atendimento assinado, documento emitido | `register_encounter_panel`, `register_document_panel` |
| `med_scheduling.appointment_actions` | `action` | Página e quadro da consulta | `register_appointment_action` |
| `med_finance.charge_panels`, `med_finance.receipt_panels` | `panel` | Conta, recibo | `register_charge_panel`, `register_receipt_panel` |

Os `register_*` atuais continuam por uma linha minor como envelopes de `contribute(...)`, com `DeprecationWarning`, e saem numa versão seguinte (regra do Core: quebra de método público só com depreciação antes). A `med_example` dos testes do Core passa a usar os encaixes.

O Business declara os encaixes do portal com `audience="external"` e sujeito `organization_id`: `med_portal.home_links` (`highlight`, a página de uma app como cartão), `med_portal.home_tasks` (`panel`, o que falta fazer) e `med_portal.home_panels` (`panel`). As outras apps do Business declaram os delas quando precisarem.

### 21.5 O que o Nutri põe em cada encaixe

| Encaixe | Contribuição | O que mostra | Vale onde |
|---|---|---|---|
| `med_patients.header_highlights` | `med_nutrition.status` | Último peso e IMC com classificação (escore-z abaixo de 19 anos); "Gestante · N semanas" quando há gestação ativa; plano vigente ("Plano desde 12/11") | Core. Só para quem lê o prontuário e o contêiner do Nutri; a recepção não vê |
| `med_records.clinical_highlights` | `med_nutrition.clinical` | Restrições e intolerâncias do perfil ("Sem lactose", "Vegano"); gestação; meta energética vigente | Core |
| `med_patients.notices` | `med_nutrition.notices` | "Plano alimentar vence em N dias"; "Avaliação há mais de 90 dias" | Core |
| `med_patients.summary` | `med_nutrition.latest` | Mini evolução de peso (últimas 5 avaliações) e o plano vigente | Core |
| `med_patients.tabs` | `med_nutrition.nutrition` | Aba Nutrição | Core |
| `med_records.chart_overview` | `med_nutrition.overview` | Avaliações, planos e prescrições do prontuário | Core |
| `med_records.encounter_draft_panels` | `med_nutrition.draft_card` | A avaliação desta consulta, a última medida e o plano em uso, ao lado do rascunho (#105) | Core |
| `med_scheduling.appointment_actions` | `med_nutrition.assess` | "Avaliação nutricional" | Core |
| `med_records.document_panels` | `med_nutrition.source` | "Ver plano com tabelas" | Core |
| `med_portal.home_links` | `med_nutrition.portal_plan` | "Meu plano alimentar" e "Lista de compras" (RN-15), pelos métodos `allow_external` | Business. Sem o portal instalado, fica inerte |

Consequência para este plano: a app-ponte `med_nutrition_portal` deixa de existir. O `med_nutrition` contribui direto para os encaixes do portal, sem depender do Business, e a lacuna L-05 vira "declarar os encaixes do portal" (no Business). L-03 é resolvida pelo encaixe `med_records.encounter_draft_actions`.

Toda leitura clínica feita por uma contribuição (o peso no cabeçalho é conteúdo clínico) grava a trilha do prontuário pelo L-01, com o encaixe como origem. Para não gravar uma linha a cada página aberta, o L-01 usa a mesma janela de 5 minutos por pessoa e alvo que o Core já aplica.

### 21.6 Itens do GitHub para os encaixes

Ordem: núcleo → Medvita Core → Nutri. Corpos no formato de cada repositório.

**alaorneto/skeleton** (texto neutro, sem a especialidade; exemplos com `orders`/`customer`), um epic "Plano: encaixes de interface para apps":

| # | Tipo | Título | Conteúdo essencial |
|---|---|---|---|
| S-1 | `feature`, `security` | Declarar encaixes de interface e registrar contribuições de outras apps | `skeleton/system/slots.py` (21.3), validação no registro, memo por requisição, filtros de app efetiva e portão, superfície pública em `docs/service-api.md` |
| S-2 | `feature`, `security` | Desenhar encaixes nas páginas com isolamento de falhas | `skeleton/web/slots.py`, templatetags `render_slot` e `slot_items`, templates por tipo com os componentes do núcleo, savepoint, recusa e erro como no `render_widget`, contexto externo para `audience="external"` |
| S-3 | `feature` | Checar encaixes e contribuições e listar os dois | `E0xx`, `E0yy`, `W0zz` (modo estrito), `docs/checks.md`, comando `skeleton_slots`, introspecção |
| S-4 | `test` | Kit de testes de contribuição em encaixes | `skeleton.testing.slots` (`isolated_slots`, `resolve_slot`, `assert_slot_contract`) e `docs/testing.md` |
| S-5 | `refactor` | Apoiar os quadros do painel nos encaixes | `skeleton.dashboard` como encaixe; `register_dashboard_widget` mantido; `E045` preservado |
| S-6 | `documentation` | Guia de encaixes em `docs/extending.md` e exemplo em `examples/notes` | `examples/notes` declara `example_notes.note_highlights` e contribui num encaixe do próprio exemplo |

**alaorneto/medvita-core**, um epic "Plano: encaixes nas telas da suíte" (depende do release do Skeleton com S-1 a S-4):

| # | Tipo | Título |
|---|---|---|
| C-1 | `feature` | Declarar os encaixes do paciente (`header_highlights`, `notices`, `summary`, `tabs`) e desenhá-los no cabeçalho único e nas abas |
| C-2 | `feature`, `security` | Declarar os encaixes do prontuário (`clinical_highlights` na faixa clínica, `chart_overview`, `encounter_draft_actions`, painéis do atendimento e do documento) |
| C-3 | `feature` | Declarar os encaixes da agenda e do financeiro (ações da consulta, painéis da conta e do recibo) |
| C-4 | `refactor` | Transformar os `register_*` de tela em envelopes depreciados de `contribute` e apagar o `Registry` repetido |
| C-5 | `test` | Levar a `med_example` aos encaixes e provar cada um com `assert_slot_contract` |
| C-6 | `documentation` | Reescrever `docs/extension-points.md` com a tabela de encaixes |

Junto, no mesmo repositório: L-01 (trilha de leitura para outras apps) e L-11 (exames).

**alaorneto/medvita-business**: L-05 passa a ser "Declarar os encaixes do portal do paciente" (no epic do portal).

**Este repositório**: o E3-4 passa a ser "Contribuir nos encaixes do paciente e do prontuário" (as linhas Core da tabela 21.5), dependendo de C-1 e C-2; o E10 passa a ser "Contribuir nos encaixes do portal", sem app-ponte.

## 22. Configurações, perfis e o cadastro do que o nutricionista pode prescrever

Pedidos do dono em 2026-11-30:

- **Item 3 resolvido:** o Nutri traz uma lista pré-preenchida de suplementos, produtos e exames; um **nutricionista com conselho ativo e acesso de administração** entra na configuração do módulo e marca o que se aplica ao nutricionista. Só o que ele marcou fica disponível ao nutricionista no prontuário e nas telas do paciente.
- As configurações dos pacotes base e dos add-ons aparecem, depois de instalados, **nas configurações da plataforma** (o que é da plataforma) e **nas configurações da organização** (o que varia por organização).
- Os **perfis** que um pacote oferece (médico, secretária, financeiro, nutricionista, nutrólogo) aparecem no núcleo quando a app é instalada.

### 22.1 O que o núcleo já tem e o que falta

| Assunto | Já existe no Skeleton `v0.12.0` | Falta |
|---|---|---|
| Configuração da app por organização | `runtime.configuration_fields` (escalares, gravados em `AppInstallation` por `configure_application`, com `managed_by: "platform"` para os geridos pela plataforma) e `runtime.administration.screens` com `scope: "organization"` (`configuration` ou `custom` com `url_name`), servidas em `/o/<org>/apps/<label>/admin/` e exigindo `apps.manage` | As telas das apps **não aparecem na área de configurações da organização** (`/o/<org>/admin/`, `SETTINGS_GROUPS` é fixo). Quem configura precisa saber que a configuração mora na página da app |
| Configuração da app pela plataforma | `scope: "platform"` com `kind: "custom"` e `handler_id`, em `/platform/apps/<label>/` | Ok; só falta o mesmo agrupamento na navegação da plataforma |
| Perfis | Papéis customizados (`Role` + `TablePermission`), grupos (`AccessGroup`), papéis internos com capacidades só em código (`BUILTIN_ROLES`) | **Uma app não consegue declarar perfis.** O Medvita Core só *sugere* grupos na documentação ("o núcleo não tem serviço para criar grupo por app") |

### 22.2 No núcleo: configurações das apps dentro das áreas de configuração (issue S-7)

- A área `/o/<org>/admin/` ganha o grupo **"Apps"** (dinâmico): uma entrada por app efetiva na organização que declara tela de `scope: "organization"`, com o rótulo da tela e o nome da app, na ordem do manifesto, visível só a quem tem `apps.manage` (como a própria tela). Nada muda na autorização: a entrada só leva à tela que já existe.
- A navegação da plataforma (`/platform/`) ganha a mesma lista para as telas `scope: "platform"`.
- Telas `custom` de organização de uma app podem pedir, além de `apps.manage`, uma **condição da própria app** (`require=<callable registrado>`), que só restringe. O Nutri usa isso para exigir conselho ativo (22.4).
- Texto neutro na issue do Skeleton.

### 22.3 No núcleo: perfis de acesso declarados por apps (issue S-8)

Mesmo princípio dos encaixes (seção 21): o dono declara, outros contribuem pelo nome, o que não existe fica inerte.

```json
"runtime": {
  "access_profiles": [
    {"id": "orders.clerk", "label": "Atendente", "description": "Registra pedidos e clientes",
     "table_permissions": [{"table_key": "orders.order", "actions": ["read", "create", "update"]}]}
  ],
  "access_profile_contributions": [
    {"profile": "crm.sales", "table_permissions": [{"table_key": "orders.order", "actions": ["read"]}]}
  ]
}
```

- **Na plataforma:** a página da app (`/platform/apps/<label>/`) lista os perfis que ela declara e para quais contribui.
- **Na organização, ao ativar a app** (e a cada atualização ou desativação), o núcleo reconcilia, numa transação por organização:
  - um `Role` gerido (marcado com o `app_id` dono e o `id` do perfil) cujas `TablePermission` são a declaração mais as contribuições das apps **efetivas**;
  - um `AccessGroup` gerido com o mesmo rótulo, ligado ao papel por `GroupRole`.

  O administrador só põe e tira pessoas do grupo. O papel gerido não é editável na tela (o administrador pode criar papéis próprios como hoje).
- **Segurança:**
  - Perfil **nunca** carrega capacidade. A regra contra escalada continua: só papéis internos dão capacidade.
  - Uma app só declara ou contribui permissão para **tabelas dela mesma** (check novo `E0xx`).
  - Desativar a app retira as permissões que ela contribuiu na reconciliação seguinte, que roda na mesma transação da desativação.
  - Desativar a app dona do perfil esvazia o papel. O grupo fica, com as pessoas, para a reativação.
- **Acesso por registro:** as concessões por registro (o contêiner de cada app) continuam no `setup` de cada app. O formulário do setup já vem com os grupos dos perfis marcados por padrão, de modo que configurar a clínica vira: ativar as apps, pôr as pessoas nos perfis, confirmar o setup.
- Auditoria: as mudanças nascem pelos serviços de acesso, com os triggers de sempre.

### 22.4 Perfis da suíte

| Perfil (`id`) | Declarado por | Recebe contribuições de | Observação |
|---|---|---|---|
| `med_patients.reception` — Recepção / secretária | Medvita Core | agenda, financeiro | Nunca recebe contêiner clínico |
| `med_patients.health_professional` — Profissional de saúde | Medvita Core | agenda, prontuário, **Nutri** (alimentos, nutrição) | O perfil clínico comum |
| `med_patients.physician` — Médico | Medvita Core | prontuário, Business (prescrição) | Clínico + o que é ato médico |
| `med_finance.finance` — Financeiro | Medvita Core | — | |
| `med_patients.clinic_admin` — Administrador da clínica | Medvita Core | — | Sem capacidade própria: a administração continua sendo o papel interno `organization_admin` |
| `med_nutrition.nutritionist` — Nutricionista | Nutri | — | Clínico + nutrição |
| `med_nutrition.nutrologist` — Nutrólogo | Nutri | — | Médico + nutrição |

O perfil diz **o que a pessoa acessa**. O que ela pode prescrever continua vindo do **conselho** na ficha do profissional (CRM ou CRN, ativo), nunca do perfil: alguém no perfil Nutricionista sem CRN ativo na ficha não prescreve nada.

### 22.5 Item 3: o cadastro do que o nutricionista pode usar

Substitui o desenho anterior de RN-08 (regra global carregada por comando com revisão jurídica).

- **Lista pré-preenchida (global, do pacote):** `refdata/scope_catalog_v1.csv` → tabela global `ScopeCatalogItem` (`kind`: `supplement_category`, `ingredient`, `product_type`, `phytotherapic`, `lab_marker`, `lab_panel`; `code`, `label`, `group`, `catalog_version`, `reference` (a norma ou fonte que orienta, texto informativo)). Carregada por `load_scope_catalog`. É só a lista de opções: **não libera nada**.
- **Seleção da organização:** `NutritionistScopeSelection` (derivada do `NutritionWorkspace`): `item_code`, `kind`, `enabled` e uma fotografia de quem decidiu: `decided_by`, `decided_by_council_label` ("CRN-3 12345"), `decided_at` e `note`. Alterar é com CAS; a auditoria do núcleo guarda o histórico.
- **Quem configura:** a tela é `administration.screens` `scope: "organization"`, `kind: "custom"`, `url_name: "med_nutrition:settings_scope"`, e aparece em Configurações → Apps → Nutrição clínica (S-7). Ela exige:
  - `apps.manage` (administrador ou gestor de apps), como toda configuração de app;
  - **e** conselho `crn` ativo na ficha do profissional do ator (`SchedulingService().my_professional`).

  O serviço confere as duas no `GET` e no `POST`. Quem não passa vê a tela só para leitura, com o motivo ("Só um nutricionista com conselho ativo e acesso de administração altera esta lista").
- **Falha fechada:** sem seleção, o nutricionista não vê nenhum suplemento, ingrediente, fitoterápico nem exame. A tela inicial do Nutri mostra a pendência para quem pode configurar ("Defina o que o nutricionista pode prescrever").
- **Efeito no uso:** `council_scope(actor)` (seção 13) passa a ler a seleção da organização em vez da regra global. CRM ativo continua com tudo (o ato médico não depende dessa lista). A prescrição e o pedido fotografam a versão da seleção vigente (a revisão mais recente da tabela, com `decided_by_council_label`), para que a auditoria saiba quem liberou o quê.
- **Mudanças depois:** desmarcar um item não altera documento já emitido. Nos rascunhos, o item fica marcado "não permitido" e a emissão é recusada até ele sair.
- **Exames:** a mesma seleção alimenta o `register_lab_scope` dos exames do Core (L-11).
- **Itens próprios (decisão de 2026-12-15, #89):** um profissional da organização escolhe da lista do pacote **e** cadastra o que ela não traz:
  - categoria de suplemento, ingrediente ou fitoterápico (`ScopeCustomItem`), com código `org.<nome>`;
  - no ingrediente e no fitoterápico, a categoria, a unidade e uma faixa de dose **diária** opcional. Dose fora da faixa é alerta que pede ciência na emissão, como o UL (RF-27).

  Quem cadastra é quem decide a seleção. O item chega desmarcado, e desativá-lo o tira da seleção. Os exames não entram: a lista do pacote já traz o catálogo inteiro do Core. A conferência jurídica da lista do pacote deixa de bloquear o G1.

### 22.6 Itens do GitHub (acréscimos)

**alaorneto/skeleton** (texto neutro), no epic dos encaixes ou num epic irmão "Plano: apps se integram às áreas de configuração e de acesso":

| # | Tipo | Título | Conteúdo essencial |
|---|---|---|---|
| S-7 | `feature` | Mostrar as telas de configuração das apps nas áreas de configuração da organização e da plataforma | Grupo "Apps" dinâmico em `SETTINGS_GROUPS` e na navegação da plataforma; condição extra registrável pela app (`require`), que só restringe |
| S-8 | `feature`, `security` | Declarar perfis de acesso nas apps e reconciliá-los na ativação | `runtime.access_profiles` e `access_profile_contributions`; `Role` e `AccessGroup` geridos; sem capacidade; check de tabelas próprias; reconciliação na ativação, atualização e desativação; listagem na plataforma; kit de testes |

**alaorneto/medvita-core**:

| # | Tipo | Título |
|---|---|---|
| C-7 | `feature` | Declarar os perfis da suíte (Recepção, Profissional de saúde, Médico, Financeiro, Administrador da clínica) e marcar os grupos deles por padrão no setup de cada app |
| C-8 | `feature` | Levar as configurações das quatro apps para as telas `administration.screens` (aparecem em Configurações → Apps) |

**Este repositório**:

- O **E3-2** passa a ser "Cadastrar o que o nutricionista pode prescrever e pedir" (22.5): catálogo global, seleção da organização, tela de configuração com a dupla condição, `council_scope` lendo a seleção, falha fechada.
- O **E3-1** declara os perfis `med_nutrition.nutritionist` e `med_nutrition.nutrologist` e a contribuição ao `med_patients.health_professional` (depende de S-8 e C-7).
- O **E8-3** lê a mesma seleção.
- A tabela `CouncilScopeRule` e o comando `load_council_rules` saem do plano. O D-07 está **resolvido**: a lista é decidida pelo nutricionista com conselho ativo da organização, no sistema.


## 23. Issues criadas em 2026-11-30

| Plano | Repositório | Epic | Filhas |
|---|---|---|---|
| Encaixes de interface (S-1 a S-6) | alaorneto/skeleton | #1050 | #1051 protocolo · #1052 desenho · #1053 checks · #1054 kit de testes · #1055 painel sobre encaixes · #1056 guia |
| Configurações e perfis (S-7, S-8) | alaorneto/skeleton | #1057 | #1058 telas das apps em Configurações · #1059 perfis declarados por apps |
| Encaixes, perfis, configurações e trilha (C-0 a C-8, L-01) | alaorneto/medvita-core | #173 | #174 subir o núcleo · #175 paciente · #176 prontuário · #177 agenda e financeiro · #178 envelopes depreciados · #179 med_example · #180 pontos de extensão · #181 perfis · #182 telas de configuração · #183 trilha para outras apps (L-01) |
| Exames laboratoriais (L-11) | alaorneto/medvita-core | #184 | #185 ADR (med_records ou app nova) · #186 catálogo · #187 pedido · #188 resultados · #189 aba e gráfico |

| Medvita Nutri (seção 20, ajustada pelas seções 21 e 22) | alaorneto/medvita-addon-nutri | #1 (epic principal) | Epics #2 fundação (#3–#7) · #8 Alimentos (#9–#12) · #13 fundação da Nutrição clínica (#14–#18) · #19 avaliação (#20–#24) · #25 gasto energético e gestação (#26, #27) · #28 inquérito (#29–#31) · #32 plano alimentar (#33–#38) · #39 prescrição (#40–#42) · #43 integração e release (#44–#47) · fases 2 e 3: #48 portal, #49 importação, #50 receitas e fotos, #51 esportivo e injetáveis, #52 IA e crônicos (sem issues ainda) |

Ainda não criadas: L-02, L-07, L-08 e L-10. Os encaixes do portal (L-05) existem no Business (medvita-business#227).
