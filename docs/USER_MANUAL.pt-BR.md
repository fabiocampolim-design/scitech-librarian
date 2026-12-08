---
title: "scitech-librarian — Manual do Usuário"
subtitle: "versão 3.7.0"
date: "2026-12-08"
lang: "pt-BR"
source-digest: "709d56630860bdb4"
---

[English](USER_MANUAL.md) · **Português (Brasil)** · [Español](USER_MANUAL.es.md) · [Deutsch](USER_MANUAL.de.md) · [Français](USER_MANUAL.fr.md)

# 1. Prepare a revisão

Execute os scripts do clone com Python 3.9 ou superior. Use um diretório de pesquisa por projeto. Os exemplos usam o padrão `lit/`. Para outro local, passe o mesmo `--outdir` a cada comando.

Copie `queries.example.json` para `queries.json` e edite a cópia. Configure as credenciais no ambiente ou no arquivo opcional `.env` ao lado dos scripts. As variáveis de ambiente têm prioridade. `--list` mostra as fontes configuradas. `--selftest` envia requisições reais. Substitua `Reviewer` e a justificativa do exemplo pelo nome de quem decidiu e pelo motivo real. O nome também pode ser definido em `LIBRARIAN_ACTOR`.

Para manter a instalação separada das pastas de pesquisa, siga o [guia rápido da CLI e do agente](CLI_AND_AGENT_QUICKSTART.md).

```sh
python project.py init --name "Solar cell review" --who Reviewer --reason "Protocol setup"
python librarian.py --list
```

Para cada busca e teste de acesso, use `--backends` ou salve as bases aprovadas com `project.py init --backends`. Atualize a lista com `approve-backends`. Decisões exigem a identidade e a justificativa reais em `--who` e `--reason`. Para um destino personalizado de credencial, passe `--credential-host ENV=ORIGIN` a cada execução. Na configuração do provedor, indique apenas o nome da variável. Use a origem HTTPS exata, sem o caminho da URL.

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

Use `--exploratory` para arquivar um teste fora dos totais formais. Acrescente `--counts-only` se quiser apenas contagens. `--limit` limita os registros por bloco e provedor na ordem de entrega. Poucos resultados, por si só, não comprovam uma lacuna.

```sh
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv \
  --counts-only --exploratory
python librarian.py --queries queries.json --blocks SOLAR --backends arxiv --limit 50
```

# 3. Localize as evidências

Na pasta indicada, confira `state.json` e `errors.json`. Buscas parciais preservam as páginas recebidas. Consulte as buscas em `queries.json`, as contagens informadas em `counts.json` e os resultados do Unpaywall em `oa.json`, quando solicitados. Os registros mantidos ficam em `records/` e os descartados pelo filtro de fontes em `junk.json`. Abra `all_records.ris` no seu gerenciador de referências.

`meta.json` registra o ID da busca (data, hora e UUID), também usado como nome da pasta. IDs antigos continuam válidos. Em `counts_history.csv`, `timestamp` indica o início e `run_id` distingue buscas simultâneas. Para retomar uma busca parcial, repita o comando com `--retry-of RUN_ID`. As duas tentativas ficam arquivadas. Um registro recuperado nas duas conta uma vez nessa busca.

Se o histórico falhar, corrija o erro e recupere as contagens salvas sem acessar a rede. Substitua `RUN_DIR` pelo caminho da rodada.

```sh
python librarian.py --publish-history RUN_DIR
```

Se uma busca ainda constar como ativa após o encerramento do processo, finalize as evidências salvas sem conexão com `python librarian.py --recover-run RUN_ID --outdir lit`. A recuperação verifica o bloqueio de escrita e as páginas salvas. Para um arquivo antigo sem esse protocolo, confirme que o processo terminou e acrescente `--confirm-stopped --who NAME --reason TEXT`. A identificação do operador original é preservada. `--publish-history` republica o histórico salvo. `--retry-of` inicia outra tentativa com atribuição.

# 4. Adicione uma fonte externa

Exporte RIS, BibTeX, CSV ou JSON do gerenciador de referências. `--name` identifica a fonte. Cada importação recebe um ID permanente e guarda os arquivos originais, mesmo quando o nome se repete. Use `--method citation` para listas de referências ou `--method database` para exportações de bases. Consulte o ID com `project.py status`.

Para outra exportação da mesma busca, use `--same-search-as ID`. Arquivos idênticos dessa busca contam uma vez no total recuperado. Para registrar uma correção, use `--supersedes ID --who NAME --reason TEXT`. Os dois originais ficam no arquivo do projeto.

Os tipos de publicação, campos bibliográficos e limites de intercâmbio aceitos estão no [guia bibliográfico](BIBLIOGRAPHY_METADATA.md).

```sh
python project.py ingest references.ris --name references-01 --method citation
python project.py status
```

Se a base informou 37 resultados, registre esse total e a data da busca ao importar as linhas exportadas. O relatório distingue o total informado da quantidade efetivamente importada.

