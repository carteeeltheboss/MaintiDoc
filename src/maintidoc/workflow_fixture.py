"""Controlled demonstration provider. It does not perform AI inference."""

from .workflow import Analysis, Answer


class FixtureLanguageProvider:
    mode = "deterministic_fixture"

    def analyze(self, query, context):
        return Analysis("document", "lexical", complex=";" in query)

    def decompose(self, query, context):
        return [part.strip() for part in query.split(";") if part.strip()]

    def assess(self, query, results):
        return "sufficient" if results and all(result.evidence for result in results) else "insufficient"

    def reformulate(self, query, subqueries, verdict):
        return subqueries

    def generate(self, query, evidence):
        shown = evidence[:4]
        return Answer(
            "Démonstration déterministe. Extraits récupérés :\n"
            + "\n".join(f"- {(item.text or '[image extraite]')[:350]} (p. {item.citation.page})"
                        for item in shown),
            tuple(item.citation for item in shown),
        )
