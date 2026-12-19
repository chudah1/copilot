// Public clues only. The case catalogue (including the reveals) stays on the server.
const rotation = [
  { id: "elm", year: 2019, clue: "This chipmaker’s sales grew 21% in a year. Now its distributors have more gaming chips than they can sell." },
  { id: "ash", year: 2022, clue: "Millions pay to watch its shows. Profit nearly doubled, but the company has to pay for new shows long before anyone watches them." },
  { id: "yew", year: 2022, clue: "Its apps are free. Advertisers pay the bills, but a phone privacy change makes it harder to tell which ads led to sales." },
  { id: "oak", year: 2021, clue: "Sales of home exercise equipment took off while gyms were closed. The business still loses money, and gyms are reopening." },
  { id: "fir", year: 2020, clue: "This chipmaker owns its factories. That gives it control, but upgrades cost billions and the latest one is running late." },
];

const firstMonday = Date.UTC(2026, 11, 14);
const week = 7 * 24 * 60 * 60 * 1000;

export function weeklyChallenge(now: number) {
  const index = Math.floor((now - firstMonday) / week);
  const start = firstMonday + index * week;
  const item = rotation[((index % rotation.length) + rotation.length) % rotation.length];
  return {
    ...item,
    weekIndex: index,
    edition: start + ":" + item.id,
    next: start + week,
  };
}
