import { Suspense } from "react";
import { IdeaWorkspace } from "./workspace";

export const metadata = {
  title: "Explore a business idea · penKeep",
  description: "Start with a question. See how companies make money, what could go wrong and where to check the figures.",
};

export default function IdeasPage() {
  return <Suspense fallback={<p className="p-8 text-center" role="status">Opening research…</p>}>
    <IdeaWorkspace />
  </Suspense>;
}
