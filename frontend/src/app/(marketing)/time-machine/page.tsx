import { Player } from "./player";
import { cases } from "@/lib/time-machine";

const title = "Time Machine · penKeep";
const description = "Would you have invested? Read a real company’s old reports, make two calls and find out what happened. Play with the name hidden or pick a business.";
export const metadata = {
  title, description, alternates: { canonical: "/time-machine" },
  openGraph: { title, description, url: "/time-machine", type: "website" },
  twitter: { title, description, card: "summary_large_image" },
};

export default function TimeMachine() {
  return <Player count={cases.length} />;
}
