import logging
import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any

from .config import load_config
from .image_optimize import save_web_image
from .models import AlgaeRecord
from .parsers.scientific_name import compile_scientific_name_patterns, detect_record_start
from .parsers.sections import build_section_alias_lookup, detect_section_heading
from .reader import iter_docx_content_blocks, source_modified_date
from .rich_text import char_styles_to_rich_segments, neutral_char_styles
from .slugs import SLUG_BINOMIAL_RE, taxon_slug

logger = logging.getLogger(__name__)


def _strict_record_start_patterns(
    compiled_patterns: list[re.Pattern[str]],
) -> list[re.Pattern[str]]:
    """
    Subset of record-start patterns safe for mid-paragraph (.search) use.
    Excludes the loose terminal-only binomial pattern to avoid false splits
    (e.g. 'Gymnodinium never ...').
    """
    return [
        p
        for p in compiled_patterns
        if r"\d{4}" in p.pattern or r"\(" in p.pattern
    ]


def _find_inline_record_split(
    text: str,
    strict_patterns: list[re.Pattern[str]],
    all_patterns: list[re.Pattern[str]],
) -> tuple[int, str, str] | None:
    """
    If a new taxon header appears after sentence-ending punctuation (not at the
    start of the paragraph), return (byte_index, scientific_name, remainder).

    Remainder is the same as detect_record_start(suffix)[1] (text after the name).
    """
    best: tuple[int, str, str] | None = None
    for pattern in strict_patterns:
        for m in pattern.finditer(text):
            idx = m.start()
            if idx == 0:
                continue
            before = text[:idx].rstrip()
            if not before or before[-1] not in ".!?":
                continue
            suffix = text[idx:]
            started = detect_record_start(text=suffix, compiled_patterns=all_patterns)
            if not started:
                continue
            name, remainder = started
            if best is None or idx < best[0]:
                best = (idx, name, remainder)
    return best


# Characters of preceding paragraph text that must also precede a link in a section.
_LINK_CONTEXT_CHARS = 20


def _new_record(source_file: str, record_updated: str | None = None) -> dict[str, Any]:
    metadata: dict[str, Any] = {"source_file": source_file}
    if record_updated:
        metadata["record_updated"] = record_updated
    return {
        "scientific_name": None,
        "images": [],
        "deferred_images": [],
        # Word hyperlinks ({text, url, before}) seen in this record's paragraphs.
        "links": [],
        "image_captions": [],
        "image_captions_rich": [],
        # First image after the taxon header (and any inline previous-name prose) is the
        # list/detail thumbnail.
        "thumbnail_assigned": False,
        "image_counter": 1,
        "plate_image_counter": 1,
        "figure_image_counter": 1,
        # sections_buffer[section_name] = list of {text, char_styles}
        # char_styles is a per-character style bitmask aligned to `text`.
        # bit 1: italic, bit 2: bold, bit 0: neutral
        "sections_buffer": {},
        "metadata": metadata,
    }




def _append_section_line(
    record: dict[str, Any],
    section_name: str,
    text: str,
    char_styles: list[int] | None = None,
):
    section_lines = record["sections_buffer"].setdefault(section_name, [])
    section_lines.append(
        {
            "text": text,
            "char_styles": char_styles if char_styles is not None else neutral_char_styles(text),
        }
    )


def _finalize_record(
    record: dict[str, Any],
    *,
    images_output_dir: Path | None = None,
    images_public_prefix: str = "/algae-images",
    record_index_fallback: int = 1,
    morphology_supplement_links: list[dict[str, Any]] | None = None,
    hyperlink_sections: list[str] | None = None,
    default_cite_authors: list[list[str]] | None = None,
) -> AlgaeRecord | None:
    deferred = record.get("deferred_images") or []
    if deferred and images_output_dir is not None:
        name = record.get("scientific_name") or _infer_scientific_name_fallback(record)
        if not name:
            name = f"record-{record_index_fallback}"
        if not record.get("scientific_name"):
            record["scientific_name"] = name
        for item in deferred:
            path = _save_image(
                blob=item["blob"],
                extension=item["extension"],
                filename_stem=item["filename_stem"],
                algae_name=name,
                images_output_dir=images_output_dir,
                images_public_prefix=images_public_prefix,
            )
            record["images"].append(path)
        record["deferred_images"] = []
    elif deferred:
        record["deferred_images"] = []

    raw_sections_plain: dict[str, str] = {}
    raw_sections_styles: dict[str, list[int]] = {}

    for section, lines in record["sections_buffer"].items():
        if not lines:
            continue

        plain_parts: list[str] = [item["text"] for item in lines if item["text"]]
        if not plain_parts:
            continue

        styles_parts: list[list[int]] = [item["char_styles"] for item in lines if item["text"]]

        # Preserve Word paragraph boundaries with newlines so the site can render
        # multiple paragraphs under one subheading (ecology, morphology, …).
        # further_reading also relies on this: one paragraph = one citation.
        joined_plain = "\n".join(plain_parts).strip()
        joined_styles: list[int] = []
        for i, styles in enumerate(styles_parts):
            joined_styles.extend(styles)
            if i + 1 < len(styles_parts):
                joined_styles.append(0)  # neutral newline

        # `strip()` should not change length (paragraph text is already stripped),
        # but keep it safe.
        if joined_plain and len(joined_plain) != len(joined_styles):
            # Fallback: neutralize if lengths drift for any reason.
            joined_styles = neutral_char_styles(joined_plain)

        raw_sections_plain[section] = joined_plain
        raw_sections_styles[section] = joined_styles

    sections, sections_rich = _normalize_structured_fields_rich(
        raw_sections_plain, raw_sections_styles
    )

    # A real record always carries at least one populated section or an image.
    # Drop content-less records -- e.g. a "Cite this record as:" citation line
    # mis-detected as a taxon header -- so they never surface as broken,
    # name-only species pages.
    if not any(sections.values()) and not record["images"]:
        if record["scientific_name"]:
            logger.warning(
                "Dropping content-less record (no sections or images): %r",
                record["scientific_name"],
            )
        return None

    rules = morphology_supplement_links or []
    if rules and sections_rich.get("morphological_features"):
        sections_rich["morphological_features"] = _apply_morphology_supplement_links(
            sections_rich["morphological_features"],
            record.get("scientific_name"),
            rules,
        )

    for link in record.get("links") or []:
        _apply_word_hyperlink(sections_rich, hyperlink_sections or [], link)

    metadata = dict(record.get("metadata") or {})
    # Source-doc date (from _new_record) wins; today is only a fallback for callers
    # that did not supply one, so extraction reruns do not churn the JSON.
    metadata.setdefault("record_updated", date.today().isoformat())

    # "Cite this record as: <authors>. <date>. ..." -- keep the authors only when the
    # record names someone other than the atlas default (in any of its written forms),
    # which the site supplies itself.
    cite_authors = [
        name.strip()
        for name in raw_sections_plain.get("cite_this_record", "").split(". ")[0].split(",")
        if name.strip()
    ]
    if cite_authors and cite_authors not in (default_cite_authors or []):
        metadata["record_authors"] = cite_authors

    return AlgaeRecord(
        scientific_name=record["scientific_name"],
        images=record["images"],
        image_captions=record["image_captions"],
        image_captions_rich=record["image_captions_rich"],
        sections=sections,
        sections_rich=sections_rich,
        metadata=metadata,
    )


