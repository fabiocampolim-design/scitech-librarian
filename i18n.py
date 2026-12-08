#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""
i18n.py -- report languages for scitech-librarian.

The *scaffolding* of a report -- headings, table headers, PRISMA stage names,
checklist items, explanatory paragraphs, suggestions -- can be written in
English (default), Brazilian Portuguese, Spanish, German or French. What the
tool found or was given is never translated: record titles, abstracts,
authors, venues, block names and notes, the exact query strings, backend
names, command-line flags quoted in prose, file names, JSON dumps and the
run log. Console output and every log stay English so that runs made in
different languages are still greppable together.

    import i18n
    _ = i18n.translator("pt-BR")
    _("Search strategy")                     -> 'Estratégia de busca'
    _("Block {n}: {title}", n="A", title=t)  -> 'Bloco A: <t>'
    _.num(12345)                             -> '12.345'

The catalogue is keyed by the English string itself, so English output is
byte-identical with or without a translator, and a missing entry falls back
to English rather than failing. The test suite holds every key to all four
languages. Stdlib only; not a command-line tool.
"""

from __future__ import annotations

import time as _time

LANGS = {"en": "English", "pt-BR": "Português (Brasil)", "es": "Español",
         "de": "Deutsch", "fr": "Français"}
_ALIASES = {"pt": "pt-BR", "pt_br": "pt-BR", "pt-br": "pt-BR", "ptbr": "pt-BR",
            "en-us": "en", "en_us": "en", "en-gb": "en", "es-es": "es", "es_es": "es",
            "es-mx": "es", "de-de": "de", "de_de": "de", "fr-fr": "fr", "fr_fr": "fr",
            "fr-ca": "fr"}
_ORDER = ("pt-BR", "es", "de", "fr")
_THOUSANDS = {"en": ",", "pt-BR": ".", "es": " ", "de": ".", "fr": " "}


def normalize(lang) -> str:
    """'pt', 'PT-br', 'fr_FR', None -> a key of LANGS; ValueError otherwise."""
    if not lang:
        return "en"
    s = str(lang).strip()
    if s in LANGS:
        return s
    low = s.lower()
    for k in LANGS:
        if k.lower() == low:
            return k
    if low in _ALIASES:
        return _ALIASES[low]
    raise ValueError(f"unknown report language {lang!r}; choose from {', '.join(LANGS)}")


def html_lang(lang: str) -> str:
    return normalize(lang)


_MONTHS = {
    "en": ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"),
    "pt-BR": ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
              "setembro", "outubro", "novembro", "dezembro"),
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
           "septiembre", "octubre", "noviembre", "diciembre"),
    "de": ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
           "September", "Oktober", "November", "Dezember"),
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"),
}


def date(lang, ymd=None) -> str:
    """A date written out in the language ('31 de agosto de 2026'); today by
    default, or (year, month, day)."""
    lang = normalize(lang)
    if ymd is None:
        ymd = _time.localtime()[:3]
    y, m, d = ymd
    month = _MONTHS[lang][m - 1]
    if lang == "pt-BR":
        return f"{'1º' if d == 1 else d} de {month} de {y}"
    if lang == "es":
        return f"{d} de {month} de {y}"
    if lang == "de":
        return f"{d}. {month} {y}"
    if lang == "fr":
        return f"{'1er' if d == 1 else d} {month} {y}"
    return f"{d} {month} {y}"                      # en


class Translator:
    """Callable: _(msgid, **kw) -> translated, formatted string."""

    def __init__(self, lang=None):
        self.lang = normalize(lang)

    def __call__(self, msgid: str, **kw) -> str:
        s = msgid
        if self.lang != "en":
            row = _C.get(msgid)
            if row:
                s = row[_ORDER.index(self.lang)] or msgid
        return s.format(**kw) if kw else s

    def num(self, v) -> str:
        """Integer with the language's thousands separator ('--' for None)."""
        if v is None:
            return "--"
        return f"{int(v):,}".replace(",", _THOUSANDS[self.lang])


def translator(lang=None) -> Translator:
    return Translator(lang)


def tr(lang, msgid: str, **kw) -> str:
    return Translator(lang)(msgid, **kw)


def missing(lang: str) -> list:
    """msgids without a translation in `lang` (the suite requires none)."""
    lang = normalize(lang)
    if lang == "en":
        return []
    i = _ORDER.index(lang)
    return [k for k, row in _C.items() if len(row) != len(_ORDER) or not row[i]]


# ---------------------------------------------------------------------------
# Catalogue: English msgid -> (pt-BR, es, de, fr). Placeholders in braces are
# formatted with str.format; keep them identical in every language.
# ---------------------------------------------------------------------------

