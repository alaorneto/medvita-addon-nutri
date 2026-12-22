# Decisões: Nutrição clínica (`med_nutrition`)

## ADR-001: acesso em conjunção

## Context

No Skeleton, uma tabela derivada só deriva de contêiner da mesma app. O dado clínico de nutrição precisa respeitar a separação do prontuário (a recepção não vê; com arquivo por profissional, cada um vê só os seus), mas não pode derivar do `Archive` do Core (seção 7 do plano).

## Decision

Um contêiner próprio (`NutritionWorkspace`) diz quem usa o módulo; o prontuário, lido pelo serviço do Core, diz de quais pacientes. Toda leitura e escrita exige as duas coisas, por um helper único (`policies.py`). As FKs para o Core são só integridade. A alternativa — pedir ao núcleo derivação entre apps ligadas por dependência (D-02, L-09) — fica como evolução.

## Consequences

Cada método clínico chama o serviço do prontuário além da consulta local; um teste com `ast` e um teste de matriz por introspecção impedem um caminho sem a segunda condição. Mudar o acesso de um lado sem o outro só nega, nunca abre.

## ADR-002: fórmulas versionadas, com a impressão digital congelada

## Context

Uma avaliação ou um plano vale como registro clínico por 20 anos: o número gravado precisa ser reproduzível com a fórmula exata que o gerou, mesmo depois de uma correção. Coeficiente digitado errado, se corrigido no lugar, mudaria silenciosamente o significado de resultados já gravados.

## Decision

Toda fórmula é um `FormulaSpec(code, version, ...)` registrado em `calc/registry.py`, pura e em `Decimal` com contexto fixo; o resultado grava o código e a versão. Uma versão publicada nunca muda: correção é versão nova. A impressão digital do código de cada versão (função e constantes) fica em `tests/formula_fingerprints.json`, que só ganha linhas; um teste reprova a mudança de uma versão já publicada. Cada fórmula diz se foi conferida contra a publicação original (`checked`); as que vieram da literatura secundária aparecem na tela como não conferidas e entram no gate G1.

## Consequences

Corrigir uma fórmula é publicar outra versão e manter a antiga (os resultados antigos continuam explicáveis). Os casos de referência de cada fórmula ficam em `tests/unit/calc_cases`. Dados de referência lidos em memória (METs, DRI, sinônimos, ingredientes) seguem a mesma regra por arquivo versionado com SHA-256.

## ADR-003: documento canônico emitido pelo prontuário

## Context

Plano alimentar e prescrição de suplementos precisam valer como documento do prontuário (RF-37, RN-09): selado, verificável, assinável com ICP-Brasil pelo Medvita Business (`med_signature`), sem que o Nutri implemente assinatura nem duplique o modelo de documento do Core.

## Decision

O Nutri registra os tipos de documento `med_nutrition.meal_plan` e `med_nutrition.supplement_prescription` (`register_document_kind`) e, ao emitir, gera um texto canônico determinístico (`plans.meal_plan_text`, `prescriptions.prescription_text`): o mesmo plano ou prescrição dá o mesmo texto, byte a byte, sem data do momento nem nota interna. O texto vira um `ClinicalDocument` pelo `RecordsService` (`draft_document` + `issue_document`), que sela e fotografa o autor; o registro do Nutri guarda a referência ao documento e é selado também. O painel `med_nutrition.source` do documento leva de volta ao plano com as tabelas.

## Consequences

A verificação e a assinatura são as do Core e do Business, sem código aqui. O documento é texto: as tabelas e os totais ficam na tela do plano. Uma correção é um plano ou prescrição nova a partir da emitida, e um documento novo.

## ADR-004: o que o nutricionista prescreve vem da organização, não do código

## Context

As normas do CFN dão critérios, não uma lista fechada; a decisão do dono (seção 22.5 do plano) é que um nutricionista com conselho ativo e acesso de administração escolha, a partir de uma lista pré-preenchida, o que vale na organização.

## Decision

A lista é um catálogo global do pacote (`ScopeCatalogItem`, carregado por comando); a escolha é uma tabela derivada do espaço (`NutritionistScopeSelection`), trocada inteira com CAS e com o registro de quem decidiu e com que conselho. `council_scope` lê o conselho da ficha do profissional: CRM ativo tudo; CRN ativo só a seleção; o resto nada. A regra é conferida no serviço.

## Consequences

Sem seleção, o nutricionista não prescreve nem pede exames (falha fechada) e Configuração > Nutrição avisa quem pode configurar. A tabela `CouncilScopeRule` e o comando `load_council_rules` do plano original saíram (D-07 resolvido). A prescrição e o pedido fotografam o `token` da seleção vigente.

## ADR-005: contribuições nas telas do Core só por encaixe

## Context

O Nutri precisa aparecer nas telas do paciente, do prontuário e da consulta, e no portal do Business quando ele existir, sem depender do Business nem mudar as telas do Core.

## Decision

Cada contribuição é registrada por nome do encaixe (`skeleton.system.slots.contribute`), devolve dados dos tipos do núcleo (ou um painel com template próprio) e reautoriza pelo serviço da app. A leitura de conteúdo clínico feita pela contribuição vai para a trilha do prontuário.

## Consequences

Contribuição para encaixe de pacote ausente fica inerte. Os destaques que dependem de dado ainda inexistente (peso, IMC, plano) só entram com o epic que cria esse dado.

## ADR-006: bioimpedância por um CSV canônico, sem formato de fabricante

## Context

O RF-12 pede o resultado da bioimpedância na avaliação. Cada fabricante exporta num formato próprio (colunas, unidades, separadores, às vezes PDF), e alguns têm API. Não há arquivo real de exportação conferido neste repositório, e escrever um leitor por fabricante sem amostra seria adivinhar o formato (#94).

## Decision

A app lê um único CSV canônico (`calc/bioimpedance.py`):
- **Formato.** Cabeçalho, uma medição por linha, separador `,` ou `;` (com `;`, vale a vírgula decimal). Colunas obrigatórias: `data` (AAAA-MM-DD) e `gordura_pct`. Opcionais: `peso_kg`, `massa_gorda_kg`, `massa_magra_kg`, `agua_pct`, `gordura_visceral` e `aparelho`. Coluna desconhecida recusa o arquivo inteiro, para que um erro de digitação no cabeçalho nunca descarte um valor em silêncio.
- **Faixas.** Só pegam erro de digitação ou de exportação; não são limites clínicos.
- **Linha usada.** Entra a medição mais recente dos 7 dias até a data da avaliação, como `BodyCompositionResult` de origem `bioimpedance` (protocolo `bia`, versão 1). Uma importação nova substitui a anterior por exclusão lógica. As medidas da avaliação não mudam.
- **Massas.** Com peso e gordura, a massa gorda e a massa magra que faltarem são calculadas pela definição (peso × gordura ÷ 100; peso − massa gorda). Nenhum coeficiente entra, e os nomes das massas calculadas ficam em `inputs`.
- **Relatório.** O relatório das linhas recusadas leva só o número da linha, a coluna e o motivo, nunca o valor.
- **Arquivo.** O arquivo é lido em memória (até 256 KB e 500 linhas) e descartado.

## Consequences

Quem usa um aparelho converte a exportação para o formato canônico (uma planilha basta). Um leitor por fabricante, ou a API de um, entra depois como conversor para este mesmo formato, com uma amostra real conferida. O recálculo das dobras só substitui os resultados calculados, então a bioimpedância importada fica.
