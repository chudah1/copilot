import { FollowFigures } from "@/components/research/follow-figures";
import type { followPreview } from "@/lib/following";

export function FollowPreview({ follow }: { follow: NonNullable<ReturnType<typeof followPreview>> }) {
  if (!follow.questions) return <p role="status" className="mt-3 text-sm text-muted-foreground">
    Your selection is no longer available in this tab. Choose figures again on the report after signing in.
  </p>;
  return <div className="mt-3 space-y-4">
    <p className="leading-relaxed text-muted-foreground">
      When {follow.ticker} reports again, you’ll see the new figures next to these in Following.
    </p>
    <div className="border-l-2 border-primary/40 pl-4">
      <FollowFigures questions={follow.questions} />
    </div>
  </div>;
}
