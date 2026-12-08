# Reading the sample reports

SciTech Librarian 3.7.0 generated these reports offline on 8 December 2026. The dates in the Sources table describe the two searches made on 28 August. The original time zone, acquisition source revision and raw response pages are unavailable in these older archives. Counts below refer to saved evidence. The screening forms contain no decisions.

| Example | Archived acquisition | Reported database hits | Retrieved rows before venue filtering | Venue removals | Duplicates after filtering | Unique references | Records screened |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| [Full](full/report.md) | `20260828T091142`, version 3.1, OpenAlex | 239 | 5 | 0 | 0 | 5 | Unknown |
| [Simple](simple/report.md), [intermediate](intermediate/report.md) and [Portuguese](pt-BR/report.md) | `20260828T160426`, version 3.2, OpenAlex, arXiv and INSPIRE | 5,705 | 1,323 | 37 | 58 | 1,228 | Unknown |
| [Project](project/report.md) and [intermediate project](project/report_intermediate.md) | Both independent searches | 5,944 | 1,328 | 37 | 63 | 1,228 | Unknown |

For the later run, MLP/OpenAlex reported 238 hits. Its archive contains 206 retained rows and 33 venue removals, or 239 acquired rows. Diagnostics preserves this discrepancy. The combined acquisition gap is unknown. A provisional count or a missing response does not establish a screening or full-text outcome.

The demonstration project includes only those two automated acquisitions. They contain no verified public journal metrics or manual imports. The simple reports display up to ten references per block and the intermediate reports display up to 15. The full report uses the smaller OpenAlex-only run because it displays abstracts. The saved INSPIRE records lack the abstract-origin evidence needed for republication. The PNG previews show pages of the accompanying PDFs. [Source terms](../docs/THIRD_PARTY.md)

The [February update](project/report_diff.md) is a separate synthetic example based on the [offline update regression](../tests/test_project_updates.py). January found A and February found A and B. The February window has two reported hits, two retrievals, two unique acquired references and one first discovery. Screening remains unknown.

The renderer revision was `9b6e7596ec07bac9c07b87465d8303b841426d4d` with unchanged runtime files. Its runtime SHA-256 fingerprint was `4cb81d0bbfd28a72d2dc1a0f6a702c1d5f3558accf2a386c3ab3ec804f86f85d`. The original acquisition versions remain in the source archives. XeLaTeX used DejaVu Serif Condensed, DejaVu Sans and DejaVu Sans Mono for the sample PDFs.
