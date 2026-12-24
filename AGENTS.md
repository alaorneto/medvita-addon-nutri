# Instruções para agentes: Medvita Nutri

## Contrato do núcleo e da suíte

Valem integralmente aqui, e não são repetidos:

- o `AGENTS.md` do Skeleton, na tag da release do núcleo instalada (`SKELETON_REF` em `.github/workflows/ci.yml`): <https://github.com/alaorneto/skeleton/blob/v0.45.0/AGENTS.md>;
- o `AGENTS.md` do Medvita Core, na tag da release instalada (`MEDVITA_CORE_REF` em `.github/workflows/ci.yml`): <https://github.com/alaorneto/medvita-core/blob/v0.36.0/AGENTS.md>. As regras da suíte (camadas de uma app, acesso por contêiner, relações entre apps, dinheiro, datas, texto visível, interface, dados pessoais e de saúde, retenção, testes) são as de lá.

Em divergência, vale o do núcleo; depois, o do Medvita Core. Este arquivo guarda só o que é próprio do Medvita Nutri. As referências sobem junto com as tags, na mesma mudança (`docs/development.md`).

## Ordem de leitura

1. `README.md` e este arquivo.
2. `docs/architecture.md` e o [plano de implantação](docs/plano-de-implantacao.md), principalmente as seções 7 a 13, 21 e 22.
3. Os `AGENTS.md` acima e o `docs/extension-points.md` do Medvita Core, que diz por onde uma app se pluga.
4. `docs/development.md` antes de rodar qualquer comando; `docs/compliance.md` e `docs/extension-points.md` daqui.
5. O `AGENTS.md` e a `docs/spec.md` da app em que vai trabalhar, quando ela existir.

## Fronteiras do repositório

- A raiz não é pacote Python. Cada app é um diretório com o nome do pacote (`med_<nome>`) e o `manifest.json` na raiz dele; `app_id` `io.medvita.<nome>`, `publisher` `katua-tech`. Cada app tem o próprio `AGENTS.md`, criado no epic dela, que aponta para este.
- As apps daqui dependem só das apps do Medvita Core e, entre si, no sentido `med_foods` ← `med_nutrition` (`docs/architecture.md`). Nunca de uma app do Medvita Business: o que depende dela entra por encaixe de interface e fica pendente sem ela.
- Uma app só importa de outra o `service_api` dela. O sentido contrário é feito por eventos de domínio do núcleo, pelos registries exportados no `service_api` e pelos encaixes de interface.
- Quando falta um ponto de extensão no Medvita Core (ou no núcleo), a mudança é uma issue lá; nunca se contorna lendo modelo de outra app nem sobrescrevendo template.
- `tests/` da raiz guarda o harness, a app de referência (`tests/apps/nutri_reference`) e os cenários que cruzam apps; `tools/` guarda scripts de desenvolvimento, que nunca entram num pacote.

## A suíte

