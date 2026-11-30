# Worked example: heat transport in disordered solids

In August 2026 a researcher searched for machine-learned interatomic potentials used to study heat transport in glasses. The narrowest question concerned Allen–Feldman or diffuson-level analysis. The numbers below come from that search. The [original walkthrough](https://github.com/fabiocampolim-design/scitech-librarian/blob/v3.6.1/docs/WALKTHROUGH.md) preserves the settings, database counts and subsequent screening example.

## 1. Compare a broad search and a narrow one

The researcher defined four blocks in `queries_demo.json`. Each added a concept to the question. The counts-only run on 28 August illustrates how differently the databases interpreted the blocks.

| Block | Concepts | OpenAlex | Scopus |
| --- | --- | ---: | ---: |
| GROUND | Machine-learned potentials | 9,580 | 3,219 |
| AMORPH | Add amorphous materials | 463 | 243 |
| THERMAL | Add thermal transport | 65 | 38 |
| NOV | Add vocabulary for vibrational modes | 17 | 9 |

The researcher inspected the returned records and the exact query strings for NOV. Nine Scopus hits gave nine candidates to read. Whether any answered the question depended on the papers themselves.

## 2. Retrieve records and trace other sources

The full search capped retrieval at 150 records per block and database. It returned 1,964 records, with 1,298 unique after deduplication. Unpaywall found open-access copies for 97 of the 127 DOIs checked in THERMAL and NOV.

A colleague then supplied seven references from a review article. Two foundational papers in that list had been missed by the database searches. The import recorded the acquisition method so a reader could trace those papers back to the reference list.

```sh
python project.py ingest colleague-reflist.ris --name colleague-reflist --method citation --outdir lit_demo
python project.py status --outdir lit_demo
```

## 3. Reopen the project

```sh
python report.py --project --outdir lit_demo --level intermediate --format html
```

Read the Sources table alongside the run archives. Use `lit_demo/screening.json` for screening totals established by the reviewers, then regenerate the report. To start a new project with a complete query example, follow the [researcher's manual](USER_MANUAL.md). To see a rendered project without querying a database, open the [sample report](../samples/project/report.md).
