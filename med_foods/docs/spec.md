# Especificação: Alimentos (`med_foods`)

`io.medvita.foods`. Tabelas de composição de alimentos, medidas caseiras, grupos de substituição e a biblioteca de alimentos da clínica, com a soma de nutrientes de uma lista de itens. É a base do inquérito alimentar e do plano alimentar da Nutrição clínica, e serve a qualquer especialidade. Não guarda dado de paciente.

## Contract

### Modelo de dados

| Tabela | Tipo | Campos | Notas |
|---|---|---|---|
| `FoodSource` | global | `code` (`taco`, `pof`; `tbca` reservado, sem uso), `version`, `name`, `citation`, `license_note`, `loaded_at`, `is_current` | Uma linha por versão carregada; só `is_current` muda, quando uma versão nova da mesma tabela é carregada. Única por (`code`, `version`); uma corrente por `code` |
| `Food` | global | `source`, `source_code`, `name`, `search_text`, `group_code`, `nutrients` (por 100 g), `edible_fraction` | Única por (`source`, `source_code`); índice `varchar_pattern_ops` em `search_text` |
| `HouseholdMeasure` | global | `food`, `label`, `grams` | Medida caseira de um alimento da tabela |
| `FoodGroup` | global | `code`, `name`, `exchange_basis_kcal`, `catalog_version`, `is_current` | Grupos de substituição do pacote (`refdata/food_groups_v1.csv`) |
| `FoodLibrary` | contêiner (`SecuredRecord`, exposto) | `name`, `is_default` | Uma por organização |
| `CustomFood` | derivada (`library`) | `name`, `brand`, `group_code`, `serving_grams`, `serving_label`, `nutrients` (por 100 g), `label_source` (`label`, `manual`; `recipe` reservado à fase 2), `is_active`, `search_text` | Alimento próprio ou rótulo de industrializado |
| `CustomMeasure` | derivada (`library`) | `food_ref`, `label`, `grams` | Medida própria para alimento da tabela ou da clínica; única viva por (`library`, `food_ref`, `label`) |
| `Recipe` | derivada (`library`) | `name`, `servings`, `yield_grams`, `instructions`, `group_code`, `nutrients` (vetor por 100 g da receita pronta, recalculado), `serving_grams`, `is_active` | Receita da clínica (RF-21, #91) |
| `RecipeItem` | derivada (`recipe`, dois saltos) | `food_ref`, `food_name` e `nutrients` (fotografia), `grams`, `position` | Ingrediente; a fotografia não muda quando o alimento muda |

As tabelas globais são `SystemRecord` com `TableSpec(scope="global")`: o modelo e o guard do banco (`"writes": "system"`) recusam escrita fora do contexto de comando. Nenhum campo é pessoal nem sensível.

### Vetor de nutrientes

Os códigos ficam em `nutrients.py` (energia, macronutrientes, gorduras por tipo, fibra, açúcares totais e adicionados, colesterol, minerais e vitaminas; unidade e casas de saída de cada um). O vetor é sempre por 100 g, gravado como `{código: texto decimal canônico}`, só com códigos registrados e valores ≥ 0 (gramas até 100 g por 100 g, energia até 900 kcal). Código ausente é **desconhecido**, nunca zero: a soma marca o total do nutriente como incompleto (`compute.sum_items`).

### Referência e fotografia

Um alimento é referido por texto opaco: `g:<sysid>` (tabela), `c:<sysid>` (da clínica) ou `r:<sysid>` (receita da clínica, #91). Quem guarda um item (inquérito, plano) guarda também a fotografia devolvida por `FoodService.food_vectors`: nome, tabela e versão (`taco-4ed`; para alimento da clínica, `custom-r<revisão>`; para receita, fonte `custom` e versão `recipe-r<revisão>`), vetor e medidas. A receita chega com o vetor por 100 g da receita pronta e a medida "Porção da receita" (rendimento ÷ porções). Uma versão nova da tabela ou a edição de um alimento da clínica não muda o cálculo antigo.

### Carga das bases

Só por comando, em `management/commands/`, com `command_context`. O arquivo inteiro é validado antes de gravar, numa transação, e o erro diz a linha; sem `--confirm`, só valida; a mesma versão de novo não muda nada, e com outro conteúdo é recusada; versão nova cria linhas novas e vira a corrente.

| Comando | Arquivo |
|---|---|
| `load_food_table <taco\|pof> (<csv> --version <v> \| --packaged)` | `source_code;name;group_code;edible_fraction;<nutriente>...` (formato em `catalog.py`) |
| `load_household_measures <taco\|pof> (<csv> --version <v> \| --packaged)` | `source_code;label;grams`, para uma versão já carregada |
| `load_food_groups [csv] --version <v>` | `code;name;exchange_basis_kcal`; sem arquivo, o do pacote |

A TACO 4ª edição e a POF 2008–2009 (composição e medidas caseiras) vão convertidas no pacote, em `refdata/` (#90). `--packaged` as carrega com a versão delas (`taco-4ed`, `pof-2008-2009`), depois de conferir o SHA-256 contra `refdata/SHA256SUMS`. Origem, conversão e pendências estão em `refdata/README.md`. Uma edição nova vira o CSV canônico por `tools/convert_taco.py`, `tools/convert_pof.py` e `tools/convert_pof_measures.py` (fora do pacote; `tools/README.md`). A TBCA fica fora desta versão (licença CC BY-NC-ND, decisão D-04 do plano).

### Acesso

- O `setup` (capacidade `access.manage`) cria a biblioteca única, privada, dá ao papel `member` a permissão de tabela e concede leitura e alteração aos grupos escolhidos. A página sugere os grupos dos perfis clínicos (Profissional de saúde, Médico e, quando existirem, Nutricionista e Nutrólogo); a recepção não precisa da biblioteca.
- Toda leitura do serviço exige ler a biblioteca, inclusive das tabelas globais: sem ela, `NotFound` (default deny). Escrever exige alteração na biblioteca.
- `CustomFood`, `CustomMeasure` e `Recipe` derivam da biblioteca, e `RecipeItem` da receita; nenhuma entra no gateway genérico, OpenAPI, CSV, busca global nem fluxos.
- O manifesto contribui com leitura e alteração de `med_foods.foodlibrary` para os perfis Profissional de saúde e Médico do Medvita Core.

### Busca

Pela busca textual do núcleo (`search_queryset`), depois da autorização: sem acento, por todas as palavras do nome (e da marca, nos alimentos da clínica), com tolerância a um erro de digitação; de 2 a 100 caracteres, até 50 resultados. Vêm primeiro os nomes que começam com as palavras, depois os da clínica; o que só casou por aproximação vem por último. Medido com as tabelas TACO e POF do pacote no PostgreSQL local: 88 a 133 ms por busca (ADR-004).

### Telas

Em `/o/<org>/apps/med_foods/`, só com componentes do núcleo, sem script, endereços só com `sysid`. As telas da área compartilham uma só linha de abas, montada por `FoodService.library_tabs`: "Alimentos" e "Receitas" daqui, e as que outra app registra (a Nutrição clínica põe Modelos de plano e Suplementos).

| Rota | Página |
|---|---|
| `home` | A entrada "Alimentos" do menu: leva à busca ou, sem a biblioteca, à configuração |
| `settings` | Configuração > Nutrição > Alimentos, dentro da moldura da configuração: as tabelas carregadas (nome, citação, versão, data) e a primeira configuração da biblioteca |
| `settings_access` | Os grupos que buscam e cadastram alimentos, com o que muda para quem sai |
| `setup`, `screen_library` | Endereços antigos, que redirecionam |
| `food_search` | Busca por POST (o termo nunca vai à URL; um `?q=` é ignorado), filtro por tabela e grupo |
| `food`, `custom_food` | Nutrientes por 100 g ("não analisado" para o desconhecido) e medidas caseiras; no da clínica, editar, desativar e medidas próprias |
| `custom_foods`, `custom_food_new`, `custom_food_edit` | Alimentos da clínica e o formulário do rótulo: os nutrientes da rotulagem brasileira por porção, convertidos para 100 g (`compute.per_100g`) |
| `recipes`, `recipe_new`, `recipe`, `recipe_edit` | Receitas (#91): a lista com a energia por porção; a receita com os ingredientes, a busca por POST para acrescentar um, as gramas de todos salvas de uma vez (`recipe_quantities`), e os nutrientes da receita inteira, por porção e por 100 g ("incompleto" quando falta em algum ingrediente) |

A entrada "Alimentos" fica no grupo **Atendimento** do menu, com o ícone de traço de `icons/menu.svg` (sistema de design v6, #71). Os botões dizem o que fazem ("Salvar o alimento", "Buscar alimento"), e o aviso de alimento desativado usa o alerta do núcleo.

O passo "Tabela de alimentos" entra na lista de configuração da clínica do Medvita Core (`register_setup_step`), feito quando a biblioteca existe e há tabela corrente.

## Acceptance

- Tabelas globais recusam escrita fora do comando de carga, pelo modelo e por SQL direto.
- A recepção e a organização B não leem a biblioteca, os alimentos próprios nem as medidas (404 nas páginas, `NotFound` no serviço); com a app desativada, o serviço responde `Unavailable`.
- Duas alterações de um alimento com a mesma revisão têm um só vencedor; a página não sobrescreve a edição de outra pessoa.
- Carregar a mesma versão não duplica; versão nova mantém as linhas antigas e muda a corrente; arquivo inválido não grava nada e o erro diz a linha.
- A busca acha sem acento e pelo começo do nome; `food_vectors` de muitas referências custa as mesmas consultas que de uma.
- Nutriente ausente nunca vira zero, nem na soma nem na tela.
- Um rótulo de 120 kcal numa porção de 30 g é gravado com 400 kcal por 100 g.
- Uma receita de 200 g de arroz e 100 g de feijão crus, com rendimento de 900 g em 4 porções, dá 225 g por porção e 116 kcal por 100 g; o nutriente que falta em algum ingrediente fica "incompleto" e sai do vetor que o plano fotografa; o item do plano guarda os valores de quando a receita entrou.