# Strip "1. ", "2) ", etc. so blocked headings still match after list numbering.
_LIST_PREFIX_RE = re.compile(r"^(?:\d+[\.\)]\s*)+")


def _strip_leading_list_markers(text: str) -> str:
    return _LIST_PREFIX_RE.sub("", text.strip())


def _should_reject_fake_record_name(
    detected_name: str | None, blocked_starts: list[str]
) -> bool:
    """
    Reject record-start matches that are section headings, not taxa (e.g. the
    loose binomial pattern matching "Previous names").
    """
    if not detected_name:
        return False
    key = detected_name.strip().lower()
    # Placeholder header left at the end of some Word drafts.
    if key.startswith("genus species"):
        return True
    # Chart titles / template leftovers sometimes look like binomials ("Time series").
    if key in {"time series", "annual pattern", "fonts"} or key.startswith("time series "):
        return True
    for prefix in blocked_starts:
        if key == prefix:
            return True
        if key.startswith(prefix):
            next_char_index = len(prefix)
            if next_char_index < len(key) and not key[next_char_index].isalnum():
                return True
        if key.startswith(prefix + " "):
            return True
    return False


def _is_word_template_placeholder_header(text: str) -> bool:
    """True for the blank species template header pasted at the end of some drafts."""
    return (text or "").strip().lower().startswith("genus species")


def _looks_like_prose_remainder(remainder: str | None) -> bool:
    """
    Guard against loose binomial matches on narrative lines.
    Real taxon headers may include authority tails, but not long sentence prose.
    """
    tail = (remainder or "").strip()
    if not tail:
        return False
    first = tail.split(maxsplit=1)[0].strip("()[],:;").lower()
    if first in {
        "is",
        "are",
        "was",
        "were",
        "has",
        "have",
        "had",
        "occurs",
        "occur",
        "occurred",
        "shows",
        "show",
        "showing",
    }:
        return True
    if len(tail) < 120:
        return False
    return bool(re.search(r"[.!?]", tail))


def _looks_like_explicit_record_header_line(text: str) -> bool:
    s = text.strip()
    if not s:
        return False
    if _looks_like_image_caption(s):
        return False
    if ":" in s:
        return False
    if len(s) > 160:
        return False
    if re.search(r"[.!?]$", s):
        return False
    return bool(re.match(r"^(?:\d+\.?\s*)?[A-Z][A-Za-z-]+(?:\s+.+)?$", s))


def _full_scientific_header(detected_name: str, remainder: str) -> str:
    r = remainder.strip()
    if r:
        return f"{detected_name.strip()} {r}".strip()
    return detected_name.strip()


def _infer_scientific_name_fallback(record: dict[str, Any]) -> str | None:
    """
    When figures precede the taxon header line, the header pattern may never run;
    infer Genus sp. or a binomial from the first Plate/Figure caption.
    """
    for cap in record.get("image_captions") or []:
        if not cap or not cap.strip():
            continue
        # Prefer explicit "Genus sp." anywhere
        # (e.g. "Figure 1. Time series of Gymnodinium sp., Lake…").
        # so we do not treat "Time series" as a fake binomial after "Figure 1.".
        m = re.search(r"(?i)\b([A-Z][a-zA-Z-]+\s+sp\.)\b", cap)
        if m:
            return m.group(1).strip()
        m = re.search(
            r"(?i)(?:Plate|Figures?|Fig\.)\s*\d+[A-Za-z]?\s*[.:]\s*"
            r"([A-Z][a-zA-Z-]+\s+sp\.)",
            cap,
        )
        if m:
            return m.group(1).strip()
        m = re.search(
            r"(?i)(?:Plate|Figures?|Fig\.)\s*\d+[A-Za-z]?\s*[.:]\s*"
            r"([A-Z][a-zA-Z-]+\s+[a-z][a-zA-Z-]+(?:\s+(?:subsp\.|var\.|f\.)\s+[a-z][a-zA-Z-]+)?)",
            cap,
        )
        if m:
            return m.group(1).strip()
    for key in ("morphological_features", "ecology", "notes"):
        buf = record.get("sections_buffer", {}).get(key)
        if not buf:
            continue
        for line in buf:
            t = (line.get("text") or "").strip()
            if not t:
                continue
            m = SLUG_BINOMIAL_RE.match(t)
            if m:
                return m.group(1).strip()
    return None


FIELD_ORDER: list[tuple[str, list[str]]] = [
    ("phylum", ["phylum"]),
    ("class", ["class"]),
    ("order", ["order"]),
    ("habitat", ["habitat"]),
    ("previous_name_used", ["previously identified", "previous name used", "synonyms"]),
    ("organization", ["organization"]),
    ("color", ["color"]),
    ("cell_shape", ["cell shape"]),
    ("colony_shape", ["colony shape"]),
    # Longer phrases first. Single-word "diameter"/"length" use _compile_field_marker_pattern
    # (parentheses required before ':') so narrative "diameter: 37 µm" does not split fields.
    ("cell_diameter_d", ["cell diameter", "cell size", "diameter"]),
    ("cell_length_l", ["cell length", "length"]),
    (
        "biovolume_per_cell",
        ["biovolume per cell", "cell biovolume", "biovolume/cell"],
    ),
    ("biovolume_equation", ["biovolume equation"]),
    # Filamentous species only (e.g. Bangia). In Word the value is often glued to
    # the end of the "Cell diameter (D):" line; the "filament length" marker pulls
    # it into its own quick fact, shown right after "Cell biovolume".
    ("filament_length", ["filament length"]),
    ("cells_per_filament", ["cells per filament", "cells/filament"]),
    ("colony_diameter", ["colony diameter"]),
    ("cells_per_colony", ["cells per colony", "cells/colony"]),
    ("indicator_species", ["indicator species"]),
    ("genus_name_meaning", ["genus name meaning"]),
    ("species_name_meaning", ["species name meaning"]),
    ("morphological_features", ["morphological features"]),
    (
        "distinctive_attributes",
        ["distinctive attributes", "distinctive features", "diagnostic features"],
    ),
    ("ecology", ["ecology"]),
    ("physiological_features", ["physiological features"]),
    ("environmental_conditions", ["environmental conditions"]),
    ("cite_this_record", ["cite this record as"]),
    ("further_reading", ["further reading"]),
]


# Single-word field labels where a bare "word:" appears in narrative (e.g.
# "diameter: 37 µm") and must not start a new field. Word uses "Diameter (D):".
_SINGLE_WORD_MARKERS_REQUIRE_PARENS_BEFORE_COLON = frozenset({"diameter", "length"})


