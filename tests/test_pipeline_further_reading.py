"""Unit tests for ecology → further_reading split in the DOCX extractor."""

import unittest

from algae_extractor.pipeline import (
    _normalize_structured_fields_rich,
    move_cell_biovolume_prefix_from_ecology_rich,
    move_inline_further_reading_from_ecology_rich,
    move_orphan_prose_after_sample_size_from_measurement_fields_rich,
    normalize_further_reading_citation_boundaries,
    normalize_further_reading_citation_boundaries_rich,
    strip_inline_cite_this_record_from_narrative_fields_rich,
)


class TestMoveOrphanProseAfterSampleSize(unittest.TestCase):
    def test_moves_lowercase_tail_after_n_into_ecology(self) -> None:
        dia = "29 – 40.5 µm, median: 34 µm (N=580) its cellular volume increases."
        eco = "Peridiniopsis borgei is common."
        fields_plain = {
            "cell_diameter_d": dia,
            "ecology": eco,
        }
        fields_styles = {
            "cell_diameter_d": [0] * len(dia),
            "ecology": [0] * len(eco),
        }
        move_orphan_prose_after_sample_size_from_measurement_fields_rich(
            fields_plain, fields_styles
        )
        self.assertEqual(
            fields_plain["cell_diameter_d"],
            "29 – 40.5 µm, median: 34 µm (N=580)",
        )
        self.assertEqual(
            fields_plain["ecology"],
            "its cellular volume increases. Peridiniopsis borgei is common.",
        )
        self.assertEqual(
            len(fields_styles["cell_diameter_d"]), len(fields_plain["cell_diameter_d"])
        )
        self.assertEqual(len(fields_styles["ecology"]), len(fields_plain["ecology"]))

    def test_normalize_notes_splits_borgei_style_blob(self) -> None:
        notes = (
            "Cell diameter (D): 29 – 40.5 µm, median: 34 µm (N=580) "
            "its tail before ecology label. "
            "Ecology: Main ecology starts here."
        )
        plain, _styles = _normalize_structured_fields_rich(
            {"notes": notes},
            {"notes": [0] * len(notes)},
        )
        self.assertEqual(
            plain["cell_diameter_d"],
            "29 – 40.5 µm, median: 34 µm (N=580)",
        )
        self.assertTrue(plain["ecology"].startswith("its tail before ecology label."))
        self.assertIn("Main ecology starts here.", plain["ecology"])


class TestCellBiovolumeEcologyPrefix(unittest.TestCase):
    def test_moves_leading_cell_biovolume_only(self) -> None:
        eco = "Cell biovolume: 17500 - 4300 µm3, median: 2900 µm3."
        fields_plain = {"ecology": eco, "biovolume_per_cell": ""}
        fields_styles = {
            "ecology": [0] * len(eco),
            "biovolume_per_cell": [],
        }
        move_cell_biovolume_prefix_from_ecology_rich(fields_plain, fields_styles)
        self.assertEqual(fields_plain["biovolume_per_cell"], "17500 - 4300 µm3, median: 2900 µm3.")
        self.assertEqual(fields_plain["ecology"], "")
        self.assertEqual(
            len(fields_styles["biovolume_per_cell"]), len(fields_plain["biovolume_per_cell"])
        )
        self.assertEqual(fields_styles["ecology"], [])

    def test_moves_prefix_then_ecology_prose(self) -> None:
        eco = (
            "Cell biovolume: 6600 - 17500 µm3, median: 11500 µm3. "
            "Ps elpatiewskyi shows a typical annual cycle."
        )
        fields_plain = {"ecology": eco, "biovolume_per_cell": ""}
        fields_styles = {
            "ecology": [0] * len(eco),
            "biovolume_per_cell": [],
        }
        move_cell_biovolume_prefix_from_ecology_rich(fields_plain, fields_styles)
        self.assertEqual(fields_plain["biovolume_per_cell"], "6600 - 17500 µm3, median: 11500 µm3.")
        self.assertEqual(
            fields_plain["ecology"],
            "Ps elpatiewskyi shows a typical annual cycle.",
        )


class TestDistinctiveFeaturesMarker(unittest.TestCase):
    def test_splits_inline_from_biovolume(self) -> None:
        notes = (
            "Biovolume/cell: 73,000 µm3 (literature value, we do not routinely measure "
            "this species) "
            "Distinctive features: Mixotroph. Too large to be grazed by zooplankton."
        )
        plain, _styles = _normalize_structured_fields_rich(
            {"notes": notes},
            {"notes": [0] * len(notes)},
        )
        self.assertEqual(
            plain["biovolume_per_cell"],
            "73,000 µm3 (literature value, we do not routinely measure this species)",
        )
        self.assertEqual(
            plain["distinctive_attributes"],
            "Mixotroph. Too large to be grazed by zooplankton.",
        )


