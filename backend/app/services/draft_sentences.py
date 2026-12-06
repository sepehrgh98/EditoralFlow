"""Find sentence spans without changing the draft text."""

import re

# Keep line endings and surrounding draft whitespace outside the writable ranges.
_SENTENCE = re.compile(r"""\S.*?(?:[.!?]["'’”)]*(?=\s|$)|(?=\r?\n|\r|$))""")


def sentence_spans(draft: str) -> list[re.Match[str]]:
    return list(_SENTENCE.finditer(draft))