def _compile_field_marker_pattern() -> re.Pattern[str]:
    """
    Match "Label:" or "Label (tag):" field starters in the notes blob.

    Multi-word labels and most single-word labels allow an optional parenthetical
    before the colon. Only diameter/length use a strict "(…)" before ':' so we
    do not split on narrative "diameter: 37 µm".
    """
    multi: list[str] = []
    single_loose: list[str] = []
    single_strict: list[str] = []
    for _name, labels in FIELD_ORDER:
        for label in labels:
            esc = re.escape(label)
            if " " in label:
                multi.append(esc)
            elif label in _SINGLE_WORD_MARKERS_REQUIRE_PARENS_BEFORE_COLON:
                single_strict.append(esc)
            else:
                single_loose.append(esc)
    multi.sort(key=len, reverse=True)
    single_loose.sort(key=len, reverse=True)
    single_strict.sort(key=len, reverse=True)
    multi_alt = "|".join(multi)
    loose_alt = "|".join(single_loose)
    strict_alt = "|".join(single_strict)
    return re.compile(
        rf"(?i)(?:\b({multi_alt})\b(?:\s*\([^)]*\))?\s*:"
        rf"|\b({loose_alt})\b(?:\s*\([^)]*\))?\s*:"
        rf"|\b({strict_alt})\b\s*\([^)]+\)\s*:)"
    )


def _marker_label_from_match(match: re.Match[str]) -> str:
    g1, g2, g3 = match.group(1), match.group(2), match.group(3)
    return (g1 or g2 or g3 or "").lower()


_IMAGE_CAPTION_RE = re.compile(
    r"^(?:Plate|Figures?|Fig\.)\s*\d+[A-Za-z]?\s*[\.:]",
    flags=re.IGNORECASE,
)


def _looks_like_image_caption(text: str) -> bool:
    # Captions are typically standalone paragraphs right under the
    # corresponding image (e.g. "Plate 1. ...", "Plate1 : ...", "Figures 2. ...").
    return bool(_IMAGE_CAPTION_RE.match(text.strip()))


def _image_filename_stem_from_caption_peek(peek_text: str | None) -> str | None:
    """
    If the paragraph after an image is a plate/figure caption, return
    'plate' or 'figure' for use in filenames (plate-1.png, figure-1.png).
    """
    if not peek_text:
        return None
    stripped = peek_text.strip()
    if not _looks_like_image_caption(stripped):
        return None
    # \s* allows both "Plate 1" and "Plate1" (no word boundary between "e" and "1").
    if re.match(r"^Plate\s*\d", stripped, flags=re.IGNORECASE):
        return "plate"
    # Note: do not use \b after "Fig." — the dot is non-word, so \b does not
    # match before the space before the figure number (e.g. "Fig. 3. …").
    if re.match(r"^(?:Figures?|Fig\.)\s*", stripped, flags=re.IGNORECASE):
        return "figure"
    return None


_CITE_THIS_RECORD_START_RE = re.compile(r"(?i)Cite this record as\s*:")


def strip_inline_cite_this_record_from_narrative_fields_rich(
    fields_plain: dict[str, str],
    fields_styles: dict[str, list[int]],
) -> None:
    """
    Remove a trailing ``Cite this record as: …`` run erroneously pasted onto
    ecology / environmental prose. The site renders a canonical cite line from
    metadata instead.
    """
    for field in (
        "indicator_species",
        "morphological_features",
        "ecology",
        "physiological_features",
        "environmental_conditions",
        "distinctive_attributes",
    ):
        plain = (fields_plain.get(field) or "").strip()
        if not plain:
            continue
        matches = list(_CITE_THIS_RECORD_START_RE.finditer(plain))
        if not matches:
            continue
        m = matches[-1]
        prefix_plain = plain[: m.start()].rstrip()
        if not prefix_plain or prefix_plain == plain:
            continue
        styles = fields_styles.get(field, [])
        if not styles or len(styles) != len(plain):
            styles = neutral_char_styles(plain)
        fields_plain[field] = prefix_plain
        fields_styles[field] = styles[: len(prefix_plain)]


def move_inline_further_reading_from_ecology_rich(
    fields_plain: dict[str, str],
    fields_styles: dict[str, list[int]],
) -> None:
    """
    If ecology ends with an inline 'Further reading:' block (Word-style), move
    the citation tail into further_reading so JSON matches the web app's section.
    Uses the last match so accidental earlier mentions stay in ecology; the
    per-character styles follow the text.
    """
    eco_plain = fields_plain.get("ecology", "").strip()
    if not eco_plain:
        return

    eco_styles = fields_styles.get("ecology", [])
    if not eco_styles or len(eco_styles) != len(eco_plain):
        eco_styles = neutral_char_styles(eco_plain)

    matches = list(re.finditer(r"(?i)\bfurther reading\s*:", eco_plain))
    if not matches:
        return

    m = matches[-1]
    prefix_plain = eco_plain[: m.start()].rstrip()
    fields_plain["ecology"] = prefix_plain
    fields_styles["ecology"] = eco_styles[: len(prefix_plain)]

    tail_raw_plain = eco_plain[m.end() :]
    if not tail_raw_plain.strip():
        return

    left_trim = len(tail_raw_plain) - len(tail_raw_plain.lstrip())
    right_trim = len(tail_raw_plain) - len(tail_raw_plain.rstrip())
    tail_plain = tail_raw_plain.strip()

    tail_styles_raw = eco_styles[m.end() :]
    if right_trim > 0:
        tail_styles = tail_styles_raw[left_trim : len(tail_styles_raw) - right_trim]
    else:
        tail_styles = tail_styles_raw[left_trim:]

    existing_plain = fields_plain.get("further_reading", "").strip()
    existing_styles = fields_styles.get("further_reading", [])
    if existing_plain:
        if not existing_styles or len(existing_styles) != len(existing_plain):
            existing_styles = neutral_char_styles(existing_plain)
        fields_plain["further_reading"] = f"{existing_plain} {tail_plain}".strip()
        fields_styles["further_reading"] = existing_styles + [0] + tail_styles
    else:
        fields_plain["further_reading"] = tail_plain
        fields_styles["further_reading"] = tail_styles


# Word sometimes runs prose after a sample-size parenthetical without a new field
# label (e.g. "... (N=580) its cellular volume increases ... Ecology: ...").
_SAMPLE_SIZE_THEN_PROSE_RE = re.compile(r"(?i)\(N=\d+\)\s+([a-z])")

_MEASUREMENT_FIELDS_ORPHAN_TAIL = (
    "cell_diameter_d",
    "cell_length_l",
    "biovolume_per_cell",
)


