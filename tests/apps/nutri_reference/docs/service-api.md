# API de serviços: Referência do Nutri

## Visão geral

`ReferenceService` cria paciente, abre prontuário e lê o conselho do ator, sempre pelos serviços do Medvita Core.

## Dependência

`app_id`: `io.medvita.nutri_reference`. Só para os testes; nenhuma app depende dela.

## Serviços

### `ReferenceService`

`register_patient`, `open_chart` e `my_council`; as docstrings trazem autorização, erros e efeitos. A autorização é sempre a do serviço do Core chamado: a app não concede nada.

## DTOs

`CouncilInfo`: `professional_id`, `council`, `council_number`, `council_state`.

## Eventos publicados

Nenhum.

## Histórico de versões
| Versão | Mudança |
|---|---|
| 0.1.0 | Primeira versão |
