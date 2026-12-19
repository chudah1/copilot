// Fixed historical editions. Figures in USD millions, from build_company_research
// at the filing dates below (not today's restated series). Keep this module on
// the server: the player imports types only. Each row points to its original 10-K.
type Figures = [sales: number, netIncome: number, cashFromOperations: number];
type Filing = {
  filed: string; end: string; accession: string; figures: Figures;
  title: string; text: string;
};

function filing(filed: string, end: string, accession: string, figures: Figures, title: string, text: string): Filing {
  return { filed, end, accession, figures, title, text };
}

export const cases = [
  {
    id: "elm", company: "Nvidia", ticker: "NVDA", priorEnd: "2018-01-28", prior: [9714, 3047, 3502],
    opening: filing("2019-02-21", "2019-01-27", "0001045810-19-000023", [11716, 4141, 3743],
      "Can a chipmaker grow beyond gaming?",
      "Gamers buy its chips to make graphics look more realistic. Data centres are buying them too, to run many calculations at once. But distributors have more gaming chips on their shelves than they can sell."),
    next: filing("2020-02-20", "2020-01-26", "0001045810-20-000010", [10918, 2796, 4761],
      "Sales fell. Cash coming in rose.",
      "The company sold fewer chips to the gaming market. Data centre sales grew, but not enough to make up the difference. Would you wait for a recovery in gaming or bet on the smaller business?"),
    final: filing("2022-03-18", "2022-01-30", "0001045810-22-000036", [26914, 9752, 9108],
      "Two businesses took off.",
      "Gaming sales recovered. By the end of the third year, Nvidia’s data centre business alone brought in $10.6 billion, nearly as much as the whole company earned in sales at the start."),
    watch: { key: "revenue_growth", label: "Sales growth", question: "How quickly are Nvidia’s sales growing now?" },
  },
  {
    id: "ash", company: "Netflix", ticker: "NFLX", priorEnd: "2020-12-31", prior: [24996.056, 2761.395, 2427.077],
    opening: filing("2022-01-27", "2021-12-31", "0001065280-22-000036", [29697.844, 5116.228, 392.61],
      "How much is a hit show worth?",
      "Viewers pay a monthly fee for films and TV shows. The company pays for productions long before a viewer sees them. Profit almost doubled, but very little of it came through as cash this year."),
    next: filing("2023-01-26", "2022-12-31", "0001065280-23-000035", [31615.55, 4491.924, 2026.257],
      "A cheaper plan comes with adverts.",
      "Sales grew more slowly and profit fell. The company introduced a lower monthly price for viewers willing to sit through adverts. Meanwhile, it generated more cash from operations. Which matters more to you?"),
    final: filing("2025-01-27", "2024-12-31", "0001065280-25-000044", [39000.966, 8711.631, 7361.364],
      "Cash caught up with profit.",
      "Netflix finished 2024 with more than 300 million paid memberships. Annual profit had grown by about 70% since the opening report. Cash from operations went from under $400 million to over $7 billion."),
    watch: { key: "operating_cash_flow", label: "Operating cash flow", question: "How much cash does Netflix generate after paying for new shows?" },
  },
  {
    id: "yew", company: "Meta", ticker: "META", priorEnd: "2020-12-31", prior: [85965, 29146, 38747],
    opening: filing("2022-02-03", "2021-12-31", "0001326801-22-000018", [117929, 39370, 57683],
      "What if the ads get harder to sell?",
      "People use these apps for free. Advertisers pay to reach them. A change to phone privacy settings makes it harder to tell whether an advert led to a sale. The company is also spending billions on virtual reality."),
    next: filing("2023-02-02", "2022-12-31", "0001326801-23-000013", [116609, 23200, 50475],
      "More ads, less money per ad.",
      "The company showed 18% more adverts but the average price fell 16%. Costs kept rising. Profit dropped by more than 40% in one year. What would need to change for you to stay interested?"),
    final: filing("2025-01-30", "2024-12-31", "0001326801-25-000017", [164501, 62360, 91328],
      "Advertisers paid more again.",
      "In 2024 Meta both showed more adverts and earned more per advert than in 2023. Its apps generated enough profit to cover a $17.7 billion operating loss at Reality Labs and still leave the group well ahead of 2021."),
    watch: { key: "operating_margin", label: "Operating margin", question: "How much of each dollar of sales does Meta keep after operating costs?" },
  },
  {
    id: "oak", company: "Peloton", ticker: "PTON", priorEnd: "2020-06-30", prior: [1825.9, -71.6, 376.4],
    opening: filing("2021-08-27", "2021-06-30", "0001639825-21-000256", [4021.8, -189, -239.7],
      "Will people keep working out at home?",
      "Customers buy exercise equipment, then pay each month for classes. Sales more than doubled while gyms were closed. The company is still losing money, and gyms are reopening."),
    next: filing("2022-09-07", "2022-06-30", "0001639825-22-000117", [3582.1, -2827.7, -2020],
      "The warehouses are full.",
      "Equipment sales fell and the company had to cut the value of unsold stock on its books. Subscription revenue kept growing. Could the monthly fees support a business selling fewer machines?"),
    final: filing("2024-08-22", "2024-06-30", "0001639825-24-000128", [2700.5, -551.9, -66.1],
      "Subscriptions overtook equipment.",
      "Members paid Peloton more for classes than customers spent on equipment in 2024. The company used far less cash than it did in 2022, but annual sales were still a third below their 2021 level."),
    watch: { key: "net_income", label: "Net income", question: "Is Peloton making a profit after all its expenses?" },
  },
  {
    id: "fir", company: "Intel", ticker: "INTC", priorEnd: "2018-12-29", prior: [70848, 21053, 29432],
    opening: filing("2020-01-24", "2019-12-28", "0000050863-20-000011", [71965, 21048, 33145],
      "Is owning the factories an advantage?",
      "This company designs computer processors and makes them in its own factories. Rivals can pay someone else to make theirs. The factories give it control, but upgrading them is expensive and its latest manufacturing process ran late."),
    next: filing("2021-01-22", "2020-12-26", "0000050863-21-000010", [77867, 20899, 35384],
      "A good year for laptop sales.",
      "Working and studying from home drove demand for laptops. Sales hit a record, but profit barely moved. The company also reported another manufacturing delay. Does the extra demand change your mind?"),
    final: filing("2023-01-27", "2022-12-31", "0000050863-23-000006", [63054, 8014, 15433],
      "The laptop rush ended.",
      "PC makers cut orders as demand cooled and they worked through stock. Intel also faced tougher competition and sold part of its memory business. By 2022, cash from operations was less than half its 2019 level."),
    watch: { key: "operating_cash_flow", label: "Operating cash flow", question: "How much cash does Intel generate before spending on factories?" },
  },
] satisfies Array<{
  id: string; company: string; ticker: string; priorEnd: string; prior: Figures;
  opening: Filing; next: Filing; final: Filing;
  watch: { key: string; label: string; question: string };
}>;

