import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ArrowUpRight } from "lucide-react";
import { getStory, stories } from "@/lib/business-stories";
import { StoryArt } from "@/components/stories/story-art";
import { CopyLink, FollowStory, Guess } from "@/components/stories/story-actions";
import { StoryList } from "@/components/stories/story-list";
import styles from "@/components/stories/stories.module.css";

type Props = { params: Promise<{ slug: string }> };

export function generateStaticParams() {
  return stories.map(({ slug }) => ({ slug }));
}

export async function generateMetadata({ params }: Props) {
  const story = getStory((await params).slug);
  if (!story) notFound();
  const url = "/stories/" + story.slug;
  const title = story.title + " · penKeep";
  const description = story.intro;
  return {
    title, description, alternates: { canonical: url },
    openGraph: { title, description, url, type: "article", siteName: "penKeep" },
    twitter: { title, description, card: "summary_large_image" },
  };
}

export default async function StoryPage({ params }: Props) {
  const story = getStory((await params).slug);
  if (!story) notFound();
  const { chart } = story;
  const max = chart.unit === "%" ? 100 : Math.max(...chart.values.map(([, n]) => n));
  const index = stories.indexOf(story);
  const next = [...stories.slice(index + 1), ...stories.slice(0, index)].slice(0, 3);
  return <main className={styles.reader}>
    <div className={styles.bar}>
      <Link href="/stories"><ArrowLeft size={16} /> All stories</Link>
      <CopyLink />
    </div>
    <article>
      <header>
        <div>
          <p className={styles.label}>{story.company} · 2025 annual report</p>
          <h1>{story.title}</h1>
          <p>{story.intro}</p>
        </div>
        <StoryArt ticker={story.ticker} />
      </header>
      <div className={styles.column}>
        <Guess key={story.slug} story={story}>
          <p>{story.takeaway}</p>
          <figure className={styles.chart}>
            <figcaption>{chart.caption}</figcaption>
            {chart.values.map(([name, amount]) => <div key={name}>
              <span>{name}</span>
              <div><div style={{ width: amount / max * 100 + "%" }} /></div>
              <strong>{chart.unit === "%" ? amount + "%" : "$" + amount.toFixed(2) + "bn"}</strong>
            </div>)}
          </figure>
        </Guess>
        <p>{story.explanation}</p>
        <p>{story.caveat}</p>
        <a className={styles.source} href={story.source} target="_blank" rel="noreferrer">
          {story.company} 2025 annual report · {story.section} <ArrowUpRight size={16} />
        </a>
        <FollowStory key={story.ticker} story={story} />
      </div>
    </article>
    <section aria-label="More stories" className={styles.more}>
      <h2>More stories</h2>
      <StoryList items={next} />
    </section>
  </main>;
}
