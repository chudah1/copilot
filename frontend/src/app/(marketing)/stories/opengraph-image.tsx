import { renderCard, socialImageSize } from "@/app/social-card";

export const size = socialImageSize;
export const contentType = "image/png";
export const alt = "Business stories · How do companies make money?";

export default function LibraryImage() {
  return renderCard({
    section: "Business stories",
    heading: "How do companies",
    title: "make money?",
    intro: "Who earns the interest on your credit card? What happens to an unused gift card? Take a guess, then check the annual report.",
    footer: "Interactive stories · No account needed",
  });
}