def move_orphan_prose_after_sample_size_from_measurement_fields_rich(
    fields_plain: dict[str, str],
    fields_styles: dict[str, list[int]],
) -> None:
    """
    If a measurement line ends with ``(N=…)`` and lowercase prose follows in the
    same parsed chunk (no ``Ecology:`` in between), move that tail into
    ``ecology`` so narrative ``diameter: …`` inside the prose does not rely on a
    field marker.
    """
    for field in _MEASUREMENT_FIELDS_ORPHAN_TAIL:
        plain = fields_plain.get(field, "")
        if not plain.strip():
            continue
        m = _SAMPLE_SIZE_THEN_PROSE_RE.search(plain)
        if not m:
            continue

        split_at = m.start(1)
        raw_head = plain[:split_at]
        head_plain = raw_head.rstrip()
        head_len = len(head_plain)
        raw_tail = plain[head_len:]
        left_trim = len(raw_tail) - len(raw_tail.lstrip())
        tail_plain = raw_tail.lstrip()
        if not tail_plain:
            continue

        styles = fields_styles.get(field, [])
        if not styles or len(styles) != len(plain):
            styles = neutral_char_styles(plain)
        head_styles = styles[:head_len]
        tail_styles_raw = styles[head_len + left_trim :]
        right_trim = len(raw_tail) - len(raw_tail.rstrip())
        if right_trim > 0:
            tail_styles = tail_styles_raw[: len(tail_styles_raw) - right_trim]
        else:
            tail_styles = tail_styles_raw
        if len(head_styles) != len(head_plain):
            head_styles = neutral_char_styles(head_plain)
        if len(tail_styles) != len(tail_plain):
            tail_styles = neutral_char_styles(tail_plain)

        fields_plain[field] = head_plain
        fields_styles[field] = head_styles

        eco_plain = fields_plain.get("ecology", "").strip()
        eco_styles = fields_styles.get("ecology", [])
        if eco_plain:
            if not eco_styles or len(eco_styles) != len(eco_plain):
                eco_styles = neutral_char_styles(eco_plain)
            fields_plain["ecology"] = f"{tail_plain} {eco_plain}".strip()
            fields_styles["ecology"] = tail_styles + [0] + eco_styles
        else:
            fields_plain["ecology"] = tail_plain
            fields_styles["ecology"] = tail_styles


# The JSON ``ecology`` slot can still receive a leading ``Cell biovolume:`` line (for
# example when a species has no ecology block in Word yet, or when inline field markers
# group that line under ``ecology``). Keep it with the other size / biovolume fields.
_CELL_BIOVOLUME_LEADING_RE = re.compile(r"(?is)^cell\s+biovolume\s*:\s*")
# End biovolume value at ". <letter>" (start of ecology prose), not at decimals.
_CELL_BIOVOLUME_THEN_SENTENCE_RE = re.compile(r"\.\s+(?=[A-Za-z\u00C0-\u024F])")


def move_cell_biovolume_prefix_from_ecology_rich(
    fields_plain: dict[str, str],
    fields_styles: dict[str, list[int]],
) -> None:
    """
    If ``ecology`` begins with ``Cell biovolume:``, move that measurement into
    ``biovolume_per_cell`` (quick facts: after diameter/length, before the biovolume
    equation). Any sentence after the measurement stays in ``ecology``.
    """
    eco_plain = fields_plain.get("ecology", "").strip()
    if not eco_plain:
        return

    m = _CELL_BIOVOLUME_LEADING_RE.match(eco_plain)
    if not m:
        return

    eco_styles = fields_styles.get("ecology", [])
    if not eco_styles or len(eco_styles) != len(eco_plain):
        eco_styles = neutral_char_styles(eco_plain)

    value_start = m.end()
    rest = eco_plain[value_start:]
    split_m = _CELL_BIOVOLUME_THEN_SENTENCE_RE.search(rest)
    if split_m:
        value_slice_end = value_start + split_m.start() + 1
        remainder_start = value_start + split_m.end()
    else:
        value_slice_end = len(eco_plain)
        remainder_start = len(eco_plain)

    raw_value = eco_plain[value_start:value_slice_end]
    left_v = len(raw_value) - len(raw_value.lstrip())
    right_v = len(raw_value) - len(raw_value.rstrip())
    value_plain = raw_value.strip()
    raw_remainder = eco_plain[remainder_start:]
    rem_plain = raw_remainder.strip()
    left_r = len(raw_remainder) - len(raw_remainder.lstrip())
    right_r = len(raw_remainder) - len(raw_remainder.rstrip())

    value_styles_raw = eco_styles[value_start:value_slice_end]
    if right_v > 0:
        value_styles = value_styles_raw[left_v : len(value_styles_raw) - right_v]
    else:
        value_styles = value_styles_raw[left_v:]

    rem_styles_raw = eco_styles[remainder_start:]
    if right_r > 0:
        rem_styles = rem_styles_raw[left_r : len(rem_styles_raw) - right_r]
    else:
        rem_styles = rem_styles_raw[left_r:]

    if len(value_styles) != len(value_plain):
        value_styles = neutral_char_styles(value_plain)
    if rem_plain and (len(rem_styles) != len(rem_plain)):
        rem_styles = neutral_char_styles(rem_plain)

    existing_plain = fields_plain.get("biovolume_per_cell", "").strip()
    existing_styles = fields_styles.get("biovolume_per_cell", [])
    if existing_plain:
        if not existing_styles or len(existing_styles) != len(existing_plain):
            existing_styles = neutral_char_styles(existing_plain)
        fields_plain["biovolume_per_cell"] = f"{existing_plain} {value_plain}".strip()
        fields_styles["biovolume_per_cell"] = existing_styles + [0] + value_styles
    else:
        fields_plain["biovolume_per_cell"] = value_plain
        fields_styles["biovolume_per_cell"] = value_styles

    fields_plain["ecology"] = rem_plain
    fields_styles["ecology"] = rem_styles


def move_inline_environmental_conditions_from_ecology_rich(
    fields_plain: dict[str, str],
    fields_styles: dict[str, list[int]],
) -> None:
    """
    In some Word exports, "Environmental conditions:" is pasted as an inline
    tail inside the Ecology field instead of being its own labeled section.

    Split the last inline "Environmental conditions:" from ecology and store it
    under `environmental_conditions`, trimming per-character styles accordingly.
    """
    eco_plain = fields_plain.get("ecology", "").strip()
    if not eco_plain:
        return

    eco_styles = fields_styles.get("ecology", [])
    if not eco_styles or len(eco_styles) != len(eco_plain):
        eco_styles = neutral_char_styles(eco_plain)

    matches = list(re.finditer(r"(?i)\benvironmental conditions\s*:", eco_plain))
    if not matches:
        return

    m = matches[-1]

    # Keep the ecology prefix (everything before the label).
    prefix_plain = eco_plain[: m.start()].rstrip()
    fields_plain["ecology"] = prefix_plain
    fields_styles["ecology"] = eco_styles[: len(prefix_plain)]

    # Extract and trim the environmental conditions tail.
    tail_raw_plain = eco_plain[m.end() :]
    if not tail_raw_plain.strip():
        return

    left_trim = len(tail_raw_plain) - len(tail_raw_plain.lstrip())
    right_trim = len(tail_raw_plain) - len(tail_raw_plain.rstrip())
    tail_plain = tail_raw_plain.strip()

    tail_styles_raw = eco_styles[m.end() :]
    if right_trim > 0:
        tail_styles = tail_styles_raw[left_trim : len(tail_styles_raw) - right_trim]
    else:
        tail_styles = tail_styles_raw[left_trim:]

    # Append into existing value if marker parsing already filled it.
    existing_plain = fields_plain.get("environmental_conditions", "").strip()
    existing_styles = fields_styles.get("environmental_conditions", [])
    if existing_plain:
        if not existing_styles or len(existing_styles) != len(existing_plain):
            existing_styles = neutral_char_styles(existing_plain)
        fields_plain["environmental_conditions"] = f"{existing_plain}\n{tail_plain}".strip()
        fields_styles["environmental_conditions"] = existing_styles + [0] + tail_styles
    else:
        fields_plain["environmental_conditions"] = tail_plain
        fields_styles["environmental_conditions"] = tail_styles


