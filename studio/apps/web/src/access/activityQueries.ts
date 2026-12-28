/**
 * Access › Activity's reads: the Dashboard, the Events list, its CSV and the evidence pack. One event's detail is
 * `readStepEvent` (Agents), read behind a fresh sign-in.
 *
 * | Hook | Reads |
 * |---|---|
 * | `useSummary` | `GET /api/activity/summary`: totals, by hour, refused, writes, most-sent fields, by agent |
 * | `useEvents` | `GET /api/activity/events`: the person's steps, filtered and paged by the engine, and their runs |
 * | `useStepCount` | `GET /api/activity/events`: how many steps the window holds |
 * | `useEventFields` | `GET /api/activity/events/fields`: every field the window's steps carried |
 * | `exportEvents` | `GET /api/activity/events/export`: every step the filters match, saved as a CSV file |
 * | `exportEvidence` | `POST /api/activity/evidence`: the signed pack for the window, saved as a file (a fresh sign-in) |
 * | `undoWrite` | `POST /api/activity/events/{id}/undo`: put back what an agent's write replaced (a fresh sign-in) |
 *
 * A window is a span of whole days, as the engine counts them (UTC). Every figure is the engine's; the pages
 * only format it.
 */

import type { components } from "@invana-studio/api-client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ProblemError } from "@/agents/queries";
import { api } from "@/app/session";

export type Summary = components["schemas"]["Summary"];
export type ActivityEvent = components["schemas"]["EventOut"];
export type EventPage = components["schemas"]["EventPage"];
export type StepKind = components["schemas"]["StepKind"];
export type StepState =
	components["schemas"]["invana__backend__policies__models__StepState"];

export const EVENTS_PAGE = 50;

/** The windows the Activity pages offer, in the address as `when`. */
export const WINDOWS = [
	{ value: "today", label: "Today", days: 1 },
	{ value: "7d", label: "7 days", days: 7 },
	{ value: "30d", label: "30 days", days: 30 },
] as const;
export type Window = (typeof WINDOWS)[number]["value"];

/** The windows Events offers: the Dashboard's, then longer ones, to every step there is (`days` null). */
export const EVENT_WINDOWS = [
	...WINDOWS,
	{ value: "90d", label: "90 days", days: 90 },
	{ value: "1y", label: "1 year", days: 365 },
	{ value: "all", label: "All time", days: null },
] as const;
export type EventWindow = (typeof EVENT_WINDOWS)[number]["value"];

/** The person's time zone (`Asia/Kolkata`): the engine reads the window's days, and buckets its hours, in it. */
export const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;

