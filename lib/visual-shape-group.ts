import type { AlgaeRecord } from "./algae-types";

/** Shape clusters for the visual index (morphology groups defined by Dr. Zohary). */
export type VisualShapeGroup =
  | "filamentous"
  | "colonial"
  | "coenobial"
  | "large_flagellate"
  | "small_flagellate"
  | "small_non_flagellated"
  | "complex_irregular"
  | "other";

export const VISUAL_SHAPE_GROUP_ORDER: VisualShapeGroup[] = [
  "filamentous",
  "colonial",
  "coenobial",
  "large_flagellate",
  "small_flagellate",
  "small_non_flagellated",
  "complex_irregular",
  "other",
];

const SMALL_FLAGELLATE_SLUGS = new Set([
  "chlamydomonas-sp",
  "chrysochromulina-parva",
  "plagioselmis-nannoplanctica",
]);

/** Small non-flagellated single cells, including Chroococcus and Colacium that also form small colonies. */
const SMALL_NON_FLAGELLATED_SLUGS = new Set([
  "chroococcus-limneticus",
  "chroococcus-minutus",
  "chroococcus-turgidus",
  "colacium",
  "pantocsekiella-polymorpha",
  "stephanocyclus-meneghinianus",
]);

const COMPLEX_IRREGULAR_SLUGS = new Set([
  "closterium-acerosum",
  "closterium-acutum-var-variabile",
  "euastrum-sp",
  "spondylosium-sp",
]);

/** Colonial species outside the cyanobacteria, placed here by Dr. Zohary. */
const COLONIAL_SLUGS = new Set(["botryococcus-braunii"]);

/** Single cells that Dr. Zohary groups with the filaments: thin and long, a filament to the untrained eye. */
const FILAMENT_LIKE_SLUGS = new Set(["closterium-aciculare"]);

const LARGE_FLAGELLATE_SLUGS = new Set([
  "cryptomonas",
  "euglena",
  "phacus-longicauda",
  "tetraselmis-cordiformis",
  "trachelomonas",
]);

function isColonialCyanobacterium(phylum: string, organization: string): boolean {
  if (!phylum.includes("cyanobacteriophyta")) return false;
  return (
    organization.includes("colonial") ||
    organization.includes("colonies") ||
    organization.includes("colony")
  );
}

export function classifyVisualShapeGroup(record: AlgaeRecord): VisualShapeGroup {
  const organization = (record.sections.organization ?? "").trim().toLowerCase();
  const phylum = (record.sections.phylum ?? "").trim().toLowerCase();

  if (SMALL_FLAGELLATE_SLUGS.has(record.slug)) {
    return "small_flagellate";
  }

  if (SMALL_NON_FLAGELLATED_SLUGS.has(record.slug)) {
    return "small_non_flagellated";
  }

  if (COMPLEX_IRREGULAR_SLUGS.has(record.slug)) {
    return "complex_irregular";
  }

  if (FILAMENT_LIKE_SLUGS.has(record.slug) || organization.includes("filament")) {
    return "filamentous";
  }

  if (organization.includes("coenob")) {
    return "coenobial";
  }

  if (COLONIAL_SLUGS.has(record.slug) || isColonialCyanobacterium(phylum, organization)) {
    return "colonial";
  }

  if (LARGE_FLAGELLATE_SLUGS.has(record.slug)) {
    return "large_flagellate";
  }

  if (phylum.includes("dinoflagellata")) {
    return "large_flagellate";
  }

  if (organization.includes("flagellat")) {
    return "large_flagellate";
  }

  // Unplaced species; hidden while empty, which Dr. Zohary wants for now.
  return "other";
}

export const VISUAL_SHAPE_GROUP_LABELS: Record<VisualShapeGroup, string> = {
  filamentous: "Filamentous",
  colonial: "Colonial",
  coenobial: "Coenobial",
  large_flagellate: "Large flagellated cells",
  small_flagellate: "Small flagellates",
  small_non_flagellated: "Small non-flagellated single cells",
  complex_irregular: "Complex/irregular shapes",
  other: "Other",
};

export function formatVisualShapeGroupLabel(group: VisualShapeGroup): string {
  return VISUAL_SHAPE_GROUP_LABELS[group];
}
