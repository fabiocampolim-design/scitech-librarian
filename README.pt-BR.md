# scitech-librarian
<!-- source-digest: 28ba1e6b8a87a13e -->

[English](README.md) · **Português (Brasil)** · [Español](README.es.md) · [Deutsch](README.de.md) · [Français](README.fr.md)

Pesquise em bases acadêmicas, guarde a consulta enviada a cada uma e consulte as mesmas evidências ao atualizar a revisão. O SciTech Librarian gera fluxogramas PRISMA 2020 e listas de verificação PRISMA-S para uma busca ou um projeto de pesquisa.

## Faça a primeira busca

Use Python 3.9 ou superior. O exemplo recupera até cinco registros do arXiv para o bloco sobre células solares do arquivo fornecido. Execute os comandos em um terminal.

```sh
git clone https://github.com/fabiocampolim-design/scitech-librarian
cd scitech-librarian
python project.py init --name "Solar cell review"
python librarian.py --queries queries.example.json --blocks PSC --backends arxiv --limit 5
python report.py --project --format html
```

Abra o relatório HTML no diretório indicado pelo último comando. Em `lit/runs/`, cada busca guarda as consultas, as contagens e os registros recuperados. Abra `all_records.ris` no seu gerenciador de referências.

Para sua revisão, copie `queries.example.json`, edite os termos e indique a cópia com `--queries`. Escolha as bases com `--backends`. Use o mesmo `--outdir` nas buscas e importações do projeto.

## Como acompanhar uma revisão

Em um bloco de busca, OR reúne sinônimos e AND combina conceitos. Escolha as bases que cobrem sua área. O Librarian adapta o bloco a cada base e arquiva a consulta exata que enviou. Pesquisadores e estudantes podem executar os scripts ou indicar ao seu agente a pasta do projeto e as instruções de busca.

Guarde a pasta para retomar a revisão. Você pode repetir a busca ou importar referências de um colega, registrando a origem e a data. A atualização considera a primeira ocorrência de cada referência em todo o projeto. Se o ADS encontrou um artigo em janeiro e a Scopus o encontrou em fevereiro, ele conta como recuperado em fevereiro e descoberto em janeiro.

## Como ler os fluxogramas PRISMA

| Uma rodada de busca nas bases | Projeto com referências importadas |
| --- | --- |
| [![Fluxograma de uma rodada com 5.722 resultados nas bases e 1.230 registros únicos](samples/img/simple_p3.png)](samples/simple/report.pdf) | [![Fluxograma do projeto com oito referências adicionais identificadas por busca de citações](samples/img/project_prisma.png)](samples/project/report.pdf) |

No exemplo de uma rodada, as bases informaram **5.722 resultados** nas consultas. O Librarian recuperou **1.325 registros** dentro dos limites da busca. Após a filtragem dos veículos de publicação e a deduplicação, restaram **1.230 registros únicos** para triagem. O fluxograma do projeto inclui também **oito referências** identificadas por busca de citações. Selecione uma figura para abrir o relatório completo em PDF.

O exemplo usa o número de registros únicos como total provisório de registros triados. Nos novos relatórios, o total triado fica desconhecido até o registro das contagens observadas para a população apresentada. Informe os totais reais de triagem, exclusão e inclusão em `prisma.json` para uma rodada ou em `screening.json` para o projeto e gere o relatório novamente. A lista PRISMA-S registra como a busca foi conduzida. [Fluxogramas PRISMA 2020](https://www.prisma-statement.org/prisma-2020-flow-diagram) · [Orientações PRISMA-S](https://www.prisma-statement.org/prisma-search)

## Para continuar

- [Manual de uso](docs/USER_MANUAL.pt-BR.md) ([HTML](docs/USER_MANUAL.pt-BR.html) · [PDF](docs/USER_MANUAL.pt-BR.pdf)) · [Exemplo de busca](docs/WALKTHROUGH.md)
- [Instruções para agentes](SKILL.md) · [CLI](AGENTS.md)
- [Exemplo de relatório de projeto](samples/project/report.md). Os relatórios de exemplo foram gerados com a versão 3.6.0.

## Próximas fontes

As fontes candidatas incluem Europe PMC, OpenAIRE, DOAJ, ERIC, EconBiz, Zenodo e ClinicalTrials.gov. [Avaliação das fontes](docs/FUTURE_BACKENDS.md) · [Arquitetura atual](docs/DESIGN.md) · [Decisões de manutenção](docs/MAINTENANCE_BASELINE.md)

## Licença

Consulte os termos de uso e os dados para citação abaixo. Cada base define os termos para seus registros. [Apache-2.0](LICENSE) · [Citação](CITATION.cff) · [Termos das fontes](docs/THIRD_PARTY.md) · [Segurança](SECURITY.md)

### Garantia e responsabilidade

O software é fornecido no estado em que se encontra, sem garantias. As seções 7 e 8 da licença Apache limitam a responsabilidade por danos, ressalvadas as obrigações legais ou as assumidas por escrito.

Este projeto é independente e não tem vínculo com os seguintes provedores — OpenAlex, NASA ADS, arXiv, INSPIRE-HEP, Elsevier (Scopus), Clarivate (Web of Science), Semantic Scholar, Crossref, CORE, Unpaywall, SCImago.

[![CI](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml/badge.svg)](https://github.com/fabiocampolim-design/scitech-librarian/actions/workflows/tests.yml)
