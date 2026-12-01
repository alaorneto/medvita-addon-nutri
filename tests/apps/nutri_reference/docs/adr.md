# Decisões: Referência do Nutri

## ADR-001: app sem modelo

## Context

O harness precisa de uma app daqui carregada junto das apps do Medvita Core, como as apps do Nutri serão.

## Decision

A app de referência não tem tabela: delega tudo aos serviços do Core. Assim ela não carrega migration nem infraestrutura de registro e prova só o que interessa ao harness (carga das apps, contexto do ator, serviços entre apps).

## Consequences

O contrato de tabela (derivadas, selo, auditoria) é provado pelas apps de verdade, nos epics delas.
