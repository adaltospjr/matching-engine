# MatchBook

Motor de casamento de ordens (matching engine) inspirado no núcleo de uma bolsa. Projeto de estudo, organizado em sprints.

- Especificação completa: [docs/especificacao.md](docs/especificacao.md)
- Onde o projeto está e o que vem a seguir: [docs/PROGRESSO.md](docs/PROGRESSO.md)
- Regras do código do engine: @docs/regras-engine.md

## Onde está cada coisa

| Caminho | Conteúdo |
|---|---|
| `src/matching_engine/order_book/` | Lib pura do order book: estrutura de dados e algoritmo de matching |
| `src/matching_engine/engine/` | Engine, comandos e eventos, ports, adaptadores (memória e Kafka), codec JSON |
| `src/matching_engine/app.py` | Processo isolado: JSON Lines -> engine -> JSON Lines |
| `src/matching_engine/kafka_app.py` | Processo com Kafka: tópico `orders` -> engine -> tópico `trades` |
| `tests/` | Testes unitários; `tests/integration/` precisa do Kafka no ar |
| `docker-compose.yml` | Kafka local (KRaft) e criação dos tópicos |
| `.github/workflows/ci.yml` | CI: ruff + pytest com cobertura |
| `docs/` | Especificação, progresso e regras do engine. É o plano geral do projeto, usado também pelos outros repositórios |
| `.claude/commands/continuar.md` | Roteiro do comando `/continuar` |

## Arquitetura em uma frase

Este repositório é o **Matching Engine**, o primeiro de quatro serviços em repositórios separados (multi-repo, seção 2 da especificação). Order Gateway, Persistence Service e Market Data Service vivem em repositórios próprios e só conversam com o engine pelo Kafka.

## Fluxo de trabalho

1. Antes de implementar uma etapa, proponha a especificação técnica dela e espere a revisão do usuário.
2. Implemente só a etapa combinada. Não adiante itens de outras etapas.
3. O usuário valida o código e os testes; só então se segue para a próxima.
4. Ao concluir um item, atualize `docs/PROGRESSO.md`.

## Regras de código

- **Sem comentários e sem docstrings**, em nenhum arquivo (Python, YAML, testes). O código precisa se explicar pelos nomes. A justificativa das decisões vai na mensagem de commit.
- O lint (`ruff check src tests`) e todos os testes precisam passar antes de qualquer commit.
- Linhas de até 100 caracteres; imports ordenados pelo ruff.
- Testes assíncronos usam `asyncio.run` dentro do teste, sem `pytest-asyncio`.

## Git

- Branches: `feat/<assunto>`, `fix/<assunto>`, `docs/<assunto>`, criadas a partir da `develop` (ou da `main`, quando o usuário pedir).
- Fluxo: branch -> PR para `develop` -> PR de `develop` para `main`. Nunca commite direto na `main` nem na `develop`.
- Commits no padrão Conventional Commits, em inglês e no imperativo: `feat: consume orders from Kafka`.
- Commit e push só quando o usuário pedir. Ao criar uma branch a partir da remota, remova o upstream (`git branch --unset-upstream`) para que um `git push` não vá para a branch de origem.

## Idioma

- Conversa, README e documentação em `docs/`: português.
- Código, nomes, mensagens de erro e mensagens de commit: inglês.

## Ambiente local

- Python 3.11+ (CI em 3.11). Instale com `pip install -e ".[dev]"` dentro do `.venv`.
- A pasta do projeto fica no iCloud Drive, que marca o `.venv` como oculto. O Python 3.13 ignora arquivos `.pth` ocultos, então `python -m matching_engine` pode falhar com "No module named". Rode com `PYTHONPATH=src`. O pytest não é afetado.

## Segurança

- Nenhum segredo no repositório: credenciais vão em `.env`, que está no `.gitignore`.
- Serviços locais do docker-compose publicam portas só em `127.0.0.1`, porque não têm autenticação.