type Scenario = typeof cases[number];
export const featuredCase = cases.find(item => item.id === "elm")!;

export function mysteryOpening(id: string | undefined) {
  const item = cases.find(item => item.id === id);
  return item ? round(item, "opening", true) : undefined;
}

export type Listing = { company: string; ticker: string; year: string };

function snapshot({ filed, end, figures, title, text }: Filing) {
  return { filed, end, figures, title, text };
}

function source({ accession, filed }: Filing) {
  const cik = Number(accession.slice(0, 10));
  return { filed, url: `https://www.sec.gov/Archives/edgar/data/${cik}/${accession.replaceAll("-", "")}/${accession}-index.htm` };
}

export function round(item: Scenario, step: "opening" | "next" | "final", mystery: boolean) {
  const { id, company, ticker, opening, next, final, watch } = item;
  const identity = { company, ticker };
  // Allow-list public fields. Even a filing accession identifies the issuer.
  if (step === "final") return {
    id, step, ...identity, ...snapshot(final), watch,
    sources: [opening, next, final].map(source),
  };
  return {
    id, step, ...snapshot(item[step]), identity: mystery ? null : identity,
    source: mystery ? null : source(item[step]),
    prior: step === "opening" ? item.prior : opening.figures,
    priorEnd: step === "opening" ? item.priorEnd : opening.end,
  };
}
export type Round = ReturnType<typeof round> & {
  // Search replays use the opening filing date as the id. Curated cases use opaque ids.
  starts?: string[];
  revenueLabel?: string;
};
