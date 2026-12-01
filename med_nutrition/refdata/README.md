# Dados de referência do pacote

## `scope_catalog_v1.csv`

A lista pré-preenchida do que um nutricionista pode prescrever e pedir: categorias de suplemento, tipos de produto, ingredientes, fitoterápicos, exames e painéis. Carregada por `python -m django load_scope_catalog --version v1 --confirm` (a migration nunca carrega catálogo).

**A lista não libera nada.** Só o que um nutricionista com conselho ativo e acesso de administração marca na configuração da organização fica disponível ao nutricionista (seção 22.5 do plano); sem seleção, nada fica liberado. O médico (CRM ativo) não depende da lista.

| Coluna | Conteúdo |
|---|---|
| `kind` | `supplement_category`, `product_type`, `ingredient`, `phytotherapic`, `lab_marker`, `lab_panel` |
| `code` | Código estável (`[a-z0-9_]`, até 60). Exames e painéis usam os códigos do catálogo de exames do Medvita Core (`med_records/refdata/lab_catalog_v1.csv`) |
| `label` | Nome exibido |
| `group` | Agrupamento na tela |
| `reference` | Norma ou fonte que orienta, só informativa |

**Origem.** Composição própria, a partir dos critérios da Lei 8.234/1991 e das Resoluções CFN 656/2020 (suplementos) e 306/2003 (exames), citadas na coluna `reference`. As normas dão critérios, não uma lista fechada: a lista é um ponto de partida para a seleção da clínica.

**Revisão.** Pendente da revisão de um nutricionista e da conferência jurídica das referências antes da primeira release (gate G1 do plano), registradas em `docs/testing-evidence.md` da raiz. Uma correção é uma versão nova do arquivo (`scope_catalog_v2.csv`), nunca a edição desta: o comando recusa recarregar `v1` com outro conteúdo.

## `mets_v1.csv`

Atividades físicas com o equivalente metabólico (MET) usado em `activity.met` (gasto = MET × peso × horas × sessões por semana ÷ 7).

**Origem.** Valores do *2011 Compendium of Physical Activities* (Ainsworth BE et al., Med Sci Sports Exerc 2011;43:1575-81), tirados da literatura secundária por decisão de 2026-12-01 e **não conferidos** contra o compêndio: a conferência é item do gate G1 (`docs/testing-evidence.md` da raiz). Os códigos são do pacote, não os do compêndio. Uma correção é uma versão nova do arquivo.

## `dri_v1.csv`

As Ingestões Dietéticas de Referência (DRI) usadas na comparação do inquérito alimentar (`calc/dri.py`): uma linha por nutriente, sexo (`any` para lactentes e crianças até 8 anos), faixa de idade em meses (`[age_from_months, age_to_months)`) e estágio (`""`, `pregnancy`, `lactation`), com EAR, RDA, AI, UL e, só para o sódio, a CDRR. Unidades dos códigos de nutriente do `med_foods` (cobre em mg, não em µg).

**Origem.** Tabelas-resumo das DRI do Institute of Medicine (1997-2005; cálcio e vitamina D, 2011) e das Academias Nacionais (sódio e potássio, 2019), citadas na coluna `source`, tiradas da literatura secundária por decisão de 2026-12-01 e **não conferidas** contra as publicações originais: a conferência é item do gate G1 (`docs/testing-evidence.md` da raiz).

**O que fica de fora de propósito.** O UL do magnésio, da niacina, do folato e da vitamina E vale só para suplementos ou formas sintéticas, e o da vitamina A só para a vitamina A pré-formada (o vetor é RAE, com carotenoides): comparar a ingestão de alimentos com eles seria errado, por isso a coluna fica vazia. Grávida ou lactante abaixo de 14 anos não tem referência (a comparação diz "sem referência", nunca adivinha). Uma correção é uma versão nova do arquivo (`dri_v2.csv`), nunca a edição desta.

## `allergen_synonyms_v1.csv`

Termos que ligam uma alergia do prontuário (pela substância) ou uma restrição do perfil (`lactose` → leite, `gluten` → glúten) ao nome de um alimento (`calc/meals.py`): grupo, rótulo e termo, comparados sem acento, sem pontuação e por palavra inteira. Grupos: leite, ovo, trigo, glúten, soja, amendoim, castanhas, peixe, crustáceos e gergelim.

**Origem.** Composição própria a partir dos alérgenos de declaração obrigatória da RDC 26/2015 da Anvisa e dos nomes de alimentos das tabelas carregadas. O alerta ajuda, não garante: um alimento cujo nome não cita o alérgeno não gera alerta. **Revisão** de um nutricionista no gate G1; uma correção é uma versão nova do arquivo.

## `supplement_ingredients_v1.csv`

Os ingredientes que um produto ou uma fórmula manipulada podem usar (`calc/supplements.py`): código (o mesmo dos `ingredient` de `scope_catalog_v1.csv`, conferido por teste), nome, categoria, unidade (`g`, `mg`, `mcg`, `ufc`) e a UL para suplemento por faixa de idade (1 a 3, 4 a 8, 9 a 13, 14 a 18 anos e adulto), com a observação de cada uma.

**Origem.** UL das tabelas do IOM (1997 a 2011) para a forma de suplemento, da literatura secundária por decisão de 2026-12-01 e **não conferidas** contra as publicações: a conferência é item do gate G1. Sem UL, a coluna fica vazia (nenhum alerta). Uma correção é uma versão nova do arquivo.

## Integridade

`SHA256SUMS` guarda o SHA-256 dos arquivos lidos em memória (`mets_v1.csv`, `dri_v1.csv`, `allergen_synonyms_v1.csv`, `supplement_ingredients_v1.csv`); um teste confere. Mudar um deles sem versão nova reprova a suíte.