def move_inline_physiological_features_from_ecology_rich(
    fields_plain: dict[str, str],
    fields_styles: dict[str, list[int]],
) -> None:
    """
    Split inline "Physiological features:" from ecology (after environmental
    tail removal when both are pasted in one block).
    """
    eco_plain = fields_plain.get("ecology", "").strip()
    if not eco_plain:
        return

    eco_styles = fields_styles.get("ecology", [])
    if not eco_styles or len(eco_styles) != len(eco_plain):
        eco_styles = neutral_char_styles(eco_plain)

    matches = list(re.finditer(r"(?i)\bphysiological features\s*:", eco_plain))
    if not matches:
        return

    m = matches[-1]

    prefix_plain = eco_plain[: m.start()].rstrip()
    fields_plain["ecology"] = prefix_plain
    fields_styles["ecology"] = eco_styles[: len(prefix_plain)]

    tail_raw_plain = eco_plain[m.end() :]
    if not tail_raw_plain.strip():
        return

    left_trim = len(tail_raw_plain) - len(tail_raw_plain.lstrip())
    right_trim = len(tail_raw_plain) - len(tail_raw_plain.rstrip())
    tail_plain = tail_raw_plain.strip()

    tail_styles_raw = eco_styles[m.end() :]
    if right_trim > 0:
        tail_styles = tail_styles_raw[left_trim : len(tail_styles_raw) - right_trim]
    else:
        tail_styles = tail_styles_raw[left_trim:]

    existing_plain = fields_plain.get("physiological_features", "").strip()
    existing_styles = fields_styles.get("physiological_features", [])
    if existing_plain:
        if not existing_styles or len(existing_styles) != len(existing_plain):
            existing_styles = neutral_char_styles(existing_plain)
        fields_plain["physiological_features"] = f"{existing_plain}\n{tail_plain}".strip()
        fields_styles["physiological_features"] = existing_styles + [0] + tail_styles
    else:
        fields_plain["physiological_features"] = tail_plain
        fields_styles["physiological_features"] = tail_styles


_FR_CITE_BOUNDARY_RE = re.compile(
    r"(\d{1,4}:\d+-\d+)(\s+)([A-Z][a-zA-Z'\-]+ [A-Z][a-zA-Z'\-]?)"
)


def normalize_further_reading_citation_boundaries(text: str) -> str:
    """
    Word often pastes the next author directly after a page range without a period
    (e.g. '120:267-285 Hansen G,'). Insert '. ' so citation lists split reliably on the site.
    Only targets journal-style vol:ppp-ppp followed by space + Author pattern.
    """
    if not text.strip():
        return text
    return _FR_CITE_BOUNDARY_RE.sub(r"\1. \3", text)


def normalize_further_reading_citation_boundaries_rich(
    text: str, styles: list[int]
) -> tuple[str, list[int]]:
    """
    Same plain-text transformation as `normalize_further_reading_citation_boundaries`,
    but keeps per-character style flags aligned (inserted period and space are neutral).
    """
    if not text.strip():
        return text, styles
    if len(styles) != len(text):
        new_plain = normalize_further_reading_citation_boundaries(text)
        return new_plain, neutral_char_styles(new_plain)
    out_plain: list[str] = []
    out_styles: list[int] = []
    last = 0
    for m in _FR_CITE_BOUNDARY_RE.finditer(text):
        out_plain.append(text[last : m.start()])
        out_styles.extend(styles[last : m.start()])
        g1, g3 = m.group(1), m.group(3)
        out_plain.append(f"{g1}. {g3}")
        out_styles.extend(styles[m.start(1) : m.end(1)])
        out_styles.append(0)
        out_styles.append(0)
        out_styles.extend(styles[m.start(3) : m.end(3)])
        last = m.end()
    out_plain.append(text[last:])
    out_styles.extend(styles[last:])
    new_plain = "".join(out_plain)
    if len(new_plain) != len(out_styles):
        new_plain = normalize_further_reading_citation_boundaries(text)
        return new_plain, neutral_char_styles(new_plain)
    return new_plain, out_styles


def _inject_href_into_rich_segments(
    segments: list[dict[str, Any]],
    link_text: str,
    href: str,
    start: int | None = None,
) -> list[dict[str, Any]]:
    """
    Set ``href`` on the characters covered by ``link_text``, splitting segments at the
    link's edges. The link sits at ``start`` in the joined text, or at the first
    occurrence when ``start`` is omitted.
    """
    if not segments or not link_text or not href:
        return segments
    if start is None:
        start = "".join(seg.get("text") or "" for seg in segments).find(link_text)
    if start < 0:
        return segments
    end = start + len(link_text)

    out: list[dict[str, Any]] = []
    pos = 0
    for seg in segments:
        text = seg.get("text") or ""
        seg_end = pos + len(text)
        spans = (
            (pos, min(seg_end, start), False),
            (max(pos, start), min(seg_end, end), True),
            (max(pos, end), seg_end, False),
        )
        for lo, hi, linked in spans:
            if lo < hi:
                piece = {**seg, "text": text[lo - pos : hi - pos]}
                if linked:
                    piece["href"] = href
                out.append(piece)
        pos = seg_end
    return out


def _apply_word_hyperlink(
    sections_rich: dict[str, list[dict[str, Any]]],
    section_names: list[str],
    link: dict[str, str],
) -> None:
    """Attach a Word hyperlink to its text in one of ``section_names``, in place.

    The occurrence must be preceded by the same text as in the Word paragraph, so a
    link from elsewhere in the record (a header field, a reference) never lands on a
    matching word in the prose. Anything but exactly one such occurrence is skipped.
    """
    link_text, url = link["text"], link["url"]
    context = link.get("before", "")[-_LINK_CONTEXT_CHARS:]
    hits: list[tuple[str, int]] = []
    for name in section_names:
        full = "".join(seg.get("text") or "" for seg in sections_rich.get(name) or [])
        for match in re.finditer(re.escape(link_text), full):
            if " ".join(full[: match.start()].split()).endswith(context):
                hits.append((name, match.start()))
    if len(hits) > 1:
        logger.warning("Hyperlink %r -> %s matches several places; not linked", link_text, url)
    elif hits:
        name, start = hits[0]
        sections_rich[name] = _inject_href_into_rich_segments(
            sections_rich[name], link_text, url, start
        )


