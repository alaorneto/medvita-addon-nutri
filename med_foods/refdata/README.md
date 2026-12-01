# Dados de referência do pacote

## `food_groups_v1.csv`

Grupos de substituição usados para trocar alimentos dentro do mesmo grupo com energia equivalente. Carregado por `python -m django load_food_groups --version v1 --confirm` (a migration nunca carrega catálogo).

| Coluna | Conteúdo |
|---|---|
| `code` | Código estável do grupo (`[A-Za-z0-9_.-]`, até 40) |
| `name` | Nome exibido |
| `exchange_basis_kcal` | Energia de uma porção de troca do grupo, em kcal |

**Origem.** Os oito grupos e a energia por porção seguem a pirâmide alimentar adaptada à população brasileira: Philippi ST, Latterza AR, Cruz ATR, Ribeiro LC. Pirâmide alimentar adaptada: guia para escolha dos alimentos. *Revista de Nutrição*, Campinas, 12(1):65-80, 1999.

**Revisão.** Pendente da revisão de um nutricionista antes da primeira release (gate G1 do plano); a revisão vai registrada em `docs/testing-evidence.md` da raiz. Uma correção é uma versão nova do arquivo (`food_groups_v2.csv`), nunca a edição desta: o comando recusa recarregar `v1` com outro conteúdo.
