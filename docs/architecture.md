# Arquitetura

Medvita Nutri é uma [suíte do núcleo](https://github.com/alaorneto/skeleton/blob/v0.45.0/docs/concepts.md#suíte-de-apps), `io.medvita.nutri`, com duas apps do Skeleton num só trem de versão. O `suite.json` da raiz lista as duas como membros obrigatórios: a suíte é instalada, atualizada, contratada e ativada inteira, por organização, e uma app sozinha é recusada. Cada app continua sendo um `.skapp` assinado; o `.sksuite`, também assinado, fixa o digest de cada uma ([publicação](releasing.md)). O detalhe de cada decisão está no [plano de implantação](plano-de-implantacao.md); este arquivo é o resumo que vale para o código.

## Lugar no Medvita

```text
Medvita Nutri      (suíte de especialidade: este repositório)
        ▲
Medvita Business   (fiscal, assinatura, mensagens, portal, clínica) ← nenhuma dependência: o Nutri contribui nos encaixes do portal
        ▲
Medvita Core       (pacientes, agenda, prontuário, financeiro)      ← dependência obrigatória
        ▲
Skeleton           (núcleo)
```

A seta aponta para quem se instala por cima. O Skeleton não tem dependência opcional entre apps: tudo em `dependencies` é obrigatório. Por isso as apps daqui dependem só do Medvita Core, e a suíte declara a dependência da suíte `io.medvita.core`. O que o Business acrescenta (assinatura ICP-Brasil, envio por WhatsApp) chega sem dependência, porque o documento que o Nutri emite é um documento do prontuário. O que aparece nas telas de outro pacote entra por encaixe de interface do núcleo: sem o pacote, a contribuição fica pendente, inerte.

No trilho do Medvita (**sistema de design v6**, `medvita-core/DESIGN.md`, prancha `E0` e tela `C15`), os aplicativos são agrupados por assunto — nunca por suíte: as apps do Nutri entram em **Atendimento** quando a suíte é contratada e não aparecem no menu quando não é (planos e suítes ficam em **Configurações › Plano e aplicativos**).

## Apps

| Pacote e label | `app_id` | Nome exibido | Depende de |
|---|---|---|---|
| `med_foods` | `io.medvita.foods` | Alimentos | Pacientes (só para o passo de configuração) |
| `med_nutrition` | `io.medvita.nutrition` | Nutrição clínica | Pacientes, Agenda médica, Prontuário (com os exames) e Alimentos |

Comum aos manifestos, como no Medvita Core: `manifest_version: 2`, `kind: "app"`, `publisher: "katua-tech"`, `compatibility.skeleton` na faixa da tag do núcleo instalada, `lifecycle` com `data_retention: "retain"`, `maintenance` e `backup`, `runtime.documentation_root: "docs"` e `runtime.service_api` declarado. As faixas de dependência apontam para a linha minor do Medvita Core instalada.

`med_foods` não é clínica: não guarda dado de paciente, e outra app pode usar a base de alimentos pelo `service_api` sem tocar no conteúdo clínico. Exames laboratoriais são do Medvita Core (`med_records`); o Nutri só consome o serviço deles e registra a regra de conselho.

## Dependências e integração

```text
Medvita Core:   med_patients ◄── med_scheduling ◄── med_records (com os exames)
                     ▲                ▲                  ▲
                     │                │                  │
Medvita Nutri:       └──── med_foods ◄┴── med_nutrition ─┘
```

A seta aponta para quem se depende. No sentido da seta: `service_api`. No sentido contrário: eventos de domínio, registries e encaixes de interface.

## Árvore do repositório

```text
medvita-addon-nutri/         <- raiz do repositório git; não é pacote Python
  suite.json  icon.svg       <- manifesto e ícone da suíte (vão só no .sksuite)
  AGENTS.md  LICENSE  README.md  pyproject.toml  conftest.py  CHANGELOG.md (automação)
  .github/                   <- dev-workflow, CI, modelos de issue e PR
  .claude/skills/dev-workflow/
  docs/                      <- documentação do pacote e o plano
  tools/                     <- scripts de desenvolvimento (nunca empacotados)
  tests/                     <- harness, app de referência (tests/apps/nutri_reference) e cenários entre apps
  med_foods/  med_nutrition/ <- uma app por diretório, no formato das apps do Medvita Core
```

Cada app tem `.gitattributes` com `AGENTS.md export-ignore` e `tests/ export-ignore`; `docs/` vai no pacote (é o `documentation_root`). O `docs/` da raiz é o da suíte e vai no `.sksuite`.

## Modelo de acesso

Cada app tem **um** contêiner por organização (`SecuredRecord` exposto): `FoodLibrary` em `med_foods`, `NutritionWorkspace` em `med_nutrition`. Ele diz *quem usa o módulo*; o arquivo clínico do prontuário diz *de quais pacientes*. Como uma tabela derivada só deriva de contêiner da mesma app, o dado clínico do Nutri não deriva do arquivo clínico do Core. Ler ou escrever conteúdo clínico exige as duas coisas (**acesso em conjunção**):

1. a ação no contêiner do Nutri, pelos serviços de acesso do núcleo;
2. a leitura do prontuário daquele paciente (`RecordsService().chart`), e `ChartInfo.writable` para escrever.

A segunda condição só restringe; se um lado nega, a resposta é negar, sem espelhar concessões. Consequências:

- Toda linha clínica tem quatro referências imutáveis: `workspace` (o `access_parent`), `chart`, `archive` e `patient` (FKs `PROTECT` para as tabelas do Core, só integridade, nunca caminho de leitura).
- Consulta de um paciente: lê o prontuário pelo serviço do Core, depois filtra pelo `chart` dentro do queryset autorizado do contêiner. Consulta transversal: filtra pelos arquivos legíveis (`RecordsService().archives`).
- Tudo passa pelo helper `policies.clinical_queryset` de cada app; tabelas derivadas nunca entram no gateway genérico, OpenAPI, CSV, busca global nem fluxos.
- A recepção não recebe concessão nos contêineres clínicos; num consultório com arquivo por profissional, a separação do arquivo vale para o Nutri.
- `med_foods` não tem dado de paciente: o contêiner basta.

## Perfis de acesso

Os perfis declarados pelas apps viram, em cada organização, um papel e um grupo geridos pelo núcleo. O Nutri declara Nutricionista e Nutrólogo e contribui para Profissional de saúde e Médico do Core com as tabelas dele; o administrador só põe e tira pessoas dos grupos. Perfil nunca dá capacidade, e o que a pessoa prescreve vem do conselho na ficha do profissional (CRM ou CRN ativo), não do perfil.

## Encaixes de interface

O Nutri contribui nas telas do Core pelos encaixes declarados lá (cabeçalho e avisos do paciente, abas, resumo, faixa clínica do prontuário, ações da consulta e do atendimento, painéis do documento), sempre por nome (`skeleton.system.slots.contribute`). A lista está em [`extension-points.md`](extension-points.md). Contribuição para encaixe de pacote que a clínica não tem (portal do Business) fica inerte.
