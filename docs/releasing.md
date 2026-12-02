# Publicação

As apps do Nutri andam num trem de versão: têm sempre a mesma versão, escrita pela automação nos manifestos. Ninguém edita a versão nem o `CHANGELOG.md` à mão ([desenvolvimento](development.md#versão)).

## Como uma versão sai

1. Um PR com o label `release` é aprovado e entra na `main`. O check "Verificação do PR" mostra antes a prévia da versão; a análise do diff acumulado (skill `dev-workflow`) decide se o nível sobe.
2. O workflow **Versão e release** (`.github/workflows/release.yml`) calcula o número, escreve a versão nos manifestos, atualiza o `CHANGELOG.md`, cria a tag `v<versão>` e a GitHub Release.
3. O workflow **Publicação dos pacotes** (`.github/workflows/publish.yml`) roda quando **Versão e release** termina com sucesso (`workflow_run`, porque um evento criado pelo `GITHUB_TOKEN` não dispara outro workflow). Ele pega a release final mais nova que ainda não tem `.skapp`, instala o núcleo que a tag fixa no `ci.yml` dela, monta `med_foods` e `med_nutrition` da tag, assina com a chave do publicador `katua-tech`, valida cada pacote e confere pelo `package inspect` que é a app, a versão e o publicador esperados, monta o índice assinado e anexa pacotes, índice e chave pública à release. Sem a chave configurada, o disparo automático só avisa.
4. Uma tag que saiu sem pacotes (a `v0.1.0`, antes deste workflow) é publicada à mão: `gh workflow run publish.yml -f tag=v0.1.0`. A execução manual falha sem a chave.

## O índice da fonte GitHub

A instância instala e atualiza as apps pela fonte GitHub do núcleo (aba "Fontes" de `/platform/updates/`), cadastrando este repositório com o publicador `katua-tech` e o canal `stable`. As apps do Medvita Core, de que estas dependem, vêm da fonte do repositório do Core. O agente lê o anexo `skeleton-index.json` da **release mais recente** e baixa cada pacote da release que a entrada aponta. Por isso a publicação:

- grava o índice como `skeleton-index.json`, com o campo `artifact` de cada entrada em `<tag>/<arquivo>`;
- acumula o índice da release mais recente que já tem um (`--previous`) e anexa o resultado sempre à release mais recente;
- põe uma pré-release (`v0.2.0-beta.1`) no canal dela (`alpha`, `beta` ou `rc`);
- não monta de novo um pacote já publicado: numa tag que já tem os `.skapp`, ela os baixa, valida e indexa;
- dá ao índice validade de 120 dias e o renova no dia 1 de cada mês (`schedule`). Para renovar à mão: `gh workflow run publish.yml` sem tag. O GitHub desliga o agendamento depois de 60 dias sem atividade no repositório: índice vencido bloqueia a fonte (`catalogue_verification_failed`).

## O que o responsável precisa ter feito

- **Chave do publicador.** A mesma do Medvita Core, gerada com `python -m skeleton.system.packages keygen --private-key katua-tech.pem --public-key katua-tech.pub.pem` numa máquina confiável, fora do Git. O conteúdo da chave privada vai no secret `SKAPP_SIGNING_KEY` deste repositório e o da pública na variável `SKAPP_PUBLIC_KEY`.
- **Permissão do workflow.** `GITHUB_TOKEN` com escrita de conteúdo (Settings → Actions → General).

## Como conferir

- `gh run list --workflow release.yml --limit 1` e `gh run list --workflow publish.yml --limit 1` terminam com sucesso.
- A release tem `med_foods-<versão>.skapp`, `med_nutrition-<versão>.skapp` e `katua-tech.pub.pem`, e a release mais recente tem o `skeleton-index.json`.
- `python -m skeleton.system.packages validate-index --trust-store trust.json skeleton-index.json` aceita o índice.

## Ensaio

O job `packages` do CI ensaia a cada PR com uma chave descartável: diagnóstico, montagem e validação de cada app, e a recusa do pacote com um byte trocado. Nada é publicado.

## Desfazer

Uma versão publicada não é editada. Se um pacote saiu com defeito, corrija numa issue e publique a versão seguinte; para retirar a release, apague os anexos e a release no GitHub e registre o motivo. A tag não é reaproveitada.
