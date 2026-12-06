"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api";

export const POLL_MS = 3000;

export const keys = {
  meta: ["meta"] as const,
  overview: ["overview"] as const,
  checks: (filters: object) => ["checks", filters] as const,
  check: (id: string) => ["check", id] as const,
  candidates: ["candidates"] as const,
  clients: ["clients"] as const,
};

export function useMeta() {
  return useQuery({ queryKey: keys.meta, queryFn: api.meta, staleTime: 30_000 });
}

export function useOverview() {
  return useQuery({ queryKey: keys.overview, queryFn: api.overview, refetchInterval: POLL_MS });
}

export function useChecks(filters: { state?: string; client?: string; q?: string }) {
  return useQuery({ queryKey: keys.checks(filters), queryFn: () => api.checks(filters), refetchInterval: POLL_MS, placeholderData: (previous) => previous });
}

export function useCheck(id: string) {
  return useQuery({ queryKey: keys.check(id), queryFn: () => api.check(id), refetchInterval: POLL_MS });
}

export function useCandidates() {
  return useQuery({ queryKey: keys.candidates, queryFn: api.candidates, refetchInterval: POLL_MS });
}

export function useClients() {
  return useQuery({ queryKey: keys.clients, queryFn: api.clients, staleTime: 10_000 });
}
