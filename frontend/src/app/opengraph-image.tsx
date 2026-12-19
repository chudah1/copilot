import { renderSocialCard, socialImageSize } from "./social-card";

export const alt = "penKeep — Understand the business behind the stock.";
export const size = socialImageSize;
export const contentType = "image/png";

export default function OpenGraphImage() {
  return renderSocialCard();
}
