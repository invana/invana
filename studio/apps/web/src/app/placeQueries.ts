/**
 * Home and places through the engine: Home's one read, opening a Graph where
 * its reader last was, and putting the place as they move.
 *
 * | Export | Does |
 * |---|---|
 * | `useHome` | `GET /api/me/home` |
 * | `useSetup` | `GET /api/me/setup`: the four first steps of the caller's Graph |
 * | `useOpenGraph` | opens a Graph at `GET …/place`, Explore when none or the read fails |
 * | `PlaceReporter` | puts the place of each Explore and Model page, 2 s after the last move, once per change; a refused put is dropped |
 */
import type { components } from "@invana-studio/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";
import { useLocation, useNavigate } from "react-router";
import { useExploreWorld } from "@/explore/world";
import { type Place, placeFromPath, placePath } from "./place";
import { api } from "./session";

export type HomeInfo = components["schemas"]["HomeOut"];
export type SetupInfo = components["schemas"]["SetupOut"];

const REPORT_AFTER_MS = 2000;

export const homeKeys = {
	home: ["me", "home"] as const,
	setup: ["me", "setup"] as const,
	place: (graph: string) => ["graphs", graph, "place"] as const,
};

export function useHome() {
	return useQuery({
		queryKey: homeKeys.home,
		queryFn: async () => {
			const { data, error } = await api.GET("/api/me/home");
			if (error !== undefined) throw error;
			return data as HomeInfo;
		},
	});
}

export function useSetup() {
	return useQuery({
		queryKey: homeKeys.setup,
		refetchOnMount: "always",
		queryFn: async () => {
			const { data, error } = await api.GET("/api/me/setup");
			if (error !== undefined) throw error;
			return data as SetupInfo;
		},
	});
}

async function readPlace(graph: string): Promise<Place | null> {
	const { data, error } = await api.GET("/api/graphs/{graph}/place", {
		params: { path: { graph } },
	});
	if (error !== undefined) throw error;
	return data ?? null;
}

/** The path ``graph`` opens at: its reader's last place, or Explore. */
export function useGraphEntry(graph: string) {
	return useQuery({
		queryKey: homeKeys.place(graph),
		queryFn: () => readPlace(graph),
		staleTime: 0,
		select: (place) => placePath(graph, place),
	});
}

/** Opens a Graph where its reader last was. */
export function useOpenGraph() {
	const queries = useQueryClient();
	const navigate = useNavigate();
	return useCallback(
		async (graph: string) => {
			const place = await queries
				.fetchQuery({
					queryKey: homeKeys.place(graph),
					queryFn: () => readPlace(graph),
					staleTime: 0,
				})
				.catch(() => null);
			navigate(placePath(graph, place));
		},
		[queries, navigate],
	);
}

/** Puts the open page's place in ``graph``; mounted by the Shell inside a Graph. */
export function PlaceReporter({ graph }: { graph: string }) {
	const { pathname } = useLocation();
	const queries = useQueryClient();
	const { world, none } = useExploreWorld(graph);
	const next =
		world !== undefined || none ? placeFromPath(pathname, world) : null;
	const key = next ? JSON.stringify(next) : "";
	const last = useRef("");

	// `key` stands for `next`: an effect per change of place, not per render.
	// biome-ignore lint/correctness/useExhaustiveDependencies: next is keyed by key
	useEffect(() => {
		if (!next || key === last.current) return;
		const timer = window.setTimeout(async () => {
			last.current = key;
			const put = await api
				.PUT("/api/graphs/{graph}/place", {
					params: { path: { graph: next.graph } },
					body: next.place,
				})
				.catch(() => null);
			if (!put || put.error !== undefined) return;
			void queries.invalidateQueries({ queryKey: homeKeys.home });
			void queries.invalidateQueries({
				queryKey: homeKeys.place(next.graph),
			});
		}, REPORT_AFTER_MS);
		return () => window.clearTimeout(timer);
	}, [key, queries]);
	return null;
}
