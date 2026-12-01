# Amostras de teste do carregador

`taco_sample.csv`, `pof_sample.csv` e `pof_measures_sample.csv` existem só para provar os comandos de carga (formato, validação, idempotência, troca de versão). **Não são dados de referência**: os nomes seguem alimentos das tabelas TACO 4ª ed. e POF 2017–2018, mas os valores foram digitados como amostra de formato e **não foram conferidos** contra as planilhas oficiais, e os códigos da POF são fictícios. Nenhum cálculo clínico usa estes arquivos; eles não entram no pacote (`tests/` é `export-ignore`).

A carga real vem das planilhas oficiais convertidas por `tools/convert_taco.py` e `tools/convert_pof.py` (veja `tools/README.md`).
