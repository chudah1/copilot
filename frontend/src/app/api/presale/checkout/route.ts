import type { NextRequest } from "next/server";
import { submitPresale } from "../submit";

export async function POST(req: NextRequest) {
  return submitPresale(req, "checkout");
}
