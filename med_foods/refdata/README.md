# Dados de referência do pacote

## Tabelas oficiais de composição (#90)

Vão no pacote por decisão do dono do produto em 2026-12-15 (D-04 do plano): uso com citação da fonte. São carregadas por `load_food_table <taco|pof> --packaged --confirm` e `load_household_measures pof --packaged --confirm`. Esses comandos conferem o SHA-256 de cada arquivo contra `SHA256SUMS` e recusam um arquivo alterado. Na organização, cada tabela aparece "Não validada pela organização" até um profissional validá-la (Configurações › Nutrição › Validação, #88).

| Arquivo | Versão carregada | Origem oficial | Citação |
|---|---|---|---|
| `taco_4ed.csv` (596 alimentos) | `taco-4ed` | Planilha `Taco-4a-Edicao.xlsx`, aba "CMVCol taco3", baixada de <https://www.nepa.unicamp.br/publicacoes/tabela-taco-excel/> em 2026-12-15 (SHA-256 da planilha: `a66b8ec528daeabc63bc2b015fc9bd8c6d76b941c2fc0ed93a4311d449302d14`) | Núcleo de Estudos e Pesquisas em Alimentação (NEPA). Tabela brasileira de composição de alimentos – TACO. 4. ed. rev. e ampl. Campinas: NEPA/UNICAMP, 2011. |
| `pof_2008_2009.csv` (1.971 itens) | `pof-2008-2009` | `tabelacompleta.zip` (`tabelacompleta.xls`, aba "Tabela de Composição"), em <https://ftp.ibge.gov.br/Orcamentos_Familiares/Pesquisa_de_Orcamentos_Familiares_2008_2009/Tabelas_de_Composicao_Nutricional_dos_Alimentos_Consumidos_no_Brasil/>, baixado em 2026-12-15 (SHA-256 do zip: `3aa01426f16f8041ce830de2dda7e5003806b437917cb829f8cefe84a0ac21e0`) | Instituto Brasileiro de Geografia e Estatística (IBGE). Pesquisa de Orçamentos Familiares 2008-2009: tabelas de composição nutricional dos alimentos consumidos no Brasil. Rio de Janeiro: IBGE, 2011. |
| `pof_2008_2009_measures.csv` (7.868 medidas) | `pof-2008-2009` | `tabelamedidas_bd.zip` (`tabelamedidas_bd.xls`, aba "Tab_Medidas Caseiras"), em <https://ftp.ibge.gov.br/Orcamentos_Familiares/Pesquisa_de_Orcamentos_Familiares_2008_2009/Tabela_de_Medidas_Referidas_para_os_Alimentos_Consumidos_no_Brasil/>, baixado em 2026-12-15 (SHA-256 do zip: `3d0ff06acf0b55c22a621f57e6fb218d4505af204ed2be1571bfbe02fbab17c9`) | IBGE. Pesquisa de Orçamentos Familiares 2008-2009: tabela de medidas referidas para os alimentos consumidos no Brasil. Rio de Janeiro: IBGE. |

**Por que a POF 2008-2009.** É a última POF com tabelas de composição e de medidas caseiras do próprio IBGE. A composição da POF 2017-2018 foi feita com a TBCA, que fica fora desta versão (D-04).

**Como foram convertidos.** A aba foi salva como CSV UTF-8 e passou por `tools/convert_taco.py`, `tools/convert_pof.py` e `tools/convert_pof_measures.py` (convenções em `tools/food_tables.py`):

- TACO: `NA`, `*` e célula vazia viram desconhecido; `Tr` (traço) vira 0;
- POF: o traço vira 0, como define a página de Convenções da publicação ("Dado numérico igual a zero não resultante de arredondamento"), e `..`, `...` e `x` viram desconhecido;
- código da POF: código do alimento e código da preparação (`6300101-99`). O nome fica em caixa de frase, sem "Não se aplica";
- medidas: `GRAMA` e `QUILO` ficam de fora, porque são unidades de massa e não medidas caseiras;
- nada é corrigido à mão. Na planilha da TACO, a piridoxina do alimento 373 está como `,0,02` e fica desconhecida. O alimento 591 (coco verde cru) só tem `*` e fica de fora.

**Grupos de substituição.** As tabelas oficiais não trazem grupo de substituição, e a categoria da TACO não corresponde a eles (a batata está em "Verduras", e os bolos estão em "Cereais"). Por isso os arquivos vão com `group_code` vazio. Associar os alimentos aos grupos é trabalho de um nutricionista e vira uma versão nova (`taco-4ed-r2`), pelo `--groups` dos conversores.

## `food_groups_v1.csv`

Grupos de substituição usados para trocar alimentos dentro do mesmo grupo com energia equivalente. Carregado por `python -m django load_food_groups --version v1 --confirm` (a migration nunca carrega catálogo).

| Coluna | Conteúdo |
|---|---|
| `code` | Código estável do grupo (`[A-Za-z0-9_.-]`, até 40) |
| `name` | Nome exibido |
| `exchange_basis_kcal` | Energia de uma porção de troca do grupo, em kcal |

**Origem.** Os oito grupos e a energia por porção seguem a pirâmide alimentar adaptada à população brasileira: Philippi ST, Latterza AR, Cruz ATR, Ribeiro LC. Pirâmide alimentar adaptada: guia para escolha dos alimentos. *Revista de Nutrição*, Campinas, 12(1):65-80, 1999.

**Revisão.** Pendente da revisão de um nutricionista antes da primeira release (gate G1 do plano); a revisão vai registrada em `docs/testing-evidence.md` da raiz. Uma correção é uma versão nova do arquivo (`food_groups_v2.csv`), nunca a edição desta: o comando recusa recarregar `v1` com outro conteúdo.
