# scitech-librarian
<!-- source-digest: 7072865c489efdeb -->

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