def _apply_morphology_supplement_links(
    segments: list[dict[str, Any]],
    scientific_name: str | None,
    rules: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not segments or not rules or not scientific_name:
        return segments
    name = scientific_name.strip()
    if not name:
        return segments
    for raw in rules:
        pattern = raw.get("scientific_name_pattern")
        link_text = (raw.get("link_text") or "").strip()
        href = (raw.get("href") or "").strip()
        if not pattern or not link_text or not href:
            continue
        try:
            if not re.search(pattern, name):
                continue
        except re.error:
            continue
        return _inject_href_into_rich_segments(segments, link_text, href)
    return segments


def _normalize_structured_fields_rich(
    raw_sections_plain: dict[str, str],
    raw_sections_styles: dict[str, list[int]],
) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]]]:
    source_plain = raw_sections_plain.get("notes", "").strip()
    source_styles = raw_sections_styles.get("notes", [])
    if not source_plain:
        plain_parts: list[str] = []
        styles_parts: list[list[int]] = []
        for section, value in raw_sections_plain.items():
            if value:
                plain_parts.append(value)
                styles_parts.append(raw_sections_styles.get(section, neutral_char_styles(value)))
        source_plain = "\n".join(plain_parts).strip()
        joined_styles: list[int] = []
        for i, styles in enumerate(styles_parts):
            joined_styles.extend(styles)
            if i + 1 < len(styles_parts):
                joined_styles.append(0)  # neutral newline
        source_styles = joined_styles

    fields_plain: dict[str, str] = {field_name: "" for field_name, _ in FIELD_ORDER}
    fields_styles: dict[str, list[int]] = {field_name: [] for field_name, _ in FIELD_ORDER}

    if not source_plain:
        return fields_plain, {}

    marker_pattern = _compile_field_marker_pattern()
    markers = list(marker_pattern.finditer(source_plain))

    if markers:
        for index, marker in enumerate(markers):
            label_text = _marker_label_from_match(marker)
            field_name = next(
                (
                    name
                    for name, labels in FIELD_ORDER
                    if label_text in labels
                ),
                None,
            )
            if not field_name:
                continue

            start = marker.end()
            end = markers[index + 1].start() if index + 1 < len(markers) else len(source_plain)

            slice_plain = source_plain[start:end]
            value_plain = slice_plain.strip()
            if not value_plain:
                continue

            left_trim = len(slice_plain) - len(slice_plain.lstrip())
            right_trim = len(slice_plain) - len(slice_plain.rstrip())

            slice_styles = source_styles[start + left_trim : end - right_trim]
            if len(slice_styles) != len(value_plain):
                slice_styles = neutral_char_styles(value_plain)

            if fields_plain[field_name]:
                fields_plain[field_name] = f"{fields_plain[field_name]}\n{value_plain}".strip()
                fields_styles[field_name].append(0)  # separator newline
                fields_styles[field_name].extend(slice_styles)
            else:
                fields_plain[field_name] = value_plain
                fields_styles[field_name] = slice_styles[:]

    if not fields_plain["ecology"] and raw_sections_plain.get("ecology"):
        eco_plain = raw_sections_plain["ecology"].strip()
        eco_styles = raw_sections_styles.get("ecology", neutral_char_styles(eco_plain))
        if len(eco_styles) != len(eco_plain):
            eco_styles = neutral_char_styles(eco_plain)
        fields_plain["ecology"] = eco_plain
        fields_styles["ecology"] = eco_styles

    for sec_key in ("phylum", "class", "order", "habitat"):
        if fields_plain[sec_key].strip() or not raw_sections_plain.get(sec_key, "").strip():
            continue
        sub_plain = raw_sections_plain[sec_key].strip()
        sub_styles = raw_sections_styles.get(sec_key, neutral_char_styles(sub_plain))
        if len(sub_styles) != len(sub_plain):
            sub_styles = neutral_char_styles(sub_plain)
        fields_plain[sec_key] = sub_plain
        fields_styles[sec_key] = sub_styles

    if raw_sections_plain.get("morphology") and not fields_plain["morphological_features"]:
        morph_plain = raw_sections_plain["morphology"].strip()
        morph_styles = raw_sections_styles.get("morphology", neutral_char_styles(morph_plain))
        if len(morph_styles) != len(morph_plain):
            morph_styles = neutral_char_styles(morph_plain)
        fields_plain["morphological_features"] = morph_plain
        fields_styles["morphological_features"] = morph_styles

    if raw_sections_plain.get("cite_this_record", "").strip() and not fields_plain[
        "cite_this_record"
    ].strip():
        cite_plain = raw_sections_plain["cite_this_record"].strip()
        cite_styles = raw_sections_styles.get("cite_this_record", neutral_char_styles(cite_plain))
        if len(cite_styles) != len(cite_plain):
            cite_styles = neutral_char_styles(cite_plain)
        fields_plain["cite_this_record"] = cite_plain
        fields_styles["cite_this_record"] = cite_styles

    # further_reading is a dedicated section heading in Word (not an inline marker),
    # so pass it through from the section buffer directly.
    if raw_sections_plain.get("further_reading", "").strip() and not fields_plain[
        "further_reading"
    ].strip():
        fr_sec_plain = raw_sections_plain["further_reading"].strip()
        fr_sec_styles = raw_sections_styles.get(
            "further_reading", neutral_char_styles(fr_sec_plain)
        )
        if len(fr_sec_styles) != len(fr_sec_plain):
            fr_sec_styles = neutral_char_styles(fr_sec_plain)
        fields_plain["further_reading"] = fr_sec_plain
        fields_styles["further_reading"] = fr_sec_styles

    move_cell_biovolume_prefix_from_ecology_rich(fields_plain, fields_styles)

    move_orphan_prose_after_sample_size_from_measurement_fields_rich(
        fields_plain, fields_styles
    )

    strip_inline_cite_this_record_from_narrative_fields_rich(fields_plain, fields_styles)
    move_inline_further_reading_from_ecology_rich(fields_plain, fields_styles)
    move_inline_environmental_conditions_from_ecology_rich(fields_plain, fields_styles)
    move_inline_physiological_features_from_ecology_rich(fields_plain, fields_styles)

    fr_raw = fields_plain.get("further_reading", "") or ""
    if fr_raw.strip():
        fr_plain = fr_raw.strip()
        left = len(fr_raw) - len(fr_raw.lstrip())
        right = len(fr_raw) - len(fr_raw.rstrip())
        raw_st = fields_styles.get("further_reading", [])
        if raw_st and len(raw_st) == len(fr_raw):
            fr_styles = raw_st[left : len(raw_st) - right] if right else raw_st[left:]
        else:
            fr_styles = neutral_char_styles(fr_plain)
        if len(fr_styles) != len(fr_plain):
            fr_styles = neutral_char_styles(fr_plain)
        new_fr, new_st = normalize_further_reading_citation_boundaries_rich(fr_plain, fr_styles)
        fields_plain["further_reading"] = new_fr
        fields_styles["further_reading"] = new_st

    fields_plain.pop("cite_this_record", None)
    fields_styles.pop("cite_this_record", None)

    sections_rich: dict[str, list[dict[str, Any]]] = {}
    for key, _ in FIELD_ORDER:
        value_plain = fields_plain.get(key, "").strip()
        if not value_plain:
            continue
        value_styles = fields_styles.get(key, [])
        if len(value_styles) != len(value_plain):
            value_styles = neutral_char_styles(value_plain)
        sections_rich[key] = char_styles_to_rich_segments(value_plain, value_styles)

    # Ship only populated sections, like sections_rich; consumers read missing keys as empty.
    sections = {key: value for key, value in fields_plain.items() if value.strip()}
    return sections, sections_rich


