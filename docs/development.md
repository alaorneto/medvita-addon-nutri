# Desenvolvimento

Como preparar o ambiente, rodar os testes e criar migrations das apps do Medvita Nutri. As regras de implementação estão no `AGENTS.md`; este guia é só o procedimento.

## Ambiente

```text
medvita-addon-nutri/      <- raiz do repositório git; não é pacote Python
  .venv/                  <- virtualenv só deste repositório, com o núcleo instalado
  var/medvita-core/       <- checkout do Medvita Core na tag MEDVITA_CORE_REF (ignorado pelo Git)
  med_foods/  med_nutrition/   <- um pacote por app
  tests/apps/nutri_reference/  <- app de referência do harness (nunca publicada)
```

O núcleo entra no virtualenv como pacote instalado, do repositório público do Skeleton na tag de uma release publicada; as quatro apps do Medvita Core entram por um checkout do repositório dele na tag de uma release. Nenhum dos dois é copiado para cá. As tags estão em `.github/workflows/ci.yml` (`SKELETON_REF`, hoje `v0.46.0`; `MEDVITA_CORE_REF`, hoje `v0.37.0`):

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/Scripts/python.exe $(python tools/install_core.py <SKELETON_REF> --dest var/wheels)
uv pip install --python .venv/Scripts/python.exe pytest==9.2.0 pytest-django==4.14.0 pytest-xdist==3.8.0 ruff==0.17.4
git clone --depth 1 --branch <MEDVITA_CORE_REF> https://github.com/alaorneto/medvita-core var/medvita-core
```

Desde a v0.21.0 o núcleo depende da biblioteca de protocolo (`skeleton-protocol`), que não está no PyPI: os dois wheels vêm da mesma release, e `tools/install_core.py` os baixa e confere contra o `SHA256SUMS` dela (`--dest` só baixa e imprime os caminhos; sem ele, instala com o `pip` do Python que o roda, como no CI).

Outro checkout do Core serve, desde que na mesma tag: aponte `MEDVITA_CORE_DIR` para ele. Para ler o código do núcleo, use o que está instalado em `.venv/Lib/site-packages/skeleton/`.

## Variáveis

`tools/devenv.py` imprime as variáveis de desenvolvimento, com os caminhos absolutos calculados, e avisa quando o checkout do Core falta ou não está na tag do CI:

```bash
eval "$(python tools/devenv.py)"
```

No PowerShell: `python tools/devenv.py --powershell | Invoke-Expression`.

| Variável | Valor |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `skeleton.testing.host.settings`: o projeto hospedeiro do núcleo, sem `config/` |
| `SKELETON_DEV_APPS` | as quatro apps do Core (`med_patients`, `med_scheduling`, `med_records`, `med_finance`), as apps daqui e a app de referência, na ordem de carga |
| `SKELETON_BUNDLED_APPS` | `calendar,ledger`: as apps first-party de que a agenda e o financeiro do Core dependem |
| `SKELETON_TEST_ALLOW_SCHEMA_RESET` | `1`: autoriza recriar o schema do banco de teste |
| `MEDVITA_CORE_DIR` | opcional: outro checkout do Core (padrão `var/medvita-core`) |
| `TEST_DATABASE_URL` | banco de teste com a role `skeleton_runtime` (asserções) |
| `TEST_MIGRATION_DATABASE_URL` | o mesmo banco com a role `skeleton_owner` (migrations) |
| `SKELETON_TEST_PG_DUMP` | opcional: caminho do `pg_dump` da mesma versão do servidor |
| `SKELETON_TEST_TEMPLATE_CACHE` | opcional: diretório do cache do template (padrão `var/test-template-cache`); `0` desliga |
| `SKELETON_TEST_SCHEMA_REUSE` | opcional: `0` recria o schema em todo teste, sem reaproveitamento |

As duas URLs têm senha: ficam no ambiente ou num `.env` na raiz, que o Git ignora e que os settings do hospedeiro leem. O script nunca as imprime. No Windows, escreva os caminhos do `.env` com barra normal (`C:/.../pg_dump.exe`): carregado pelo bash (`set -a; . ./.env`), a barra invertida some, o `pg_dump` não é achado e cada teste migra o banco do zero.

## Banco de teste

O nome do banco termina em `_skeleton_test` (qualquer outro é recusado pela fixture e pelo kit do núcleo), as migrations rodam como `skeleton_owner` e toda asserção roda como `skeleton_runtime`. Para provisionar num PostgreSQL que você administra, a partir do SQL que o núcleo distribui:

```bash
SKELETON_TEST_ADMIN_DATABASE_URL=postgres://postgres:<senha>@127.0.0.1:5432/postgres \
SKELETON_TEST_OWNER_PASSWORD=<senha do owner> SKELETON_TEST_RUNTIME_PASSWORD=<senha do runtime> \
python -m skeleton.testing.database provision --database nutri_skeleton_test
```

Para rodar em paralelo (`-n N`), provisione também um banco por worker: `nutri_gw0_skeleton_test` até `nutri_gw<N-1>_skeleton_test`. A fixture `skeleton_db` do `conftest.py` da raiz escolhe o banco do worker sozinha.

Sem PostgreSQL instalado, o script `tools/dev_postgres.py` de um clone do Skeleton (na mesma tag) sobe um servidor descartável, sem Docker, com `local_skeleton_test` e um banco por worker (`start --workers 8`); `env` mostra as URLs a copiar para o `.env`. O servidor é por checkout do Skeleton: para não dividir o banco de teste com outro repositório, copie o script e o `deploy/postgres/bootstrap.sql` da tag para uma pasta só deste repositório (por exemplo `var/pgroot/tools/` e `var/pgroot/deploy/postgres/`, ignoradas pelo Git) e rode de lá.

A fixture usa o cache do template e o reaproveitamento do schema do kit de testes do núcleo (`skeleton.testing.schema`, #84):

- **Cache do template entre execuções.** O `pg_dump` do schema migrado fica em `var/test-template-cache`. A chave cobre todos os arquivos das apps carregadas fora de uma distribuição instalada (as daqui, a de referência e as do Core em `MEDVITA_CORE_DIR`), o `conftest.py`, as versões do núcleo, das bibliotecas, do PostgreSQL e do `pg_dump`, as apps instaladas e as variáveis `SKELETON_*`. Editar só testes mantém o cache; editar uma app, daqui ou do Core, migra de novo. Sem o template no cache, um worker migra e os outros esperam por ele. `SKELETON_TEST_TEMPLATE_CACHE=0` desliga o cache e qualquer outro valor muda o diretório; no CI, o job usa um diretório vazio, e por isso migra uma vez.
- **Reaproveitamento do schema entre testes.** Antes de cada teste, o kit apaga como `skeleton_owner` as linhas que o teste anterior gravou, devolve as sequências e confere que nada mais mudou; uma mudança de estrutura, de linha semeada pelas migrations, um erro ou uma dúvida dá a recriação do schema a partir do template. `SKELETON_TEST_SCHEMA_REUSE=0` recria o schema em todo teste.

A execução termina com uma linha de quantos schemas foram migrados, lidos do cache, recriados e reaproveitados, e dos motivos de cada recriação. Sem `pg_dump`, ou com `MED_TEST_SCHEMA_TEMPLATE=0`, cada teste migra do zero.

## Comandos

Todos a partir da raiz, com o virtualenv e as variáveis carregados.

| Para | Comando |
|---|---|
| Checks do Django e do núcleo | `python -m django check --fail-level WARNING` |
| Criar migration | `python -m django makemigrations <label>`, depois `python -m django record_infrastructure <label> --write`, depois `migrations.leaves` do manifesto |
| Conferir que não falta migration | `python -m django makemigrations --check --dry-run` |
| Testes de uma app | `python -m pytest med_foods/tests -q` |
| Suíte inteira | `python -m pytest -q -n auto` |
| Orçamento de desempenho | `python -m pytest -q -m performance` (fora da suíte comum) |
| Orçamento das páginas (#68), com o relatório | `python -m pytest tests/test_page_budget.py -q -s -m performance`, sem `-n`: tempo e instruções SQL de cada página acima de 80 % do orçamento e as páginas do paciente com a suíte ligada e desligada |
| Lint | `ruff check .` e `ruff format --check .` |
| Diagnóstico da suíte e de cada app | `python -m skeleton.system.packages suite-doctor . --git-ref HEAD` (só enxerga o que está commitado) |

Se `python -m django <comando>` não achar um comando do núcleo com os settings do hospedeiro, é defeito a relatar, não a contornar copiando um `manage.py`.

## Tabelas de alimentos no ambiente

O banco nasce sem tabela de composição: a migration nunca carrega catálogo. Para navegar com dados, carregue as amostras do carregador (que **não** são dados de referência, veja `med_foods/tests/data/README.md`) ou as tabelas oficiais que vão no pacote (`med_foods/refdata/README.md`):

```bash
python -m django load_food_table taco --packaged --confirm
python -m django load_food_table pof --packaged --confirm
python -m django load_household_measures pof --packaged --confirm
```

As amostras:

```bash
python -m django load_food_groups --version v1 --confirm
python -m django load_food_table taco med_foods/tests/data/taco_sample.csv --version taco-amostra --confirm
python -m django load_food_table pof med_foods/tests/data/pof_sample.csv --version pof-amostra --confirm
python -m django load_household_measures pof med_foods/tests/data/pof_measures_sample.csv --version pof-amostra --confirm
```

Sem `--confirm`, cada comando só valida. Uma versão carregada nunca muda: outra carga com o mesmo nome e outro conteúdo é recusada.

## Testes

| Fixture (`conftest.py` da raiz) | O que entrega |
|---|---|
| `skeleton_db` | O banco isolado da seção acima, com o schema recém-migrado e as asserções na role runtime (a mesma fixture do Medvita Core) |
| `clinic` | As organizações A e B com as apps do Core, as daqui e a de referência abertas e ativas. Em cada uma: `admin` (dono), `reception`, `doctor` (CRM), `finance`, `nutrologist` (CRM), `nutritionist` (CRN) e `solo` (CRN); os grupos dos perfis do Core com as pessoas (`clinic.a.groups["professionals"]` etc.); o cadastro de pacientes, o consultório com a ficha de cada profissional (`clinic.a.professionals["nutritionist"]`), o arquivo clínico compartilhado (`clinic.a.shared_archive`, escrito pelos profissionais) e o arquivo pessoal de `solo` (`clinic.a.solo_archive`). `clinic.as_user(user, organization)` abre o contexto do ator; `clinic.new_patient(side)` e `clinic.open_chart(side, user, patient_id)` criam paciente e prontuário pelos serviços do Core |

Regras:

- Pré-requisito de outra app se cria pelo serviço público dela, nunca por `Model.objects.create` de outra app.
- Testes de leitura dividem um preparo com `subtests`. Nada de `sleep`, porta fixa, arquivo fora de `tmp_path` ou dependência de ordem: a suíte roda em paralelo.
- Toda asserção de isolamento roda na role runtime.
- `tests/support.py` monta pessoas, organizações e grupos com as funções de provisionamento que o próprio kit do núcleo usa, como o `tests/support.py` do Medvita Core. Ele não entra em pacote nenhum; código e testes das apps importam do núcleo só as superfícies públicas.
- Cada diretório de testes entra em `testpaths` do `pyproject.toml` por conta própria: o pytest descarta um caminho que fica dentro de outro da lista (`tests/apps/...` dentro de `tests`). Uma app nova acrescenta `<app>/tests`.

## Versão

Ninguém edita `version` do `suite.json` ou dos manifestos nem o `CHANGELOG.md`: a automação do `dev-workflow` escreve o mesmo número, a versão da suíte, em todos eles (`.github/dev-workflow.toml`, `[[versioning.files]]`, onde cada app entra no epic dela). O trem começa em 0.0.0; a primeira release sai 0.1.0, com o epic de integração da fase 1. Como a versão vira pacotes assinados na release: [publicação](releasing.md).

## CI

`.github/workflows/ci.yml` roda em todo PR e push na `main`:

| Job | O que faz |
|---|---|
| `lint` | `ruff check .` e `ruff format --check .` |
| `test` | PostgreSQL 16 de serviço; instala o núcleo da tag `SKELETON_REF`; faz checkout do Medvita Core na tag `MEDVITA_CORE_REF` em `var/medvita-core`; lê `SKELETON_DEV_APPS` do `tools/devenv.py`; provisiona `ci_skeleton_test` e um banco por worker; `django check --fail-level WARNING`; `makemigrations --check`; `pytest -n 4`. Em Python 3.12 e 3.14 |
| `performance` | Só os testes marcados `performance` (`pytest -m performance`), sozinhos na máquina. Sem nenhum teste marcado, termina com aviso |
| `packages` | `package suite-doctor`; `package build-suite` com chave descartável (um `.skapp` por app e o `.sksuite`); `package validate` de cada app e a recusa do mesmo pacote com um byte trocado; o índice de ensaio, conferido por `tools/check_index.py`. Só em Linux: o núcleo recusa construir e validar sem `O_NOFOLLOW` (Windows) |
| `CI` | Agregador: falha se qualquer job falhar. É o check que o ruleset da `main` exige, ao lado de "Verificação do PR" |

Uma app que precise de algo da instância (chaveiro, email, segredo da plataforma) o declara em `runtime.requirements`, com o motivo, e o agente confere antes de instalar, atualizar ou retirar. Hoje nenhuma precisa; `tests/test_instance_requirements.py` compara o manifesto com o código.

Cada app nova entra em `members.required` do `suite.json`, em `PACKAGES` do `publish.yml`, em `NUTRI_APPS` do `tools/devenv.py` e do `tests/support.py`, e em `testpaths`.

### Trocar o núcleo ou o Core

É uma mudança própria. Suba na mesma mudança: `SKELETON_REF` e `MEDVITA_CORE_REF` no `ci.yml`; a faixa `compatibility.skeleton` dos manifestos e do `suite.json` (piso na versão da tag, teto no minor seguinte) e as faixas `io.medvita.*` das dependências do Core, inclusive a de `io.medvita.core` no `suite.json`; os links fixados na tag (`AGENTS.md` da raiz, `docs/architecture.md`, `docs/releasing.md` e `docs/service-api.md` de cada app); e o checkout local (`git -C var/medvita-core fetch --depth 1 origin tag <ref> && git -C var/medvita-core checkout <ref>`).

## PRs empilhados

Um PR por epic. Enquanto o epic anterior não está na `main`, a base do PR é a branch dele. O GitHub só fecha as issues citadas com `Closes` quando o PR entra na branch padrão: mescle a pilha de baixo para cima, apagando a branch de cada PR depois do merge (o GitHub muda a base do seguinte para a `main`).
