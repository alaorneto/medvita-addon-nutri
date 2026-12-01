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
