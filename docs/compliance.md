# Conformidade

> Este documento não é parecer jurídico nem promessa de certificação. Confira o texto oficial das normas antes de afirmar conformidade.

O que o Medvita Nutri faz, e o que fica com o núcleo, o Medvita Core, o Pro, o Business ou o deployment, em relação aos requisitos não funcionais do [documento de requisitos](plano-de-implantacao.md) (seção 5 do plano). Cada epic atualiza a linha do que entregou e registra a prova em [`testing-evidence.md`](testing-evidence.md).

## Normas de referência

| Norma | Assunto |
|---|---|
| Lei 13.709/2018 (LGPD) | Tratamento de dados pessoais e de dados pessoais sensíveis (saúde) |
| Manual de Certificação SBIS-CFM, NGS2 | Segurança de sistemas de registro eletrônico em saúde |
| Lei 13.787/2018 | Digitalização e guarda do prontuário (20 anos a partir do último registro) |
| MP 2.200-2/2001 (ICP-Brasil) | Assinatura digital com validade jurídica |
| Lei 8.234/1991; Resoluções CFN 656/2020 e 306/2003 | Atribuições do nutricionista (prescrição dietética, de suplementos e pedido de exames) — base informativa da lista que a organização seleciona |
| Resolução CFM 2.299/2021 | Prontuário eletrônico (regras do Medvita Core, que valem para o conteúdo do Nutri registrado no prontuário) |

## Quem cobre cada requisito

| ID | Requisito | Onde | O que o Nutri faz |
|---|---|---|---|
| RNF-01 | SBIS-CFM NGS2 (certificação na fase 2) | Skeleton + Core + Pro + Nutri | Auditoria de escrita por trigger (núcleo), trilha de leitura do prontuário (Core), selo e assinatura ICP (Core e Pro). O Nutri grava a leitura do próprio conteúdo clínico na trilha do prontuário (`RecordsService.record_read`) e mantém aqui o checklist do pacote |
| RNF-02 | Assinatura ICP-Brasil em evolução, prescrição e atestado | Pro (`med_signature`) | O Nutri emite plano e prescrição como documento do prontuário ou seção de atendimento, assináveis pelo Pro sem código no Nutri |
| RNF-03 | Guarda de 20 anos | Core + Nutri | Guarda de retenção registrada no Core com o último registro do Nutri; nada apagado fisicamente |
| RNF-04 | LGPD: consentimento, finalidade, DPO, direitos do titular | Core + Skeleton + Nutri | `personal_fields`/`sensitive_fields` em toda tabela; provedor do relatório do titular; finalidade de consentimento para o envio do plano; nada pessoal em evento. DPO é dado da organização, fora do código |
| RNF-05 | TLS e AES-256 com KMS | Deployment | Responsabilidade de quem implanta (guia de implantação do Core e do núcleo) |
| RNF-06 | MFA obrigatório para profissionais; sessão expira | Skeleton | A organização liga "exigir MFA de todos os membros"; o passo de configuração do Nutri mostra se está ligado |
| RNF-07 | Auditoria imutável de quem leu, criou ou alterou, com IP | Skeleton (escrita) + Core (leitura) | Escrita pela auditoria do núcleo; leitura pela trilha do prontuário. O IP na trilha é pendência do Core (L-02 do plano) |
| RNF-08 | Pentest anual e análise de vulnerabilidades | Processo | O CI roda `ruff` com as regras `S` e o Dependabot; pentest é do operador |
| RNF-09 | Disponibilidade de 99,5% | Deployment | Fora do código |
| RNF-10 | Backup diário, RPO 24 h, RTO 4 h | Deployment (com `docs/backup-recovery.md` do núcleo) | Os manifestos declaram `lifecycle.backup: true` |
| RNF-11 | Data center no Brasil | Deployment | Fora do código |
| RNF-12 | Recalcular o plano em menos de 300 ms | Nutri | Cálculo em memória sobre vetores de nutrientes fotografados; teste de orçamento no job `performance` do CI |
| RNF-13 | Navegadores atuais; iOS 16+ e Android 10+ | Nutri (web) / app móvel | Páginas SSR do núcleo; app móvel fora deste repositório (decisão D-01) |
| RNF-14 | Offline | App móvel | Fora deste repositório (D-01); o plano publicado tem versão de impressão |
| RNF-15 | Plano de 6 refeições em 10 min | Nutri | Editor com atalhos, busca por prefixo, cópia de refeição e modelos; teste de usabilidade registrado nas evidências |
| RNF-16 | WCAG 2.1 AA | Nutri | Componentes do núcleo; gráficos sempre com tabela alternativa |
| RNF-17 | Exportar o prontuário em PDF e FHIR | Business (`med_interop`) + Nutri | O Nutri oferece o próprio conteúdo ao relatório do titular e, quando o Business tiver o registry FHIR, um mapeamento (L-06) |

Responsabilidade do deployment, fora do código: RNF-05, RNF-09, RNF-10 e RNF-11.

## Dados pessoais e de saúde

As regras são as do Medvita Core ([conformidade do Core](https://github.com/alaorneto/medvita-core/blob/v0.4.0/docs/compliance.md)) e valem integralmente para as apps daqui:

- Dado pessoal em `TableSpec.personal_fields`; conteúdo clínico (medidas, avaliações, inquéritos, planos, prescrições, restrições, orientação ao paciente, notas internas) em `sensitive_fields`.
- Payload de evento, snapshot de notificação, log, URL, título de página e nome de arquivo nunca levam dado pessoal nem de saúde: levam `sysid`, código comercial e situação.
- Nada é apagado fisicamente.
- O paciente só vê o que foi publicado (RN-15): notas internas nunca saem para o portal.

## Checklist NGS2 do pacote

Preenchido pelo epic de integração da fase 1, com a prova de cada item nas evidências. Nenhum item está declarado como atendido antes disso.
