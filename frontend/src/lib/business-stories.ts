import type { ResearchQuestion } from "./research-intent.ts";

export type BusinessStory = {
  slug: string;
  ticker: "MCD" | "AAPL" | "COST" | "NFLX" | "UBER";
  company: string;
  title: string;
  intro: string;
  guess: string;
  choices: [string, string, string];
  answer: number;
  takeaway: string;
  chart: { caption: string; values: [string, number][]; unit: "%" | "bn" };
  explanation: string;
  caveat: string;
  source: string;
  section: string;
  watch: { key: string; label: string; question: string };
};

export const stories = [
  {
    slug: "mcdonalds-rent", ticker: "MCD", company: "McDonald’s",
    title: "Why does McDonald’s collect rent?",
    intro: "The person who runs your local McDonald’s may also be its tenant. That gives the company two ways to earn money from the same order.",
    guess: "Which brought in more from franchisees in 2025?",
    choices: ["Rent", "Royalties", "About the same"], answer: 0,
    takeaway: "Rent brought in $4.4 billion more than royalties.",
    chart: { caption: "Two sources of franchise revenue · 2025", values: [["Rent", 10.44], ["Royalties", 6.02]], unit: "bn" },
    explanation: "In a typical franchise, the operator pays for the right to use the McDonald’s name and system. That payment is a royalty. McDonald’s also owns or leases many restaurant sites and charges the operator rent, often a share of sales with a minimum payment.",
    caveat: "McDonald’s has property costs of its own. To see how much the whole business keeps after running costs, look at operating profit.",
    source: "https://www.sec.gov/Archives/edgar/data/63908/000006390826000035/mcd-20251231.htm",
    section: "Franchise arrangements",
    watch: { key: "operating_income", label: "Operating profit", question: "Is McDonald’s earning more after the costs of running the business?" },
  },
  {
    slug: "apple-services", ticker: "AAPL", company: "Apple",
    title: "How does Apple earn money from your old iPhone?",
    intro: "Keep your iPhone for another year and Apple misses a sale. But you might still pay for iCloud every month. Those two kinds of sales have very different costs.",
    guess: "For every $100 in services revenue, how much was left after direct costs in 2025?",
    choices: ["About $25", "About $50", "About $75"], answer: 2,
    takeaway: "Apple kept about $75 per $100 of services sales, compared with $37 for products.",
    chart: { caption: "Gross margin by business · 2025", values: [["Services", 75.4], ["Products", 36.8]], unit: "%" },
    explanation: "The share left after direct costs is called gross margin. Apple’s services include advertising, the App Store and cloud storage. Products include Macs, watches and other devices alongside the iPhone.",
    caveat: "These are averages across each group. They don’t tell us the profit on a particular phone or subscription. Products still generated more gross profit in total because Apple sold so much hardware.",
    source: "https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm",
    section: "Gross margin",
    watch: { key: "gross_margin", label: "Gross margin", question: "Is Apple keeping more of each sales dollar after direct costs across the whole company?" },
  },
  {
    slug: "costco-memberships", ticker: "COST", company: "Costco",
    title: "Why pay Costco just to shop there?",
    intro: "Before the first item lands in your trolley, Costco has already sold you something: a year of access to its warehouses.",
    guess: "Roughly how many members out of ten renewed worldwide in 2025?",
    choices: ["Five", "Seven", "Nine"], answer: 2,
    takeaway: "Costco reported a worldwide renewal rate of 89.8%.",
    chart: { caption: "Annual membership fees", values: [["2023", 4.58], ["2024", 4.83], ["2025", 5.32]], unit: "bn" },
    explanation: "Costco buys in bulk and keeps its warehouses simple. That helps it sell goods at small markups. If shoppers reckon the savings cover the fee, they have a reason to renew. Costco gets another year of fees.",
    caveat: "A bigger fee total doesn’t always mean more loyal shoppers. New sign-ups and higher prices both helped in 2025. The renewal rate also looks back at memberships that came up for renewal months earlier.",
    source: "https://www.sec.gov/Archives/edgar/data/909832/000090983225000101/cost-20250831.htm",
    section: "Membership fees",
    watch: { key: "operating_margin", label: "Operating margin", question: "How much of Costco’s total revenue is left after running costs?" },
  },
  {
    slug: "netflix-profit", ticker: "NFLX", company: "Netflix",
    title: "How much of a subscription does Netflix keep?",
    intro: "Imagine Netflix brings in $100. It has to pay for shows, run the service and find new viewers. What’s left after all that?",
    guess: "How much operating profit did Netflix earn per $100 of revenue in 2025?",
    choices: ["About $10", "About $30", "About $60"], answer: 1,
    takeaway: "In 2025, $100 of revenue left Netflix with $29.50 in operating profit.",
    chart: { caption: "Operating margin", values: [["2023", 20.6], ["2024", 26.7], ["2025", 29.5]], unit: "%" },
    explanation: "Once Netflix has paid for a series, a new subscriber can watch it without Netflix having to film it again. In 2025, revenue grew faster than several big costs, including marketing and the cost of providing the service.",
    caveat: "This is an average across the company, including advertising. It’s before interest and taxes. A rise in the cost of shows or slower sales could leave less of each dollar next time.",
    source: "https://www.sec.gov/Archives/edgar/data/1065280/000106528026000034/nflx-20251231.htm",
    section: "Results of operations",
    watch: { key: "operating_margin", label: "Operating margin", question: "Is Netflix keeping more of each dollar after running costs?" },
  },
  {
    slug: "uber-fares", ticker: "UBER", company: "Uber",
    title: "Does a $20 trip count as $20 in sales for Uber?",
    intro: "You see one total on the receipt. Uber reports two different numbers for the business, and they’re billions of dollars apart.",
    guess: "In 2025, Uber reported $193 billion in bookings. How much revenue did it report?",
    choices: ["$193 billion", "$52 billion", "$12 billion"], answer: 1,
    takeaway: "Uber reported $52 billion in revenue on $193 billion in bookings.",
    chart: { caption: "Across Uber’s businesses · 2025", values: [["Bookings", 193.45], ["Revenue", 52.02]], unit: "bn" },
    explanation: "Gross bookings count the full value of rides and delivery orders, including taxes and tolls but excluding driver tips. Uber also includes freight revenue. When Uber acts as an agent, it records its fee as revenue, rather than the entire fare.",
    caveat: "Dividing those two totals won’t tell you what your driver took home. The figures mix several businesses and payment arrangements. Uber still has to pay expenses out of its revenue.",
    source: "https://www.sec.gov/Archives/edgar/data/1543151/000154315126000015/uber-20251231.htm",
    section: "Financial highlights and key business metrics",
    watch: { key: "revenue_growth", label: "Sales growth", question: "How quickly is Uber’s revenue growing compared with a year earlier?" },
  },
] satisfies BusinessStory[];

export function getStory(slug: string) {
  return stories.find(story => story.slug === slug);
}

export type StoryReport = {
  ticker: string;
  status: string;
  period: string;
  period_end: string | null;
  as_of: string;
  metrics: (Pick<ResearchQuestion, "key" | "unit" | "label" | "sources"> & { value: number | null })[];
};

// The story is historical. Only the live report can supply a baseline for Following.
export type WatchTarget = { ticker: string; company: string; watch: BusinessStory["watch"] };
export function storyQuestion(story: WatchTarget, report: StoryReport): ResearchQuestion | null {
  if (report.ticker !== story.ticker || report.status !== "available" || report.period !== "ttm" || !report.period_end) return null;
  const metric = report.metrics.find(item => item.key === story.watch.key);
  if (!metric || metric.value === null || !Number.isFinite(metric.value) || !metric.sources.length) return null;
  return {
    key: metric.key, label: metric.label, unit: metric.unit, value: metric.value, sources: metric.sources,
    question: story.watch.question, period: report.period, period_end: report.period_end, as_of: report.as_of,
  };
}