class TestFilamentLengthMarker(unittest.TestCase):
    def test_splits_filament_length_from_cell_diameter(self) -> None:
        # Bangia-style: Word glues "Filament length:" onto the cell diameter line.
        notes = (
            "Cell diameter (D): ~ 20 mm (but highly variable) "
            "Filament length: Several centimeters"
        )
        plain, _styles = _normalize_structured_fields_rich(
            {"notes": notes},
            {"notes": [0] * len(notes)},
        )
        self.assertEqual(plain["cell_diameter_d"], "~ 20 mm (but highly variable)")
        self.assertEqual(plain["filament_length"], "Several centimeters")


class TestNameMeaningFieldMarkers(unittest.TestCase):
    def test_splits_name_meanings_before_morphological_features(self) -> None:
        notes = (
            "Indicator species: no "
            "Genus name meaning: Microcystis - from Greek mikros (small) and kystis (bladder) "
            "Species name meaning: flos-aquae - from Latin flos (flower) and aqua (water) "
            "Morphological features: Colonies spherical."
        )
        plain, _styles = _normalize_structured_fields_rich(
            {"notes": notes},
            {"notes": [0] * len(notes)},
        )
        self.assertEqual(plain["indicator_species"], "no")
        self.assertEqual(
            plain["genus_name_meaning"],
            "Microcystis - from Greek mikros (small) and kystis (bladder)",
        )
        self.assertEqual(
            plain["species_name_meaning"],
            "flos-aquae - from Latin flos (flower) and aqua (water)",
        )
        self.assertEqual(plain["morphological_features"], "Colonies spherical.")


class TestColonyAndFilamentFieldMarkers(unittest.TestCase):
    def test_splits_colony_fields_from_single_blob(self) -> None:
        notes = (
            "Cell shape: spherical "
            "Colony shape: spherical to ellipsoidal "
            "Cell diameter (D): 9-22 mm "
            "Cell biovolume: 380-4500 mm3, median: 1900 mm3 "
            "Biovolume equation: Sphere V, µm3 = 4/3 p (D/2)3 "
            "Colony diameter: 40-150 mm "
            "Cells per colony: 4-16"
        )
        plain, _styles = _normalize_structured_fields_rich(
            {"notes": notes},
            {"notes": [0] * len(notes)},
        )
        self.assertEqual(plain["cell_shape"], "spherical")
        self.assertEqual(plain["colony_shape"], "spherical to ellipsoidal")
        self.assertEqual(plain["cell_diameter_d"], "9-22 mm")
        self.assertEqual(plain["biovolume_per_cell"], "380-4500 mm3, median: 1900 mm3")
        self.assertEqual(plain["biovolume_equation"], "Sphere V, µm3 = 4/3 p (D/2)3")
        self.assertEqual(plain["colony_diameter"], "40-150 mm")
        self.assertEqual(plain["cells_per_colony"], "4-16")

    def test_splits_cells_per_filament_from_filament_length(self) -> None:
        notes = (
            "Filament length: 200-500 µm "
            "Cells per filament: 20-80"
        )
        plain, _styles = _normalize_structured_fields_rich(
            {"notes": notes},
            {"notes": [0] * len(notes)},
        )
        self.assertEqual(plain["filament_length"], "200-500 µm")
        self.assertEqual(plain["cells_per_filament"], "20-80")


class TestMoveInlineFurtherReadingFromEcology(unittest.TestCase):
    """Plain-text behaviour of the mover; styles are neutral (empty) here."""

    @staticmethod
    def _move(fields: dict[str, str]) -> None:
        move_inline_further_reading_from_ecology_rich(fields, {})

    def test_moves_last_further_reading_block(self) -> None:
        eco_main = "Alpha beta. Fig. 3. Gamma ends here."
        citations = (
            "Pollingher U, Hickel B (1991) Arch. 120:267-285. Hansen G (2007) Limnology 1:1-2."
        )
        fields = {
            "ecology": f"{eco_main} Further reading: {citations}",
            "further_reading": "",
        }
        self._move(fields)
        self.assertEqual(fields["ecology"], eco_main)
        self.assertEqual(fields["further_reading"], citations)

    def test_appends_to_existing_further_reading(self) -> None:
        fields = {
            "ecology": "Eco text. Further reading: Second ref.",
            "further_reading": "First ref.",
        }
        self._move(fields)
        self.assertEqual(fields["ecology"], "Eco text.")
        self.assertIn("First ref.", fields["further_reading"])
        self.assertIn("Second ref.", fields["further_reading"])

    def test_no_marker_leaves_ecology(self) -> None:
        fields = {"ecology": "No further reading marker.", "further_reading": ""}
        self._move(fields)
        self.assertEqual(fields["ecology"], "No further reading marker.")

    def test_case_insensitive_marker(self) -> None:
        fields = {"ecology": "End. FURTHER READING: Smith (2020) Journal.", "further_reading": ""}
        self._move(fields)
        self.assertEqual(fields["ecology"], "End.")
        self.assertEqual(fields["further_reading"], "Smith (2020) Journal.")

    def test_uses_last_marker_when_multiple(self) -> None:
        fields = {
            "ecology": "Say further reading: is rare. End. Further reading: Real refs here.",
            "further_reading": "",
        }
        self._move(fields)
        self.assertIn("Say further reading:", fields["ecology"])
        self.assertEqual(fields["further_reading"], "Real refs here.")


