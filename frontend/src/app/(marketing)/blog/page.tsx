import Link from "next/link";

export const metadata = {
  title: "Blog · penKeep",
  description: "Why we built a memory for investment decisions",
};

export default function BlogPage() {
  return (
    <main className="mx-auto max-w-2xl px-6 py-16 sm:py-24">
      <article className="space-y-6 text-lg leading-8 text-[#38493f]">
        <h1 className="mb-10 font-display text-5xl font-medium tracking-tight text-foreground sm:text-6xl">
          Why we built penKeep
        </h1>
        <p>We could always find the price we paid for a stock. A few months later, we often couldn’t remember why we’d bought it.</p>
        <p>By then we knew what the price had done. It was easy to convince ourselves we’d seen the good news coming, or that we’d never really believed in the business in the first place.</p>
        <p>So we started writing down what we expected to happen. The useful notes were usually quite short.</p>
        <blockquote className="border-l-2 border-primary pl-6 font-display text-3xl font-medium leading-tight text-primary">
          I bought it because existing customers keep spending more. I’d reconsider if that stopped for two quarters.
        </blockquote>
        <p>That note tells you where to look when the next results come out. Sales might be up because the company signed new customers. What happened to the customers it already had?</p>
        <p>That’s the question we wanted penKeep to bring back. You can look up a business, save the figures you care about and compare new evidence with your original note. When you make a decision, you can keep the reason alongside it.</p>
        <p className="text-base font-medium">The penKeep team</p>
      </article>
      <Link className="mt-10 inline-block border-t pt-6 font-medium text-primary hover:underline" href="/research">Research a company →</Link>
    </main>
  );
}
