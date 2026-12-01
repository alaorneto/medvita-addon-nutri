# Decisões: Nutrição clínica (`med_nutrition`)

## ADR-001: acesso em conjunção

## Context

No Skeleton, uma tabela derivada só deriva de contêiner da mesma app. O dado clínico de nutrição precisa respeitar a separação do prontuário (a recepção não vê; com arquivo por profissional, cada um vê só os seus), mas não pode derivar do `Archive` do Core (seção 7 do plano).

## Decision

Um contêiner próprio (`NutritionWorkspace`) diz quem usa o módulo; o prontuário, lido pelo serviço do Core, diz de quais pacientes. Toda leitura e escrita exige as duas coisas, por um helper único (`policies.py`). As FKs para o Core são só integridade. A alternativa — pedir ao núcleo derivação entre apps ligadas por dependência (D-02, L-09) — fica como evolução.

## Consequences

Cada método clínico chama o serviço do prontuário além da consulta local; um teste com `ast` e um teste de matriz por introspecção impedem um caminho sem a segunda condição. Mudar o acesso de um lado sem o outro só nega, nunca abre.

## ADR-004: o que o nutricionista prescreve vem da organização, não do código

## Context

As normas do CFN dão critérios, não uma lista fechada; a decisão do dono (seção 22.5 do plano) é que um nutricionista com conselho ativo e acesso de administração escolha, a partir de uma lista pré-preenchida, o que vale na organização.

## Decision

A lista é um catálogo global do pacote (`ScopeCatalogItem`, carregado por comando); a escolha é uma tabela derivada do espaço (`NutritionistScopeSelection`), trocada inteira com CAS e com o registro de quem decidiu e com que conselho. `council_scope` lê o conselho da ficha do profissional: CRM ativo tudo; CRN ativo só a seleção; o resto nada. A regra é conferida no serviço.

## Consequences

Sem seleção, o nutricionista não prescreve nem pede exames (falha fechada) e a tela inicial avisa quem pode configurar. A tabela `CouncilScopeRule` e o comando `load_council_rules` do plano original saíram (D-07 resolvido). A prescrição e o pedido fotografam o `token` da seleção vigente.

## ADR-005: contribuições nas telas do Core só por encaixe

## Context

O Nutri precisa aparecer nas telas do paciente, do prontuário e da consulta, e no portal do Business quando ele existir, sem depender do Business nem mudar as telas do Core.

## Decision

Cada contribuição é registrada por nome do encaixe (`skeleton.system.slots.contribute`), devolve dados dos tipos do núcleo (ou um painel com template próprio) e reautoriza pelo serviço da app. A leitura de conteúdo clínico feita pela contribuição vai para a trilha do prontuário.

## Consequences

Contribuição para encaixe de pacote ausente fica inerte. Os destaques que dependem de dado ainda inexistente (peso, IMC, plano) só entram com o epic que cria esse dado.