/** The window's first and last day, the person's own (not UTC's), as ISO dates the engine reads. */
export function windowDates(when: Exclude<EventWindow, "all">): {
	since: string;
	until: string;
} {
	const days = EVENT_WINDOWS.find((w) => w.value === when)?.days ?? 1;
	const until = new Date();
	const since = new Date(until);
	since.setDate(until.getDate() - (days - 1));
	const iso = (d: Date) =>
		`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
	return { since: iso(since), until: iso(until) };
}

/** The window as Events' query: its days in the person's time zone; no days for every step. */
function windowQuery(when: EventWindow) {
	return when === "all" ? { tz: TZ } : { ...windowDates(when), tz: TZ };
}

export interface EventFilters {
	when: EventWindow;
	agent: string;
	kind: "" | StepKind;
	state: "" | StepState;
	/** A connection id: where the step was sent. */
	destination: string;
	/** `Model.Type.field` the step carried. */
	field: string;
	/** Only steps that took at least this long, in ms. */
	min_ms: string;
	page: number;
}

/** Put back what an agent's write replaced, or remove the file it made; the undo's own step. */
export async function undoWrite(step: string): Promise<ActivityEvent> {
	const { data, error } = await api.POST(
		"/api/activity/events/{step_id}/undo",
		{
			params: { path: { step_id: step } },
		},
	);
	if (!data) throw new ProblemError(error);
	return data;
}

export const activityKeys = {
	summary: (when: Window, graph: string) =>
		["activity", "summary", when, graph] as const,
	events: (f: EventFilters) => ["activity", "events", f] as const,
	steps: (when: EventWindow) => ["activity", "steps", when] as const,
	fields: (when: EventWindow) => ["activity", "fields", when] as const,
};

/** The Dashboard for the window, in one Graph or every Graph. */
export function useSummary(when: Window, graph: string) {
	return useQuery<Summary>({
		queryKey: activityKeys.summary(when, graph),
		placeholderData: keepPreviousData,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/activity/summary", {
				params: {
					query: { ...windowDates(when), tz: TZ, graph: graph || undefined },
				},
				signal,
			});
			if (!data) throw new ProblemError(error);
			return data;
		},
	});
}

/** The filters as the engine reads them, for the list and its export. */
function filterQuery(f: EventFilters) {
	return {
		...windowQuery(f.when),
		agent: f.agent || undefined,
		kind: f.kind || undefined,
		state: f.state || undefined,
		destination: f.destination || undefined,
		field: f.field || undefined,
		min_ms: f.min_ms ? Number(f.min_ms) : undefined,
	};
}

/** Save a response's file under the name the engine gave it, else `fallback`. */
function save(data: Blob, response: Response, fallback: string) {
	const named = /filename="([^"]+)"/.exec(
		response.headers.get("Content-Disposition") ?? "",
	);
	const url = URL.createObjectURL(data);
	const link = document.createElement("a");
	link.href = url;
	link.download = named?.[1] ?? fallback;
	link.click();
	URL.revokeObjectURL(url);
}

/** One page of the person's steps, newest first. */
export function useEvents(f: EventFilters) {
	return useQuery<EventPage>({
		queryKey: activityKeys.events(f),
		placeholderData: keepPreviousData,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/activity/events", {
				params: {
					query: {
						...filterQuery(f),
						offset: f.page * EVENTS_PAGE,
						limit: EVENTS_PAGE,
					},
				},
				signal,
			});
			if (!data) throw new ProblemError(error);
			return data;
		},
	});
}

/** How many steps the window holds, whatever the list is filtered to. */
export function useStepCount(when: EventWindow) {
	return useQuery<number>({
		queryKey: activityKeys.steps(when),
		placeholderData: keepPreviousData,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/activity/events", {
				params: { query: { ...windowQuery(when), limit: 1 } },
				signal,
			});
			if (!data) throw new ProblemError(error);
			return data.total;
		},
	});
}

/** Every field the window's steps carried, by name, to filter by one. */
export function useEventFields(when: EventWindow) {
	return useQuery<string[]>({
		queryKey: activityKeys.fields(when),
		placeholderData: keepPreviousData,
		queryFn: async ({ signal }) => {
			const { data, error } = await api.GET("/api/activity/events/fields", {
				params: { query: windowQuery(when) },
				signal,
			});
			if (!data) throw new ProblemError(error);
			return data;
		},
	});
}

/** Save the person's evidence pack for the window. Rejects with `auth.reauth_required` until a fresh sign-in. */
export async function exportEvidence(when: Window): Promise<void> {
	const { since, until } = windowDates(when);
	const { data, error, response } = await api.POST("/api/activity/evidence", {
		body: { since, until, tz: TZ },
		parseAs: "blob",
	});
	if (!data) throw new ProblemError(error);
	save(data as Blob, response, `invana-evidence-${until}.zip`);
}

/** Save every step the filters match as CSV. Rejects with `activity.too_many` past what one file holds. */
export async function exportEvents(f: EventFilters): Promise<void> {
	const { data, error, response } = await api.GET(
		"/api/activity/events/export",
		{ params: { query: filterQuery(f) }, parseAs: "blob" },
	);
	if (!data) throw new ProblemError(error);
	save(data as Blob, response, "invana-events.csv");
}
