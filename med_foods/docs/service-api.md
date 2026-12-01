# API de serviços: Alimentos (`med_foods`)

## Visão geral

`FoodService` dá a outras apps (a Nutrição clínica, e qualquer outra especialidade) a busca de alimentos, os vetores de nutrientes para fotografar num item, as medidas caseiras e a biblioteca de alimentos da clínica. A soma de nutrientes de uma lista é a função pura `sum_items`, reexportada pelo `service_api` com `ItemInput`, `NutrientTotals`, `round_output`, `per_100g` e `nutrients()` (é parte do contrato: não lê banco).

## Dependência

`app_id`: `io.medvita.foods`. Declare em `dependencies` a faixa da linha minor instalada (`">=0.1.0,<0.2.0"` a partir da primeira release). Importe só `applications.med_foods.service_api` (o núcleo recusa qualquer outro módulo, inclusive `compute`). Na suíte: `https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/service-api.md` vale para o contrato geral.

## Serviços

### `FoodService`

Todo método recebe `actor` e participa da transação do chamador. Toda leitura exige ler a biblioteca da organização (`NotFound` sem ela); escrita exige alteração.

| Método | O que faz |
|---|---|
| `setup(*, actor, member_group_ids=(), idempotency_key)` | Cria a biblioteca única e a compartilha com os grupos (capacidade `access.manage`); `Conflict("already_set_up")` com outra chave |
| `library(*, actor)` | A biblioteca, com `writable` |
| `is_set_up(*, actor)`, `has_current_table(*, actor)` | Sim ou não, para a lista de configuração; não revelam conteúdo |
| `sources(*, actor, include_old=False)` | Tabelas carregadas (só as correntes, ou todas as versões) |
| `groups(*, actor)` | Grupos de substituição da versão corrente |
| `search(*, actor, query, sources=None, group=None, include_own=True, limit=50)` | Busca sem acento: prefixo primeiro, depois palavras soltas; alimentos ativos da clínica antes das tabelas |
| `food_vectors(*, actor, refs)` | Vetores na ordem das referências (repetidas uma vez), até 200, com custo constante de consultas; `NotFound` se uma referência não existe, é de outra organização ou ilegível |
| `measures(*, actor, ref)` | Medidas caseiras de um alimento: da tabela, a porção do rótulo e as da clínica |
| `custom_foods(*, actor, include_inactive=False)`, `custom_food(*, actor, food_id)` | Alimentos da clínica |
| `create_custom_food(*, actor, data, idempotency_key=None)` | Cadastra; o vetor exige energia; erros em `nutrients.<código>` |
| `update_custom_food(*, actor, food_id, data, expected_revision)` | Altera com CAS (`Conflict("stale_revision")`) |
| `set_custom_food_active(*, actor, food_id, active, expected_revision)` | Desativa ou reativa; inativo sai da busca, continua em `food_vectors` |
| `add_custom_measure(*, actor, ref, label, grams, idempotency_key=None)`, `remove_custom_measure(*, actor, measure_id, expected_revision)` | Medidas da clínica; rótulo repetido é `Conflict("integrity_conflict")`; remover é exclusão lógica |

As docstrings trazem autorização, erros e efeitos de cada método.

## DTOs

| DTO | Campos |
|---|---|
| `FoodLibraryInfo` | `sysid`, `name`, `is_default`, `revision`, `writable` |
| `FoodSourceInfo` | `sysid`, `code`, `version`, `name`, `citation`, `license_note`, `loaded_at`, `is_current` |
| `FoodGroupInfo` | `code`, `name`, `exchange_basis_kcal`, `catalog_version` |
| `FoodHit` | `ref`, `name`, `source_code`, `source_version`, `group_code`, `energy_kcal` (por 100 g ou `None`), `own` |
| `FoodVector` | `ref`, `name`, `source_code`, `source_version`, `group_code`, `edible_fraction`, `nutrients` (pares código, `Decimal` por 100 g; ausente = desconhecido), `measures`; `nutrient_map()` |
| `MeasureInfo` | `sysid` (`None` para a porção do rótulo), `ref`, `label`, `grams`, `own`, `revision` |
| `CustomFoodInput` | `name`, `brand`, `group_code`, `serving_grams`, `serving_label`, `nutrients` (pares por 100 g), `label_source` (`label`, `manual`) |
| `CustomFoodInfo` | `sysid`, `ref`, `library_id`, `name`, `brand`, `group_code`, `serving_grams`, `serving_label`, `nutrients`, `label_source`, `is_active`, `revision` |

`sum_items(items) -> NutrientTotals` (`ItemInput(grams, nutrients)`), com `values`, `incomplete`, `get(code)` e `rounded(code)`; `round_output(code, value)` (arredonda nas casas de saída do nutriente); `nutrients()` (o registro: `code`, `unit`, `label`, `decimals`); `per_100g(values, serving_grams)`.

## Eventos publicados

Nenhum.

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
