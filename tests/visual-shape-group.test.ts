import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { normalizeAlgaeRecords, type RawAlgaeRecord } from "../lib/algae";
import { classifyVisualShapeGroup } from "../lib/visual-shape-group";

function loadCatalogRecords() {
  const filePath = resolve(__dirname, "../data/processed/algae_records.json");
  const raw = JSON.parse(readFileSync(filePath, "utf-8")) as RawAlgaeRecord[];
  return normalizeAlgaeRecords(raw);
}

describe("visual-shape-group", () => {
  const records = loadCatalogRecords();
  const bySlug = new Map(records.map((record) => [record.slug, record]));

  it("assigns the requested morphology clusters", () => {
    expect(classifyVisualShapeGroup(bySlug.get("mougeotia")!)).toBe("filamentous");
    expect(classifyVisualShapeGroup(bySlug.get("aulacoseira-granulata")!)).toBe("filamentous");
    expect(classifyVisualShapeGroup(bySlug.get("microcystis-aeruginosa")!)).toBe(
      "colonial"
    );
    expect(classifyVisualShapeGroup(bySlug.get("botryococcus-braunii")!)).toBe("colonial");
    expect(classifyVisualShapeGroup(bySlug.get("eudorina-elegans")!)).toBe("coenobial");
    expect(classifyVisualShapeGroup(bySlug.get("pandorina-morum")!)).toBe("coenobial");
    expect(classifyVisualShapeGroup(bySlug.get("gymnodinium")!)).toBe("large_flagellate");
    expect(classifyVisualShapeGroup(bySlug.get("cryptomonas")!)).toBe("large_flagellate");
    expect(classifyVisualShapeGroup(bySlug.get("euglena")!)).toBe("large_flagellate");
    expect(classifyVisualShapeGroup(bySlug.get("phacus-longicauda")!)).toBe("large_flagellate");
    expect(classifyVisualShapeGroup(bySlug.get("tetraselmis-cordiformis")!)).toBe(
      "large_flagellate"
    );
    for (const slug of ["chlamydomonas-sp", "chrysochromulina-parva", "plagioselmis-nannoplanctica"]) {
      expect(classifyVisualShapeGroup(bySlug.get(slug)!), slug).toBe("small_flagellate");
    }
    for (const slug of [
      "chroococcus-limneticus",
      "chroococcus-minutus",
      "chroococcus-turgidus",
      "colacium",
      "pantocsekiella-polymorpha",
      "stephanocyclus-meneghinianus",
    ]) {
      expect(classifyVisualShapeGroup(bySlug.get(slug)!), slug).toBe("small_non_flagellated");
    }
    expect(classifyVisualShapeGroup(bySlug.get("closterium-aciculare")!)).toBe("filamentous");
    for (const slug of ["closterium-acerosum", "closterium-acutum-var-variabile", "euastrum-sp", "spondylosium-sp"]) {
      expect(classifyVisualShapeGroup(bySlug.get(slug)!), slug).toBe("complex_irregular");
    }
  });

  it("places every species in a named group, leaving Other empty", () => {
    const unplaced = records.filter((r) => classifyVisualShapeGroup(r) === "other").map((r) => r.slug);
    expect(unplaced).toEqual([]);
  });
});
