# API de serviços: Alimentos (`med_foods`)

## Visão geral

`FoodService` dá a outras apps (a Nutrição clínica, e qualquer outra especialidade) a busca de alimentos, os vetores de nutrientes para fotografar num item, as medidas caseiras e a biblioteca de alimentos da clínica. A soma de nutrientes de uma lista é a função pura `sum_items`, reexportada pelo `service_api` com `ItemInput`, `NutrientTotals`, `round_output`, `per_100g` e `nutrients()` (é parte do contrato: não lê banco).

## Dependência

`app_id`: `io.medvita.foods`. Declare em `dependencies` a faixa da linha minor instalada (`">=0.1.0,<0.2.0"` a partir da primeira release). Importe só `applications.med_foods.service_api` (o núcleo recusa qualquer outro módulo, inclusive `compute`). Na suíte: `https://github.com/alaorneto/skeleton/blob/v0.42.0/docs/service-api.md` vale para o contrato geral.

## Serviços

### `FoodService`

Todo método recebe `actor` e participa da transação do chamador. Toda leitura exige ler a biblioteca da organização (`NotFound` sem ela); escrita exige alteração.

| Método | O que faz |
|---|---|
| `setup(*, actor, member_group_ids=(), idempotency_key)` | Cria a biblioteca única e a compartilha com os grupos (capacidade `access.manage`); `Conflict("already_set_up")` com outra chave |
| `library(*, actor)` | A biblioteca, com `writable` |
| `is_set_up(*, actor)`, `has_current_table(*, actor)` | Sim ou não, para a lista de configuração; não revelam conteúdo |
| `access_groups(*, actor)`, `set_access_groups(*, actor, group_ids, expected_group_ids)` | Desde 0.3.0. Os grupos com quem a biblioteca é compartilhada, e a troca deles (capacidade `access.manage`); quem mudou no meio recebe `Conflict("stale_revision")` |
| `library_tabs(*, actor)` | Desde 0.3.0. As abas da área: as da biblioteca para quem a lê e as que outras apps ativas registraram, em ordem |
| `sources(*, actor, include_old=False)` | Tabelas carregadas (só as correntes, ou todas as versões) |
| `groups(*, actor)` | Grupos de substituição da versão corrente |
| `search(*, actor, query, sources=None, group=None, include_own=True, limit=50)` | Busca textual do núcleo, sem acento e tolerante a um erro de digitação: primeiro os nomes que começam com as palavras, depois os da clínica; termo vazio lista, de um caractere é `InvalidInput` |
| `food_vectors(*, actor, refs, skip_missing=False)` | Vetores na ordem das referências (repetidas uma vez), até 200, com custo constante de consultas; `NotFound` se uma referência não existe, é de outra organização ou ilegível, ou sai do resultado com `skip_missing` (desde 0.3.0) |
| `measures(*, actor, ref)` | Medidas caseiras de um alimento: da tabela, a porção do rótulo e as da clínica |
| `custom_foods(*, actor, include_inactive=False)`, `custom_food(*, actor, food_id)` | Alimentos da clínica |
| `create_custom_food(*, actor, data, idempotency_key=None)` | Cadastra; o vetor exige energia; erros em `nutrients.<código>` |
| `update_custom_food(*, actor, food_id, data, expected_revision)` | Altera com CAS (`Conflict("stale_revision")`) |
| `set_custom_food_active(*, actor, food_id, active, expected_revision)` | Desativa ou reativa; inativo sai da busca, continua em `food_vectors` |
| `add_custom_measure(*, actor, ref, label, grams, idempotency_key=None)`, `remove_custom_measure(*, actor, measure_id, expected_revision)` | Medidas da clínica; rótulo repetido é `Conflict("integrity_conflict")`; remover é exclusão lógica |
| `recipes(*, actor, include_inactive=False)`, `recipe(*, actor, recipe_id)` | Desde 0.2.0. Receitas da clínica com ingredientes e totais (#91) |
| `create_recipe(*, actor, data, idempotency_key=None)`, `update_recipe(*, actor, recipe_id, data, expected_revision)`, `set_recipe_active(*, actor, recipe_id, active, expected_revision)` | Desde 0.2.0. Cadastra, altera com CAS e desativa; o vetor por 100 g é recalculado a cada mudança |
| `add_recipe_item(*, actor, recipe_id, ref, grams, expected_revision)`, `remove_recipe_item(*, actor, recipe_id, item_id, expected_revision)` | Desde 0.2.0. Ingrediente da tabela ou da clínica (nunca outra receita), com a fotografia do vetor; até 60; remover é exclusão lógica |
| `set_recipe_quantities(*, actor, recipe_id, grams, expected_revision)` | Desde 0.3.0. As gramas de vários ingredientes numa revisão só, com a receita recalculada uma vez |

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
| `RecipeInput` | `name`, `servings` (1 a 200), `yield_grams` (peso pronto; `None` = soma dos ingredientes), `instructions`, `group_code` |
| `RecipeItemInfo` | `sysid`, `ref`, `name`, `grams`, `position`, `nutrients` (a fotografia por 100 g) |
| `RecipeTotalsInfo` | `total`, `per_serving`, `per_100g` (pares código, `Decimal`, sem arredondar), `grams`, `yield_grams`, `serving_grams`, `incomplete` |
| `RecipeInfo` | `sysid`, `ref` (`r:<sysid>`), `library_id`, `name`, `servings`, `yield_grams`, `instructions`, `group_code`, `is_active`, `revision`, `nutrients` (o vetor por 100 g que o plano fotografa: só os nutrientes completos), `serving_grams`, `items`, `totals` (`None` sem ingrediente) |
| `LibraryTab` | `code` (`<app>.<nome>`), `label`, `url_name` (recebe só a organização), `order`, `icon`, `visible(actor=...)`; registrada com `register_library_tab` no `ready()` |
| `LibraryTabInfo` | `code`, `label`, `url_name`, `order`, `icon` |

`source_label(source_code, source_version)` diz de onde veio um alimento como a pessoa lê ("TACO 4ed", "Da clínica"). `sum_items(items) -> NutrientTotals` (`ItemInput(grams, nutrients)`), com `values`, `incomplete`, `get(code)` e `rounded(code)`; `round_output(code, value)` (arredonda nas casas de saída do nutriente); `nutrients()` (o registro: `code`, `unit`, `label`, `decimals`); `per_100g(values, serving_grams)`; `recipe_totals(items, *, servings, yield_grams=None) -> RecipeTotals` (total, por porção e por 100 g, com `incomplete` e `vector`).

## Eventos publicados

Nenhum.

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
| 0.2.0 | Receitas (#91): `recipes`, `recipe`, `create_recipe`, `update_recipe`, `set_recipe_active`, `add_recipe_item`, `remove_recipe_item`, os DTOs `RecipeInput`, `RecipeItemInfo`, `RecipeTotalsInfo`, `RecipeInfo` e `recipe_totals`; a referência `r:<sysid>` em `search`, `food_vectors` e `measures` |
| 0.3.0 | Telas por perfil (#105): `access_groups`, `set_access_groups`, `library_tabs`, `set_recipe_quantities`, `register_library_tab`, `source_label`, os DTOs `LibraryTab` e `LibraryTabInfo` e `skip_missing` em `food_vectors`; `search` passa à busca textual do núcleo (ADR-004) |