def prune_catalog_images(
    records: list[dict[str, Any]],
    images_output_dir: Path,
    *,
    protected_slugs: set[str] | None = None,
) -> tuple[int, int]:
    """
    After extraction, drop image files not referenced in merged JSON and remove
    species folders that no longer appear in the catalog.

    Folders in `protected_slugs` (e.g. supplement image dirs that share
    public/algae-images/) are never deleted as "obsolete species" folders.
    """
    if not images_output_dir.is_dir():
        return 0, 0

    keep_by_slug: dict[str, set[str]] = {}
    for record in records:
        name = (record.get("scientific_name") or "").strip()
        if not name:
            continue
        slug = taxon_slug(name)
        filenames = {Path(p).name for p in (record.get("images") or []) if p}
        if slug in keep_by_slug:
            keep_by_slug[slug] |= filenames
        else:
            keep_by_slug[slug] = filenames

    protected = {s for s in (protected_slugs or set()) if s}

    files_removed = 0
    for slug, keep_names in keep_by_slug.items():
        species_dir = images_output_dir / slug
        if not species_dir.is_dir():
            continue
        for path in species_dir.iterdir():
            if path.is_file() and path.name not in keep_names:
                path.unlink()
                files_removed += 1

    dirs_removed = 0
    for child in images_output_dir.iterdir():
        if not child.is_dir() or child.name in keep_by_slug or child.name in protected:
            continue
        shutil.rmtree(child)
        dirs_removed += 1

    return files_removed, dirs_removed


def _save_image(
    blob: bytes,
    extension: str,
    filename_stem: str,
    algae_name: str,
    images_output_dir: Path,
    images_public_prefix: str,
) -> str:
    return save_web_image(
        blob,
        extension,
        images_output_dir=images_output_dir,
        dir_slug=taxon_slug(algae_name),
        stem=filename_stem,
        images_public_prefix=images_public_prefix,
    )


def _flush_missing_image_caption(current: dict[str, Any]) -> None:
    """Keep `image_captions` index-aligned with `images` when no caption paragraph follows."""
    current["image_captions"].append("")
    current["image_captions_rich"].append([])


