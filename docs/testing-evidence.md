# Evidência de testes

Só testes realmente executados, com comando, ambiente e resultado. Serviço indisponível é bloqueio de verificação, nunca aprovação por inferência. Cada epic acrescenta uma seção no formato abaixo; o teste de usabilidade do plano alimentar (RNF-15) e a revisão profissional dos casos de referência das fórmulas (gate G1) também entram aqui, com quem fez e quando.

```markdown
## Epic <nome> (#<número>, <data>)

Ambiente: <sistema>, Python <versão>, núcleo <tag>, Medvita Core <tag>, PostgreSQL <origem>, asserções na role runtime.

- `<comando>` → <resultado>.
- CI do PR <link>: <jobs e situação>.
```

## Pendências do gate G1

Itens que só uma pessoa qualificada fecha; cada um entra aqui com quem fez, quando e o resultado.

- **Fórmulas de composição corporal** (JP3, JP7, Durnin-Womersley, Faulkner, Petroski, Siri, Brozek) e **classes do SISVAN**: implementadas a partir da literatura secundária (decisão de 2026-12-01), com `checked=False`. Conferir cada coeficiente contra a publicação citada no `FormulaSpec` e acrescentar a `tests/unit/calc_cases` ao menos cinco casos da literatura e três conferidos por profissional; uma correção é uma versão nova da fórmula.
- **Fórmulas de TMB, faixas do IOM, acréscimo por trimestre e METs** (`calc/energy.py`, `calc/pregnancy.py`, `refdata/mets_v1.csv`): mesma situação das de composição corporal; conferir contra as publicações citadas.
- **DRI** (`med_nutrition/refdata/dri_v1.csv`, `calc/dri.py`): valores das tabelas-resumo do IOM e das Academias Nacionais tirados da literatura secundária; conferir cada linha contra as publicações citadas na coluna `source` (versão nova do arquivo se algo mudar).
- **Tabelas TACO e POF**: converter as planilhas oficiais e conferir a carga (as amostras dos testes são só de formato).
- **Lista do que o nutricionista pode usar** e **grupos de substituição**: revisão de um nutricionista e conferência jurídica das referências.
