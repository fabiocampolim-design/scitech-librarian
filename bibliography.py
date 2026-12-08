# SPDX-License-Identifier: Apache-2.0
"""Shared bibliography schema; implementation stays bundled in the lone search script."""
try:
    import librarian as _source
except ModuleNotFoundError as error:
    if error.name != "librarian":
        raise
    import litscan as _source

TEXT_FIELDS = _source.BIBLIOGRAPHY_TEXT_FIELDS
NAME_FIELDS = _source.BIBLIOGRAPHY_NAME_FIELDS
FIELDS = _source.BIBLIOGRAPHY_FIELDS
BIB_TYPES = _source._BIBLIOGRAPHY_BIB_TYPES
CSL_TYPES = _source._BIBLIOGRAPHY_CSL_TYPES
RIS_TYPES = _source._BIBLIOGRAPHY_RIS_TYPES
metadata = _source._bibliography_metadata
validate_conflicts = _source._validate_bibliography_conflicts
csl_people = _source._csl_people
csl_name = _source._csl_name
validate_names = _source._validate_name_details
issn_values = _source._issn_values
issn_fields = _source._issn_fields
issn_problem = _source._issn_problem
byline = _source._byline
publication_year = _source._publication_year
validate_ris_dates = _source._validate_ris_dates
