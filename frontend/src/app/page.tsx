import Link from "next/link";
import { ArrowRight, ArrowUpRight, Plus } from "lucide-react";
import { InfoTip } from "@/components/ui/info-tip";
import { ArchiveClock } from "@/components/stories/archive-clock";
import { StoryChart } from "@/components/stories/story-chart";
import { getStory } from "@/lib/business-stories";
import { featuredCase } from "@/lib/time-machine";
import { challengePath } from "@/lib/time-machine-challenge";
import { MarketingNav } from "./_mkt/nav";
import { MarketingFooter } from "./_mkt/footer";
import { StressTestSearch } from "./_mkt/stress-test-search";
import { ExampleReport, FeaturedQuestion, PositionExamples } from "./_mkt/home-examples";
import { Restaurant } from "./_mkt/restaurant";
import styles from "./_mkt/home.module.css";

export const metadata = {
  title: "penKeep · Understand the companies you invest in",
  description: "Look up a company’s sales, profit and cash flow. Read the filings, follow the figures you care about and keep track of why you invest.",
};

const questions = [
  ["Can I research a stock without an account?", "Yes. Search for a company and read its financial results for free. Create an account to save companies and see what changes."],
  ["Where do the numbers come from?", "The financial figures come from annual and quarterly reports filed with the US Securities and Exchange Commission (SEC). Open the source link next to a figure to check it yourself. Some companies and funds aren’t covered."],
  ["Do I need to own shares?", "No. Follow a company before you buy. If you already own shares, you can add them by hand, import a CSV or connect a supported broker in read-only mode."],
  ["When will I hear from penKeep?", "You can get an email when a company you follow reports new figures, a weekly digest, or both. Choose in Settings. For holdings you monitor, we also flag evidence that challenges a reason you wrote down."],
  ["Will penKeep tell me what to buy?", "No. You can compare companies and explore risks, but penKeep doesn’t recommend trades or manage your money."],
];

export default function LandingPage() {
  const story = getStory("mcdonalds-rent")!;
  const growth = Math.round((featuredCase.opening.figures[0] / featuredCase.prior[0] - 1) * 100);
  return (
    <div className={styles.home}>
      <MarketingNav />
      <main>
        <section className={styles.hero} aria-labelledby="home-title">
          <div className={styles.intro}>
            <h1 id="home-title">Understand the business<br />behind the stock.</h1>
            <p>Explore sales, profit and cash flow. <span>No account needed.</span></p>
            <StressTestSearch />
          </div>
        </section>

        <FeaturedQuestion choices={story.choices} answer={story.answer} art={<Restaurant />}>
          <p>{story.takeaway}</p>
          <StoryChart chart={story.chart} />
          <p>Many restaurant owners pay McDonald’s twice: rent for the site and royalties for using the brand.</p>
          <div className={styles.references}>
            <Link href={"/stories/" + story.slug}>Read the story <ArrowRight size={15} /></Link>
            <a href={story.source} target="_blank" rel="noreferrer">Annual report <ArrowUpRight size={15} /></a>
          </div>
        </FeaturedQuestion>

        <section className={styles.archive} aria-labelledby="archive-title">
          <div className={styles.edition}>
            <ArchiveClock />
            <div>
              <p className={styles.kicker}>Time Machine · {featuredCase.opening.filed.slice(0, 4)}</p>
              <h2 id="archive-title">Would you have invested?</h2>
              <p>This chipmaker’s sales grew {growth}% in a year. Now its distributors have more gaming chips than they can sell.</p>
            </div>
            <Link href={challengePath(featuredCase.id)}>Play the mystery <ArrowRight size={17} /></Link>
          </div>
        </section>
        <section id="how-it-works" className={styles.section}>
          <ExampleReport />
        </section>

        <section id="try-it" className={styles.ownership}>
          <div className={styles.section}>
            <p className={styles.kicker}>For shares you own</p>
            <h2>Would you still buy it today?</h2>
            <p className={styles.description}>Write down why you invested. When news or results challenge that reason, compare them with your original note.</p>
            <PositionExamples />
            <div className={styles.terms}>
              <span>Decision record <InfoTip label="Decision record" align="center">Your original reason, the evidence you reviewed and what you decided to do, saved together.</InfoTip></span>
              <span>Counter-thesis <InfoTip label="Counter-thesis" align="center">The strongest argument against your reason for owning the stock.</InfoTip></span>
            </div>
          </div>
        </section>

        <section id="faq" className={`${styles.section} ${styles.faq}`}>
          <div><h2>Common questions</h2><Link href="/faq" className={styles.link}>All FAQs <ArrowRight size={16} /></Link></div>
          <div>
            {questions.map(([title, answer]) => <details key={title}>
              <summary>{title}<Plus size={19} aria-hidden /></summary>
              <p>{answer}</p>
            </details>)}
          </div>
        </section>
        <section id="signup" className={styles.closing}>
          <h2>Have a company in mind?</h2>
          <a href="#company-search" className={styles.link}>Look up a stock <ArrowRight size={19} /></a>
        </section>
      </main>
      <MarketingFooter />
    </div>
  );
}
