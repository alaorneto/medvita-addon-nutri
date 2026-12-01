# med_foods

Regras do núcleo, da suíte e do repositório: [`AGENTS.md` da raiz](../AGENTS.md), que aponta para os do Skeleton e do Medvita Core e vale integralmente aqui.

## Propósito e limites

Alimentos: as tabelas de composição (TACO e POF/IBGE; a TBCA fica fora nesta versão), as medidas caseiras, os grupos de substituição e a biblioteca de alimentos da clínica (alimentos próprios e rótulos de industrializados), com a soma de nutrientes de uma lista de itens. Não guarda dado de paciente: o contêiner `FoodLibrary` basta, sem a regra em conjunção das apps clínicas.

## Tabelas

- Globais, escritas só pelos comandos de carga em `management/commands/` (`command_context`): `FoodSource`, `Food`, `HouseholdMeasure`, `FoodGroup`. Versão nova cria linhas novas; só `is_current` muda nas antigas.
- Contêiner `FoodLibrary` (um por organização) e derivadas `CustomFood` e `CustomMeasure`.
- Nenhum campo pessoal nem sensível.

## Invariantes

- Vetor de nutrientes sempre por 100 g, só com os códigos de `nutrients.py`, valores ≥ 0 gravados como texto decimal canônico; nutriente ausente é desconhecido, nunca zero.
- `compute.py` e `nutrients.py` são puros (sem ORM): o cálculo roda sem banco.
- Referência de alimento opaca: `g:<sysid>` (tabela) ou `c:<sysid>` (da clínica). Quem guarda um item guarda também a fotografia (nome, vetor e versão da fonte), nunca só a referência.
- Toda leitura exige ler a biblioteca da clínica (inclusive das tabelas globais): sem isso, `NotFound`.

## Testes e documentação

`python -m pytest med_foods/tests -q -n auto` com o ambiente de `docs/development.md` da raiz. A especificação está em `docs/` desta app (`documentation_root`).
