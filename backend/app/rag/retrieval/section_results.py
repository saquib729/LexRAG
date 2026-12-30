"""Format section hits consistently for the initial search and agent tools."""

import re

from app.common.act_code_mapping import ACT_CODE_TO_NAME


def format_sections(hits, *, act_key="act_code"):
    results = []
    seen = set()
    for hit in hits:
        payload = hit.payload or {}
        section_id = payload["section_id"]
        # Sections and schedule articles can have the same Act and number.
        if section_id in seen:
            continue
        seen.add(section_id)

        # Only strip the generated header. Titles can contain square brackets
        # and the source text itself may start with a bracketed repeal note.
        text = re.sub(
            r"^\[Act: .*?\]\r?\n(?!\]\r?\n)", "", payload["text"], count=1, flags=re.DOTALL
        ).strip()
        intact = payload.get("is_intact_section", False)
        if not intact and len(text) > 1000:
            text = text[:1000].rsplit(" ", 1)[0] + "..."

        act = payload["act"]
        results.append({
            act_key: act,
            "section_id": section_id,
            "section_number": payload["section_number"],
            "section_title": payload.get("section_title", ""),
            "document_title": ACT_CODE_TO_NAME.get(act, act),
            "is_complete": intact,
            "is_source_note": payload.get("is_source_note", False),
            "text": text,
        })
    return results
