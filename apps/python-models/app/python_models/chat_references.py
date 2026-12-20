# Entity: Main Chat
# Relationship: Formats a named Work or study from an authorized tool result for the existing Project chat link renderer.

import re
from typing import Literal
from uuid import UUID


def chat_reference(kind: Literal['work', 'study'], identity, title):
    """Only a stored title can label a link. The client rechecks the target in its own Project."""
    if not isinstance(title, str) or not title.strip():
        return None
    name = ' '.join(title.split())
    if re.fullmatch(r'(?:[a-f0-9]{32,}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})', name, re.I):
        return None
    try:
        target = UUID(str(identity))
    except ValueError:
        return None
    # Do not let a stored title introduce a second Markdown destination.
    label = name.translate(str.maketrans('[]\\<>|', '［］＼＜＞｜'))
    return {'name': name, 'markdown': f'[{label}]({kind}:{target})'}