class TestMoveInlineFurtherReadingFromEcologyRich(unittest.TestCase):
    def test_moves_tail_and_merges_styles(self) -> None:
        eco = "Eco body. Further reading: Smith A, Jones B (2000) Journal 1:1-2."
        # Per-char styles: italic (1) on citation tail only for test
        styles = [0] * len(eco)
        tail_start = eco.index("Smith")
        for i in range(tail_start, len(eco)):
            styles[i] = 1
        fields_plain = {"ecology": eco, "further_reading": ""}
        fields_styles: dict[str, list[int]] = {"ecology": styles[:], "further_reading": []}
        move_inline_further_reading_from_ecology_rich(fields_plain, fields_styles)
        self.assertTrue(fields_plain["ecology"].endswith("Eco body."))
        fr = fields_plain["further_reading"]
        self.assertTrue(fr.startswith("Smith"))
        self.assertEqual(len(fields_styles["further_reading"]), len(fr))
        self.assertEqual(fields_styles["further_reading"][0], 1)


class TestNormalizeFurtherReadingCitationBoundaries(unittest.TestCase):
    def test_inserts_period_before_next_author_after_pages(self) -> None:
        raw = (
            "Pollingher U, Hickel B (1991) … Arch Hydrobiol 120:267-285 Hansen G, Flaim G. 2007. …"
        )
        out = normalize_further_reading_citation_boundaries(raw)
        self.assertIn("120:267-285. Hansen G", out)
        self.assertNotIn("267-285 Hansen G", out)

    def test_idempotent_when_period_present(self) -> None:
        raw = "Arch Hydrobiol 120:267-285. Hansen G, Flaim G. 2007."
        self.assertEqual(normalize_further_reading_citation_boundaries(raw), raw)


class TestNormalizeFurtherReadingCitationBoundariesRich(unittest.TestCase):
    def test_matches_plain_and_inserts_neutral_styles(self) -> None:
        raw = "Arch Hydrobiol 120:267-285 Hansen G"
        styles = [0] * len(raw)
        # Mark "Hansen G" as italic (bit 1)
        hi = raw.index("Hansen")
        for i in range(hi, len(raw)):
            styles[i] = 1
        out_plain, out_styles = normalize_further_reading_citation_boundaries_rich(raw, styles)
        self.assertEqual(out_plain, normalize_further_reading_citation_boundaries(raw))
        self.assertEqual(len(out_plain), len(out_styles))
        self.assertEqual(out_plain[out_plain.index(".") + 1], " ")  # ". " inserted
        # Period and space after pages are neutral
        dot = out_plain.index("285.") + 3  # position of '.'
        self.assertEqual(out_styles[dot], 0)
        self.assertEqual(out_styles[dot + 1], 0)
        # Hansen still italic after insertion
        h2 = out_plain.index("Hansen")
        self.assertEqual(out_styles[h2], 1)


class TestStripInlineCiteThisRecord(unittest.TestCase):
    def test_trims_trailing_cite_from_ecology(self) -> None:
        eco = (
            "Some ecology prose. "
            "Cite this record as: Tamar Zohary, Alla Alster. "
            "16 April 2026. Electronic publication."
        )
        fields_plain = {"ecology": eco}
        fields_styles = {"ecology": [0] * len(eco)}
        strip_inline_cite_this_record_from_narrative_fields_rich(fields_plain, fields_styles)
        self.assertEqual(fields_plain["ecology"], "Some ecology prose.")
        self.assertEqual(fields_styles["ecology"], [0] * len("Some ecology prose."))


if __name__ == "__main__":
    unittest.main()
