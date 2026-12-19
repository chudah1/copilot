import type { ResearchQuestion } from "./research-intent.ts";

export const topics = ["Subscriptions", "Retail", "Technology", "Payments"] as const;
export type Topic = typeof topics[number];

export type BusinessStory = {
  slug: string;
  ticker: "MCD" | "AAPL" | "COST" | "NFLX" | "UBER" | "SPOT" | "NVDA" | "AMZN" | "SBUX" | "V";
  company: string;
  topic: Topic;
  compare?: { ticker: string; company: string; source: string; section: string };
  reportOnly?: boolean;
  title: string;
  intro: string;
  guess: string;
  choices: [string, string, string];
  answer: number;
  takeaway: string;
  chart: { caption: string; values: [string, number][]; unit: "%" | "bn" | "m" };
  explanation: string;
  caveat: string;
  source: string;
  section: string;
  watch: { key: string; label: string; question: string };
};

export const stories: BusinessStory[] = [
  {
    slug: "mcdonalds-rent", ticker: "MCD", company: "McDonald’s", topic: "Retail",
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
    slug: "apple-services", ticker: "AAPL", company: "Apple", topic: "Technology",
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
    slug: "costco-memberships", ticker: "COST", company: "Costco", topic: "Subscriptions",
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
    slug: "netflix-profit", ticker: "NFLX", company: "Netflix", topic: "Subscriptions",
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
    slug: "uber-fares", ticker: "UBER", company: "Uber", topic: "Payments",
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
  {
    slug: "how-spotify-makes-money", ticker: "SPOT", company: "Spotify", topic: "Subscriptions", reportOnly: true,
    title: "How does Spotify make money?",
    intro: "Two people play the same song. One pays a monthly fee to skip the ads. The other listens for free, and an advertiser picks up the bill.",
    guess: "Of every €100 Spotify earned in 2025, how much came from Premium?",
    choices: ["€29", "€59", "€89"], answer: 2,
    takeaway: "Premium brought in €89 of every €100. The ad-supported service accounted for the other €11.",
    chart: { caption: "Share of Spotify revenue · 2025", values: [["Premium", 89], ["With ads", 11]], unit: "%" },
    explanation: "A free listener can turn into a paying subscriber. That matters because adding listeners and selling ads are two different jobs. In 2025, Premium revenue rose 11% while revenue from the ad-supported service fell 1%.",
    caveat: "Spotify pays for the right to stream music. Higher royalty costs can eat into the extra money subscribers bring in. Check how much of each euro remains after those costs.",
    source: "https://www.sec.gov/Archives/edgar/data/1639920/000162828026006874/ck0001639920-20251231.htm",
    section: "Premium and Ad-Supported revenue",
    watch: { key: "gross_margin", label: "Gross margin", question: "How much revenue does Spotify keep after direct costs?" },
  },
  {
    slug: "how-amazon-makes-money", ticker: "AMZN", company: "Amazon", topic: "Retail",
    title: "Where does Amazon make most of its profit?",
    intro: "Amazon can send a parcel to your door or rent computing power to a business. The second job accounts for just 18% of its sales.",
    guess: "How much of Amazon’s operating profit came from its cloud business, AWS, in 2025?",
    choices: ["18%", "35%", "57%"], answer: 2,
    takeaway: "Amazon Web Services earned $45.6 billion of Amazon’s $80 billion in operating profit.",
    chart: { caption: "AWS share of Amazon’s results · 2025", values: [["Sales", 18], ["Op. profit", 57]], unit: "%" },
    explanation: "In 2025, Amazon kept about $35 in operating profit for every $100 of cloud sales. Across the rest of the business it kept about $6. That gap explains how the smaller business earned more.",
    caveat: "The rest includes advertising and subscriptions as well as shopping. And running a cloud business means buying servers. Operating profit spreads their cost over several years, even when Amazon pays upfront.",
    source: "https://www.sec.gov/Archives/edgar/data/1018724/000101872426000004/amzn-20251231.htm",
    section: "Segment information",
    watch: { key: "operating_margin", label: "Operating margin", question: "How much of each sales dollar does Amazon keep across all its businesses?" },
  },
  {
    slug: "how-nvidia-grew", ticker: "NVDA", company: "Nvidia", topic: "Technology",
    title: "How did Nvidia grow so fast?",
    intro: "A graphics chip can draw thousands of pixels at once. The same ability to do many calculations in parallel turns out to be useful for training AI models.",
    guess: "For every $1 Nvidia earned in gaming sales in its 2025 financial year, how much came from data centres?",
    choices: ["About $2", "About $10", "About $25"], answer: 1,
    takeaway: "Data centres brought in $115.2 billion. Gaming brought in $11.4 billion.",
    chart: { caption: "Data centre sales · financial years", values: [["2023", 15.01], ["2024", 47.53], ["2025", 115.19]], unit: "bn" },
    explanation: "A gamer might buy one graphics card. A cloud provider building a data centre buys processors in clusters and needs a network to connect them. Nvidia sells both the computing hardware and the networking equipment.",
    caveat: "The chart ends in January 2025. It shows what happened when customers built out their data centres. It can’t tell you when those customers will need to order again.",
    source: "https://www.sec.gov/Archives/edgar/data/1045810/000104581025000023/nvda-20250126.htm",
    section: "Revenue by specialised market",
    watch: { key: "revenue_growth", label: "Sales growth", question: "How quickly are Nvidia’s total sales growing compared with a year ago?" },
  },
  {
    slug: "starbucks-unused-gift-cards", ticker: "SBUX", company: "Starbucks", topic: "Retail",
    title: "What happens to unused Starbucks gift cards?",
    intro: "You load $20 onto a gift card, buy three coffees and forget about the last dollar. When can Starbucks count that dollar as a sale?",
    guess: "How much revenue did Starbucks record from balances it expects people won’t spend in its 2025 financial year?",
    choices: ["$22 million", "$222 million", "$2 billion"], answer: 1,
    takeaway: "Starbucks recorded $222.4 million across its own stores and licensed locations.",
    chart: { caption: "Revenue from expected unused balances", values: [["2023", 215], ["2024", 207.6], ["2025", 222.4]], unit: "m" },
    explanation: "When you load the card, Starbucks owes you coffee. It counts the sale when you spend the balance. For amounts it expects will never be spent, it uses past spending patterns to recognise revenue gradually as people redeem their cards. Accountants call this breakage.",
    caveat: "It’s an estimate across many cards. It doesn’t mean Starbucks has cancelled your last dollar. In the US, Starbucks says its stored value cards don’t expire.",
    source: "https://www.sec.gov/Archives/edgar/data/829224/000082922425000114/sbux-20250928.htm",
    section: "Stored value cards",
    watch: { key: "revenue_growth", label: "Sales growth", question: "Are Starbucks sales across the whole business growing year on year?" },
  },
  {
    slug: "visa-vs-mastercard", ticker: "V", company: "Visa", topic: "Payments",
    title: "Visa vs Mastercard: who gets paid when you tap?",
    intro: "The shop sees an approval in seconds. Behind that little green tick, your bank and a payment network have each done a different job.",
    guess: "If you carry a balance on a credit card, who earns the interest?",
    choices: ["The issuing bank", "The card network", "The shop"], answer: 0,
    takeaway: "The bank lends you the money. Visa and Mastercard run the networks that connect the two sides of the payment.",
    chart: { caption: "Net revenue · each company’s 2025 financial year", values: [["Visa", 40], ["Mastercard", 32.79]], unit: "bn" },
    explanation: "When you tap, the network helps the shop’s bank ask your bank to approve the purchase. The networks charge for services such as processing payments. The fee known as interchange generally goes to the bank that issued your card.",
    caveat: "Visa’s financial year ended in September and Mastercard’s in December. These totals include other services, so dividing them by the number of taps wouldn’t tell you the fee on your coffee.",
    source: "https://www.sec.gov/Archives/edgar/data/1403161/000140316125000089/v-20250930.htm",
    section: "Our business and net revenue",
    compare: { company: "Mastercard", ticker: "MA", source: "https://www.sec.gov/Archives/edgar/data/1141391/000114139126000013/ma-20251231.htm", section: "Payment network and services" },
    watch: { key: "revenue_growth", label: "Sales growth", question: "How fast is Visa’s net revenue growing?" },
  },
];

export function getStory(slug: string) {
  return stories.find(story => story.slug === slug);
}

export function relatedStories(story: BusinessStory) {
  return stories.filter(item => item !== story && item.topic === story.topic);
}

function normalise(value: string) {
  return value.toLowerCase().replace(/[’']/g, "").replace(/[^a-z0-9]+/g, " ").trim();
}

const libraryTickers = new Set(stories.flatMap(item => [item.ticker, item.compare?.ticker]));

export function storyMatches(story: BusinessStory, query: string) {
  const term = normalise(query);
  if (term && !term.includes(" ") && libraryTickers.has(term.toUpperCase())) {
    return story.ticker === term.toUpperCase() || story.compare?.ticker === term.toUpperCase();
  }
  const words = term.replace(/^how (does|do) (.+) make money$/, "$2").split(" ").filter(Boolean);
  const tickers = [story.ticker, story.compare?.ticker].map(t => t?.toLowerCase());
  const terms = normalise([story.company, story.compare?.company, story.title, story.topic,
    story.intro, story.guess, story.explanation, story.chart.caption].join(" ")).split(" ");
  return words.every(word => tickers.includes(word) || terms.some(token => word.length === 1 ? token === word : token.startsWith(word)));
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