def extract_records(
    docx_path: str | Path,
    config_path: str | Path | None = None,
    images_output_dir: str | Path | None = None,
    images_public_prefix: str = "/algae-images",
    use_word_renderer: bool = False,
) -> list[AlgaeRecord]:
    config = load_config(config_path)
    section_alias_lookup = build_section_alias_lookup(config["section_aliases"])
    record_start_patterns = compile_scientific_name_patterns(config["record_start_patterns"])
    strict_record_start_patterns = _strict_record_start_patterns(record_start_patterns)
    default_section = config.get("default_section", "notes")
    blocked_starts = [value.lower() for value in config.get("record_start_blocked_prefixes", [])]
    following_markers = [value.lower() for value in config.get("record_following_markers", [])]
    marker_lookahead = int(config.get("record_following_marker_lookahead", 4))

    source_file = Path(docx_path).name
    record_updated = source_modified_date(docx_path)
    records: list[AlgaeRecord] = []
    current = _new_record(source_file=source_file, record_updated=record_updated)
    current_section = default_section
    resolved_images_output_dir = Path(images_output_dir) if images_output_dir else None
    expect_image_caption = False
    morphology_supplement_links = config.get("morphology_supplement_links") or []
    hyperlink_sections = config.get("hyperlink_sections") or []
    default_cite_authors = config.get("default_cite_authors") or []

    blocks = list(iter_docx_content_blocks(docx_path, use_word_renderer=use_word_renderer))
    pending_relaxed_record_markers = False

    for index, block in enumerate(blocks):
        if block["type"] == "page_break":
            if expect_image_caption:
                _flush_missing_image_caption(current)
                expect_image_caption = False
            finalized = _finalize_record(
                current,
                images_output_dir=resolved_images_output_dir,
                images_public_prefix=images_public_prefix,
                record_index_fallback=len(records) + 1,
                morphology_supplement_links=morphology_supplement_links,
                hyperlink_sections=hyperlink_sections,
                default_cite_authors=default_cite_authors,
            )
            if finalized:
                records.append(finalized)
            current = _new_record(source_file=source_file, record_updated=record_updated)
            current_section = default_section
            pending_relaxed_record_markers = True
            continue

        if block["type"] == "image":
            if resolved_images_output_dir is None:
                continue
            if expect_image_caption:
                _flush_missing_image_caption(current)
                expect_image_caption = False
            peek_text: str | None = None
            if index + 1 < len(blocks):
                nxt = blocks[index + 1]
                if nxt["type"] == "paragraph":
                    peek_text = nxt["text"]
            kind = _image_filename_stem_from_caption_peek(peek_text)
            if not current["thumbnail_assigned"]:
                stem = "thumbnail-1"
                current["thumbnail_assigned"] = True
            elif kind == "plate":
                stem = f"plate-{current['plate_image_counter']}"
                current["plate_image_counter"] += 1
            elif kind == "figure":
                stem = f"figure-{current['figure_image_counter']}"
                current["figure_image_counter"] += 1
            else:
                stem = f"image-{current['image_counter']}"
                current["image_counter"] += 1
            algae_name = current.get("scientific_name")
            if algae_name:
                image_path = _save_image(
                    blob=block["blob"],
                    extension=block["extension"],
                    filename_stem=stem,
                    algae_name=algae_name,
                    images_output_dir=resolved_images_output_dir,
                    images_public_prefix=images_public_prefix,
                )
                current["images"].append(image_path)
            else:
                current["deferred_images"].append(
                    {
                        "blob": block["blob"],
                        "extension": block["extension"],
                        "filename_stem": stem,
                    }
                )
            expect_image_caption = True
            continue

        if block["type"] == "table":
            if expect_image_caption:
                _flush_missing_image_caption(current)
                expect_image_caption = False
            rows = block.get("rows") or []
            if rows:
                lines = [
                    " | ".join(cell.strip() for cell in row)
                    for row in rows
                    if any(c.strip() for c in row)
                ]
                table_plain = "\n".join(lines).strip()
                if table_plain:
                    buf = current["sections_buffer"].setdefault(current_section, [])
                    leading = "\n" if buf else ""
                    styled = leading + table_plain
                    _append_section_line(
                        current,
                        current_section,
                        styled,
                        neutral_char_styles(styled),
                    )
            continue

        text = block["text"]
        current["links"].extend(block.get("links") or [])
        if _is_word_template_placeholder_header(text):
            # Draft Word files sometimes append a blank species template; ignore it
            # and everything after so chart titles / placeholder fields cannot become
            # fake records or pollute the preceding species.
            break
        if expect_image_caption:
            if _looks_like_image_caption(text):
                char_styles = block.get("char_styles")
                if isinstance(char_styles, list) and len(char_styles) == len(text):
                    caption_rich = char_styles_to_rich_segments(text, char_styles)
                else:
                    caption_rich = char_styles_to_rich_segments(
                        text, neutral_char_styles(text)
                    )
                current["image_captions"].append(text)
                current["image_captions_rich"].append(caption_rich)
                expect_image_caption = False
                continue
            # We expected a caption right after the image but didn't see one.
            # Stop skipping paragraphs so we don't drop real content.
            _flush_missing_image_caption(current)
            expect_image_caption = False
        use_relaxed_record_markers = pending_relaxed_record_markers
        if pending_relaxed_record_markers:
            pending_relaxed_record_markers = False

        text_for_block = _strip_leading_list_markers(text)
        should_block = any(
            text_for_block.lower().startswith(prefix) for prefix in blocked_starts
        )
        active_record_start_patterns = (
            strict_record_start_patterns
            if use_relaxed_record_markers
            else record_start_patterns
        )
        record_start = (
            None
            if should_block
            else detect_record_start(
                text=text,
                compiled_patterns=active_record_start_patterns,
            )
        )
        if record_start and _should_reject_fake_record_name(record_start[0], blocked_starts):
            record_start = None
        if record_start and _looks_like_prose_remainder(record_start[1]):
            record_start = None
        if record_start and following_markers and not use_relaxed_record_markers:
            # Next K *paragraph* blocks in document order (skip images/page breaks).
            # A thumbnail between the taxon header and "Organization:" must not hide
            # the marker when the lookahead window is only a fixed slice of block indices.
            paragraphs_ahead: list[dict[str, Any]] = []
            for candidate in blocks[index + 1 :]:
                if candidate["type"] != "paragraph":
                    continue
                paragraphs_ahead.append(candidate)
                if len(paragraphs_ahead) >= marker_lookahead:
                    break
            next_starts_with_marker = any(
                candidate["text"].lower().startswith(marker)
                for candidate in paragraphs_ahead
                for marker in following_markers
            )
            if not next_starts_with_marker:
                record_start = None
        if record_start:
            detected_name, remaining_text = record_start
            if expect_image_caption:
                _flush_missing_image_caption(current)
                expect_image_caption = False
            finalized = _finalize_record(
                current,
                images_output_dir=resolved_images_output_dir,
                images_public_prefix=images_public_prefix,
                record_index_fallback=len(records) + 1,
                morphology_supplement_links=morphology_supplement_links,
                hyperlink_sections=hyperlink_sections,
                default_cite_authors=default_cite_authors,
            )
            if finalized:
                records.append(finalized)

            current = _new_record(source_file=source_file, record_updated=record_updated)
            current["scientific_name"] = _full_scientific_header(
                detected_name, remaining_text or ""
            )
            current_section = default_section

            continue

        if not should_block and following_markers:
            header_name = _strip_leading_list_markers(text).strip()
            if (
                _looks_like_explicit_record_header_line(text)
                and not _should_reject_fake_record_name(header_name, blocked_starts)
            ):
                paragraphs_ahead: list[dict[str, Any]] = []
                for candidate in blocks[index + 1 :]:
                    if candidate["type"] != "paragraph":
                        continue
                    paragraphs_ahead.append(candidate)
                    if len(paragraphs_ahead) >= marker_lookahead:
                        break
                next_starts_with_marker = any(
                    candidate["text"].lower().startswith(marker)
                    for candidate in paragraphs_ahead
                    for marker in following_markers
                )
                if next_starts_with_marker:
                    if expect_image_caption:
                        _flush_missing_image_caption(current)
                        expect_image_caption = False
                    finalized = _finalize_record(
                        current,
                        images_output_dir=resolved_images_output_dir,
                        images_public_prefix=images_public_prefix,
                        record_index_fallback=len(records) + 1,
                        morphology_supplement_links=morphology_supplement_links,
                        hyperlink_sections=hyperlink_sections,
                        default_cite_authors=default_cite_authors,
                    )
                    if finalized:
                        records.append(finalized)

                    current = _new_record(source_file=source_file, record_updated=record_updated)
                    current["scientific_name"] = header_name
                    current_section = default_section
                    continue

        if not should_block:
            inline = _find_inline_record_split(
                text, strict_record_start_patterns, record_start_patterns
            )
            if inline and _should_reject_fake_record_name(inline[1], blocked_starts):
                inline = None
            if inline:
                split_idx, detected_name, remainder = inline
                prefix = text[:split_idx]
                if prefix.strip():
                    char_styles = block.get("char_styles")
                    prefix_trimmed = prefix.rstrip()
                    if char_styles is not None and len(char_styles) == len(text):
                        prefix_styles = char_styles[: len(prefix_trimmed)]
                    else:
                        prefix_styles = None
                    _append_section_line(
                        current, current_section, prefix_trimmed, prefix_styles
                    )
                if expect_image_caption:
                    _flush_missing_image_caption(current)
                    expect_image_caption = False
                finalized = _finalize_record(
                    current,
                    images_output_dir=resolved_images_output_dir,
                    images_public_prefix=images_public_prefix,
                    record_index_fallback=len(records) + 1,
                    morphology_supplement_links=morphology_supplement_links,
                    hyperlink_sections=hyperlink_sections,
                    default_cite_authors=default_cite_authors,
                )
                if finalized:
                    records.append(finalized)

                current = _new_record(source_file=source_file, record_updated=record_updated)
                current["scientific_name"] = _full_scientific_header(
                    detected_name, remainder or ""
                )
                current_section = default_section

                continue

        detected_section = detect_section_heading(text=text, alias_lookup=section_alias_lookup)
        if detected_section:
            current_section = detected_section
            continue

        _append_section_line(
            current,
            current_section,
            text,
            char_styles=block.get("char_styles"),
        )

    if expect_image_caption:
        _flush_missing_image_caption(current)
    finalized = _finalize_record(
        current,
        images_output_dir=resolved_images_output_dir,
        images_public_prefix=images_public_prefix,
        record_index_fallback=len(records) + 1,
        morphology_supplement_links=morphology_supplement_links,
        hyperlink_sections=hyperlink_sections,
        default_cite_authors=default_cite_authors,
    )
    if finalized:
        records.append(finalized)

    return records
