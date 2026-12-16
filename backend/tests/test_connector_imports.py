from app.connectors.imports import ImportDocument, document_body


def test_notion_page_preview_extracts_only_document_body():
    article = (
        'Here is the result of "fetch" for the Page with URL https://app.notion.com/p/test:\n'
        '<page url="https://app.notion.com/p/test">\n'
        '<properties>\n{"title":"Scratch"}\n</properties>\n'
        "<content>\n"
        r"Budget: \$12,000, or \$2,000 per week."
        "\n\nA second paragraph.\n\n<p />\n</content>\n</page>\n"
    )
    original = ImportDocument(article=article)
    assert document_body(original, "get_document") == original
    assert document_body(original, "notion-fetch") == ImportDocument(
        title="Scratch", article="Budget: $12,000, or $2,000 per week.\n\nA second paragraph."
    )
