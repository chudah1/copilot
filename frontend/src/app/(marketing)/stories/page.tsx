import { TimeMachineLink } from "@/components/stories/story-list";
import { StoryLibrary } from "@/components/stories/story-library";
import { stories } from "@/lib/business-stories";
import styles from "@/components/stories/stories.module.css";

const title = "Business stories: how companies make money · penKeep";
const description = "How familiar companies make money, told through their annual reports. Take a guess, check the numbers and follow what happens next.";
export const metadata = {
  title, description, alternates: { canonical: "/stories" },
  openGraph: { title, description, url: "/stories", type: "website" },
  twitter: { title, description, card: "summary_large_image" },
};

export default function Stories() {
  const list = {
    "@context": "https://schema.org", "@type": "ItemList", name: "Business stories",
    itemListElement: stories.map((story, i) => ({
      "@type": "ListItem", position: i + 1, name: story.title, url: "https://penkeep.io/stories/" + story.slug,
    })),
  };
  return <main className={styles.index}>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(list).replace(/</g, "\\u003c") }} />
    <header>
      <h1>Business stories</h1>
      <p>How familiar companies make money, one question at a time.</p>
    </header>
    <StoryLibrary />
    <TimeMachineLink />
  </main>;
}
