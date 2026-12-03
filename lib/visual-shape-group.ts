import type { AlgaeRecord } from "./algae-types";

/** Shape clusters for the visual index (morphology groups defined by Dr. Zohary). */
export type VisualShapeGroup =
  | "filamentous"
  | "colonial"
  | "coenobial"
  | "large_flagellate"
  | "small_flagellate"
  | "small_non_flagellated"
  | "other";

export const VISUAL_SHAPE_GROUP_ORDER: VisualShapeGroup[] = [
  "filamentous",
  "colonial",
  "coenobial",
  "large_flagellate",
  "small_flagellate",
  "small_non_flagellated",
  "other",
];

const SMALL_FLAGELLATE_SLUGS = new Set([
  "chlamydomonas-sp",
  "chrysochromulina-parva",
  "plagioselmis-nannoplanctica",
]);

/** Small non-flagellated single cells, including Chroococcus that also form small colonies. */
const SMALL_NON_FLAGELLATED_SLUGS = new Set([
  "chroococcus-limneticus",
  "chroococcus-minutus",
  "chroococcus-turgidus",
  "pantocsekiella-polymorpha",
  "stephanocyclus-meneghinianus",
]);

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

  if (organization.includes("filament")) {
    return "filamentous";
  }

  if (organization.includes("coenob")) {
    return "coenobial";
  }

  if (isColonialCyanobacterium(phylum, organization)) {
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

  return "other";
}

export const VISUAL_SHAPE_GROUP_LABELS: Record<VisualShapeGroup, string> = {
  filamentous: "Filamentous",
  colonial: "Colonial",
  coenobial: "Coenobial",
  large_flagellate: "Large flagellated cells",
  small_flagellate: "Small flagellates",
  small_non_flagellated: "Small non-flagellated single cells",
  other: "Other",
};

export function formatVisualShapeGroupLabel(group: VisualShapeGroup): string {
  return VISUAL_SHAPE_GROUP_LABELS[group];
}
