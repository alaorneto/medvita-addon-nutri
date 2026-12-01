# API de serviços: Nutrição clínica (`med_nutrition`)

## Visão geral

`NutritionService` dá a outras apps (o portal do Business, os lembretes do Pro, os indicadores) o espaço da nutrição clínica, o perfil nutricional do paciente e o escopo do que o ator pode prescrever. Todo método clínico exige o espaço **e** o prontuário legível (ou alterável), lido pelo serviço do Medvita Core.

## Dependência

`app_id`: `io.medvita.nutrition`. Declare em `dependencies` a faixa da linha minor instalada (`">=0.1.0,<0.2.0"` a partir da primeira release) e importe só `applications.med_nutrition.service_api`. O contrato geral é o do núcleo: <https://github.com/alaorneto/skeleton/blob/v0.15.0/docs/service-api.md>.

## Serviços

### `NutritionService`

| Método | O que faz |
|---|---|
| `setup(*, actor, member_group_ids=(), idempotency_key)` | Cria o espaço único e o compartilha com os grupos (capacidade `access.manage`); `Conflict("already_set_up")` com outra chave |
| `workspace(*, actor)`, `is_set_up(*, actor)` | O espaço, com `writable`; sim ou não para a lista de configuração |
| `profile(*, actor, chart_id)` | O perfil nutricional do prontuário, ou `None` |
| `update_profile(*, actor, chart_id, data, expected_revision=None)` | Cria (`None`) ou altera com CAS; `Forbidden("chart_read_only")` para prontuário só legível |
| `my_scope(*, actor)` | O `CouncilScope` do ator: CRM ativo tudo, CRN ativo a seleção, o resto nada |
| `can_configure_scope(*, actor)` | `apps.manage` **e** CRN ativo **e** espaço alterável |
| `scope_items(*, actor)`, `scope_version(*, actor)` | A lista corrente com o que está liberado; o estado da seleção (`token`, contagem, quem decidiu e quando) |
| `set_scope(*, actor, enabled, expected_token, note="")` | Troca a seleção inteira, com CAS pelo `token` |
| `create_templates(*, actor, archive_id=None, idempotency_key)` | Modelos de atendimento de nutrologia e nutrição no arquivo clínico, pelo serviço do prontuário |

As docstrings trazem autorização, erros e efeitos de cada método.

## DTOs

| DTO | Campos |
|---|---|
| `WorkspaceInfo` | `sysid`, `name`, `is_default`, `revision`, `writable` |
| `ProfileInput` | `dietary_pattern`, `restrictions` (códigos), `intolerances`, `preferences`, `goal` |
| `ProfileInfo` | `sysid`, `chart_id`, `patient_id`, `dietary_pattern`, `restrictions`, `intolerances`, `preferences`, `goal`, `last_entry_at`, `revision` |
| `CouncilScope` | `council`, `council_label`, `active`, `allowed` (pares tipo, códigos; `None` = todos), `injectables`; `codes(kind)`, `allows(kind, code)`, `empty` |
| `ScopeItemInfo` | `kind`, `code`, `label`, `group`, `reference`, `enabled` |
| `ScopeVersion` | `token`, `enabled_count`, `decided_by_council_label`, `decided_at` |

## Eventos publicados

Nenhum ainda. A avaliação, o plano e a prescrição publicam os deles nos epics seguintes (`docs/extension-points.md` da raiz).

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
