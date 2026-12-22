# Decisões: Alimentos (`med_foods`)

## ADR-001: tabelas de composição globais, versionadas e só por comando

## Context

As tabelas de composição (TACO, POF/IBGE) são públicas, iguais para todas as clínicas e mudam por edição. O cálculo de um plano ou inquérito antigo precisa continuar reproduzível depois de uma edição nova (RN-05 e RN-06 do plano).

## Decision

As tabelas são globais (`SystemRecord`, `scope="global"`), escritas só pelos comandos de carga com `command_context`. Cada carga é uma versão (`FoodSource`); versão nova cria linhas novas e só move `is_current`. Quem usa um alimento guarda a fotografia (nome, versão, vetor), nunca só a referência. A TBCA fica fora desta versão por causa da licença (D-04).

## Consequences

O banco cresce a cada edição carregada, e nada é recalculado sozinho: trocar a base de um plano é uma ação explícita da Nutrição clínica, com aviso. As amostras dos testes são só de formato; a carga real depende da planilha oficial convertida pelo operador.

## ADR-002: busca sem trigram (substituída pela ADR-004)

## Context

O Medvita Core proíbe extensão própria do PostgreSQL, então não há `pg_trgm`. O SQL de busca textual do núcleo não é superfície pública para apps. O editor do plano precisa de busca rápida em até ~6.000 alimentos (RNF-12, RNF-15).

## Decision

`search_text` dobrado (minúsculas, sem acento) com índice B-tree `varchar_pattern_ops`: primeiro o prefixo da frase (usa o índice), depois as linhas que contêm todas as palavras (`LIKE '%palavra%'`), até 50 resultados. Medido com 6.000 alimentos sintéticos no PostgreSQL local: medianas de 21 a 25 ms por busca, máximo 30 ms, já com a autorização (issue #11).

## Consequences

Erros de digitação não são tolerados (sem similaridade). Se a base crescer muito além de 10.000 alimentos, a medição é refeita antes de mudar o desenho.

## ADR-003: a biblioteca da clínica é o portão de toda leitura

## Context

As tabelas globais são públicas, mas a app não deve responder a quem não usa nutrição (a recepção, o financeiro), e as apps que consomem o serviço precisam de default deny.

## Decision

Todo método de leitura do `FoodService` exige ler a biblioteca da organização, inclusive para os alimentos da tabela; sem ela, `NotFound`. Os únicos métodos que não leem a biblioteca são `is_set_up` e `has_current_table`, que só dizem sim ou não para a lista de configuração.

## Consequences

Um profissional sem grupo na biblioteca não busca alimentos: a configuração da clínica precisa pôr os perfis clínicos na biblioteca (a página do `setup` já os marca).

## ADR-004: busca pela busca textual do núcleo

## Context

A ADR-002 escreveu uma busca própria porque o SQL de busca do núcleo não era superfície pública. Desde então o núcleo publica `search_queryset` em `skeleton.service_api` e pede que toda busca de app a use (`skeleton.W077`). A busca própria não tolerava erro de digitação.

## Decision

`services.matching` aplica `search_queryset` sobre as linhas já autorizadas: nome nas tabelas e nas receitas, nome e marca nos alimentos da clínica. A ordem continua da app: quem começa com as palavras primeiro, os da clínica antes das tabelas, e o que só casou por aproximação no fim. `search_text` fica para ordenar a lista sem termo.

## Consequences

Uma busca custa mais que a da ADR-002: 88 a 133 ms com a TACO e a POF inteiras no PostgreSQL local, dentro do orçamento da página e sem índice novo. Termo de um caractere é recusado. Uma base muito maior pede medir de novo.
