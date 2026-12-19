"use client";

import useSWR from "swr";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Follow } from "@/lib/following";

export const followingEndpoint = "/api/research/following";

export function useFollowing() {
  const { isAuthenticated, isLoading, sessionVersion } = useAuth();
  return useSWR<Follow[]>(isAuthenticated && !isLoading ? [followingEndpoint, sessionVersion] : null, () => api.get<Follow[]>(followingEndpoint), {
    shouldRetryOnError: false, revalidateOnFocus: true,
  });
}
