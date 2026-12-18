import { notFound } from "next/navigation";
import { renderSocialCard, socialImageSize } from "@/app/social-card";
import { getStory } from "@/lib/business-stories";

export const size = socialImageSize;
export const contentType = "image/png";

export default async function StoryImage({ params }: { params: Promise<{ slug: string }> }) {
  const story = getStory((await params).slug);
  if (!story) notFound();
  return renderSocialCard(story);
}
