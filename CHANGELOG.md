# Changelog

Todas as mudanças publicadas deste projeto. Este arquivo é escrito pela automação de release; não edite as seções de versão à mão.

## [0.9.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.8.0...v0.9.0) — 2026-12-26

### ⚠ Mudanças incompatíveis

- **suite:** check that the apps need nothing from the instance (PR [#121](https://github.com/alaorneto/medvita-addon-nutri/pull/121)) — `!` em e3cc8a2: check that the apps need nothing from the instance; BREAKING CHANGE em e3cc8a2: Upgrade Skeleton to 0.46.x and the Medvita Core to 0.37.x together with these apps.; `!` em título do PR: check that the apps need nothing from the instance; label `breaking-change`; a suíte passa a exigir o Skeleton >=0.46.0,<0.47.0 e o Medvita Core >=0.37.0,<0.38.0; o serviço das apps não muda

### Funcionalidades

- Declarar o que as apps exigem da instância e subir para o Skeleton v0.46.0 ([#120](https://github.com/alaorneto/medvita-addon-nutri/issues/120)) — PR [#121](https://github.com/alaorneto/medvita-addon-nutri/pull/121)

## [0.8.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.7.0...v0.8.0) — 2026-12-24

### ⚠ Mudanças incompatíveis

- **deps:** move to Skeleton v0.45.0 and the Medvita Core v0.36.0 (PR [#119](https://github.com/alaorneto/medvita-addon-nutri/pull/119)) — `!` em ddd4627: move to Skeleton v0.45.0 and the Medvita Core v0.36.0; BREAKING CHANGE em ddd4627: Upgrade Skeleton to 0.45.x and the Medvita Core to 0.36.x together with these apps.; `!` em título do PR: move to Skeleton v0.45.0 and the Medvita Core v0.36.0; label `breaking-change`

### Manutenção

- Subir para o Skeleton v0.45.0 e o Medvita Core v0.36.0 ([#118](https://github.com/alaorneto/medvita-addon-nutri/issues/118)) — PR [#119](https://github.com/alaorneto/medvita-addon-nutri/pull/119)

## [0.7.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.6.0...v0.7.0) — 2026-12-24

### ⚠ Mudanças incompatíveis

- **suite:** tratar as apps do Nutri como a suíte io.medvita.nutri (PR [#117](https://github.com/alaorneto/medvita-addon-nutri/pull/117)) — `!` em f5d29bd: make the Nutri apps the core suite io.medvita.nutri; BREAKING CHANGE em f5d29bd: med_foods and med_nutrition can no longer be offered,; `!` em título do PR: tratar as apps do Nutri como a suíte io.medvita.nutri; label `breaking-change`; med_foods e med_nutrition viram membros obrigatórios da suíte io.medvita.nutri: uma app sozinha não é mais instalada, disponibilizada nem ativada, e os .skapp mudam de nome

### Melhorias

- Tratar as apps do Medvita Nutri como uma suíte do núcleo ([#116](https://github.com/alaorneto/medvita-addon-nutri/issues/116)) — PR [#117](https://github.com/alaorneto/medvita-addon-nutri/pull/117)

## [0.6.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.5.0...v0.6.0) — 2026-12-23

### ⚠ Mudanças incompatíveis

- **deps:** move to the Medvita Core v0.34.0 (PR [#115](https://github.com/alaorneto/medvita-addon-nutri/pull/115)) — `!` em f5291e0: move to the Medvita Core v0.34.0; BREAKING CHANGE em f5291e0: the apps now require the Medvita Core 0.34 and no longer; `!` em título do PR: move to the Medvita Core v0.34.0; label `breaking-change`; O Medvita Nutri passa a exigir o Medvita Core 0.34 e deixa de instalar ao lado do 0.33. Atualize os dois juntos.

### Melhorias

- Dar folga à aba Nutrição do paciente no limite de tempo ([#112](https://github.com/alaorneto/medvita-addon-nutri/issues/112)) — PR [#113](https://github.com/alaorneto/medvita-addon-nutri/pull/113)

### Manutenção

- Subir o Medvita Nutri para o Medvita Core v0.34.0 ([#114](https://github.com/alaorneto/medvita-addon-nutri/issues/114)) — PR [#115](https://github.com/alaorneto/medvita-addon-nutri/pull/115)

## [0.5.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.4.0...v0.5.0) — 2026-12-23

### ⚠ Mudanças incompatíveis

- **deps:** run on the Medvita Core v0.33.1 (PR [#111](https://github.com/alaorneto/medvita-addon-nutri/pull/111)) — `!` em título do PR: run on the Medvita Core v0.33.1; label `breaking-change`; O add-on passa a exigir o Medvita Core 0.33.1 e deixa de instalar ao lado do 0.32; o código das apps não muda.

### Manutenção

- Subir o add-on para o Medvita Core v0.33.1 ([#110](https://github.com/alaorneto/medvita-addon-nutri/issues/110)) — PR [#111](https://github.com/alaorneto/medvita-addon-nutri/pull/111)

## [0.4.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.3.0...v0.4.0) — 2026-12-23

### ⚠ Mudanças incompatíveis

- **nutrition:** show the evolution, build the meal plan with allergies in sight and open it in the portal (PR [#109](https://github.com/alaorneto/medvita-addon-nutri/pull/109)) — `!` em 4ed6f39: move to Skeleton v0.42.0 and Medvita Core v0.31.0; BREAKING CHANGE em 4ed6f39: Upgrade Skeleton to 0.42.x and the Medvita Core to 0.31.x together with the add-on.; `!` em 16a8379: move to Skeleton v0.43.0; BREAKING CHANGE em 16a8379: Upgrade Skeleton to 0.43.x together with these apps.; `!` em título do PR: show the evolution, build the meal plan with allergies in sight and open it in the portal; label `breaking-change`; O add-on passa a exigir o Medvita Core 0.32 e o Skeleton 0.43 e deixa de instalar com as versões anteriores; a API de serviços só ganha métodos e parâmetros opcionais.

### Melhorias

- Mostrar a evolução do paciente e avaliar com a medida anterior ao lado ([#104](https://github.com/alaorneto/medvita-addon-nutri/issues/104)) — PR [#109](https://github.com/alaorneto/medvita-addon-nutri/pull/109)
- Montar e entregar o plano alimentar com alergias e intolerâncias à vista ([#105](https://github.com/alaorneto/medvita-addon-nutri/issues/105)) — PR [#109](https://github.com/alaorneto/medvita-addon-nutri/pull/109)

### Manutenção

- Subir o add-on para o núcleo e o Medvita Core da revisão por perfil ([#103](https://github.com/alaorneto/medvita-addon-nutri/issues/103)) — PR [#109](https://github.com/alaorneto/medvita-addon-nutri/pull/109)

## [0.3.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.2.0...v0.3.0) — 2026-12-22

### ⚠ Mudanças incompatíveis

- **deps:** run on the core v0.41.0 and the Medvita Core v0.31.0 (PR [#108](https://github.com/alaorneto/medvita-addon-nutri/pull/108)) — `!` em 71d4c9b: run on the core v0.40.0 and the Medvita Core v0.29.0; BREAKING CHANGE em 71d4c9b: the add-on no longer installs next to Skeleton 0.39 or; `!` em 0bf6d58: run on the core v0.41.0 and the Medvita Core v0.30.0; BREAKING CHANGE em 0bf6d58: the add-on no longer installs next to Skeleton 0.40 or; `!` em 4c02c3e: run on the Medvita Core v0.31.0; BREAKING CHANGE em 4c02c3e: the add-on no longer installs next to Medvita Core; `!` em título do PR: run on the core v0.41.0 and the Medvita Core v0.31.0; label `breaking-change`; As apps passam a exigir o núcleo 0.41 e o Medvita Core 0.31 e deixam de instalar ao lado do núcleo 0.29 e do Core 0.15, aceitos pela v0.2.0; o código das apps não muda

### Documentação

- Trocar as referências ao Medvita Pro pelo Medvita Business ([#101](https://github.com/alaorneto/medvita-addon-nutri/issues/101)) — PR [#102](https://github.com/alaorneto/medvita-addon-nutri/pull/102)

### Manutenção

- Subir o add-on para o núcleo v0.41.0 e o Medvita Core v0.31.0 ([#107](https://github.com/alaorneto/medvita-addon-nutri/issues/107)) — PR [#108](https://github.com/alaorneto/medvita-addon-nutri/pull/108)

## [0.2.0](https://github.com/alaorneto/medvita-addon-nutri/compare/v0.1.0...v0.2.0) — 2026-12-16

### ⚠ Mudanças incompatíveis

- **deps:** run on the core v0.29.0 and the Medvita Core v0.15.0 (PR [#87](https://github.com/alaorneto/medvita-addon-nutri/pull/87)) — `!` em a153043: run on the core v0.29.0 and the Medvita Core v0.15.0; BREAKING CHANGE em a153043: the packages require the core >=0.29.0,<0.30.0 and the; `!` em título do PR: run on the core v0.29.0 and the Medvita Core v0.15.0; label `breaking-change`; Os pacotes passam a exigir o núcleo >=0.29.0,<0.30.0 e o Medvita Core v0.15.0; instalação em núcleo anterior é recusada

### Funcionalidades

- Validar pela organização as fórmulas e os dados de referência ([#88](https://github.com/alaorneto/medvita-addon-nutri/issues/88)) — PR [#96](https://github.com/alaorneto/medvita-addon-nutri/pull/96)
- Cadastrar itens próprios na lista de prescrição, com faixa de dose ([#89](https://github.com/alaorneto/medvita-addon-nutri/issues/89)) — PR [#96](https://github.com/alaorneto/medvita-addon-nutri/pull/96)
- Levar no pacote as tabelas oficiais TACO e POF ([#90](https://github.com/alaorneto/medvita-addon-nutri/issues/90)) — PR [#96](https://github.com/alaorneto/medvita-addon-nutri/pull/96)
- Receitas com cálculo por porção e receita no plano ([#91](https://github.com/alaorneto/medvita-addon-nutri/issues/91)) — PR [#100](https://github.com/alaorneto/medvita-addon-nutri/pull/100)
- Lista de compras a partir do plano ([#92](https://github.com/alaorneto/medvita-addon-nutri/issues/92)) — PR [#100](https://github.com/alaorneto/medvita-addon-nutri/pull/100)
- Fotos de evolução por pose com comparação ([#93](https://github.com/alaorneto/medvita-addon-nutri/issues/93)) — PR [#100](https://github.com/alaorneto/medvita-addon-nutri/pull/100)
- Importar bioimpedância por CSV ([#94](https://github.com/alaorneto/medvita-addon-nutri/issues/94)) — PR [#100](https://github.com/alaorneto/medvita-addon-nutri/pull/100)
- Periodização esportiva com metas por fase ([#95](https://github.com/alaorneto/medvita-addon-nutri/issues/95)) — PR [#100](https://github.com/alaorneto/medvita-addon-nutri/pull/100)

### Melhorias

- Levar as telas de nutrição aos padrões v4 ([#71](https://github.com/alaorneto/medvita-addon-nutri/issues/71)) — PR [#83](https://github.com/alaorneto/medvita-addon-nutri/pull/83)
- Trazer de volta ao orçamento as abas Prontuário, Exames e Nutrição com o add-on ([#81](https://github.com/alaorneto/medvita-addon-nutri/issues/81)) — PR [#87](https://github.com/alaorneto/medvita-addon-nutri/pull/87)

### Documentação

- Alinhar a documentação do Medvita Nutri ao sistema de design v6 ([#72](https://github.com/alaorneto/medvita-addon-nutri/issues/72)) — PR [#73](https://github.com/alaorneto/medvita-addon-nutri/pull/73)

### Manutenção

- Medir no orçamento de 300 ms as páginas do paciente com a app de nutrição ativa ([#68](https://github.com/alaorneto/medvita-addon-nutri/issues/68)) — PR [#74](https://github.com/alaorneto/medvita-addon-nutri/pull/74)
- Subir o núcleo para v0.27 e o Medvita Core para v0.12 ([#76](https://github.com/alaorneto/medvita-addon-nutri/issues/76)) — PR [#79](https://github.com/alaorneto/medvita-addon-nutri/pull/79)
- Atualizar o skill dev-workflow para a 1.3.1 (gatilho do workflow de evidências) ([#77](https://github.com/alaorneto/medvita-addon-nutri/issues/77)) — PR [#78](https://github.com/alaorneto/medvita-addon-nutri/pull/78)
- Subir o núcleo para v0.29 e o Medvita Core para v0.15 ([#86](https://github.com/alaorneto/medvita-addon-nutri/issues/86)) — PR [#87](https://github.com/alaorneto/medvita-addon-nutri/pull/87)
- Usar o cache do template e o reaproveitamento do schema do kit de testes do núcleo ([#84](https://github.com/alaorneto/medvita-addon-nutri/issues/84)) — PR [#87](https://github.com/alaorneto/medvita-addon-nutri/pull/87)
- Publicar os pacotes assinados e fechar o gate G1 pelas decisões de 2026-12-15 ([#47](https://github.com/alaorneto/medvita-addon-nutri/issues/47)) — PR [#96](https://github.com/alaorneto/medvita-addon-nutri/pull/96)
- **release:** publish the signed packages and the source index (PR [#65](https://github.com/alaorneto/medvita-addon-nutri/pull/65)) — parte de [#47](https://github.com/alaorneto/medvita-addon-nutri/issues/47)
- **deps:** Bump anthropics/claude-code-action from 1.0.290 to 1.0.295 (PR [#66](https://github.com/alaorneto/medvita-addon-nutri/pull/66))
- **deps:** Bump anthropics/claude-code-action from 1.0.296 to 1.0.298 (PR [#97](https://github.com/alaorneto/medvita-addon-nutri/pull/97))

## [0.1.0](https://github.com/alaorneto/medvita-addon-nutri/releases/tag/v0.1.0) — 2026-12-01

### Funcionalidades

- Criar a app Alimentos com a biblioteca da clínica e as tabelas globais ([#9](https://github.com/alaorneto/medvita-addon-nutri/issues/9)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Carregar TACO e POF por comando versionado ([#10](https://github.com/alaorneto/medvita-addon-nutri/issues/10)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Buscar alimentos e calcular nutrientes de uma lista de itens ([#11](https://github.com/alaorneto/medvita-addon-nutri/issues/11)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Páginas de bases, busca e alimentos próprios ([#12](https://github.com/alaorneto/medvita-addon-nutri/issues/12)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Criar a app Nutrição clínica com o contêiner, o perfil nutricional e o acesso em conjunção ([#14](https://github.com/alaorneto/medvita-addon-nutri/issues/14)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Cadastrar o que o nutricionista pode prescrever e pedir, escolhido por um nutricionista com CRN ativo ([#15](https://github.com/alaorneto/medvita-addon-nutri/issues/15)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Registrar a anamnese nutricional e o resumo da avaliação como seções do prontuário ([#16](https://github.com/alaorneto/medvita-addon-nutri/issues/16)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Contribuir nos encaixes da página do paciente e do prontuário ([#17](https://github.com/alaorneto/medvita-addon-nutri/issues/17)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Declarar os perfis Nutricionista e Nutrólogo e contribuir para o perfil Profissional de saúde ([#18](https://github.com/alaorneto/medvita-addon-nutri/issues/18)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Montar o registro de fórmulas versionadas e as impressões digitais ([#20](https://github.com/alaorneto/medvita-addon-nutri/issues/20)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Calcular IMC, classificação de adulto e composição corporal pelos protocolos ([#21](https://github.com/alaorneto/medvita-addon-nutri/issues/21)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Calcular escore-z e percentil pelas curvas da OMS ([#22](https://github.com/alaorneto/medvita-addon-nutri/issues/22)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Registrar a avaliação nutricional e finalizar com o resumo no atendimento ([#23](https://github.com/alaorneto/medvita-addon-nutri/issues/23)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Mostrar a evolução e as curvas em gráficos gerados no servidor ([#24](https://github.com/alaorneto/medvita-addon-nutri/issues/24)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Calcular TMB e GET com fórmula escolhida e atividades em METs ([#26](https://github.com/alaorneto/medvita-addon-nutri/issues/26)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Acompanhar a gestação com idade gestacional, ganho de peso do IOM e necessidades por trimestre ([#27](https://github.com/alaorneto/medvita-addon-nutri/issues/27)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Registrar recordatório de 24 h, dia habitual e frequência alimentar com cálculo ([#29](https://github.com/alaorneto/medvita-addon-nutri/issues/29)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Comparar a ingestão com a DRI e destacar déficit e excesso ([#30](https://github.com/alaorneto/medvita-addon-nutri/issues/30)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Telas do inquérito alimentar ([#31](https://github.com/alaorneto/medvita-addon-nutri/issues/31)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Montar o plano alimentar calculado e livre com refeições e itens ([#33](https://github.com/alaorneto/medvita-addon-nutri/issues/33)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Calcular os totais do plano em tempo real dentro do orçamento de 300 ms ([#34](https://github.com/alaorneto/medvita-addon-nutri/issues/34)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Trocar a base de alimentos do plano com recálculo e aviso ([#35](https://github.com/alaorneto/medvita-addon-nutri/issues/35)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Gerar substituições por grupo e por equivalência calórica ([#36](https://github.com/alaorneto/medvita-addon-nutri/issues/36)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Alertar alergias, intolerâncias e restrições ao inserir alimento ([#37](https://github.com/alaorneto/medvita-addon-nutri/issues/37)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Editor do plano, impressão, modelos e documento emitido pelo prontuário ([#38](https://github.com/alaorneto/medvita-addon-nutri/issues/38)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Manter o catálogo de suplementos e fórmulas da clínica ([#40](https://github.com/alaorneto/medvita-addon-nutri/issues/40)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Prescrever suplementos e fórmulas filtrados pelo conselho, com modelos por protocolo ([#41](https://github.com/alaorneto/medvita-addon-nutri/issues/41)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Aplicar a seleção do nutricionista aos pedidos de exame do prontuário ([#42](https://github.com/alaorneto/medvita-addon-nutri/issues/42)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- Gravar as leituras clínicas do Nutri na trilha do prontuário ([#44](https://github.com/alaorneto/medvita-addon-nutri/issues/44)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)

### Documentação

- Escrever o AGENTS.md do repositório ([#4](https://github.com/alaorneto/medvita-addon-nutri/issues/4)) — PR [#53](https://github.com/alaorneto/medvita-addon-nutri/pull/53)
- Documentar conformidade e pontos de extensão do pacote ([#7](https://github.com/alaorneto/medvita-addon-nutri/issues/7)) — PR [#53](https://github.com/alaorneto/medvita-addon-nutri/pull/53)
- Especificações, ADRs e evidências da fase 1 ([#46](https://github.com/alaorneto/medvita-addon-nutri/issues/46)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)

### Manutenção

- Inicializar o repositório com a estrutura básica, o dev-workflow e o plano ([#3](https://github.com/alaorneto/medvita-addon-nutri/issues/3)) — PR [#53](https://github.com/alaorneto/medvita-addon-nutri/pull/53)
- Montar o harness de testes com o núcleo e o Medvita Core instalados ([#5](https://github.com/alaorneto/medvita-addon-nutri/issues/5)) — PR [#53](https://github.com/alaorneto/medvita-addon-nutri/pull/53)
- Rodar testes, lint, orçamento de desempenho e ensaio de pacotes no CI ([#6](https://github.com/alaorneto/medvita-addon-nutri/issues/6)) — PR [#53](https://github.com/alaorneto/medvita-addon-nutri/pull/53)
- Cenários que cruzam as apps e matriz de isolamento ([#45](https://github.com/alaorneto/medvita-addon-nutri/issues/45)) — PR [#64](https://github.com/alaorneto/medvita-addon-nutri/pull/64)
- start the repository with the license and a README ([0fadb8b](https://github.com/alaorneto/medvita-addon-nutri/commit/0fadb8baaa99a1d5b13e1d05c8f274bcf44a2114)) — parte de [#3](https://github.com/alaorneto/medvita-addon-nutri/issues/3)
- **deps:** Bump anthropics/claude-code-action from 1.0.281 to 1.0.290 (PR [#63](https://github.com/alaorneto/medvita-addon-nutri/pull/63))
