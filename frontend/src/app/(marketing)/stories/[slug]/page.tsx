import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ArrowUpRight } from "lucide-react";
import { getStory, relatedStories, stories } from "@/lib/business-stories";
import { StoryArt } from "@/components/stories/story-art";
import { StoryChart } from "@/components/stories/story-chart";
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
  const next = relatedStories(story);
  const sources = story.compare ? [story, story.compare] : [story];
  const article = {
    "@context": "https://schema.org", "@type": "Article", headline: story.title, description: story.intro,
    mainEntityOfPage: "https://penkeep.io/stories/" + story.slug,
    author: { "@type": "Organization", name: "penKeep", url: "https://penkeep.io" },
    articleSection: story.topic, citation: sources.map(item => item.source),
    about: sources.map(item => ({ "@type": "Organization", name: item.company })),
  };
  return <main className={styles.reader}>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(article).replace(/</g, "\\u003c") }} />
    <div className={styles.bar}>
      <Link href="/stories"><ArrowLeft size={16} /> All stories</Link>
      <CopyLink />
    </div>
    <article>
      <header>
        <div>
          <p className={styles.label}>{story.topic} · 2025 annual {story.compare ? "reports" : "report"}</p>
          <h1>{story.title}</h1>
          <p>{story.intro}</p>
        </div>
        <StoryArt ticker={story.ticker} />
      </header>
      <div className={styles.column}>
        <Guess key={story.slug} story={story}>
          <p>{story.takeaway}</p>
          <StoryChart chart={story.chart} />
        </Guess>
        <p>{story.explanation}</p>
        <p>{story.caveat}</p>
        <div className={styles.sources}>
          {sources.map(item => <a key={item.ticker} className={styles.source} href={item.source} target="_blank" rel="noreferrer">
            {item.company} 2025 annual report · {item.section} <ArrowUpRight size={16} />
          </a>)}
        </div>
        {story.reportOnly ? <section className={styles.follow}>
          <p className={styles.label}>What to watch next</p>
          <h2>{story.watch.question}</h2>
          <p>Look for {story.watch.label.toLowerCase()} in the annual report. penKeep doesn’t track {story.company}’s figures automatically.</p>
        </section> : <FollowStory key={story.ticker} story={story} compare={story.compare} />}
      </div>
    </article>
    <section aria-label="More stories" className={styles.more}>
      <h2>More on {story.topic.toLowerCase()}</h2>
      <StoryList items={next} />
    </section>
  </main>;
}
