# Especificação: Referência do Nutri

App só de testes, nunca publicada. Existe para provar o harness do repositório: com o núcleo e as quatro apps do Medvita Core carregados, uma app daqui cria paciente, abre prontuário e lê a ficha do profissional do ator usando só o `service_api` do Core.

## Contract

- Nenhuma tabela: cada método de `ReferenceService` chama o serviço do Core e devolve o identificador ou um DTO.
- Importa do Core só `applications.med_patients.service_api`, `applications.med_records.service_api` e `applications.med_scheduling.service_api` (W019 e E019 limpos).
- Não abre `system_context` e não lê modelo de outra app; a autorização é sempre a do serviço do Core chamado.

## Acceptance

- Um profissional do grupo dos profissionais cria paciente e abre o prontuário no arquivo compartilhado; repetir a mesma chave devolve o mesmo paciente.
- `my_council` devolve o conselho da ficha do profissional ligado ao ator e `None` para quem não tem ficha.
- O arquivo pessoal de um profissional não é legível pelos outros; a organização B não alcança o paciente da A.
