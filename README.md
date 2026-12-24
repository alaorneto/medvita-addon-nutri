# Medvita Nutri

[![CI](https://github.com/alaorneto/medvita-addon-nutri/actions/workflows/ci.yml/badge.svg)](https://github.com/alaorneto/medvita-addon-nutri/actions/workflows/ci.yml)

Medvita Nutri é a suíte de nutrologia e nutrição clínica do Medvita, sobre o [Skeleton](https://github.com/alaorneto/skeleton). Ela se instala por cima do [Medvita Core](https://github.com/alaorneto/medvita-core) e se pluga nele pelos pontos de extensão, sem mudar as telas de lá. As apps formam a suíte `io.medvita.nutri` ([`suite.json`](suite.json)), publicada assinada (`.sksuite`, com um `.skapp` por app) e instalada, contratada e ativada inteira.

## Apps

Cada app nasce no epic dela (veja as issues `epic` e o [plano de implantação](docs/plano-de-implantacao.md)). As releases saem assinadas pelo publicador `katua-tech` ([releases](https://github.com/alaorneto/medvita-addon-nutri/releases)). As tabelas oficiais TACO e POF 2008–2009 vão no pacote de `med_foods`, e depois de instalar basta carregá-las (`load_food_table <taco|pof> --packaged --confirm`, [origem e citação](med_foods/refdata/README.md)).

| Pacote e label | `app_id` | Nome exibido | Para quê |
|---|---|---|---|
| `med_foods` | `io.medvita.foods` | Alimentos | Tabelas de composição (TACO e POF/IBGE), medidas caseiras, grupos de substituição e alimentos da clínica; o cálculo de nutrientes de uma lista de itens. Implementada ([especificação](med_foods/docs/spec.md)) |
| `med_nutrition` | `io.medvita.nutrition` | Nutrição clínica | Avaliação antropométrica com as curvas da OMS, gasto energético, gestação, inquérito alimentar com a DRI, plano alimentar com substituições e alertas, prescrição de suplementos por conselho, escopo dos pedidos de exame e documentos do prontuário. Fase 1 implementada ([especificação](med_nutrition/docs/spec.md)); a publicação ao paciente é da fase 2 |

O núcleo e as apps do Medvita Core não são copiados para cá: entram no ambiente como dependências instaladas (o núcleo pelo pacote, o Core por um checkout na tag da release).

## Como desenvolver

As regras para agentes e desenvolvedores estão no [`AGENTS.md`](AGENTS.md); a arquitetura em [`docs/architecture.md`](docs/architecture.md); o ambiente, os testes e o CI em [`docs/development.md`](docs/development.md). O que cada camada da suíte garante em conformidade (LGPD, NGS2, guarda) está em [`docs/compliance.md`](docs/compliance.md), e o que as apps daqui oferecem a outras em [`docs/extension-points.md`](docs/extension-points.md).

## Licença

Software proprietário da Katuá Tech. Todos os direitos reservados; veja `LICENSE`.
