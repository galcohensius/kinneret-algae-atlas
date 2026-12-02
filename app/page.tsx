import type { Metadata } from "next";
import {
  ALLA_ALSTER_PROFILE_URL,
  TAMAR_ZOHARY_PROFILE_URL,
} from "../lib/collaborator-profile-links";
import { getAlgaeCatalogRecords } from "../lib/algae";
import { publicAssetPath } from "../lib/public-path";
import AlgaeIndexSectionShell from "./components/AlgaeIndexSectionShell";
import RecentlyUpdatedLine from "./components/RecentlyUpdatedLine";
import StudyAreaBlock from "./components/StudyAreaBlock";
import { buildAtlasAttribution } from "../lib/cite-this-record";
import { buildStudyAreaJsonLd } from "../lib/study-area";
import { absoluteUrl, CITE_ATLAS_PATH, DATASET_ID, SITE_NAME, socialPreviewMetadata } from "../lib/site";

const HOME_DESCRIPTION =
  "Atlas of Kinneret microalgae by Dr. Tamar Zohary and Dr. Alla Alster, with species records, glossary definitions, and supplementary material.";

export const metadata: Metadata = {
  title: { absolute: SITE_NAME },
  description: HOME_DESCRIPTION,
  alternates: {
    canonical: absoluteUrl("/"),
  },
  ...socialPreviewMetadata({
    title: "Kinneret Algae Atlas",
    description: HOME_DESCRIPTION,
    path: "/",
  }),
};

export default async function HomePage() {
  const records = await getAlgaeCatalogRecords();
  const datasetJsonLd = {
    "@context": "https://schema.org",
    "@type": "Dataset",
    "@id": DATASET_ID,
    name: "Kinneret Algae Atlas",
    url: absoluteUrl("/"),
    description:
      "Atlas of Kinneret microalgae with species profiles, glossary terms, and supplementary material.",
    creator: [
      {
        "@type": "Person",
        name: "Dr. Tamar Zohary",
      },
      {
        "@type": "Person",
        name: "Dr. Alla Alster",
      },
    ],
    publisher: {
      "@type": "Organization",
      name: "Israel Oceanographic & Limnological Research",
    },
    citation: buildAtlasAttribution(),
    license: absoluteUrl(CITE_ATLAS_PATH),
    copyrightNotice: "All rights reserved",
    spatialCoverage: buildStudyAreaJsonLd(),
    sameAs: [absoluteUrl("/about/"), absoluteUrl("/llms.txt")],
  };

  return (
    <main className="home">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(datasetJsonLd) }}
      />
      <div className="home-hero">
        <picture className="home-hero-picture">
          <source srcSet={publicAssetPath("/kinneret-lake.webp")} type="image/webp" />
          <img
            src={publicAssetPath("/kinneret-lake.jpg")}
            alt="Lake Kinneret (Sea of Galilee), view from the eastern hills"
            className="home-hero-img"
            decoding="async"
            fetchPriority="high"
          />
        </picture>
        <div className="home-hero-scrim" aria-hidden />
        <div className="home-hero-content">
          <h1>Atlas of Kinneret Microalgae</h1>
          <p className="home-hero-lead">
            <a
              href={TAMAR_ZOHARY_PROFILE_URL}
              target="_blank"
              rel="noopener noreferrer"
            >
              Dr. Tamar Zohary
            </a>
            {" & "}
            <a
              href={ALLA_ALSTER_PROFILE_URL}
              target="_blank"
              rel="noopener noreferrer"
            >
              Dr. Alla Alster
            </a>
          </p>
          <p className="home-hero-affiliation">
            <a
              href="https://www.ocean.org.il/%d7%94%d7%9e%d7%9b%d7%95%d7%9f-%d7%9c%d7%97%d7%a7%d7%a8-%d7%94%d7%9b%d7%a0%d7%a8%d7%aa/"
              target="_blank"
              rel="noopener noreferrer"
            >
              Kinneret Limnological Institute
            </a>
            {", "}
            <a
              href="https://www.ocean.org.il/"
              target="_blank"
              rel="noopener noreferrer"
            >
              Israel Oceanographic and Limnological Research
            </a>
          </p>
        </div>
      </div>

      <div className="home-below-hero">
        <AlgaeIndexSectionShell />
        <StudyAreaBlock variant="footer" />
        <RecentlyUpdatedLine records={records} />
      </div>
    </main>
  );
}
