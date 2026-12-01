---
title: "scitech-librarian — Manual do Usuário"
subtitle: "versão 3.6.1"
date: "2026-09-07"
lang: "pt-BR"
source-digest: "25eab9eec181dbb1"
---

[English](USER_MANUAL.md) · **Português (Brasil)** · [Español](USER_MANUAL.es.md) · [Deutsch](USER_MANUAL.de.md) · [Français](USER_MANUAL.fr.md)

# 1. Prepare a revisão

Execute os scripts do clone com Python 3.9 ou superior. Use um diretório de pesquisa por projeto. Os exemplos usam o padrão `lit/`. Para outro local, passe o mesmo `--outdir` a cada comando.

Copie `queries.example.json` para `queries.json` e edite a cópia. Configure as credenciais no ambiente ou no arquivo opcional `.env` ao lado dos scripts. As variáveis de ambiente têm prioridade. `--list` mostra as fontes configuradas. `--selftest` envia requisições reais.

```sh
python project.py init --name "Solar cell review"
python librarian.py --list
```

# 2. Defina e execute uma busca

Dê a cada bloco um identificador, um título e grupos de termos. O Librarian combina termos do mesmo grupo com OR e grupos com AND. O exemplo busca células solares E umidade. Cada provedor recebe a consulta em sua própria sintaxe.
Salve o exemplo como `queries.json` para executar os dois comandos abaixo.

```json
{
  "SOLAR": {
    "title": "Solar cells under humid conditions",
    "groups": [["solar cell", "photovoltaic"], ["moisture", "humidity"]]
  }
}
```

Escolha as fontes explicitamente. Uma rodada de contagens ajuda a conferir o vocabulário e a cobertura. Remova `--counts-only` para recuperar registros. `--limit` limita a recuperação por bloco e provedor, na ordem em que os resultados são fornecidos. Uma contagem baixa, por si só, não comprova uma lacuna.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --counts-only
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Localize as evidências

Abra o diretório indicado ao fim da rodada. Consulte `queries.json` para as consultas enviadas, `counts.json` para as contagens e `errors.json` para as falhas. `records/` contém os registros recuperados que passaram pelo filtro de fontes. Quando há exclusões, elas ficam em `junk.json`. Abra `all_records.ris` no Zotero, Mendeley ou EndNote. Confira `state.json` antes de usar uma rodada. Uma rodada parcial preserva as páginas recebidas. Consulte `errors.json` para falhas de recuperação e, se solicitou o Unpaywall, `oa.json` para consultas sem resposta conclusiva.

`meta.json` registra um ID composto por data, hora e UUID. O nome completo da pasta identifica a rodada mesmo após mover o projeto. Arquivos antigos identificados apenas pela data e hora continuam válidos. Em `counts_history.csv`, `timestamp` registra o início e `run_id` distingue buscas simultâneas.

Se a gravação do histórico falhar, corrija o problema indicado. Substitua `RUN_DIR` pelo caminho da rodada. O comando lê as contagens salvas sem acessar a rede e pode ser repetido.

```sh
python librarian.py --publish-history RUN_DIR
```

# 4. Adicione uma fonte externa

Exporte RIS, BibTeX, CSV ou JSON do gerenciador de referências. `--name` identifica a fonte. Cada importação recebe um ID permanente e guarda os arquivos originais, mesmo quando o nome se repete. Use `--method citation` para listas de referências ou `--method database` para exportações de bases. Consulte o ID com `project.py status`.

Para outra exportação da mesma busca, use `--same-search-as ID`. Arquivos idênticos dessa busca contam uma vez no total recuperado. Para registrar uma correção, use `--supersedes ID --who NAME`. Os dois originais ficam no arquivo do projeto.

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Se a base informou 37 resultados, registre esse total e a data da busca ao importar as linhas exportadas. O relatório distingue o total informado da quantidade efetivamente importada.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Para Web of Science, o provedor `wos` usa uma chave autorizada da API Starter. Na busca manual, `wos_manual.py prep` prepara as consultas, `walk` orienta o preenchimento da interface e `ingest` importa o RIS exportado.

# 5. Gere e atualize o relatório

Use `--latest` para a rodada automática mais recente ou `--project` para combinar rodadas e fontes manuais incluídas. Os níveis são `simple`, `intermediate` e `full`. Há saída em Markdown, HTML, texto, LaTeX e PDF. `--lang` define o idioma do relatório. Registros e consultas mantêm o texto original.

A atualização abaixo lista referências cuja primeira ocorrência em todo o projeto foi em fevereiro. O total recuperado inclui os registros reencontrados nesse mês. Uma importação manual anterior também estabelece a data do primeiro registro.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Registre os totais observados na triagem em `prisma.json` para uma rodada ou em `screening.json` para o projeto. Gere novamente o relatório sem filtros para essa população. Relatórios filtrados deixam as etapas de triagem sem contagem.

Use `project.py oa` com `CONTACT_EMAIL` para localizar cópias de acesso aberto. Use `journals.py fetch` para obter métricas de periódicos ou importe dados licenciados do JCR. Informe o provedor e o ano ao citar um valor.

[Referência dos comandos e arquivos](../AGENTS.md) · [Importação do JCR](JCR_IMPORT.md) · [Exemplo de busca](WALKTHROUGH.md) · [Limitações conhecidas](CODE_REVIEW_v3.6.1.md)
