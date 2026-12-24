# Ferramentas de desenvolvimento

Scripts que nunca entram num pacote.

| Script | Para quê |
|---|---|
| `devenv.py` | Imprime as variáveis de desenvolvimento (`docs/development.md`) |
| `install_core.py` | Instala o núcleo de uma release publicada: os wheels do núcleo e da biblioteca de protocolo, conferidos contra o `SHA256SUMS` da release (`--dest` só baixa e confere) |
| `check_index.py` | Confere o índice montado: os artefatos em `<tag>/<arquivo>` e, com `--tag`, a suíte do `suite.json` com os membros e os digests das apps (CI e publicação) |
| `tamper_package.py` | Copia um pacote com um byte trocado dentro do conteúdo de um membro: a prova negativa do job `packages` (a validação tem de recusar a cópia) |
| `convert_taco.py`, `convert_pof.py` | Convertem a planilha oficial, salva como CSV, no CSV canônico de `load_food_table` (convenções em `food_tables.py`) |
| `convert_pof_measures.py` | Converte a aba de medidas caseiras da POF no CSV de `load_household_measures` |

## Tabelas de composição

| Tabela | Onde baixar | Citação |
|---|---|---|
| TACO, 4ª edição revisada e ampliada | Núcleo de Estudos e Pesquisas em Alimentação da Unicamp: <https://www.nepa.unicamp.br/> (publicações, TACO) | Núcleo de Estudos e Pesquisas em Alimentação (NEPA). Tabela brasileira de composição de alimentos – TACO. 4. ed. rev. e ampl. Campinas: NEPA/UNICAMP, 2011. |
| POF 2008–2009, Tabelas de Composição Nutricional e Tabela de Medidas Referidas | FTP do IBGE: <https://ftp.ibge.gov.br/Orcamentos_Familiares/Pesquisa_de_Orcamentos_Familiares_2008_2009/> | Instituto Brasileiro de Geografia e Estatística (IBGE). Pesquisa de Orçamentos Familiares 2008-2009: tabelas de composição nutricional dos alimentos consumidos no Brasil. Rio de Janeiro: IBGE, 2011. |

As três vão convertidas no pacote (`med_foods/refdata/README.md`): `load_food_table <taco|pof> --packaged --confirm` e `load_household_measures pof --packaged --confirm` as carregam, sem baixar nada. O passo a passo abaixo serve para uma edição nova.

A TBCA (USP/FoRC) não é carregada nesta versão: a licença dela (CC BY-NC-ND 4.0) proíbe uso comercial sem autorização (decisão D-04 do plano).

## Passo a passo de uma carga

1. Baixe a planilha oficial e salve a aba da composição como CSV (UTF-8).
2. `python tools/convert_taco.py oficial.csv taco.csv --groups grupos_taco.csv`. O arquivo de grupos (`source_code;group_code`, com os códigos de `med_foods/refdata/food_groups_v1.csv`) é escrito por um nutricionista: as tabelas oficiais não trazem grupo de substituição. Confira as colunas que o script lista como não mapeadas.
3. `python -m django load_food_table taco taco.csv --version taco-4ed` só valida; acrescente `--confirm` para gravar.
4. Medidas caseiras (POF): `python tools/convert_pof_measures.py oficial.csv medidas.csv` e `python -m django load_household_measures pof medidas.csv --version pof-2008-2009 --confirm`, com o arquivo `source_code;label;grams`.
5. Grupos de substituição: `python -m django load_food_groups --version v1 --confirm`.

Uma versão carregada nunca muda: correção é uma versão nova (`taco-4ed-r2`), que vira a corrente; os planos e inquéritos antigos guardam a fotografia da versão que usaram.