```sh
python project.py ingest wos.ris --method database \
  --reported-hits 37 --search-date 2026-11-30
```

Para Web of Science, use uma chave autorizada da API Starter ou a via manual com `wos_manual.py prep`, `walk` e `ingest`. Para testes, use `walk --exploratory` ou importe o arquivo com `project.py ingest --exploratory`. Lotes vinculados herdam a classificação.

Para seguir referências citadas ou artigos que citam um trabalho, use `project.py snowball` com DOIs iniciais, provedores, direção e limite escolhidos explicitamente. O comando segue uma geração e arquiva uma importação por citações. [Fluxo de busca por citações](CITATION_SEARCH.md)

Os arquivos, as datas, as bases e os blocos selecionados definem a população adquirida. Os filtros de ano, citações, acesso aberto e métricas selecionam a bibliografia. Com 1.500 resultados e seis registros recuperados, a remoção de um por veículo e de uma duplicata deixa quatro referências únicas. Um filtro de acesso aberto pode mostrar uma e omitir três. Os 1.494 resultados não recuperados dizem respeito à cobertura. A triagem e a recuperação de textos completos continuam desconhecidas. Os filtros de calendário usam o dia local do registro. Datas antigas sem fuso deixam incerta a ordem entre fusos. A data de busca em uma exportação manual descreve a consulta à base.

# 5. Gere e atualize o relatório

Use `--latest` para a rodada automática mais recente ou `--project` para combinar rodadas e fontes manuais incluídas. Os níveis são `simple`, `intermediate` e `full`. Há saída em Markdown, HTML, texto, LaTeX e PDF. `--lang` define o idioma do relatório. Registros e consultas mantêm o texto original.

A atualização abaixo lista referências cuja primeira ocorrência em todo o projeto foi em fevereiro. O total recuperado inclui os registros reencontrados nesse mês. Uma importação manual anterior também estabelece a data do primeiro registro.

```sh
python report.py --latest --level simple --format md
python report.py --project --level intermediate --format html pdf
python report.py --project --since 2026-02-01 --until 2026-02-28 --diff
```

Registre contagens observadas com `project.py aggregate FIELD N --who NAME --reason TEXT`. Por padrão, elas abrangem todas as buscas formais incluídas. Use `--members` para indicar outra população. Os formulários antigos continuam legíveis: `prisma.json` para uma busca e `screening.json` para o projeto. Confira a lista `members` com o registro de triagem. Uma população filtrada requer evidência própria.

Para decisões individuais, consulte as chaves com `project.py records`. Use `screen KEY title include` ou `screen KEY fulltext exclude` com o nome e o motivo. Agentes precisam da autorização `authorize NAME` e usam `--agent`. Para corrigir, repita o comando. Consulte `history` para rastrear a decisão original e sua correção. Use `reconcile` para contagens conflitantes e `link-study` para publicações do mesmo estudo. Recupere um relatório citado com `report.py --replay ID --out DIR`.

Os comandos opcionais `project.py suggest-screening` e `project.py sample-screening` salvam sugestões de regras escritas pelo pesquisador e amostras reproduzíveis para revisão. Revisores registram as decisões efetivas separadamente. [Assistência à triagem](SCREENING_ASSISTANCE.md)

Use `project.py oa` com `UNPAYWALL_EMAIL` para obter links de acesso aberto. `CONTACT_EMAIL` continua como alternativa quando `UNPAYWALL_EMAIL` não está definida; um valor explicitamente vazio de `UNPAYWALL_EMAIL` impede a consulta. [Configurações de contato por provedor](PROVIDER_CONTACTS.md)

Use `project.py download-pdfs` para baixar links positivos de PDFs de acesso aberto já salvos, dentro do escopo e limite escolhidos. Registre as decisões de obtenção do texto completo e de triagem separadamente dos resultados do download. [Download de PDFs](PDF_DOWNLOADS.md)

Use `project.py verify-dois` com provedores escolhidos explicitamente para observações datadas de metadados e situação da publicação. DOIs candidatos precisam da aprovação de um revisor e não substituem os registros salvos. [Verificação de DOIs](DOI_VERIFICATION.md)

Use `journals.py fetch` para obter métricas de periódicos ou importe dados licenciados do JCR. Informe o provedor e o ano ao citar um valor.

Para um repositório privado de PDFs aprovado, acrescente `--allow-local-network` ao primeiro download. Uma nova tentativa herda essa escolha e os limites originais. O tempo limite abrange a resolução DNS e a transferência até o fim da resposta. Guarde junto ao PDF o arquivo UTF-8 indicado pelo gerador alternativo. A restauração pelo recibo recupera ambos. O recibo pode conter caminhos locais, argumentos e dados do estudo. Revise os resultados antes de compartilhá-los e mantenha privado o diretório de pesquisa completo.

[Referência dos comandos e arquivos](../AGENTS.md) · [Importação do JCR](JCR_IMPORT.md) · [Exemplo de busca](WALKTHROUGH.md) · [Revisão histórica da v3.6.1](CODE_REVIEW_v3.6.1.md)