As apps formam uma [suíte do núcleo](https://github.com/alaorneto/skeleton/blob/v0.45.0/docs/concepts.md#suíte-de-apps), `io.medvita.nutri`: o `suite.json` da raiz (`kind: "suite"`) e `"suite": "io.medvita.nutri"` no manifesto de cada app. Ela é instalada, atualizada, disponibilizada, contratada e ativada inteira, e publicada com o pacote assinado `.sksuite` ([publicação](docs/releasing.md)).

- **Todas as apps são membros obrigatórios.** Uma app nova entra em `members.required` do `suite.json` e declara `suite` no manifesto, no epic dela. Um membro opcional é decisão do dono, e nenhum obrigatório depende dele.
- **Uma versão para todas.** O `suite.json` e os manifestos têm sempre a mesma `version`, escrita só pela automação de versão.
- **Mesmo publicador e mesma faixa.** Toda app tem o `publisher` da suíte (`katua-tech`) e uma `compatibility` que cobre a do `suite.json`. A suíte depende da suíte do Medvita Core (`io.medvita.core`), na faixa da tag instalada.
- **Integração só pela API de serviços**, com a dependência declarada no manifesto: estar na mesma suíte não abre modelo, serviço interno nem template de outra app.
- **A suíte não aparece para quem atende:** o menu e as telas seguem o assunto, sem grupo nem selo de suíte (abaixo).
- **Antes de commitar e de publicar**, os testes de todas as apps e `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` passam (`docs/development.md`).

## Regras próprias do Nutri

### Acesso em conjunção

O dado clínico do Nutri não pode derivar do arquivo clínico do prontuário (uma tabela derivada só deriva de contêiner da mesma app). A regra adotada (seção 7 do plano) exige, em toda leitura e escrita de conteúdo clínico, **as duas** condições:

1. a ação no contêiner da app (`NutritionWorkspace`), por `authorized_queryset`, `require_record_action` ou `require_parent_action`;
2. a leitura (ou a escrita, `ChartInfo.writable`) do prontuário daquele paciente, pelo `RecordsService` do Core.

Todo queryset clínico passa pelo helper único `policies.clinical_queryset` da app (e a criação por `policies.require_clinical_create`). `authorized_queryset(` sobre tabela clínica fora de `policies.py` é proibido, e um teste com `ast` reprova. A segunda condição só restringe: se um lado nega, a resposta é negar.

### Motor de cálculo

- `med_nutrition/calc/` e `med_foods/compute.py` são puros: recebem valores, devolvem DTO congelado; sem ORM, Django, relógio nem rede. Testes sem banco.
- Números em `decimal.Decimal` com contexto fixo, arredondados só na saída; nunca `float` em valor gravado.
- Toda fórmula é um `FormulaSpec(code, version, ...)` registrado. Uma versão publicada nunca muda: correção é versão nova. A impressão digital do código de cada versão publicada fica em `tests/formula_fingerprints.json`, que só ganha linhas.
- Cada fórmula tem casos de referência com a origem de cada linha (publicação original ou calculadora validada, e casos conferidos por profissional). Coeficiente nunca é digitado de memória: a fonte primária vai anexada ao PR.

### Dados de referência

Tabelas de alimentos, curvas da OMS, DRI, METs e catálogos chegam só por comando de carga versionado (`management/commands/`, `command_context`) ou por arquivo do pacote em `refdata/` com README de origem (URL oficial, citação, SHA-256 quando o arquivo é lido em memória). Versão nova cria linhas novas; nada carregado é alterado.

### O que o nutricionista pode prescrever

Vem da seleção feita na organização por um nutricionista com conselho ativo e acesso de administração, a partir da lista pré-preenchida do pacote (seção 22.5 do plano), nunca de código. Sem seleção, nada fica liberado (falha fechada). O conselho vem da ficha do profissional na agenda, nunca do perfil de acesso. A regra é conferida no serviço, não só na tela.

### Telas de outros pacotes e interface (v6)

O Nutri segue o sistema de design **v6** (Base Skeleton + Extensão Medvita em `medvita-core/DESIGN.md`; issue #72):

- **Trilho por assunto (`LEIA-ME.md`, `E0`, `C15`):** as apps do Nutri tratam dado clínico do paciente e entram no grupo **Atendimento** do menu lateral (nunca num grupo de suíte). Quando a suíte não é contratada, não aparecem no menu; a visão de planos e suítes fica em **Configurações › Plano e aplicativos**.
- **Encaixes de interface:** o Nutri aparece nas telas do Core (e, quando existirem, do Business) só pelos encaixes de interface do núcleo (`skeleton.system.slots`), por nome, em cartões padrão **sem selo de suíte**. Nunca sobrescreve template de outra app nem do núcleo.
- **Estados e componentes:** toda situação usa `status_badge` e `marker` nos cinco tons fixos da base (nunca `<span class="badge">` manual), e toda tabela segue o padrão da base (`table-scroll table-stack`, `empty-row.html` com próximo passo).

### Orçamento de tempo das páginas

`tests/test_page_budget.py` (#68) mede as páginas do paciente e as telas do Nutri com a suíte ativa, contra o orçamento de 300 ms do núcleo. Uma rota acima dele, ou a menos de 15 % dele, só passa se estiver em `KNOWN_OVER`, com a issue que a traz de volta. A lista só diminui: uma rota sai com a mudança que a deixa rápida, e nenhuma entra sem issue.

## Rastreabilidade

O fluxo deste repositório é o skill `dev-workflow` (`.claude/skills/dev-workflow/`, configurado em
`.github/dev-workflow.toml`). Carregue o skill e siga-o (no Claude Code, pela ferramenta Skill; em
outro agente ou à mão, lendo `.claude/skills/dev-workflow/SKILL.md`) sempre que:

- entrar no modo de planejamento ou escrever um plano: ele termina com a seção "Itens do GitHub";
- um plano for aceito: as issues e o epic são criados antes de qualquer edição;
- for começar, sem plano, qualquer mudança em arquivo versionado (código, testes, documentação, CI,
  dependências);
- for criar ou atualizar uma issue ou um epic, criar branch, commitar ou abrir PR;
- for decidir se um PR publica versão e com que nível, ou mexer em release, changelog ou tag;
- for fechar uma issue.

Perguntas e investigações sem mudança de arquivo não precisam do skill. Valem sempre, mesmo sem ele:
nenhuma mudança versionada sem issue; nunca `--no-verify`; ninguém edita a versão nem o changelog à mão.

Próprio deste repositório:

- Issues e PRs têm a seção "Segurança e contrato do AGENTS.md"; o label `security` marca impacto em isolamento, autorização, dados de saúde, auditoria ou segredos.
- As apps daqui andam num só trem de versão, a versão da suíte: a automação escreve o mesmo número no `suite.json` e em todos os manifestos (cada app nova entra em `[[versioning.files]]` no epic dela). Ninguém edita `version` nem o changelog.
- Um PR por epic; cada epic parte da branch do anterior enquanto o anterior não está na `main`. A primeira release (0.1.0) sai com o epic de integração da fase 1.

## Proibido

- Copiar código do núcleo ou do Medvita Core para o repositório, ou importar módulo deles fora das superfícies públicas.
- Abrir `system_context` num serviço de app, usar SQL cru ou relação reversa sem filtro.
- Excluir fisicamente qualquer registro.
- Acrescentar biblioteca de terceiros sem issue própria.
- Pôr dado pessoal ou de saúde em payload de evento, log, URL, título de página ou nome de arquivo.
