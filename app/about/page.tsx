import type { Metadata } from "next";
import { getAbout } from "../../lib/about-server";
import { getAllAlgae } from "../../lib/algae";
import {
  ALLA_ALSTER_PROFILE_URL,
  GAL_COHENSIUS_PROFILE_URL,
  TAMAR_ZOHARY_PROFILE_URL,
} from "../../lib/collaborator-profile-links";
import CiteThisRecordBlock from "../components/CiteThisRecordBlock";
import { RichText } from "../components/RichText";
import StudyAreaBlock from "../components/StudyAreaBlock";
import StudyAreaMapFigure from "../components/StudyAreaMapFigure";
import { citationToScholarSearchUrl } from "../../lib/further-reading";
import { absoluteUrl, DATASET_ID, socialPreviewMetadata } from "../../lib/site";

export const metadata: Metadata = {
  title: "About",
  description:
    "Vision, collaborators, and background for the Atlas of Kinneret Microalgae by Dr. Tamar Zohary and Dr. Alla Alster.",
  alternates: {
    canonical: absoluteUrl("/about/"),
  },
  ...socialPreviewMetadata({
    title: "About",
    description:
      "Vision, collaborators, and background for the Atlas of Kinneret Microalgae by Dr. Tamar Zohary and Dr. Alla Alster.",
    path: "/about/",
  }),
};

const COLLABORATOR_PROFILE_URL: Record<string, string> = {
  tamar_zohary: TAMAR_ZOHARY_PROFILE_URL,
  alla_alster: ALLA_ALSTER_PROFILE_URL,
  gal_cohensius: GAL_COHENSIUS_PROFILE_URL,
};

export default async function AboutPage() {
  const about = await getAbout();
  const atlasUpdatedIso =
    (await getAllAlgae())
      .flatMap((record) => record.recordUpdated ?? [])
      .sort()
      .at(-1) ?? null;
  const aboutJsonLd = {
    "@context": "https://schema.org",
    "@type": "AboutPage",
    name: "About – Kinneret Algae Atlas",
    url: absoluteUrl("/about/"),
    description:
      "Vision, collaborators, and background for the Atlas of Kinneret Microalgae by Dr. Tamar Zohary and Dr. Alla Alster.",
    isPartOf: {
      "@type": "WebSite",
      name: "Kinneret Algae Atlas",
      url: absoluteUrl("/"),
    },
    about: { "@id": DATASET_ID },
  };

  return (
    <main className="algae-detail about-page">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(aboutJsonLd) }}
      />
      <header className="algae-detail-header">
        <h1>{about.title}</h1>
      </header>

      <article className="card algae-profile about-card">
        <StudyAreaBlock variant="full" paragraphs={about.sections.study_area} />

        {about.sections.our_vision.length > 0 ? (
          <section className="narrative-block" aria-labelledby="vision-heading">
            <h2 id="vision-heading" className="section-heading">
              Vision
            </h2>
            <div className="algae-prose about-vision-prose">
              <StudyAreaMapFigure className="about-vision-figure" />
              {about.sections.our_vision.map((para, i) => (
                <p key={`vision-${i}`}>
                  <RichText segments={para} />
                </p>
              ))}
            </div>
          </section>
        ) : null}

        {about.collaborators.length > 0 ? (
          <section className="narrative-block" aria-labelledby="collaborators-heading">
            <h2 id="collaborators-heading" className="section-heading">
              Collaborators
            </h2>
            <div className="about-collaborators">
              {about.collaborators.map((person) => {
                const profileUrl = COLLABORATOR_PROFILE_URL[person.id];
                return (
                  <section
                    key={person.id}
                    className="about-person"
                    aria-labelledby={`person-${person.id}`}
                  >
                    <h3 id={`person-${person.id}`} className="about-person-name">
                      {profileUrl ? (
                        <a href={profileUrl} target="_blank" rel="noopener noreferrer">
                          {person.name}
                        </a>
                      ) : (
                        person.name
                      )}
                    </h3>
                    <div className="algae-prose">
                      {person.paragraphs.map((para, i) => (
                        <p key={`${person.id}-${i}`}>
                          <RichText segments={para} />
                        </p>
                      ))}
                    </div>
                  </section>
                );
              })}
            </div>
          </section>
        ) : null}

        {about.sections.information.length > 0 ? (
          <section className="narrative-block" aria-labelledby="information-heading">
            <h2 id="information-heading" className="section-heading">
              Information presented in this atlas
            </h2>
            <div className="algae-prose">
              {about.sections.information.map((block, i) =>
                Array.isArray(block) ? (
                  <p key={`information-${i}`}>
                    <RichText segments={block} />
                  </p>
                ) : (
                  <h3 key={`information-${i}`} className="about-subheading">
                    {block.heading}
                  </h3>
                )
              )}
            </div>
          </section>
        ) : null}

        <CiteThisRecordBlock
          recordUpdatedIso={atlasUpdatedIso}
          label="Cite this website as:"
        />

        {about.sections.references.length > 0 ? (
          <section className="narrative-block further-reading-block" aria-labelledby="references-heading">
            <h2 id="references-heading" className="section-heading">
              References cited
            </h2>
            <ul className="further-reading-list">
              {about.sections.references.map((ref, i) => (
                <li key={`ref-${i}`}>
                  {ref.href ? (
                    <a href={ref.href}>{ref.text}</a>
                  ) : (
                    <a
                      href={citationToScholarSearchUrl(ref.text)}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {ref.text}
                    </a>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </article>
    </main>
  );
}
