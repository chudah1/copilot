import { StoryList, TimeMachineLink } from "@/components/stories/story-list";
import styles from "@/components/stories/stories.module.css";

const title = "Business stories · penKeep";
const description = "How familiar companies make money, told through their annual reports. Take a guess, check the numbers and follow what happens next.";
export const metadata = {
  title, description, alternates: { canonical: "/stories" },
  openGraph: { title, description, url: "/stories", type: "website" },
  twitter: { title, description, card: "summary_large_image" },
};

export default function Stories() {
  return <main className={styles.index}>
    <header>
      <h1>Business stories</h1>
      <p>How familiar companies make money, in their own numbers.</p>
    </header>
    <StoryList />
    <TimeMachineLink />
  </main>;
}
