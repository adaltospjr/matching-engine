---
description: Retoma o projeto de onde parou e propõe a próxima etapa
argument-hint: "[item ou sprint específico, opcional]"
---

Retome o projeto MatchBook de onde ele parou. Responda em português.

## 1. Recupere o contexto

- Leia `docs/PROGRESSO.md` e identifique a sprint em andamento e o primeiro item não marcado.
- Consulte `docs/especificacao.md` só nas seções que tratam desse item.
- Rode `git status`, `git branch --show-current` e `git log --oneline -5`.
- Rode `ruff check src tests` e `pytest -q` para saber se a base está verde.

## 2. Mostre onde estamos

Em poucas linhas:

- A sprint atual e o que já foi entregue nela.
- A branch atual e se há alterações sem commit. Se houver, diga quais arquivos e pergunte o que fazer com eles antes de seguir.
- Se o lint ou os testes falharem, mostre a falha e proponha a correção antes de qualquer item novo.
- As pendências de `docs/PROGRESSO.md` que afetam o próximo item.

## 3. Proponha o próximo item

Se o usuário indicou um item ou sprint, use-o: $ARGUMENTS

Caso contrário, use o primeiro item não marcado da sprint em andamento. Se ele pertencer a outro repositório (por exemplo, a Sprint 5 é do Order Gateway), avise e pergunte como o usuário quer seguir.

Escreva a especificação técnica do item:

- O que será feito e o que fica de fora.
- Arquivos que serão criados ou alterados.
- Decisões de design e alternativas descartadas, com o motivo.
- Como será testado.
- A branch que será usada.

## 4. Espere a aprovação

Não escreva código antes de o usuário aprovar ou ajustar a especificação. Depois de aprovada, implemente só aquele item, seguindo as regras do `AGENTS.md`, e ao final:

- Rode o lint e os testes.
- Marque o item em `docs/PROGRESSO.md`.
- Mostre um resumo e sugira a mensagem de commit. Commit e push só quando o usuário pedir.