_C = {
    "Database records acquired": ("Registros das bases obtidos", "Registros de bases obtenidos",
                                  "Abgerufene Datenbankdatensätze", "Références obtenues des bases"),
    "Database hits not acquired": ("Resultados das bases não obtidos", "Resultados de bases no obtenidos",
                                   "Nicht abgerufene Datenbanktreffer", "Résultats des bases non obtenus"),
    "Database records acquired (n = {n})": (
        "Registros das bases obtidos (n = {n})", "Registros de bases obtenidos (n = {n})",
        "Abgerufene Datenbankdatensätze (n = {n})", "Références obtenues des bases (n = {n})"),
    "Database hits not acquired (n = {n})": (
        "Resultados das bases não obtidos (n = {n})", "Resultados de bases no obtenidos (n = {n})",
        "Nicht abgerufene Datenbanktreffer (n = {n})", "Résultats des bases non obtenus (n = {n})"),
    "Unique acquired records (n = {n})": (
        "Registros únicos obtidos (n = {n})", "Registros únicos obtenidos (n = {n})",
        "Eindeutige abgerufene Datensätze (n = {n})", "Références uniques obtenues (n = {n})"),
    "{member} / {block} / {backend} / {page}: {received} entries received, "
    "{acquired} rows acquired before venue filtering.": (
        "{member} / {block} / {backend} / {page}: {received} entradas recebidas, {acquired} registros obtidos antes do filtro de veículos.",
        "{member} / {block} / {backend} / {page}: {received} entradas recibidas, {acquired} registros obtenidos antes del filtro de fuentes.",
        "{member} / {block} / {backend} / {page}: {received} Einträge empfangen, {acquired} Datensätze vor der Quellenfilterung erfasst.",
        "{member} / {block} / {backend} / {page} : {received} entrées reçues, {acquired} références obtenues avant filtrage des sources."),
    "Eligible for retrieval (n = {n})": (
        "Elegíveis para recuperação (n = {n})", "Elegibles para recuperación (n = {n})",
        "Für die Beschaffung geeignet (n = {n})", "Admissibles pour la recherche du texte (n = {n})"),
    "Excluded at title screening (n = {n})": (
        "Excluídos na triagem de títulos (n = {n})", "Excluidos en el cribado de títulos (n = {n})",
        "Nach Titelsichtung ausgeschlossen (n = {n})", "Exclus après sélection sur titre (n = {n})"),
    "Excluded at title screening": ("Excluídos na triagem de títulos", "Excluidos en el cribado de títulos",
                                   "Nach Titelsichtung ausgeschlossen", "Exclus après sélection sur titre"),
    "Other methods: reports excluded": ("Outros métodos: relatos excluídos", "Otros métodos: informes excluidos",
                                        "Andere Methoden: ausgeschlossene Berichte", "Autres méthodes : rapports exclus"),
    "{search}: {hits} reported hits, {acquired} acquired rows. Acquisition gap unknown.": (
        "{search}: {hits} resultados informados, {acquired} registros obtidos. Quantidade não obtida desconhecida.",
        "{search}: {hits} resultados declarados, {acquired} registros obtenidos. Se desconoce cuántos no se obtuvieron.",
        "{search}: {hits} gemeldete Treffer, {acquired} erfasste Datensätze. Die Erfassungslücke ist unbekannt.",
        "{search} : {hits} résultats déclarés, {acquired} références obtenues. Le nombre de résultats non obtenus est inconnu."),
    "Database hits": ("Resultados das bases", "Resultados de bases", "Datenbanktreffer", "Résultats des bases"),
    "Other-method records": ("Registros de outros métodos", "Registros de otros métodos",
                             "Datensätze aus anderen Methoden", "Références issues d’autres méthodes"),
    "Duplicates within databases": ("Duplicatas entre registros das bases", "Duplicados entre registros de bases",
                                    "Dubletten unter Datenbankdatensätzen", "Doublons parmi les références des bases"),
    "Duplicates across all routes": ("Total de duplicatas em todas as vias", "Total de duplicados en todas las vías",
                                     "Dubletten insgesamt", "Doublons toutes voies confondues"),
    "Discovery dates use the full project history. The dated view includes earlier formal "
    "discoveries inside the window. Without a date window, only first discoveries by selected "
    "sources are shown. Omitted pilots and excluded sources retain their original credit.": (
        "A data da descoberta considera todo o histórico. O intervalo inclui descobertas formais anteriores "
        "dentro do período. Sem intervalo, só entram descobertas das fontes selecionadas. A descoberta "
        "original continua atribuída aos pilotos omitidos e às fontes excluídas.",
        "La fecha de descubrimiento usa todo el historial. El intervalo incluye descubrimientos formales "
        "anteriores del período. Sin intervalo solo figuran los de las fuentes elegidas. Los pilotos "
        "omitidos y las fuentes excluidas conservan la atribución original.",
        "Das Erstfunddatum beruht auf der gesamten Projekthistorie. Im Zeitfenster zählen auch frühere "
        "formale Erstfunde. Ohne Zeitfenster erscheinen nur Erstfunde gewählter Quellen. Ausgelassene "
        "Pilotläufe und ausgeschlossene Quellen behalten die ursprüngliche Zuordnung.",
        "La date de découverte repose sur tout l’historique. La période inclut les découvertes formelles "
        "antérieures qui y ont eu lieu. Sans période, seules figurent celles des sources choisies. Les "
        "recherches pilotes omises et sources exclues conservent l’attribution initiale."),
    "Acquisition version": (
        "Versão da aquisição",
        "Versión de adquisición",
        "Version bei der Erfassung",
        "Version lors de l’acquisition"),
    "Report renderer": (
        "Gerador do relatório",
        "Generador del informe",
        "Berichtsgenerator",
        "Générateur du rapport"),
    "Calendar dates": (
        "Datas de calendário",
        "Fechas de calendario",
        "Kalendertage",
        "Dates calendaires"),
    "Recording zone": (
        "Fuso horário do registro",
        "Zona horaria del registro",
        "Zeitzone der Erfassung",
        "Fuseau horaire de la saisie"),
    "timezone unknown": (
        "fuso horário desconhecido",
        "zona horaria desconocida",
        "Zeitzone unbekannt",
        "fuseau horaire inconnu"),
    "unknown": (
        "desconhecida",
        "desconocida",
        "unbekannt",
        "inconnue"),
    "Original local run start or import day. Legacy wall times with unknown offsets have uncertain cross-zone order.": (
        "Dia local de início da busca ou da importação. Sem o fuso horário original, a ordem entre fusos é incerta.",
        "Día local de inicio de la búsqueda o de la importación. Sin el huso horario original, el orden entre zonas es incierto.",
        "Lokaler Tag des Suchbeginns oder Imports. Bei älteren Zeitangaben ohne UTC-Abstand bleibt die Reihenfolge über Zeitzonen hinweg ungewiss.",
        "Jour local du début de la recherche ou de l’importation. Sans décalage horaire d’origine, l’ordre entre fuseaux reste incertain."),
    "Archived total": (
        "Total arquivado",
        "Total archivado",
        "Archivierte Summe",
        "Total archivé"),
    "The acquisition and PRISMA totals below cover published archives. Additional Web of Science observations are listed in Diagnostics.": (
        "Os totais de aquisição e do PRISMA abrangem os arquivos publicados. Consulte as observações adicionais da Web of Science no diagnóstico.",
        "Los totales de adquisición y de PRISMA abarcan los archivos publicados. Consulte en el diagnóstico las observaciones adicionales de Web of Science.",
        "Die Erfassungs- und PRISMA-Summen umfassen die veröffentlichten Archive. Weitere Beobachtungen aus Web of Science stehen in der Diagnose.",
        "Les totaux d’acquisition et du diagramme PRISMA couvrent les archives publiées. Les observations Web of Science supplémentaires figurent dans le diagnostic."),
    "recorded {day} {zone}": (
        "registro em {day} {zone}",
        "registro el {day} {zone}",
        "erfasst am {day} {zone}",
        "saisie le {day} {zone}"),
    "recording date unknown": (
        "data de registro desconhecida",
        "fecha de registro desconocida",
        "Erfassungsdatum unbekannt",
        "date de saisie inconnue"),
    "{recorded}, applicability to the selected dates unknown": (
        "{recorded}, relação com o período selecionado desconhecida",
        "{recorded}, aplicabilidad al período seleccionado desconocida",
        "{recorded}, Zuordnung zum gewählten Zeitraum ungewiss",
        "{recorded}, appartenance à la période sélectionnée inconnue"),
    "Web of Science {block} (search date {day}, {recorded})": (
        "Web of Science {block} (data da busca {day}, {recorded})",
        "Web of Science {block} (fecha de búsqueda {day}, {recorded})",
        "Web of Science {block} (Suchdatum {day}, {recorded})",
        "Web of Science {block} (date de recherche {day}, {recorded})"),
    "{label}, {token}: {hits} reported hits, RIS pending; 0 retrieved records, 0 unique records archived for this session.": (
        "{label}, {token}: {hits} resultados informados, RIS pendente. Nesta sessão, 0 registros recuperados e 0 registros únicos arquivados.",
        "{label}, {token}: {hits} resultados declarados, RIS pendiente. En esta sesión se recuperaron 0 registros y se archivaron 0 registros únicos.",
        "{label}, {token}: {hits} gemeldete Treffer, RIS ausstehend. In dieser Sitzung wurden 0 Datensätze abgerufen und 0 eindeutige Datensätze archiviert.",
        "{label}, {token} : {hits} résultats déclarés, RIS en attente. Pour cette session, 0 notices récupérées et 0 notices uniques archivées."),
    "{label}: {hits} reported hits in a legacy observation without a search ID; its relationship to archived exports is unknown.": (
        "{label}: {hits} resultados informados em registro antigo sem ID de busca. A relação com as exportações arquivadas é desconhecida.",
        "{label}: {hits} resultados declarados en una observación antigua sin ID de búsqueda. Se desconoce su relación con las exportaciones archivadas.",
        "{label}: {hits} gemeldete Treffer in einer früheren Beobachtung ohne Such-ID. Der Bezug zu archivierten Exporten ist unbekannt.",
        "{label} : {hits} résultats déclarés dans une ancienne observation sans identifiant de recherche. Son lien avec les exports archivés est inconnu."),
    "Acquisition dates": ("Datas de aquisição", "Fechas de adquisición", "Erfassungsdaten", "Dates d’acquisition"),
    "{start} to {end}": ("{start} a {end}", "{start} a {end}", "{start} bis {end}", "du {start} au {end}"),
    "(link)": ("(link)", "(enlace)", "(Link)", "(lien)"),
    " Found by (project-wide): {who}.": (
        " Encontrado no projeto por: {who}.", " Encontrado en el proyecto por: {who}.",
        " Projektweit gefunden von: {who}.", " Trouvé dans le projet par : {who}."),
    "Import {member} recorded a future search date ({date}).": (
        "A importação {member} registrou uma data de busca futura ({date}).",
        "La importación {member} registró una fecha de búsqueda futura ({date}).",
        "Der Import {member} enthält ein zukünftiges Suchdatum ({date}).",
        "L’import {member} a enregistré une date de recherche future ({date})."),
    "Import {member}: hit count belongs to {block}. Its allocation to row blocks ({rows}) is unknown.": (
        "Importação {member}: a contagem pertence a {block}. A distribuição entre os blocos ({rows}) é desconhecida.",
        "Importación {member}: el recuento corresponde a {block}. Se desconoce el reparto entre los bloques ({rows}).",
        "Import {member}: Die Trefferzahl gehört zu {block}. Ihre Verteilung auf die Blöcke ({rows}) ist unbekannt.",
        "Import {member} : le décompte concerne {block}. Sa répartition entre les blocs ({rows}) est inconnue."),
    "{member} / {block} / {backend}: reported hits are an estimate. Acquisition gap unknown.": (
        "{member} / {block} / {backend}: o total é uma estimativa. Quantidade não obtida desconhecida.",
        "{member} / {block} / {backend}: el total es una estimación. Se desconoce cuántos no se obtuvieron.",
        "{member} / {block} / {backend}: Die Trefferzahl ist geschätzt. Die Erfassungslücke ist unbekannt.",
        "{member} / {block} / {backend} : total estimé. Le nombre de résultats non obtenus est inconnu."),
    "Calls failed ({providers}). For a finalized partial run, repeat the original acquisition command with `--retry-of {member}` to retry this search.": (
        "Falha nas chamadas ({providers}). Para uma execução parcial finalizada, repita o comando original com `--retry-of {member}`.",
        "Fallaron las llamadas ({providers}). Para una ejecución parcial finalizada, repita el comando original con `--retry-of {member}`.",
        "Aufrufe fehlgeschlagen ({providers}). Bei einem abgeschlossenen Teillauf den ursprünglichen Befehl mit `--retry-of {member}` wiederholen.",
        "Échec des appels ({providers}). Pour une exécution partielle finalisée, relancer la commande d’origine avec `--retry-of {member}`."),
    "Block {n}: {tot} reported hits. Read each record before claiming novelty.": (
        "Bloco {n}: {tot} resultados informados. Leia os registros antes de afirmar que há novidade.",
        "Bloque {n}: {tot} resultados declarados. Lea los registros antes de afirmar que hay novedad.",
        "Block {n}: {tot} gemeldete Treffer. Vor Aussagen zur Neuheit jeden Datensatz lesen.",
        "Bloc {n} : {tot} résultats déclarés. Lire chaque référence avant de conclure à la nouveauté."),
    "Run the revised search independently.": (
        "Execute a busca revisada de forma independente.", "Realice la búsqueda revisada de forma independiente.",
        "Die geänderte Suche eigenständig durchführen.", "Effectuer la recherche révisée indépendamment."),
    "Obtain researcher approval for the revised scope and run it as an independent search.": (
        "Obtenha a aprovação do pesquisador para o novo escopo e execute uma busca independente.",
        "Obtenga la aprobación del investigador para el nuevo alcance y realice una búsqueda independiente.",
        "Die Zustimmung der Forschenden zum geänderten Umfang einholen und eine eigenständige Suche durchführen.",
        "Obtenir l’accord de l’équipe de recherche pour le nouveau périmètre et effectuer une recherche indépendante."),
    "Archive inventory before block and provider selection. Record counts reflect the selected calls.": (
        "Inventário dos arquivos antes da seleção por bloco e provedor. As contagens refletem as chamadas selecionadas.",
        "Inventario de archivos antes de seleccionar bloques y proveedores. Los recuentos reflejan las consultas seleccionadas.",
        "Archivübersicht vor der Block- und Anbieterauswahl. Die Datensatzzahlen beziehen sich auf die ausgewählten Abfragen.",
        "Inventaire des archives avant la sélection des blocs et des fournisseurs. Les effectifs correspondent aux appels sélectionnés."),
    "Archived form context. Applicability to the selected searches is unconfirmed.": (
        "Contexto do formulário arquivado. Sua aplicação às buscas selecionadas não foi confirmada.",
        "Contexto del formulario archivado. Su aplicación a las búsquedas seleccionadas no está confirmada.",
        "Kontext aus dem archivierten Formular. Die Anwendbarkeit auf die ausgewählten Suchen ist unbestätigt.",
        "Contexte du formulaire archivé. Son applicabilité aux recherches sélectionnées reste à confirmer."),
    "These export searches cover a different block. Their applicability to the selected rows is unconfirmed.": (
        "As buscas dessas exportações abrangem outro bloco. Sua aplicação aos registros selecionados não foi confirmada.",
        "Las búsquedas de estas exportaciones abarcan otro bloque. Su aplicación a los registros seleccionados no está confirmada.",
        "Die Suchen zu diesen Exporten betreffen einen anderen Block. Ihre Anwendbarkeit auf die ausgewählten Datensätze ist unbestätigt.",
        "Les recherches de ces exports portent sur un autre bloc. Leur applicabilité aux références sélectionnées reste à confirmer."),
    "Obtain researcher approval before adding databases or expanding the search.": (
        "Obtenha a aprovação do pesquisador antes de adicionar bases ou ampliar a busca.",
        "Obtenga la aprobación del investigador antes de añadir bases o ampliar la búsqueda.",
        "Vor zusätzlichen Datenbanken oder einer Ausweitung der Suche die Zustimmung der Forschenden einholen.",
        "Obtenir l’accord de l’équipe de recherche avant d’ajouter des bases ou d’élargir la recherche."),
    "For manual exports, record the source and acquisition method with `project.py ingest`.": (
        "Para exportações manuais, registre a fonte e o método com `project.py ingest`.",
        "Para exportaciones manuales, registre la fuente y el método con `project.py ingest`.",
        "Bei manuellen Exporten Quelle und Methode mit `project.py ingest` erfassen.",
        "Pour les exports manuels, consigner la source et la méthode avec `project.py ingest`."),
    "Strategies are listed by source and search date. Missing archived queries are unknown.": (
        "Estratégias por fonte e data da busca. Consultas ausentes do arquivo são desconhecidas.",
        "Estrategias por fuente y fecha. Se desconocen las consultas ausentes del archivo.",
        "Suchstrategien nach Quelle und Suchdatum. Fehlende archivierte Abfragen sind unbekannt.",
        "Stratégies par source et date de recherche. Les requêtes absentes des archives sont inconnues."),
    "Acquisition and screening totals cover the selected sources. Before the per-block display "
    "limit, {shown} unique references match the bibliography filters; {removed} are omitted.": (
        "Os totais de aquisição e triagem abrangem as fontes selecionadas. Antes do limite por bloco, a seleção "
        "mostra {shown} referências únicas; {removed} omitidas da exibição.",
        "Los totales de adquisición y cribado cubren las fuentes elegidas. Antes del límite por bloque, la bibliografía "
        "muestra {shown} referencias únicas; {removed} omitidas de la vista.",
        "Erfassungs- und Screeningzahlen gelten für die gewählten Quellen. Vor der Anzeigegrenze je Block enthält die "
        "Bibliografie {shown} eindeutige Referenzen; {removed} ausgeblendet.",
        "Les totaux d’acquisition et de sélection couvrent les sources choisies. Avant la limite par bloc, la bibliographie "
        "affiche {shown} références uniques ; {removed} masquées."),
    "Missing filter evidence (counts may overlap): {values}.": (
        "Dados de filtro ausentes (as contagens podem se sobrepor): {values}.",
        "Datos de filtro ausentes (los recuentos pueden solaparse): {values}.",
        "Fehlende Filterangaben (Mehrfachzählung möglich): {values}.",
        "Données de filtrage manquantes (comptages pouvant se recouper) : {values}."),
    "The study count requires complete study links or a supported study total.": (
        "A contagem de estudos requer vínculos completos ou um total de estudos documentado.",
        "El recuento de estudios requiere vínculos completos o un total de estudios documentado.",
        "Die Studienzahl erfordert vollständige Studienzuordnungen oder eine belegte Gesamtzahl.",
        "Le nombre d’études exige des liens complets vers les études ou un total documenté."),
    "Seed DOI": ("DOI de partida", "DOI inicial", "Ausgangs-DOI", "DOI de départ"),
    "Direction": ("Direção", "Dirección", "Richtung", "Direction"),
    "Reported hits": ("Resultados informados", "Resultados declarados", "Gemeldete Treffer", "Résultats annoncés"),
    "Received rows": ("Linhas recebidas", "Filas recibidas", "Empfangene Zeilen", "Lignes reçues"),
    "Citation searches follow indexed links from explicit seed DOIs for one generation. "
    "Received rows include unusable and repeated responses; retrieved records retain "
    "repeat finds across seeds, directions and providers. Unknown reported totals are --. "
    "These records belong to the citation-searching route, outside database hit totals.": (
        "A busca por citações segue vínculos indexados de DOIs de partida explícitos por uma geração. "
        "As linhas recebidas incluem respostas inutilizáveis e repetidas; os registros recuperados mantêm "
        "achados repetidos entre DOIs, direções e fontes. Totais informados desconhecidos aparecem como --. "
        "Esses registros pertencem à rota de citações, fora dos totais de resultados das bases.",
        "La búsqueda por citas sigue enlaces indexados desde DOI iniciales explícitos durante una generación. "
        "Las filas recibidas incluyen respuestas inutilizables y repetidas; los registros recuperados conservan "
        "hallazgos repetidos entre DOI, direcciones y fuentes. Los totales declarados desconocidos son --. "
        "Estos registros pertenecen a la ruta de citas, fuera de los totales de las bases de datos.",
        "Die Zitationssuche folgt indexierten Verknüpfungen expliziter Ausgangs-DOIs für eine Generation. "
        "Empfangene Zeilen enthalten unbrauchbare und wiederholte Antworten; abgerufene Datensätze behalten "
        "wiederholte Funde über DOIs, Richtungen und Anbieter bei. Unbekannte gemeldete Summen erscheinen als --. "
        "Diese Datensätze gehören zur Zitationssuche und nicht zu den Datenbank-Treffersummen.",
        "La recherche de citations suit les liens indexés de DOI de départ explicites sur une génération. "
        "Les lignes reçues incluent les réponses inutilisables et répétées ; les notices récupérées conservent "
        "les découvertes répétées entre DOI, directions et fournisseurs. Les totaux annoncés inconnus sont --. "
        "Ces notices relèvent de la voie des citations, hors des totaux des bases de données."),
    "The built-in Crossref search uses the first term in each group. "
    "Its reported hits describe the archived query sent to Crossref.": (
        "A busca padrão do Crossref usa o primeiro termo de cada grupo. O total se refere à consulta arquivada enviada ao Crossref.",
        "La búsqueda predeterminada de Crossref usa el primer término de cada grupo. El total corresponde a la consulta archivada enviada a Crossref.",
        "Die integrierte Crossref-Suche verwendet den ersten Begriff jeder Gruppe. Die Trefferzahl bezieht sich auf die archivierte Anfrage an Crossref.",
        "La recherche intégrée de Crossref utilise le premier terme de chaque groupe. Le total correspond à la requête archivée envoyée à Crossref."),
    "Effective limit": ("Limite efetivo", "Límite efectivo", "Wirksame Obergrenze", "Limite effective"),
    "Ordering": ("Ordenação", "Ordenación", "Reihenfolge", "Ordre"),
    "Stop reason": ("Motivo da parada", "Motivo de finalización", "Endgrund", "Motif d’arrêt"),
    "Imports disagree on the hit count for search {search} ({observations}). "
    "This draft leaves the affected totals unknown.": (
        "As importações registram números de resultados diferentes para a busca {search} ({observations}). "
        "Os totais afetados ficam indeterminados neste rascunho.",
        "Las importaciones registran distintos números de resultados para la búsqueda {search} ({observations}). "
        "Los totales afectados quedan indeterminados en este borrador.",
        "Die Importe enthalten unterschiedliche Trefferzahlen für die Suche {search} ({observations}). "
        "Die betroffenen Summen bleiben in diesem Entwurf unbestimmt.",
        "Les imports indiquent des nombres de résultats différents pour la recherche {search} ({observations}). "
        "Les totaux concernés restent indéterminés dans ce brouillon."),
    "Search {search} has 0 hits recorded in {zeros}. Exported rows by import ({rows}). "
    "Check the database count and export.": (
        "A busca {search} tem 0 resultados registrados em {zeros}. Linhas exportadas por importação ({rows}). "
        "Confira a contagem na base e o arquivo exportado.",
        "La búsqueda {search} tiene 0 resultados registrados en {zeros}. Filas exportadas por importación ({rows}). "
        "Compruebe el recuento en la base de datos y el archivo exportado.",
        "Für die Suche {search} sind in {zeros} 0 Treffer erfasst. Exportierte Zeilen je Import ({rows}). "
        "Prüfen Sie die Trefferzahl der Datenbank und die Exportdatei.",
        "La recherche {search} compte 0 résultat enregistré dans {zeros}. Lignes exportées par import ({rows}). "
        "Vérifiez le nombre indiqué par la base et le fichier exporté."),
    "Provisional screening figure in {file}: {conflict}.": (
        "Contagem de triagem provisória em {file}: {conflict}.",
        "Cifra de cribado provisional en {file}: {conflict}.",
        "Vorläufige Screeningzahl in {file}: {conflict}.",
        "Chiffre de sélection provisoire dans {file} : {conflict}."),
    "Database records available for screening": (
        "Registros das bases disponíveis para triagem",
        "Registros de bases disponibles para cribado",
        "Datenbanktreffer für das Screening",
        "Notices des bases disponibles pour la sélection"),
    "Duplicates within other methods": (
        "Duplicatas entre registros de outros métodos",
        "Duplicados entre registros de otros métodos",
        "Dubletten innerhalb der anderen Methoden",
        "Doublons parmi les autres méthodes"),
    "Other-method records also found in databases": (
        "Registros de outros métodos também encontrados nas bases",
        "Registros de otros métodos también encontrados en bases",
        "Auch in Datenbanken gefundene Treffer anderer Methoden",
        "Notices des autres méthodes aussi trouvées dans les bases"),
    "Unique records found only by other methods": (
        "Registros únicos encontrados apenas por outros métodos",
        "Registros únicos encontrados solo por otros métodos",
        "Eindeutige Treffer nur aus anderen Methoden",
        "Notices uniques trouvées uniquement par les autres méthodes"),
    "Unique records across all routes": (
        "Registros únicos de todas as fontes",
        "Registros únicos de todas las vías",
        "Eindeutige Datensätze über alle Suchwege",
        "Références uniques toutes voies confondues"),
    "Within-route duplicates (n = {n})": (
        "Duplicatas nesta via (n = {n})",
        "Duplicados en esta vía (n = {n})",
        "Dubletten in diesem Suchweg (n = {n})",
        "Doublons dans cette voie (n = {n})"),
    "Also found in databases (n = {n})": (
        "Também encontrados nas bases (n = {n})",
        "También encontrados en las bases (n = {n})",
        "Auch in Datenbanken gefunden (n = {n})",
        "Aussi trouvées dans les bases (n = {n})"),
    "Unique to this route (n = {n})": (
        "Exclusivos desta via (n = {n})",
        "Exclusivos de esta vía (n = {n})",
        "Nur über diesen Suchweg (n = {n})",
        "Propres à cette voie (n = {n})"),
    "Mixed acquisition settings (see individual runs)": (
        "Configurações de busca diferentes (ver rodadas)",
        "Opciones de búsqueda distintas (véanse las búsquedas)",
        "Verschiedene Sucheinstellungen (siehe einzelne Läufe)",
        "Paramètres de recherche différents (voir chaque recherche)"),
    "Manual imports": (
        "Importações manuais",
        "Importaciones manuales",
        "Manuelle Importe",
        "Imports manuels"),
    "Run status": ("Estado da execução", "Estado de la ejecución", "Laufstatus", "État de l’exécution"),
    "Project context": ("Contexto do projeto", "Contexto del proyecto", "Projektkontext", "Contexte du projet"),
    "Retry evidence links {key} to multiple possible references ({matches}). Review decisions for this key require verification.": (
        "Os dados da nova tentativa associam {key} a várias referências possíveis ({matches}). Verifique as decisões de revisão relativas a essa chave.",
        "Los datos del reintento asocian {key} con varias referencias posibles ({matches}). Verifique las decisiones de revisión relativas a esa clave.",
        "Die Daten der Wiederholung ordnen {key} mehreren möglichen Referenzen zu ({matches}). Prüfentscheidungen zu diesem Schlüssel müssen überprüft werden.",
        "Les données de la reprise associent {key} à plusieurs références possibles ({matches}). Les décisions de sélection relatives à cette clé sont à vérifier."),
    "Search {search} / {block} / {backend} returned provider ID {native} with different DOIs ({dois}). Distinct works are retained.": (
        "Em {search} / {block} / {backend}, o provedor devolveu o ID {native} com DOIs diferentes ({dois}). Os trabalhos permanecem separados.",
        "En {search} / {block} / {backend}, el proveedor devolvió el ID {native} con distintos DOI ({dois}). Se conservan las obras separadas.",
        "Bei {search} / {block} / {backend} trug die Anbieter-ID {native} verschiedene DOIs ({dois}). Die Werke bleiben getrennt.",
        "Pour {search} / {block} / {backend}, le fournisseur a renvoyé l’identifiant {native} avec plusieurs DOI ({dois}). Les publications restent distinctes."),
    "Project-wide records excluded": ("Registros excluídos no projeto inteiro", "Registros excluidos en todo el proyecto",
                                     "Im gesamten Projekt ausgeschlossene Datensätze", "Notices exclues dans tout le projet"),
    "Retry of {parent} (search {search})": ("Nova tentativa de {parent} (busca {search})",
        "Reintento de {parent} (búsqueda {search})", "Wiederholung von {parent} (Suche {search})",
        "Reprise de {parent} (recherche {search})"),
    "Invalid retry link for {member}. Its attempt is counted separately. {reason}": (
        "Vínculo inválido para {member}. A tentativa é contada separadamente. {reason}",
        "Enlace de reintento no válido para {member}. El intento se cuenta por separado. {reason}",
        "Ungültiger Wiederholungsverweis für {member}. Der Versuch wird getrennt gezählt. {reason}",
        "Lien de reprise invalide pour {member}. La tentative est comptée séparément. {reason}"),
    "Retry attempts disagree on reported hits for {search} / {block} / {backend} "
    "({observations}). The search hit count is unknown.": (
        "As tentativas registraram totais diferentes para {search} / {block} / {backend} ({observations}). O total é desconhecido.",
        "Los intentos registraron totales distintos para {search} / {block} / {backend} ({observations}). El total es desconocido.",
        "Abweichende Trefferzahlen für {search} / {block} / {backend} ({observations}). Die Trefferzahl ist unbekannt.",
        "Les décomptes divergent pour {search} / {block} / {backend} ({observations}). Le total est inconnu."),
    "Each attempt shows the records it retrieved. Project totals count matching retrievals and agreeing hit counts once per search, block and provider.": (
        "Cada tentativa mostra os registros recuperados. Os totais do projeto contam uma vez os registros reencontrados e as contagens concordantes por busca, bloco e provedor.",
        "Cada intento muestra los registros recuperados. Los totales del proyecto cuentan una sola vez los registros repetidos y los recuentos coincidentes por búsqueda, bloque y proveedor.",
        "Jeder Versuch zeigt seine abgerufenen Datensätze. Die Projektsummen zählen wiederholt abgerufene Datensätze und übereinstimmende Trefferzahlen je Suche, Block und Anbieter einmal.",
        "Chaque tentative indique les notices récupérées. Les totaux du projet comptent une fois les notices retrouvées et les décomptes concordants par recherche, bloc et fournisseur."),
    "Exploratory search. Project PRISMA totals omit this run.": (
        "Busca exploratória. Os totais PRISMA do projeto excluem esta busca.",
        "Búsqueda exploratoria. Los totales PRISMA del proyecto excluyen esta búsqueda.",
        "Explorative Suche. Die PRISMA-Zahlen des Projekts schließen diesen Suchlauf aus.",
        "Recherche exploratoire. Les totaux PRISMA du projet excluent cette recherche."),
    "Exploratory searches omitted from project PRISMA totals: {members}.": (
        "Buscas exploratórias excluídas dos totais PRISMA do projeto: {members}.",
        "Búsquedas exploratorias excluidas de los totales PRISMA del proyecto: {members}.",
        "Von den PRISMA-Zahlen des Projekts ausgeschlossene explorative Suchen: {members}.",
        "Recherches exploratoires exclues des totaux PRISMA du projet : {members}."),
    "Partial": ("Parcial", "Parcial", "Teilweise", "Partiel"),
    "Complete": ("Completa", "Completa", "Vollständig", "Complet"),
    "{n} (partial retrieval)": ("{n} (recuperação parcial)", "{n} (recuperación parcial)",
                                "{n} (teilweiser Abruf)", "{n} (récupération partielle)"),
    "Review these archive diagnostics before interpreting the results.": (
        "Consulte o diagnóstico do arquivo antes de interpretar os resultados.",
        "Revise el diagnóstico del archivo antes de interpretar los resultados.",
        "Prüfen Sie diese Archivdiagnose vor der Interpretation der Ergebnisse.",
        "Consulter ce diagnostic d’archive avant d’interpréter les résultats."),
    "{member}: Unpaywall, {n} unresolved of {total} DOIs ({reasons}); see oa.json.": (
        "{member}: Unpaywall, {n} de {total} DOIs sem resposta ({reasons}); consulte oa.json.",
        "{member}: Unpaywall, {n} de {total} DOI sin resolver ({reasons}); véase oa.json.",
        "{member}: Unpaywall, {n} von {total} DOIs ungeklärt ({reasons}); siehe oa.json.",
        "{member} : Unpaywall, {n} DOI non résolus sur {total} ({reasons}) ; voir oa.json."),
    "{n} records retained for duplicate review. {titles}": (
        "{n} registros mantidos para revisão de duplicatas. {titles}",
        "{n} registros conservados para revisar posibles duplicados. {titles}",
        "{n} Datensätze zur Dublettenprüfung beibehalten. {titles}",
        "{n} références conservées pour vérification des doublons. {titles}"),
    "Screening totals for this selection have not been recorded.": (
        "Os totais de triagem para esta seleção ainda não foram registrados.",
        "Aún no se han registrado los totales de cribado de esta selección.",
        "Für diese Auswahl wurden keine Screening-Zahlen erfasst.",
        "Les totaux de sélection pour ce périmètre n’ont pas été consignés."),
    "Incomplete ({n} known)": ("Incompleto ({n} conhecidos)", "Incompleto ({n} conocidos)",
                               "Unvollständig ({n} bekannt)", "Incomplet ({n} connus)"),
    ". Manual database totals remain unknown until a search count is recorded": (
        ". Os totais das bases importadas manualmente ficam desconhecidos até o registro da contagem da busca",
        ". Los totales de las bases importadas manualmente siguen sin conocerse hasta que se registra el recuento de la búsqueda",
        ". Bei manuellen Datenbankexporten bleibt die Trefferzahl unbekannt, bis sie erfasst wird",
        ". Le total d’un export manuel reste inconnu jusqu’à la saisie du nombre de résultats de la recherche"),
    "not recorded": ("não registrado", "sin registrar", "nicht erfasst", "non renseigné"),
    "DOI match or corroborated full title, year and authors; {n} duplicates removed": (
        "Correspondência de DOI ou de título completo, ano e autores; {n} duplicatas removidas",
        "Coincidencia de DOI o de título completo, año y autores; {n} duplicados eliminados",
        "Übereinstimmung von DOI oder vollständigem Titel, Jahr und Autoren; {n} Dubletten entfernt",
        "Concordance du DOI ou du titre complet, de l’année et des auteurs ; {n} doublons éliminés"),
    # --- titles and metadata --------------------------------------------------
    "Literature search report -- {name}": (
        "Relatório de busca bibliográfica -- {name}",
        "Informe de búsqueda bibliográfica -- {name}",
        "Bericht zur Literaturrecherche -- {name}",
        "Rapport de recherche bibliographique -- {name}"),
    "Literature search report -- run {stamp}": (
        "Relatório de busca bibliográfica -- execução {stamp}",
        "Informe de búsqueda bibliográfica -- ejecución {stamp}",
        "Bericht zur Literaturrecherche -- Lauf {stamp}",
        "Rapport de recherche bibliographique -- exécution {stamp}"),
    "Generated by scitech-librarian {version} (report level: {level}). Every number below is "
    "reproducible from the archived {what} `{dir}`.": (
        "Gerado por scitech-librarian {version} (nível do relatório: {level}). Todos os números "
        "abaixo são reproduzíveis a partir do {what} arquivado `{dir}`.",
        "Generado por scitech-librarian {version} (nivel del informe: {level}). Todas las cifras "
        "siguientes son reproducibles a partir del {what} archivado `{dir}`.",
        "Erstellt von scitech-librarian {version} (Berichtsstufe: {level}). Jede Zahl unten ist aus "
        "dem archivierten {what} `{dir}` reproduzierbar.",
        "Généré par scitech-librarian {version} (niveau du rapport : {level}). Chaque nombre "
        "ci-dessous est reproductible à partir du {what} archivé `{dir}`."),
    "research directory": ("diretório de pesquisa", "directorio de investigación",
                           "Forschungsverzeichnis", "répertoire de recherche"),
    "run directory": ("diretório da execução", "directorio de la ejecución",
                      "Laufverzeichnis", "répertoire de l'exécution"),
    "counts only (no records fetched)": (
        "apenas contagens (nenhum registro baixado)", "solo recuentos (no se descargaron registros)",
        "nur Trefferzahlen (keine Datensätze abgerufen)", "décomptes seulement (aucune référence téléchargée)"),
    "full fetch, up to {limit} records per block and backend": (
        "coleta completa, até {limit} registros por bloco e backend",
        "descarga completa, hasta {limit} registros por bloque y backend",
        "vollständiger Abruf, bis zu {limit} Datensätze je Block und Backend",
        "téléchargement complet, jusqu'à {limit} références par bloc et backend"),
    "n/a": ("n/d", "n/d", "k. A.", "s. o."),
    "Search dates": ("Datas das buscas", "Fechas de las búsquedas", "Suchdaten", "Dates des recherches"),
    "Run started": ("Início da execução", "Inicio de la ejecución", "Laufbeginn", "Début de l'exécution"),
    "Project": ("Projeto", "Proyecto", "Projekt", "Projet"),
    "Description": ("Descrição", "Descripción", "Beschreibung", "Description"),
    "Sources": ("Fontes", "Fuentes", "Quellen", "Sources"),
    "{runs} automated run(s), {manual} manual source(s)": (
        "{runs} execução(ões) automatizada(s), {manual} fonte(s) manual(is)",
        "{runs} ejecución(es) automatizada(s), {manual} fuente(s) manual(es)",
        "{runs} automatisierte(r) Lauf/Läufe, {manual} manuelle Quelle(n)",
        "{runs} exécution(s) automatisée(s), {manual} source(s) manuelle(s)"),
    "Duration": ("Duração", "Duración", "Dauer", "Durée"),
    "Query file": ("Arquivo de consultas", "Archivo de consultas", "Abfragedatei", "Fichier de requêtes"),
    "Blocks": ("Blocos", "Bloques", "Blöcke", "Blocs"),
    "Backends / sources": ("Backends / fontes", "Backends / fuentes", "Backends / Quellen", "Backends / sources"),
    "Mode": ("Modo", "Modo", "Modus", "Mode"),
    "Non-curated venue filter": ("Filtro de veículos não curados", "Filtro de fuentes no curadas",
                                 "Filter für nicht kuratierte Quellen", "Filtre des supports non curatés"),
    "off (--keep-junk)": ("desligado (--keep-junk)", "desactivado (--keep-junk)",
                          "aus (--keep-junk)", "désactivé (--keep-junk)"),
    "on": ("ligado", "activado", "an", "activé"),
    "Open-access lookup": ("Consulta de acesso aberto", "Consulta de acceso abierto",
                           "Open-Access-Abfrage", "Recherche de libre accès"),
    "status saved in references": ("situação registrada nas referências", "estado guardado en las referencias",
                                   "Status in den Referenzen gespeichert", "statut consigné dans les références"),
    "not run": ("não executada", "no ejecutada", "nicht ausgeführt", "non exécutée"),
    "Journal metrics": ("Métricas de periódicos", "Métricas de revistas",
                        "Zeitschriftenmetriken", "Indicateurs des revues"),
    "on file for {n} journals": ("registradas para {n} periódicos", "registradas para {n} revistas",
                                 "für {n} Zeitschriften hinterlegt", "enregistrés pour {n} revues"),
    "none (journals.py fetch)": ("nenhuma (journals.py fetch)", "ninguna (journals.py fetch)",
                                 "keine (journals.py fetch)", "aucun (journals.py fetch)"),
    "Filters": ("Filtros", "Filtros", "Filter", "Filtres"),
    "none": ("nenhum", "ninguno", "keine", "aucun"),
    "Interrupted": ("Interrompida", "Interrumpida", "Abgebrochen", "Interrompue"),
    "yes -- partial run": ("sim -- execução parcial", "sí -- ejecución parcial",
                           "ja -- unvollständiger Lauf", "oui -- exécution partielle"),
    "no": ("não", "no", "nein", "non"),
    "yes": ("sim", "sí", "ja", "oui"),
    "Item": ("Item", "Elemento", "Punkt", "Élément"),
    "Value": ("Valor", "Valor", "Wert", "Valeur"),

    # --- sources (project) ------------------------------------------------------
    "Every search that feeds this report, oldest first. 'New here' counts unique records that no "
    "earlier source had found -- what each search added.": (
        "Todas as buscas que alimentam este relatório, da mais antiga à mais recente. 'Novos aqui' "
        "conta os registros únicos que nenhuma fonte anterior havia encontrado -- o que cada busca "
        "acrescentou.",
        "Todas las búsquedas que alimentan este informe, de la más antigua a la más reciente. "
        "'Nuevos aquí' cuenta los registros únicos que ninguna fuente anterior había encontrado -- "
        "lo que aportó cada búsqueda.",
        "Jede Suche, die in diesen Bericht einfließt, älteste zuerst. 'Neu hier' zählt eindeutige "
        "Datensätze, die keine frühere Quelle gefunden hatte -- was jede Suche beigetragen hat.",
        "Chaque recherche alimentant ce rapport, de la plus ancienne à la plus récente. « Nouvelles "
        "ici » compte les références uniques qu'aucune source antérieure n'avait trouvées -- ce que "
        "chaque recherche a apporté."),
    "Source": ("Fonte", "Fuente", "Quelle", "Source"),
    "Kind": ("Tipo", "Tipo", "Art", "Type"),
    "Date": ("Data", "Fecha", "Datum", "Date"),
    "Method": ("Método", "Método", "Methode", "Méthode"),
    "Records": ("Registros", "Registros", "Datensätze", "Références"),
    "New here": ("Novos aqui", "Nuevos aquí", "Neu hier", "Nouvelles ici"),
    "Label / origin": ("Rótulo / origem", "Etiqueta / origen", "Bezeichnung / Herkunft", "Étiquette / origine"),

    # --- search strategy ----------------------------------------------------------
    "Search strategy": ("Estratégia de busca", "Estrategia de búsqueda", "Suchstrategie", "Stratégie de recherche"),
    "Each block is one structural query -- a conjunction of synonym groups, (a OR b) AND (c OR d) -- "
    "rendered into every backend's native grammar. The strings below are exactly what was sent "
    "(PRISMA-S item 8){tail}": (
        "Cada bloco é uma consulta estrutural -- uma conjunção de grupos de sinônimos, (a OR b) AND "
        "(c OR d) -- traduzida para a gramática nativa de cada backend. As cadeias abaixo são "
        "exatamente o que foi enviado (item 8 do PRISMA-S){tail}",
        "Cada bloque es una consulta estructural -- una conjunción de grupos de sinónimos, (a OR b) "
        "AND (c OR d) -- traducida a la gramática nativa de cada backend. Las cadenas siguientes son "
        "exactamente lo que se envió (ítem 8 de PRISMA-S){tail}",
        "Jeder Block ist eine strukturelle Abfrage -- eine Konjunktion von Synonymgruppen, (a OR b) "
        "AND (c OR d) -- in die native Grammatik jedes Backends übersetzt. Die Zeichenketten unten "
        "wurden genau so gesendet (PRISMA-S Punkt 8){tail}",
        "Chaque bloc est une requête structurelle -- une conjonction de groupes de synonymes, (a OR b) "
        "AND (c OR d) -- traduite dans la grammaire native de chaque backend. Les chaînes ci-dessous "
        "sont exactement ce qui a été envoyé (élément 8 de PRISMA-S){tail}"),
    ", from the most recent run of each block.": (
        ", da execução mais recente de cada bloco.", ", de la ejecución más reciente de cada bloque.",
        ", aus dem jeweils letzten Lauf jedes Blocks.", ", issues de l'exécution la plus récente de chaque bloc."),
    "Block {n}: {title}": ("Bloco {n}: {title}", "Bloque {n}: {title}", "Block {n}: {title}", "Bloc {n} : {title}"),
    "Purpose: {note}": ("Finalidade: {note}", "Propósito: {note}", "Zweck: {note}", "Objectif : {note}"),
    "arXiv receives groups {groups} only (nested-boolean limitation).": (
        "O arXiv recebe apenas os grupos {groups} (limitação de booleanos aninhados).",
        "arXiv recibe solo los grupos {groups} (limitación de booleanos anidados).",
        "arXiv erhält nur die Gruppen {groups} (Einschränkung bei verschachtelten Booleschen Ausdrücken).",
        "arXiv ne reçoit que les groupes {groups} (limitation des booléens imbriqués)."),
    "Backend": ("Backend", "Backend", "Backend", "Backend"),
    "Query string sent": ("Cadeia de consulta enviada", "Cadena de consulta enviada",
                          "Gesendete Abfrage", "Chaîne de requête envoyée"),

    # --- results summary ------------------------------------------------------------
    "Results summary": ("Resumo dos resultados", "Resumen de resultados", "Ergebnisübersicht", "Synthèse des résultats"),
    "Block": ("Bloco", "Bloque", "Block", "Bloc"),
    "Identified": ("Identificados", "Identificados", "Identifiziert", "Identifiées"),
    "Retrieved": ("Recuperados", "Recuperados", "Abgerufen", "Récupérées"),
    "Unique": ("Únicos", "Únicos", "Eindeutig", "Uniques"),
    "New to project": ("Novos no projeto", "Nuevos en el proyecto", "Neu im Projekt", "Nouvelles dans le projet"),
    "The reference list shows project discoveries in this update. Retrieval and PRISMA totals "
    "cover all selected records.": (
        "A lista de referências mostra as descobertas do projeto nesta atualização. Os totais de "
        "registros recuperados e do fluxo PRISMA abrangem todos os registros selecionados.",
        "La lista de referencias muestra los hallazgos del proyecto en esta actualización. Los "
        "totales de registros recuperados y del flujo PRISMA abarcan todos los registros seleccionados.",
        "Das Literaturverzeichnis zeigt die in dieser Aktualisierung neu entdeckten Referenzen. "
        "Die Abrufzahlen und die PRISMA-Angaben umfassen alle ausgewählten Datensätze.",
        "La liste des références présente les découvertes du projet lors de cette mise à jour. "
        "Les totaux de références récupérées et du diagramme PRISMA couvrent toutes les références sélectionnées."),
    "Total": ("Total", "Total", "Gesamt", "Total"),
    "Identified counts depend on database coverage and query syntax{proj}. Retrieved counts "
    "downloaded or ingested records before the venue filter. Unique counts the retained "
    "references after deduplication.": (
        "As contagens de identificação dependem da cobertura das bases e da sintaxe da consulta{proj}. "
        "Os registros recuperados foram baixados ou importados antes do filtro de veículos. Os únicos "
        "são as referências mantidas após a deduplicação.",
        "Las cifras de identificación dependen de la cobertura de las bases y la sintaxis de búsqueda{proj}. "
        "Los registros recuperados se descargaron o importaron antes del filtro de fuentes. Los únicos "
        "son las referencias conservadas tras la deduplicación.",
        "Die Trefferzahlen hängen von Datenbankabdeckung und Abfragesyntax ab{proj}. Als abgerufen zählen "
        "vor dem Quellenfilter heruntergeladene oder importierte Datensätze. Eindeutig sind die nach "
        "der Dublettenbereinigung beibehaltenen Referenzen.",
        "Les nombres de résultats dépendent de la couverture des bases et de la syntaxe de recherche{proj}. "
        "Les références récupérées ont été téléchargées ou importées avant le filtre des supports. Les "
        "références uniques sont celles conservées après dédoublonnage."),
    "Failed calls: {calls}.": ("Chamadas com falha: {calls}.", "Llamadas fallidas: {calls}.",
                               "Fehlgeschlagene Aufrufe: {calls}.", "Appels en échec : {calls}."),

    # --- timeline -----------------------------------------------------------------------
    "Timeline": ("Linha do tempo", "Cronología", "Zeitverlauf", "Chronologie"),
    "Per-block hit totals in each automated run (sum over backends), oldest first; drift shows how "
    "the indexes -- or the queries -- changed.": (
        "Totais de acertos por bloco em cada execução automatizada (soma dos backends), da mais "
        "antiga à mais recente; a deriva mostra como os índices -- ou as consultas -- mudaram.",
        "Totales de aciertos por bloque en cada ejecución automatizada (suma de los backends), de la "
        "más antigua a la más reciente; la deriva muestra cómo cambiaron los índices -- o las consultas.",
        "Treffersummen je Block in jedem automatisierten Lauf (Summe über Backends), älteste zuerst; "
        "die Drift zeigt, wie sich die Indizes -- oder die Abfragen -- verändert haben.",
        "Totaux de résultats par bloc pour chaque exécution automatisée (somme des backends), de la "
        "plus ancienne à la plus récente ; la dérive montre comment les index -- ou les requêtes -- ont changé."),
    "When records entered the project": ("Quando os registros entraram no projeto",
                                         "Cuándo entraron los registros en el proyecto",
                                         "Wann Datensätze ins Projekt kamen",
                                         "Quand les références sont entrées dans le projet"),
    "Month": ("Mês", "Mes", "Monat", "Mois"),
    "Records first seen": ("Registros vistos pela primeira vez", "Registros vistos por primera vez",
                           "Erstmals gesehene Datensätze", "Références vues pour la première fois"),

    # --- PRISMA ---------------------------------------------------------------------------
    "PRISMA 2020 flow": ("Fluxo PRISMA 2020", "Flujo PRISMA 2020", "PRISMA-2020-Flussdiagramm", "Flux PRISMA 2020"),
    "Records identified from databases": (
        "Registros identificados em bases de dados", "Registros identificados en bases de datos",
        "Über Datenbanken identifizierte Datensätze", "Références identifiées dans les bases de données"),
    "Records identified via other methods": (
        "Registros identificados por outros métodos", "Registros identificados por otros métodos",
        "Über andere Methoden identifizierte Datensätze", "Références identifiées par d'autres méthodes"),
    "Records retrieved (downloaded / ingested)": (
        "Registros recuperados (baixados / importados)", "Registros recuperados (descargados / importados)",
        "Abgerufene Datensätze (heruntergeladen / importiert)", "Références récupérées (téléchargées / importées)"),
    "Removed before screening: automation (non-curated venues)": (
        "Removidos antes da triagem: automação (veículos não curados)",
        "Eliminados antes del cribado: automatización (fuentes no curadas)",
        "Vor der Sichtung entfernt: Automatisierung (nicht kuratierte Quellen)",
        "Retirées avant la sélection : automatisation (supports non curatés)"),
    "Removed before screening: duplicates": (
        "Removidos antes da triagem: duplicatas", "Eliminados antes del cribado: duplicados",
        "Vor der Sichtung entfernt: Duplikate", "Retirées avant la sélection : doublons"),
    "Records to screen (unique)": ("Registros a triar (únicos)", "Registros por cribar (únicos)",
                                   "Zu sichtende Datensätze (eindeutig)", "Références à sélectionner (uniques)"),
    "Records screened": ("Registros triados", "Registros cribados", "Gesichtete Datensätze", "Références examinées"),
    " (assumed = unique)": (" (assumido = únicos)", " (se asume = únicos)",
                            " (angenommen = eindeutig)", " (supposé = uniques)"),
    "Records excluded at screening": ("Registros excluídos na triagem", "Registros excluidos en el cribado",
                                      "Bei der Sichtung ausgeschlossene Datensätze",
                                      "Références exclues à la sélection"),
    "Reports sought for retrieval": ("Relatos buscados para recuperação", "Informes buscados para su recuperación",
                                     "Zur Beschaffung gesuchte Berichte", "Rapports recherchés pour récupération"),
    "Reports not retrieved": ("Relatos não recuperados", "Informes no recuperados",
                              "Nicht beschaffte Berichte", "Rapports non récupérés"),
    "Reports assessed for eligibility": ("Relatos avaliados quanto à elegibilidade",
                                         "Informes evaluados para elegibilidad",
                                         "Auf Eignung geprüfte Berichte", "Rapports évalués pour éligibilité"),
    "  excluded: {reason}": ("  excluídos: {reason}", "  excluidos: {reason}",
                             "  ausgeschlossen: {reason}", "  exclus : {reason}"),
    "Other methods: reports sought": ("Outros métodos: relatos buscados", "Otros métodos: informes buscados",
                                      "Andere Methoden: gesuchte Berichte", "Autres méthodes : rapports recherchés"),
    "Other methods: reports not retrieved": ("Outros métodos: relatos não recuperados",
                                             "Otros métodos: informes no recuperados",
                                             "Andere Methoden: nicht beschaffte Berichte",
                                             "Autres méthodes : rapports non récupérés"),
    "Other methods: reports assessed": ("Outros métodos: relatos avaliados", "Otros métodos: informes evaluados",
                                        "Andere Methoden: geprüfte Berichte", "Autres méthodes : rapports évalués"),
    "  other methods, excluded: {reason}": ("  outros métodos, excluídos: {reason}",
                                            "  otros métodos, excluidos: {reason}",
                                            "  andere Methoden, ausgeschlossen: {reason}",
                                            "  autres méthodes, exclus : {reason}"),
    "Studies included": ("Estudos incluídos", "Estudios incluidos", "Eingeschlossene Studien", "Études incluses"),
    "Reports of included studies": ("Relatos dos estudos incluídos", "Informes de los estudios incluidos",
                                    "Berichte eingeschlossener Studien", "Rapports des études incluses"),
    "Stage": ("Etapa", "Etapa", "Stufe", "Étape"),
    "Manual figures come from {file}. '--' marks an unknown or provisional count. "
    "Identified counts are database-reported hits. Retrieved counts include records "
    "downloaded up to `--limit` and records imported manually.": (
        "As contagens manuais vêm de {file}. '--' indica uma contagem desconhecida ou provisória. "
        "Os resultados identificados são os informados pelas bases. Os registros recuperados incluem os baixados "
        "até o limite definido por `--limit` e os importados manualmente.",
        "Las cifras manuales proceden de {file}. '--' indica un recuento desconocido o provisional. "
        "Los resultados identificados son los comunicados por las bases de datos. Los registros recuperados incluyen "
        "los descargados hasta el límite fijado por `--limit` y los importados manualmente.",
        "Die manuell erfassten Zahlen stammen aus {file}. '--' kennzeichnet eine unbekannte oder vorläufige Zahl. "
        "Als identifiziert gelten die von den Datenbanken gemeldeten Treffer. Abgerufene Datensätze umfassen "
        "Downloads bis zur mit `--limit` festgelegten Grenze und manuelle Importe.",
        "Les chiffres saisis manuellement proviennent de {file}. « -- » indique un nombre inconnu ou provisoire. "
        "Les résultats identifiés sont ceux annoncés par les bases. Les notices récupérées comprennent les notices "
        "téléchargées dans la limite fixée par `--limit` et les notices importées manuellement."),
    "PRISMA-S search-reporting checklist": ("Lista de verificação PRISMA-S para relato da busca",
                                            "Lista de verificación PRISMA-S para el informe de la búsqueda",
                                            "PRISMA-S-Checkliste zur Berichterstattung der Suche",
                                            "Liste de contrôle PRISMA-S pour le compte rendu de la recherche"),
    "Requirement": ("Requisito", "Requisito", "Anforderung", "Exigence"),
    "This search": ("Esta busca", "Esta búsqueda", "Diese Suche", "Cette recherche"),

    # PRISMA-S item names (Rethlefsen et al. 2021)
    "Database name": ("Nome da base de dados", "Nombre de la base de datos", "Datenbankname", "Nom de la base de données"),
    "Multi-database searching": ("Busca em múltiplas bases", "Búsqueda en múltiples bases",
                                 "Suche in mehreren Datenbanken", "Recherche multi-bases"),
    "Study registries": ("Registros de estudos", "Registros de estudios", "Studienregister", "Registres d'études"),
    "Online resources and browsing": ("Recursos on-line e navegação", "Recursos en línea y navegación",
                                      "Online-Ressourcen und Browsing", "Ressources en ligne et navigation"),
    "Citation searching": ("Busca por citações", "Búsqueda de citas", "Zitationssuche", "Recherche par citations"),
    "Contacts": ("Contatos", "Contactos", "Kontakte", "Contacts"),
    "Other methods": ("Outros métodos", "Otros métodos", "Andere Methoden", "Autres méthodes"),
    "Full search strategies": ("Estratégias de busca completas", "Estrategias de búsqueda completas",
                               "Vollständige Suchstrategien", "Stratégies de recherche complètes"),
    "Limits and restrictions": ("Limites e restrições", "Límites y restricciones",
                                "Limits und Einschränkungen", "Limites et restrictions"),
    "Search filters": ("Filtros de busca", "Filtros de búsqueda", "Suchfilter", "Filtres de recherche"),
    "Prior work": ("Trabalhos anteriores", "Trabajos previos", "Vorarbeiten", "Travaux antérieurs"),
    "Updates": ("Atualizações", "Actualizaciones", "Aktualisierungen", "Mises à jour"),
    "Dates of searches": ("Datas das buscas", "Fechas de las búsquedas", "Suchdaten", "Dates des recherches"),
    "Peer review": ("Revisão por pares", "Revisión por pares", "Begutachtung", "Relecture par les pairs"),
    "Total records": ("Total de registros", "Total de registros", "Gesamtzahl der Datensätze", "Total des références"),
    "Deduplication": ("Deduplicação", "Deduplicación", "Deduplizierung", "Dédoublonnage"),

    # PRISMA-S automatic values
    "{dbs} (documented public APIs)": ("{dbs} (APIs públicas documentadas)", "{dbs} (API públicas documentadas)",
                                       "{dbs} (dokumentierte öffentliche APIs)", "{dbs} (API publiques documentées)"),
    "Manual database exports: {names}": ("Exportações manuais de bases: {names}",
                                        "Exportaciones manuales de bases de datos: {names}",
                                        "Manuelle Datenbankexporte: {names}",
                                        "Exports manuels de bases de données : {names}"),
    "1 database, one structural query per block rendered into each native grammar; see Search strategy": (
        "1 base de dados, uma consulta estrutural por bloco traduzida para a gramática nativa; ver "
        "Estratégia de busca",
        "1 base de datos, una consulta estructural por bloque traducida a la gramática nativa; véase "
        "Estrategia de búsqueda",
        "1 Datenbank, eine strukturelle Abfrage je Block in die native Grammatik übersetzt; siehe "
        "Suchstrategie",
        "1 base de données, une requête structurelle par bloc traduite dans la grammaire native ; voir "
        "Stratégie de recherche"),
    "{n} databases, one structural query per block rendered into each native grammar; see Search strategy": (
        "{n} bases de dados, uma consulta estrutural por bloco traduzida para cada gramática nativa; "
        "ver Estratégia de busca",
        "{n} bases de datos, una consulta estructural por bloque traducida a cada gramática nativa; "
        "véase Estrategia de búsqueda",
        "{n} Datenbanken, eine strukturelle Abfrage je Block in jede native Grammatik übersetzt; siehe "
        "Suchstrategie",
        "{n} bases de données, une requête structurelle par bloc traduite dans chaque grammaire "
        "native ; voir Stratégie de recherche"),
    "none recorded": ("nenhum registrado", "ninguno registrado", "keine erfasst", "aucun enregistré"),
    "not performed": ("não realizada", "no realizada", "nicht durchgeführt", "non effectuée"),
    "reported verbatim per backend under Search strategy; archived in queries.json{tail}": (
        "relatadas literalmente por backend em Estratégia de busca; arquivadas em queries.json{tail}",
        "reportadas literalmente por backend en Estrategia de búsqueda; archivadas en queries.json{tail}",
        "je Backend wörtlich unter Suchstrategie wiedergegeben; archiviert in queries.json{tail}",
        "reproduites mot pour mot par backend sous Stratégie de recherche ; archivées dans queries.json{tail}"),
    " of each run": (" de cada execução", " de cada ejecución", " jedes Laufs", " de chaque exécution"),
    "counts only, no records": ("apenas contagens, sem registros", "solo recuentos, sin registros",
                                "nur Trefferzahlen, keine Datensätze", "décomptes seulement, aucune référence"),
    "record download capped at {limit} per block and backend, in provider order": (
        "download de registros limitado a {limit} por bloco e backend, na ordem do provedor",
        "descarga de registros limitada a {limit} por bloque y backend, en el orden del proveedor",
        "Datensatzabruf auf {limit} je Block und Backend begrenzt, in der Reihenfolge des Anbieters",
        "téléchargement des références plafonné à {limit} par bloc et backend, dans l’ordre du fournisseur"),
    "; no date, language or document-type limits applied": (
        "; sem limites de data, idioma ou tipo de documento",
        "; sin límites de fecha, idioma ni tipo de documento",
        "; keine Einschränkung nach Datum, Sprache oder Dokumenttyp",
        " ; aucune limite de date, de langue ou de type de document"),
    "; report filters: {filters}": ("; filtros do relatório: {filters}", "; filtros del informe: {filters}",
                                    "; Berichtsfilter: {filters}", " ; filtres du rapport : {filters}"),
    "venue filter {filt}": ("filtro de veículos {filt}", "filtro de fuentes {filt}",
                            "Quellenfilter {filt}", "filtre des supports {filt}"),
    "off": ("desligado", "desactivado", "aus", "désactivé"),
    "on: records from non-curated repositories (Zenodo, Figshare, SSRN...) removed": (
        "ligado: registros de repositórios não curados (Zenodo, Figshare, SSRN...) removidos",
        "activado: registros de repositorios no curados (Zenodo, Figshare, SSRN...) eliminados",
        "an: Datensätze aus nicht kuratierten Repositorien (Zenodo, Figshare, SSRN...) entfernt",
        "activé : références des dépôts non curatés (Zenodo, Figshare, SSRN...) retirées"),
    "{n} earlier run(s) archived; counts tracked in counts_history.csv": (
        "{n} execução(ões) anterior(es) arquivada(s); contagens acompanhadas em counts_history.csv",
        "{n} ejecución(es) anterior(es) archivada(s); recuentos registrados en counts_history.csv",
        "{n} frühere(r) Lauf/Läufe archiviert; Trefferzahlen in counts_history.csv verfolgt",
        "{n} exécution(s) antérieure(s) archivée(s) ; décomptes suivis dans counts_history.csv"),
    "{n} run(s) combined; see Timeline": ("{n} execução(ões) combinada(s); ver Linha do tempo",
                                          "{n} ejecución(es) combinada(s); véase Cronología",
                                          "{n} Lauf/Läufe zusammengeführt; siehe Zeitverlauf",
                                          "{n} exécution(s) combinée(s) ; voir Chronologie"),
    "Incomplete": ("Incompleto", "Incompleto", "Unvollständig", "Incomplet"),
    "Count history unavailable": ("Histórico de contagens indisponível", "Historial de recuentos no disponible",
                                  "Trefferzahlverlauf nicht verfügbar", "Historique des décomptes indisponible"),
    "No strictly earlier start is recorded in the count history": (
        "O histórico de contagens não registra nenhum início estritamente anterior",
        "El historial de recuentos no registra ningún inicio estrictamente anterior",
        "Im Trefferzahlverlauf ist kein früherer Startzeitpunkt verzeichnet",
        "L’historique des décomptes ne mentionne aucune heure de début strictement antérieure"),
    "searched on {date}": ("buscado em {date}", "búsqueda realizada el {date}",
                           "gesucht am {date}", "recherche effectuée le {date}"),
    "{n} identified from databases": ("{n} identificados em bases de dados", "{n} identificados en bases de datos",
                                      "{n} über Datenbanken identifiziert", "{n} identifiées dans les bases de données"),
    ", {n} via other methods": (", {n} por outros métodos", ", {n} por otros métodos",
                                ", {n} über andere Methoden", ", {n} par d'autres méthodes"),
    "; {r} retrieved; {u} unique": ("; {r} recuperados; {u} únicos", "; {r} recuperados; {u} únicos",
                                    "; {r} abgerufen; {u} eindeutig", " ; {r} récupérées ; {u} uniques"),
    "exact DOI match, else first 90 characters of the lower-cased title; {n} duplicates removed": (
        "DOI idêntico ou, na falta, os 90 primeiros caracteres do título em minúsculas; {n} duplicatas "
        "removidas",
        "DOI idéntico o, en su defecto, los 90 primeros caracteres del título en minúsculas; {n} "
        "duplicados eliminados",
        "exakte DOI-Übereinstimmung, sonst die ersten 90 Zeichen des kleingeschriebenen Titels; {n} "
        "Duplikate entfernt",
        "DOI identique, sinon les 90 premiers caractères du titre en minuscules ; {n} doublons retirés"),
    "not applicable": ("não se aplica", "no aplicable", "nicht zutreffend", "sans objet"),
    "to be completed": ("a preencher", "por completar", "noch auszufüllen", "à compléter"),

    # --- records ------------------------------------------------------------------------------
    "Top {n} records per block": ("{n} principais registros por bloco", "{n} registros principales por bloque",
                                  "Top {n} Datensätze je Block", "{n} premières références par bloc"),
    "Deduplicated across sources, sorted by {sort}.{tail}": (
        "Deduplicados entre fontes, ordenados por {sort}.{tail}",
        "Deduplicados entre fuentes, ordenados por {sort}.{tail}",
        "Über Quellen dedupliziert, sortiert nach {sort}.{tail}",
        "Dédoublonnées entre sources, triées par {sort}.{tail}"),
    " The complete set is in all_records.csv / .ris of each run.": (
        " O conjunto completo está em all_records.csv / .ris de cada execução.",
        " El conjunto completo está en all_records.csv / .ris de cada ejecución.",
        " Der vollständige Satz liegt in all_records.csv / .ris jedes Laufs.",
        " L'ensemble complet se trouve dans all_records.csv / .ris de chaque exécution."),
    " The complete set is in all_records.csv / .ris.": (
        " O conjunto completo está em all_records.csv / .ris.",
        " El conjunto completo está en all_records.csv / .ris.",
        " Der vollständige Satz liegt in all_records.csv / .ris.",
        " L'ensemble complet se trouve dans all_records.csv / .ris."),
    "Block {n} ({k} unique)": ("Bloco {n} ({k} únicos)", "Bloque {n} ({k} únicos)",
                               "Block {n} ({k} eindeutig)", "Bloc {n} ({k} uniques)"),
    "(no authors)": ("(sem autores)", "(sin autores)", "(keine Autoren)", "(sans auteurs)"),
    "Cited by {k}.": ("Citado por {k}.", "Citado por {k}.", "Zitiert von {k}.", "Cité par {k}."),
    "Citation count unknown.": ("Número de citações desconhecido.", "Número de citas desconocido.",
                                "Zitationszahl unbekannt.", "Nombre de citations inconnu."),
    "New project references": ("Novas referências no projeto", "Nuevas referencias en el proyecto",
                               "Neue Referenzen im Projekt", "Nouvelles références dans le projet"),
    " First seen in project on {date}.": (
        " Primeiro registro no projeto em {date}.", " Primer registro en el proyecto el {date}.",
        " Erstmals im Projekt erfasst am {date}.", " Premier signalement dans le projet le {date}."),
    "First seen in project": ("Primeiro registro no projeto", "Primer registro en el proyecto",
                              "Erstmals im Projekt erfasst", "Premier signalement dans le projet"),
    "Project sources": ("Fontes do projeto", "Fuentes del proyecto", "Projektquellen", "Sources du projet"),
    " Found by: {who}.": (" Encontrado por: {who}.", " Encontrado por: {who}.",
                          " Gefunden von: {who}.", " Trouvé par : {who}."),
    " OA: {yn}": (" AA: {yn}", " AA: {yn}", " OA: {yn}", " LA : {yn}"),
    "Abstract: ": ("Resumo: ", "Resumen: ", "Abstract: ", "Résumé : "),
    "Title": ("Título", "Título", "Titel", "Titre"),
    "Authors": ("Autores", "Autores", "Autoren", "Auteurs"),
    "Year": ("Ano", "Año", "Jahr", "Année"),
    "Venue": ("Veículo", "Revista", "Zeitschrift", "Revue"),
    "Cited": ("Citações", "Citas", "Zitiert", "Citations"),
    "DOI": ("DOI", "DOI", "DOI", "DOI"),

    # --- intermediate analyses ------------------------------------------------------------------
    "Source overlap": ("Sobreposição entre fontes", "Solapamiento entre fuentes",
                       "Überschneidung der Quellen", "Recouvrement entre sources"),
    "Found only here": ("Só encontrados aqui", "Solo encontrados aquí", "Nur hier gefunden", "Trouvées ici seulement"),
    "Filtered venues": ("Veículos filtrados", "Fuentes filtradas", "Gefilterte Quellen", "Supports filtrés"),
    "'Found only here' counts unique records no other source returned -- a measure of each database's "
    "marginal contribution.": (
        "'Só encontrados aqui' conta os registros únicos que nenhuma outra fonte retornou -- uma medida "
        "da contribuição marginal de cada base.",
        "'Solo encontrados aquí' cuenta los registros únicos que ninguna otra fuente devolvió -- una "
        "medida de la contribución marginal de cada base.",
        "'Nur hier gefunden' zählt eindeutige Datensätze, die keine andere Quelle geliefert hat -- ein "
        "Maß für den Grenzbeitrag jeder Datenbank.",
        "« Trouvées ici seulement » compte les références uniques qu'aucune autre source n'a "
        "renvoyées -- une mesure de la contribution marginale de chaque base."),
    "Distributions": ("Distribuições", "Distribuciones", "Verteilungen", "Distributions"),
    "Publication year": ("Ano de publicação", "Año de publicación", "Erscheinungsjahr", "Année de publication"),
    "Top venues": ("Principais veículos", "Revistas principales", "Häufigste Zeitschriften", "Principales revues"),
    "Most frequent authors": ("Autores mais frequentes", "Autores más frecuentes",
                              "Häufigste Autorinnen und Autoren", "Auteurs les plus fréquents"),
    "Author": ("Autor", "Autor", "Autor/in", "Auteur"),
    "Open access": ("Acesso aberto", "Acceso abierto", "Open Access", "Libre accès"),
    "Of {n} references with a recorded status, {oa} have an open-access copy ({pct}%).": (
        "Das {n} referências com situação registrada, {oa} têm uma cópia em acesso aberto ({pct}%).",
        "De las {n} referencias con estado registrado, {oa} tienen una copia en acceso abierto ({pct}%).",
        "Von {n} Referenzen mit erfasstem Status haben {oa} eine Open-Access-Kopie ({pct} %).",
        "Parmi les {n} références au statut connu, {oa} disposent d’une copie en libre accès ({pct} %)."),
    "Metric: {label} ({metric}), from {dir}/journals/metrics.json (journals.py). Values are kept per "
    "year; OpenAlex figures are snapshots taken in the fetch year (the API serves only current values); "
    "the evolution table shows every year on file for venues that appear in this record set.": (
        "Métrica: {label} ({metric}), de {dir}/journals/metrics.json (journals.py). Os valores são "
        "guardados por ano; os do OpenAlex são instantâneos do ano da coleta (a API só fornece valores "
        "atuais); a tabela de evolução mostra todos os anos registrados para os veículos deste conjunto.",
        "Métrica: {label} ({metric}), de {dir}/journals/metrics.json (journals.py). Los valores se "
        "guardan por año; los de OpenAlex son instantáneas del año de la descarga (la API solo sirve "
        "valores actuales); la tabla de evolución muestra todos los años registrados para las revistas "
        "de este conjunto.",
        "Metrik: {label} ({metric}), aus {dir}/journals/metrics.json (journals.py). Werte werden je "
        "Jahr gehalten; OpenAlex-Werte sind Momentaufnahmen des Abrufjahrs (die API liefert nur "
        "aktuelle Werte); die Verlaufstabelle zeigt jedes hinterlegte Jahr für Zeitschriften dieses "
        "Datensatzes.",
        "Indicateur : {label} ({metric}), issu de {dir}/journals/metrics.json (journals.py). Les "
        "valeurs sont conservées par année ; celles d'OpenAlex sont des instantanés de l'année de "
        "collecte (l'API ne sert que les valeurs courantes) ; la table d'évolution montre chaque année "
        "enregistrée pour les revues de cet ensemble."),
    "Venues in this set by {label}": ("Veículos deste conjunto por {label}", "Revistas de este conjunto por {label}",
                                      "Zeitschriften dieses Satzes nach {label}", "Revues de cet ensemble par {label}"),
    "Q": ("Q", "Q", "Q", "Q"),
    "Legacy Q (provider unknown)": ("Q anterior (provedor desconhecido)", "Q anterior (proveedor desconocido)",
                                    "Früheres Q (Anbieter unbekannt)", "Q antérieur (fournisseur inconnu)"),
    "{label}: evolution": ("{label}: evolução", "{label}: evolución", "{label}: Verlauf", "{label} : évolution"),
    "Years": ("Anos", "Años", "Jahre", "Années"),
    "Filtered non-curated venues": ("Veículos não curados filtrados", "Fuentes no curadas filtradas",
                                    "Gefilterte nicht kuratierte Quellen", "Supports non curatés filtrés"),
    "Records removed": ("Registros removidos", "Registros eliminados", "Entfernte Datensätze", "Références retirées"),
    "Count history": ("Histórico de contagens", "Historial de recuentos", "Verlauf der Trefferzahlen", "Historique des décomptes"),
    "Per-block totals across archived runs (counts_history.csv); drift shows how the indexes -- or "
    "your queries -- changed.": (
        "Totais por bloco nas execuções arquivadas (counts_history.csv); a deriva mostra como os "
        "índices -- ou as suas consultas -- mudaram.",
        "Totales por bloque en las ejecuciones archivadas (counts_history.csv); la deriva muestra cómo "
        "cambiaron los índices -- o sus consultas.",
        "Summen je Block über archivierte Läufe (counts_history.csv); die Drift zeigt, wie sich die "
        "Indizes -- oder Ihre Abfragen -- verändert haben.",
        "Totaux par bloc sur les exécutions archivées (counts_history.csv) ; la dérive montre comment "
        "les index -- ou vos requêtes -- ont changé."),
    "Errors": ("Erros", "Errores", "Fehler", "Erreurs"),

    # --- full dumps ------------------------------------------------------------------------------
    "Per-source raw results (before deduplication)": (
        "Resultados brutos por fonte (antes da deduplicação)", "Resultados brutos por fuente (antes de la deduplicación)",
        "Rohergebnisse je Quelle (vor der Deduplizierung)", "Résultats bruts par source (avant dédoublonnage)"),
    "{stem} ({n} records)": ("{stem} ({n} registros)", "{stem} ({n} registros)",
                             "{stem} ({n} Datensätze)", "{stem} ({n} références)"),
    "Filtered records": ("Registros filtrados", "Registros filtrados", "Gefilterte Datensätze", "Références filtrées"),
    "Backend configuration": ("Configuração dos backends", "Configuración de los backends",
                              "Backend-Konfiguration", "Configuration des backends"),
    "Endpoint": ("Endpoint", "Endpoint", "Endpunkt", "Point d'accès"),
    "Auth": ("Autenticação", "Autenticación", "Auth", "Auth"),
    "Paging": ("Paginação", "Paginación", "Paginierung", "Pagination"),
    "Run log": ("Registro de execução", "Registro de ejecución", "Laufprotokoll", "Journal d'exécution"),
    "Environment": ("Ambiente", "Entorno", "Umgebung", "Environnement"),
    "Python": ("Python", "Python", "Python", "Python"),
    "Platform": ("Plataforma", "Plataforma", "Plattform", "Plateforme"),
    "Tool version": ("Versão da ferramenta", "Versión de la herramienta", "Werkzeugversion", "Version de l'outil"),
    "Report generated": ("Relatório gerado em", "Informe generado el", "Bericht erstellt am", "Rapport généré le"),

    # --- suggestions ------------------------------------------------------------------------------
    "Suggestions": ("Sugestões", "Sugerencias", "Empfehlungen", "Suggestions"),
    "Block {n}: {big} hits -- a generic term is probably driving this; tighten a group or add a more "
    "specific one before reading.": (
        "Bloco {n}: {big} acertos -- provavelmente um termo genérico está por trás disso; restrinja um "
        "grupo ou acrescente um mais específico antes de ler.",
        "Bloque {n}: {big} aciertos -- probablemente un término genérico lo explica; restrinja un grupo "
        "o añada uno más específico antes de leer.",
        "Block {n}: {big} Treffer -- wahrscheinlich treibt ein allgemeiner Begriff das an; eine Gruppe "
        "enger fassen oder eine spezifischere hinzufügen, bevor Sie lesen.",
        "Bloc {n} : {big} résultats -- un terme générique en est probablement la cause ; resserrez un "
        "groupe ou ajoutez-en un plus précis avant de lire."),
    "Block {n}: zero hits on every backend. Either the intersection is genuinely empty (a finding -- "
    "check the synonyms first) or one group is too narrow; try dropping one group and rerunning.": (
        "Bloco {n}: zero acertos em todos os backends. Ou a interseção é realmente vazia (um achado "
        "-- verifique os sinônimos primeiro) ou um grupo é estreito demais; tente remover um grupo e "
        "executar de novo.",
        "Bloque {n}: cero aciertos en todos los backends. O la intersección está realmente vacía (un "
        "hallazgo -- revise primero los sinónimos) o un grupo es demasiado estrecho; pruebe a quitar "
        "un grupo y volver a ejecutar.",
        "Block {n}: null Treffer bei jedem Backend. Entweder ist die Schnittmenge wirklich leer (ein "
        "Befund -- zuerst die Synonyme prüfen) oder eine Gruppe ist zu eng; eine Gruppe weglassen und "
        "erneut ausführen.",
        "Bloc {n} : zéro résultat sur tous les backends. Soit l'intersection est réellement vide (un "
        "constat -- vérifiez d'abord les synonymes), soit un groupe est trop étroit ; essayez de "
        "retirer un groupe et de relancer."),
    "Block {n}: only {tot} hit(s) in total -- novelty-check territory. Read every record by hand "
    "before claiming a gap, and quote the Scopus / Web of Science count in the paper.": (
        "Bloco {n}: apenas {tot} acerto(s) no total -- território de verificação de novidade. Leia cada "
        "registro à mão antes de afirmar uma lacuna e cite a contagem do Scopus / Web of Science no artigo.",
        "Bloque {n}: solo {tot} acierto(s) en total -- territorio de comprobación de novedad. Lea cada "
        "registro a mano antes de afirmar un vacío y cite el recuento de Scopus / Web of Science en el "
        "artículo.",
        "Block {n}: nur {tot} Treffer insgesamt -- Neuheitsprüfung. Jeden Datensatz von Hand lesen, "
        "bevor eine Lücke behauptet wird, und die Scopus-/Web-of-Science-Zahl im Artikel angeben.",
        "Bloc {n} : seulement {tot} résultat(s) au total -- territoire de vérification de nouveauté. "
        "Lisez chaque référence à la main avant d'affirmer une lacune, et citez le décompte Scopus / "
        "Web of Science dans l'article."),
    "Block {n}: counts differ >20x across backends ({lo} to {hi}); grammar and coverage diverge, so "
    "do not compare these numbers -- discover here, quote one source.": (
        "Bloco {n}: as contagens diferem >20x entre backends ({lo} a {hi}); gramática e cobertura "
        "divergem, portanto não compare esses números -- descubra aqui, cite uma única fonte.",
        "Bloque {n}: los recuentos difieren >20x entre backends ({lo} a {hi}); la gramática y la "
        "cobertura divergen, así que no compare estas cifras -- descubra aquí, cite una sola fuente.",
        "Block {n}: Trefferzahlen unterscheiden sich >20x zwischen Backends ({lo} bis {hi}); Grammatik "
        "und Abdeckung weichen ab, diese Zahlen also nicht vergleichen -- hier entdecken, eine Quelle "
        "zitieren.",
        "Bloc {n} : les décomptes diffèrent de plus de 20x entre backends ({lo} à {hi}) ; grammaire et "
        "couverture divergent, ne comparez donc pas ces nombres -- explorez ici, citez une seule source."),
    "This was a counts-only run: no records were fetched, so the record sections and the "
    "deduplicated set are empty. Rerun without `--counts-only` for records, RIS and PRISMA numbers.": (
        "Esta execução foi apenas de contagens: nenhum registro foi baixado, então as seções de "
        "registros e o conjunto deduplicado estão vazios. Execute de novo sem `--counts-only` para "
        "obter registros, RIS e números do PRISMA.",
        "Esta ejecución fue solo de recuentos: no se descargaron registros, así que las secciones de "
        "registros y el conjunto deduplicado están vacíos. Vuelva a ejecutar sin `--counts-only` para "
        "obtener registros, RIS y cifras PRISMA.",
        "Dies war ein reiner Zähllauf: keine Datensätze abgerufen, daher sind die Datensatzabschnitte "
        "und der deduplizierte Satz leer. Ohne `--counts-only` erneut ausführen für Datensätze, RIS und "
        "PRISMA-Zahlen.",
        "Cette exécution ne comptait que les résultats : aucune référence téléchargée, les sections de "
        "références et l'ensemble dédoublonné sont donc vides. Relancez sans `--counts-only` pour les "
        "références, le RIS et les nombres PRISMA."),
    "{n} block/backend pair(s) hit the `--limit` cap ({limit}); raise it (largest total {worst}) if "
    "you need more records.": (
        "{n} par(es) bloco/backend atingiram o limite `--limit` ({limit}); aumente-o (maior total "
        "{worst}) se precisar de mais registros.",
        "{n} par(es) bloque/backend alcanzaron el tope `--limit` ({limit}); auméntelo (mayor total "
        "{worst}) si necesita más registros.",
        "{n} Block/Backend-Paar(e) haben die `--limit`-Grenze ({limit}) erreicht; erhöhen (größte "
        "Summe {worst}), wenn Sie mehr Datensätze benötigen.",
        "{n} paire(s) bloc/backend ont atteint le plafond `--limit` ({limit}) ; augmentez-le (plus "
        "grand total {worst}) si vous avez besoin de plus de notices."),
    "{b}: {k} of {tot} records ({pct}%) came from non-curated venues and were filtered; its raw count "
    "overstates the curated literature by about that much.": (
        "{b}: {k} de {tot} registros ({pct}%) vieram de veículos não curados e foram filtrados; sua "
        "contagem bruta superestima a literatura curada mais ou menos nessa proporção.",
        "{b}: {k} de {tot} registros ({pct}%) procedían de fuentes no curadas y se filtraron; su "
        "recuento bruto sobreestima la literatura curada aproximadamente en esa proporción.",
        "{b}: {k} von {tot} Datensätzen ({pct}%) stammten aus nicht kuratierten Quellen und wurden "
        "gefiltert; die Rohzahl überschätzt die kuratierte Literatur etwa in diesem Maß.",
        "{b} : {k} des {tot} références ({pct}%) provenaient de supports non curatés et ont été "
        "filtrées ; son décompte brut surestime d'autant la littérature curatée."),
    "No citation-grade backend (Scopus, Web of Science, NASA ADS) was in this search; add ADS (free "
    "token) or Scopus before quoting counts.": (
        "Nenhum backend de nível de citação (Scopus, Web of Science, NASA ADS) participou desta busca; "
        "acrescente o ADS (token gratuito) ou o Scopus antes de citar contagens.",
        "Ningún backend de nivel de citas (Scopus, Web of Science, NASA ADS) participó en esta "
        "búsqueda; añada ADS (token gratuito) o Scopus antes de citar recuentos.",
        "Kein zitationsfähiges Backend (Scopus, Web of Science, NASA ADS) war Teil dieser Suche; ADS "
        "(kostenloses Token) oder Scopus hinzufügen, bevor Zahlen zitiert werden.",
        "Aucun backend de niveau citation (Scopus, Web of Science, NASA ADS) n'a participé à cette "
        "recherche ; ajoutez ADS (jeton gratuit) ou Scopus avant de citer des décomptes."),
    "{n} selected run archive(s). Settings unverified for {members}.": (
        "{n} arquivo(s) de execução selecionado(s). Configurações não verificadas para {members}.",
        "{n} archivo(s) de ejecución seleccionado(s). Configuración sin verificar para {members}.",
        "{n} ausgewählte Laufarchive. Die Einstellungen für {members} sind unbestätigt.",
        "{n} archive(s) d’exécution sélectionnée(s). Paramètres non vérifiés pour {members}."),
    "Use `project.py oa` for saved project records. A retry of the same acquisition can also request "
    "Unpaywall links with `--pdfs` (optionally `--pdf-blocks`).": (
        "Use `project.py oa` para registros salvos no projeto. Uma nova tentativa da mesma aquisição também pode "
        "obter links do Unpaywall com `--pdfs` (opcionalmente `--pdf-blocks`).",
        "Use `project.py oa` para los registros guardados en el proyecto. Al reintentar la misma adquisición también "
        "puede solicitar enlaces de Unpaywall con `--pdfs` (opcionalmente `--pdf-blocks`).",
        "Für gespeicherte Projektdatensätze `project.py oa` verwenden. Bei einer Wiederholung derselben Abfrage "
        "lassen sich Unpaywall-Links mit `--pdfs` (optional `--pdf-blocks`) abrufen.",
        "Utiliser `project.py oa` pour les références enregistrées du projet. Une nouvelle tentative de la même "
        "acquisition permet aussi de demander les liens Unpaywall avec `--pdfs` (et éventuellement `--pdf-blocks`)."),
    "The PRISMA flow's manual stages are empty: fill in {file} (screened / excluded / assessed / "
    "included) and rerun report.py to complete the diagram.": (
        "As etapas manuais do fluxo PRISMA estão vazias: preencha {file} (triados / excluídos / "
        "avaliados / incluídos) e execute report.py de novo para completar o diagrama.",
        "Las etapas manuales del flujo PRISMA están vacías: rellene {file} (cribados / excluidos / "
        "evaluados / incluidos) y vuelva a ejecutar report.py para completar el diagrama.",
        "Die manuellen Stufen des PRISMA-Flusses sind leer: {file} ausfüllen (gesichtet / "
        "ausgeschlossen / geprüft / eingeschlossen) und report.py erneut ausführen, um das Diagramm zu "
        "vervollständigen.",
        "Les étapes manuelles du flux PRISMA sont vides : renseignez {file} (examinées / exclues / "
        "évaluées / incluses) et relancez report.py pour compléter le diagramme."),
    "No journal metrics on file; run `python journals.py fetch` (OpenAlex, no key) to add "
    "impact-factor-like figures and enable `--min-metric`.": (
        "Nenhuma métrica de periódico registrada; execute `python journals.py fetch` (OpenAlex, sem "
        "chave) para acrescentar indicadores do tipo fator de impacto e habilitar `--min-metric`.",
        "No hay métricas de revistas registradas; ejecute `python journals.py fetch` (OpenAlex, sin "
        "clave) para añadir indicadores tipo factor de impacto y habilitar `--min-metric`.",
        "Keine Zeitschriftenmetriken hinterlegt; `python journals.py fetch` (OpenAlex, ohne Schlüssel) "
        "ausführen, um impact-factor-ähnliche Kennzahlen zu ergänzen und `--min-metric` zu aktivieren.",
        "Aucun indicateur de revue enregistré ; lancez `python journals.py fetch` (OpenAlex, sans clé) "
        "pour ajouter des indicateurs de type facteur d'impact et activer `--min-metric`."),
    "Runs {a} and {b} sent identical query strings; PRISMA 'identified' sums both. If one was a "
    "reconnaissance of the same search, hide it with `python project.py exclude {a}` so hits are not "
    "counted twice.": (
        "As execuções {a} e {b} enviaram cadeias de consulta idênticas; o 'identificados' do PRISMA "
        "soma as duas. Se uma foi um reconhecimento da mesma busca, oculte-a com `python project.py "
        "exclude {a}` para que os acertos não sejam contados duas vezes.",
        "Las ejecuciones {a} y {b} enviaron cadenas de consulta idénticas; el 'identificados' de PRISMA "
        "suma ambas. Si una fue un reconocimiento de la misma búsqueda, ocúltela con `python "
        "project.py exclude {a}` para que los aciertos no se cuenten dos veces.",
        "Die Läufe {a} und {b} haben identische Abfragen gesendet; PRISMA 'identifiziert' summiert "
        "beide. War einer eine Erkundung derselben Suche, mit `python project.py exclude {a}` "
        "ausblenden, damit Treffer nicht doppelt zählen.",
        "Les exécutions {a} et {b} ont envoyé des chaînes de requête identiques ; le « identifiées » "
        "de PRISMA additionne les deux. Si l'une était une reconnaissance de la même recherche, "
        "masquez-la avec `python project.py exclude {a}` pour ne pas compter les résultats deux fois."),
    "Every source is an automated run. Records you obtained by hand -- a Zotero export, a reference "
    "list, a Web of Science session -- go in with `python project.py ingest FILE --method "
    "citation|database|...` and then appear in the PRISMA flow's other-methods column.": (
        "Todas as fontes são execuções automatizadas. Registros obtidos à mão -- uma exportação do "
        "Zotero, uma lista de referências, uma sessão no Web of Science -- entram com `python "
        "project.py ingest FILE --method citation|database|...` e passam a aparecer na coluna de "
        "outros métodos do fluxo PRISMA.",
        "Todas las fuentes son ejecuciones automatizadas. Los registros obtenidos a mano -- una "
        "exportación de Zotero, una lista de referencias, una sesión en Web of Science -- entran con "
        "`python project.py ingest FILE --method citation|database|...` y aparecen luego en la columna "
        "de otros métodos del flujo PRISMA.",
        "Jede Quelle ist ein automatisierter Lauf. Von Hand beschaffte Datensätze -- ein Zotero-Export, "
        "ein Literaturverzeichnis, eine Web-of-Science-Sitzung -- kommen mit `python project.py ingest "
        "FILE --method citation|database|...` hinein und erscheinen dann in der Spalte 'andere "
        "Methoden' des PRISMA-Flusses.",
        "Toutes les sources sont des exécutions automatisées. Les références obtenues à la main -- un "
        "export Zotero, une liste de références, une session Web of Science -- entrent avec `python "
        "project.py ingest FILE --method citation|database|...` et apparaissent ensuite dans la "
        "colonne « autres méthodes » du flux PRISMA."),
    "Block {n}: the same queries returned {prev} total hits in {when} and {now} in this run.": (
        "Bloco {n}: as mesmas consultas retornaram {prev} resultados em {when} e {now} nesta execução.",
        "Bloque {n}: las mismas consultas devolvieron {prev} resultados en {when} y {now} en esta ejecución.",
        "Block {n}: Dieselben Abfragen ergaben insgesamt {prev} Treffer in {when} und {now} in diesem Lauf.",
        "Bloc {n} : les mêmes requêtes ont donné au total {prev} résultats lors de {when} et {now} cette fois-ci."),
    "Nothing flagged: counts are in a sensible range on every backend and every call succeeded. "
    "Next step is reading the small blocks by hand.": (
        "Nada a sinalizar: as contagens estão em uma faixa razoável em todos os backends e todas as "
        "chamadas tiveram sucesso. O próximo passo é ler os blocos pequenos à mão.",
        "Nada que señalar: los recuentos están en un rango razonable en todos los backends y todas "
        "las llamadas tuvieron éxito. El siguiente paso es leer los bloques pequeños a mano.",
        "Nichts auffällig: Trefferzahlen liegen bei jedem Backend in einem sinnvollen Bereich und jeder "
        "Aufruf war erfolgreich. Nächster Schritt: die kleinen Blöcke von Hand lesen.",
        "Rien à signaler : les décomptes sont dans une plage raisonnable sur chaque backend et chaque "
        "appel a réussi. Prochaine étape : lire les petits blocs à la main."),

    # --- PRISMA flow diagram (render.py) --------------------------------------------------------------
    "(n = {n})": ("(n = {n})", "(n = {n})", "(n = {n})", "(n = {n})"),
    "Records removed before screening:": ("Registros removidos antes da triagem:",
                                          "Registros eliminados antes del cribado:",
                                          "Vor der Sichtung entfernte Datensätze:",
                                          "Références retirées avant la sélection :"),
    "automation tools (venue filter) (n = {n})": ("ferramentas de automação (filtro de veículos) (n = {n})",
                                                  "herramientas de automatización (filtro de fuentes) (n = {n})",
                                                  "Automatisierungswerkzeuge (Quellenfilter) (n = {n})",
                                                  "outils d'automatisation (filtre des supports) (n = {n})"),
    "duplicates removed (n = {n})": ("duplicatas removidas (n = {n})", "duplicados eliminados (n = {n})",
                                     "Duplikate entfernt (n = {n})", "doublons retirés (n = {n})"),
    "Records screened (n = {n})": ("Registros triados (n = {n})", "Registros cribados (n = {n})",
                                   "Gesichtete Datensätze (n = {n})", "Références examinées (n = {n})"),
    "Records excluded (n = {n})": ("Registros excluídos (n = {n})", "Registros excluidos (n = {n})",
                                   "Ausgeschlossene Datensätze (n = {n})", "Références exclues (n = {n})"),
    "Reports sought for retrieval (n = {n})": ("Relatos buscados para recuperação (n = {n})",
                                               "Informes buscados para su recuperación (n = {n})",
                                               "Zur Beschaffung gesuchte Berichte (n = {n})",
                                               "Rapports recherchés pour récupération (n = {n})"),
    "Reports not retrieved (n = {n})": ("Relatos não recuperados (n = {n})", "Informes no recuperados (n = {n})",
                                        "Nicht beschaffte Berichte (n = {n})", "Rapports non récupérés (n = {n})"),
    "Reports assessed for eligibility (n = {n})": ("Relatos avaliados quanto à elegibilidade (n = {n})",
                                                   "Informes evaluados para elegibilidad (n = {n})",
                                                   "Auf Eignung geprüfte Berichte (n = {n})",
                                                   "Rapports évalués pour éligibilité (n = {n})"),
    "Reports excluded:": ("Relatos excluídos:", "Informes excluidos:", "Ausgeschlossene Berichte:", "Rapports exclus :"),
    "Studies included in review (n = {n})": ("Estudos incluídos na revisão (n = {n})",
                                             "Estudios incluidos en la revisión (n = {n})",
                                             "In die Übersichtsarbeit eingeschlossene Studien (n = {n})",
                                             "Études incluses dans la revue (n = {n})"),
    "Reports of included studies (n = {n})": ("Relatos dos estudos incluídos (n = {n})",
                                              "Informes de los estudios incluidos (n = {n})",
                                              "Berichte eingeschlossener Studien (n = {n})",
                                              "Rapports des études incluses (n = {n})"),
    "not retrieved (n = {n})": ("não recuperados (n = {n})", "no recuperados (n = {n})",
                                "nicht beschafft (n = {n})", "non récupérés (n = {n})"),
    "excluded: {r} (n = {n})": ("excluídos: {r} (n = {n})", "excluidos: {r} (n = {n})",
                                "ausgeschlossen: {r} (n = {n})", "exclus : {r} (n = {n})"),
    "IDENTIFICATION": ("IDENTIFICAÇÃO", "IDENTIFICACIÓN", "IDENTIFIKATION", "IDENTIFICATION"),
    "IDENTIFICATION VIA OTHER METHODS": ("IDENTIFICAÇÃO POR OUTROS MÉTODOS", "IDENTIFICACIÓN POR OTROS MÉTODOS",
                                         "IDENTIFIKATION ÜBER ANDERE METHODEN", "IDENTIFICATION PAR D'AUTRES MÉTHODES"),
    "SCREENING": ("TRIAGEM", "CRIBADO", "SICHTUNG", "SÉLECTION"),
    "INCLUDED": ("INCLUÍDOS", "INCLUIDOS", "EINGESCHLOSSEN", "INCLUS"),
    "Identification": ("Identificação", "Identificación", "Identifikation", "Identification"),
    "Screening": ("Triagem", "Cribado", "Sichtung", "Sélection"),
    "Included": ("Incluídos", "Incluidos", "Eingeschlossen", "Inclus"),

    "{block} / {b}: {n} retrieved. {reason}": (
        "{block} / {b}: {n} recuperados. {reason}", "{block} / {b}: {n} recuperados. {reason}",
        "{block} / {b}: {n} abgerufen. {reason}", "{block} / {b} : {n} récupérés. {reason}"),
    "{block} / {b}: the same query returned {prev} hits in {when} and 0 in this run.": (
        "{block} / {b}: a mesma consulta retornou {prev} resultados em {when} e 0 nesta execução.",
        "{block} / {b}: la misma consulta devolvió {prev} resultados en {when} y 0 en esta ejecución.",
        "{block} / {b}: Dieselbe Abfrage ergab {prev} Treffer in {when} und 0 in diesem Lauf.",
        "{block} / {b} : la même requête a donné {prev} résultats lors de {when} et 0 cette fois-ci."),
    "{member}: Unpaywall returned HTTP 404 for {n} DOIs. Open-access status is unknown.": (
        "{member}: o Unpaywall retornou HTTP 404 para {n} DOIs. A situação de acesso aberto é desconhecida.",
        "{member}: Unpaywall devolvió HTTP 404 para {n} DOI. Se desconoce el acceso abierto.",
        "{member}: Unpaywall lieferte HTTP 404 für {n} DOIs. Der Open-Access-Status ist unbekannt.",
        "{member} : Unpaywall a renvoyé HTTP 404 pour {n} DOI. Le statut d’accès ouvert est inconnu."),
    # --- diagnostics (3.6.0) --------------------------------------------------
    # Backend names, flags, HTTP codes and the hints that come from
    # backends.json are data: they appear verbatim inside these sentences.
    "Older imports with no verifiable copy of the parsed records: {ids}.": (
        "Importações antigas sem cópia verificável dos registros processados: {ids}.",
        "Importaciones antiguas sin copia verificable de los registros procesados: {ids}.",
        "Ältere Importe ohne überprüfbare Kopie der eingelesenen Datensätze: {ids}.",
        "Importations anciennes sans copie vérifiable des notices analysées : {ids}."),
    "Earlier evidence is unreadable. Affected first-discovery dates and new-record counts are unknown.": (
        "Há evidências anteriores ilegíveis. As datas de primeira ocorrência e as contagens de registros novos afetadas são desconhecidas.",
        "Hay evidencia anterior ilegible. Se desconocen las fechas de primera aparición y los recuentos de registros nuevos afectados.",
        "Frühere Belege sind unlesbar. Betroffene Erstfunddaten und die Anzahl neuer Datensätze sind unbekannt.",
        "Des données antérieures sont illisibles. Les dates de première occurrence et les nombres de nouvelles références concernés restent inconnus."),
    "This draft lists verified evidence. Project totals affected by damaged files are unknown.": (
        "Este rascunho apresenta as evidências verificadas. Os totais do projeto afetados por arquivos danificados são desconhecidos.",
        "Este borrador presenta la evidencia verificada. Se desconocen los totales del proyecto afectados por archivos dañados.",
        "Dieser Entwurf führt die überprüften Belege auf. Betroffene Projektsummen sind wegen beschädigter Dateien unbekannt.",
        "Ce brouillon présente les données vérifiées. Les totaux du projet affectés par des fichiers endommagés restent inconnus."),
    "Diagnostics": ("Diagnóstico", "Diagnóstico", "Diagnose", "Diagnostic"),
    "The run checked itself and found {n} problem(s). Each line below is computed from the "
    "hit counts and the failed calls, not from the records: a credential, a database, or the "
    "query vocabulary. Read them before quoting any number in this report.": (
        "A execução verificou a si mesma e encontrou {n} problema(s). Cada linha abaixo é "
        "calculada a partir das contagens e das chamadas que falharam, não dos registros: uma "
        "credencial, uma base de dados ou o vocabulário da consulta. Leia-as antes de citar "
        "qualquer número deste relatório.",
        "La ejecución se verificó a sí misma y encontró {n} problema(s). Cada línea siguiente se "
        "calcula a partir de los recuentos y de las llamadas fallidas, no de los registros: una "
        "credencial, una base de datos o el vocabulario de la consulta. Léalas antes de citar "
        "cualquier número de este informe.",
        "Der Lauf hat sich selbst geprüft und {n} Problem(e) gefunden. Jede Zeile unten wird aus "
        "den Trefferzahlen und den fehlgeschlagenen Aufrufen berechnet, nicht aus den "
        "Datensätzen: eine Zugangsberechtigung, eine Datenbank oder das Suchvokabular. Lesen Sie "
        "sie, bevor Sie eine Zahl aus diesem Bericht zitieren.",
        "L'exécution s'est vérifiée elle-même et a trouvé {n} problème(s). Chaque ligne ci-dessous "
        "est calculée à partir des comptages et des appels en échec, non des notices : un "
        "identifiant, une base de données ou le vocabulaire de la requête. Lisez-les avant de "
        "citer le moindre chiffre de ce rapport."),
    "every call was": ("todas as chamadas foram", "todas las llamadas fueron",
                       "alle Aufrufe wurden", "tous les appels ont été"),
    "{k} of {n} calls were": ("{k} de {n} chamadas foram", "{k} de {n} llamadas fueron",
                              "{k} von {n} Aufrufen wurden", "{k} appels sur {n} ont été"),
    "{b}: {scope} refused as unauthorised (HTTP {code}). Check the API key and entitlement. "
    "If your institution requires campus access, check its VPN connection.": (
        "{b}: {scope} recusadas por falta de autorização (HTTP {code}). Confira a chave e a permissão para a API. Se sua instituição exigir acesso pela rede do campus, verifique a conexão VPN.",
        "{b}: {scope} rechazadas por falta de autorización (HTTP {code}). Revisa la clave y el permiso de la API. Si tu institución exige acceso desde el campus, comprueba la conexión VPN.",
        "{b}: {scope} als unberechtigt abgewiesen (HTTP {code}). Prüfen Sie API-Schlüssel und Zugriffsrechte. Ist ein Zugang über das Campusnetz erforderlich, prüfen Sie die VPN-Verbindung.",
        "{b} : {scope} refusés faute d’autorisation (HTTP {code}). Vérifiez la clé API et vos droits. Si votre établissement exige un accès depuis le campus, vérifiez la connexion VPN."),
    "{b}: {scope} rate-limited (HTTP {code}). The database works; the calls came too fast or "
    "without a key.": (
        "{b}: {scope} limitadas por taxa (HTTP {code}). A base funciona; as chamadas vieram "
        "rápido demais ou sem chave.",
        "{b}: {scope} limitadas por tasa (HTTP {code}). La base funciona; las llamadas llegaron "
        "demasiado rápido o sin clave.",
        "{b}: {scope} durch ein Ratenlimit abgewiesen (HTTP {code}). Die Datenbank funktioniert; "
        "die Aufrufe kamen zu schnell oder ohne Schlüssel.",
        "{b} : {scope} limités en débit (HTTP {code}). La base fonctionne ; les appels sont "
        "arrivés trop vite ou sans clé."),
    "{b}: {scope} rejected as a malformed query (HTTP {code}). This engine parsed the generated "
    "string and refused it -- check the block's synonyms for characters it treats as operators, "
    "or drop the backend with `--skip`.": (
        "{b}: {scope} rejeitadas como consulta malformada (HTTP {code}). Este motor leu a string "
        "gerada e a recusou -- verifique nos sinônimos do bloco os caracteres que ele trata como "
        "operadores, ou descarte a base com `--skip`.",
        "{b}: {scope} rechazadas como consulta mal formada (HTTP {code}). Este motor analizó la "
        "cadena generada y la rechazó -- revise en los sinónimos del bloque los caracteres que "
        "trata como operadores, o descarte la base con `--skip`.",
        "{b}: {scope} als fehlerhafte Anfrage abgewiesen (HTTP {code}). Diese Suchmaschine hat "
        "die erzeugte Zeichenkette gelesen und verworfen -- prüfen Sie die Synonyme des Blocks "
        "auf Zeichen, die sie als Operatoren behandelt, oder lassen Sie die Datenbank mit "
        "`--skip` weg.",
        "{b} : {scope} rejetés comme requête mal formée (HTTP {code}). Ce moteur a analysé la "
        "chaîne produite et l'a refusée -- vérifiez dans les synonymes du bloc les caractères "
        "qu'il traite comme des opérateurs, ou écartez la base avec `--skip`."),
    "{b}: {scope} failed on the database's side (HTTP {code}). That is the database, not your "
    "query.": (
        "{b}: {scope} falharam do lado da base (HTTP {code}). Isso é a base, não a sua consulta.",
        "{b}: {scope} fallaron del lado de la base (HTTP {code}). Es la base, no su consulta.",
        "{b}: {scope} auf Seiten der Datenbank fehlgeschlagen (HTTP {code}). Das ist die "
        "Datenbank, nicht Ihre Anfrage.",
        "{b} : {scope} en échec du côté de la base (HTTP {code}). C'est la base, pas votre "
        "requête."),
    "{b}: {scope} unreachable (network error or timeout). That is the connection, not your "
    "query.": (
        "{b}: {scope} inalcançáveis (erro de rede ou tempo esgotado). Isso é a conexão, não a "
        "sua consulta.",
        "{b}: {scope} inalcanzables (error de red o tiempo agotado). Es la conexión, no su "
        "consulta.",
        "{b}: {scope} nicht erreichbar (Netzwerkfehler oder Zeitüberschreitung). Das ist die "
        "Verbindung, nicht Ihre Anfrage.",
        "{b} : {scope} injoignables (erreur réseau ou délai dépassé). C'est la connexion, pas "
        "votre requête."),
    "{b}: not configured, so it was never asked.": (
        "{b}: não configurada, portanto nunca foi consultada.",
        "{b}: no configurada, por lo que nunca se consultó.",
        "{b}: nicht konfiguriert und daher nie abgefragt.",
        "{b} : non configurée, elle n'a donc jamais été interrogée."),
    "{b}: {scope} failed.": ("{b}: {scope} falharam.", "{b}: {scope} fallaron.",
                             "{b}: {scope} fehlgeschlagen.", "{b} : {scope} en échec."),
    " Hint: {hint}.": (" Dica: {hint}.", " Sugerencia: {hint}.", " Hinweis: {hint}.",
                       " Indice : {hint}."),
    " Affected {b} blocks: {blocks} (rerun: `--blocks {blocks} --backends {b}`).": (
        " Blocos afetados de {b}: {blocks} (reexecute: `--blocks {blocks} --backends {b}`).",
        " Bloques afectados de {b}: {blocks} (reejecute: `--blocks {blocks} --backends {b}`).",
        " Betroffene Blöcke für {b}: {blocks} (erneut ausführen: `--blocks {blocks} "
        "--backends {b}`).",
        " Blocs concernés pour {b} : {blocks} (relancer : `--blocks {blocks} --backends {b}`)."),
    "{b} returned 0 hits on every block while other databases found up to {max}. Either it does "
    "not index this subject at all, or it ignored the query silently -- check one block by hand "
    "in its web interface before reporting its zero as evidence.": (
        "{b} devolveu 0 resultados em todos os blocos, enquanto outras bases encontraram até "
        "{max}. Ou ela não indexa este assunto, ou ignorou a consulta em silêncio -- verifique um "
        "bloco à mão na interface web dela antes de relatar esse zero como evidência.",
        "{b} devolvió 0 resultados en todos los bloques, mientras que otras bases encontraron "
        "hasta {max}. O no indexa este tema, o ignoró la consulta en silencio -- compruebe un "
        "bloque a mano en su interfaz web antes de informar ese cero como evidencia.",
        "{b} lieferte in jedem Block 0 Treffer, während andere Datenbanken bis zu {max} fanden. "
        "Entweder erschließt sie dieses Fachgebiet gar nicht, oder sie hat die Anfrage still "
        "ignoriert -- prüfen Sie einen Block von Hand in ihrer Weboberfläche, bevor Sie diese "
        "Null als Befund berichten.",
        "{b} a renvoyé 0 résultat sur tous les blocs alors que d'autres bases en ont trouvé "
        "jusqu'à {max}. Soit elle n'indexe pas ce domaine, soit elle a ignoré la requête en "
        "silence -- vérifiez un bloc à la main dans son interface web avant de rapporter ce zéro "
        "comme un résultat."),
    "Block {n}: exactly 0 hits on {bs} -- databases that answered other blocks of this run (up to "
    "{max} hits). Independent indexes returning zero point at the vocabulary, not at an empty "
    "field: one synonym group probably holds no term these databases use. Drop one group at a "
    "time and rerun the block before reading this as a gap.": (
        "Bloco {n}: exatamente 0 resultados em {bs} -- bases que responderam a outros blocos "
        "desta execução (até {max} resultados). Índices independentes devolvendo zero apontam "
        "para o vocabulário, não para um campo vazio: provavelmente um grupo de sinônimos não "
        "contém nenhum termo que essas bases usem. Retire um grupo de cada vez e reexecute o "
        "bloco antes de ler isso como uma lacuna.",
        "Bloque {n}: exactamente 0 resultados en {bs} -- bases que respondieron a otros bloques "
        "de esta ejecución (hasta {max} resultados). Que índices independientes devuelvan cero "
        "apunta al vocabulario, no a un campo vacío: probablemente un grupo de sinónimos no "
        "contiene ningún término que esas bases usen. Quite un grupo cada vez y reejecute el "
        "bloque antes de leerlo como una laguna.",
        "Block {n}: genau 0 Treffer bei {bs} -- Datenbanken, die andere Blöcke dieses Laufs "
        "beantwortet haben (bis zu {max} Treffer). Wenn unabhängige Indizes null liefern, deutet "
        "das auf das Vokabular hin, nicht auf ein leeres Feld: wahrscheinlich enthält eine "
        "Synonymgruppe keinen Begriff, den diese Datenbanken verwenden. Lassen Sie eine Gruppe "
        "nach der anderen weg und wiederholen Sie den Block, bevor Sie dies als Lücke lesen.",
        "Bloc {n} : exactement 0 résultat sur {bs} -- des bases qui ont répondu aux autres blocs "
        "de cette exécution (jusqu'à {max} résultats). Des index indépendants renvoyant zéro "
        "désignent le vocabulaire, non un domaine vide : un groupe de synonymes ne contient "
        "probablement aucun terme employé par ces bases. Retirez un groupe à la fois et relancez "
        "le bloc avant d'y voir une lacune."),
    "{n} backend call(s) failed ({bad}); Diagnostics above says why for each. Rerun those with "
    "`--backends {flags}` or exclude them with `--skip` so the counts table is complete.": (
        "{n} chamada(s) de base falharam ({bad}); o Diagnóstico acima diz por quê em cada caso. "
        "Reexecute-as com `--backends {flags}` ou exclua-as com `--skip` para que a tabela de "
        "contagens fique completa.",
        "{n} llamada(s) a bases fallaron ({bad}); el Diagnóstico anterior dice por qué en cada "
        "caso. Reejecútelas con `--backends {flags}` o exclúyalas con `--skip` para que la tabla "
        "de recuentos quede completa.",
        "{n} Datenbankaufruf(e) fehlgeschlagen ({bad}); die Diagnose oben nennt für jeden den "
        "Grund. Wiederholen Sie sie mit `--backends {flags}` oder lassen Sie sie mit `--skip` "
        "weg, damit die Trefferzahlentabelle vollständig ist.",
        "{n} appel(s) de base en échec ({bad}) ; le Diagnostic ci-dessus en donne la raison pour "
        "chacun. Relancez-les avec `--backends {flags}` ou écartez-les avec `--skip` pour que le "
        "tableau des comptages soit complet."),
    "Conflicting open-access observations for {records}. Status is unknown.": (
        "Há observações conflitantes de acesso aberto para {records}. O estado é desconhecido.",
        "Hay observaciones contradictorias de acceso abierto para {records}. El estado es desconocido.",
        "Widersprüchliche Open-Access-Angaben für {records}. Der Status ist unbekannt.",
        "Indications contradictoires sur le libre accès pour {records}. Le statut est inconnu."),
    "{n} records had negative citation counts. These observations are shown as unknown.": (
        "Em {n} registros, o número de citações era negativo. Essas contagens aparecem como desconhecidas.",
        "En {n} registros, el número de citas era negativo. Esos recuentos figuran como desconocidos.",
        "Bei {n} Datensätzen war die Zitationszahl negativ. Diese Angaben werden als unbekannt ausgewiesen.",
        "Pour {n} notices, le nombre de citations était négatif. Ces valeurs sont indiquées comme inconnues."),

}
