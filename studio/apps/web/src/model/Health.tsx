/**
 * What Health › Usage and Health › Performance share: the model and window
 * picked above the page (`?model=` and `?days=`, so a link keeps them), and
 * how the engine's times and callers are shown. Studio counts nothing here;
 * every number is the engine's.
 *
 * | Export | Does |
 * |---|---|
 * | `useHealthScope` | the picked model (the Graph's first when none is), the window, and setters |
 * | `HealthPickers` | the Model and Last N days menus |
 * | `when` | a time as `10:02` today, `yesterday`, `2 Nov` before; `never` when there is none |
 * | `callersText` | the top callers with their runs, and how many more |
 * | `percent` | an engine share (0 to 1) as a whole percent |
 */

import { dataVar } from "@invana/styling/color";
import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from "@invana/ui";
import { ChevronDown } from "lucide-react";
import { useSearchParams } from "react-router";
import { clock } from "@/app/ago";
import { useHues } from "./hues";
import { type TopCallers, useModels } from "./queries";

export const WINDOWS = [7, 30, 90] as const;
const DEFAULT_DAYS = 30;

/** The picked model and window, read from and written to the page's query string. */
export function useHealthScope(graph: string) {
	const [params, setParams] = useSearchParams();
	const models = useModels(graph).data ?? [];
	const hue = useHues(graph);
	const days = Number(params.get("days")) || DEFAULT_DAYS;
	const model = params.get("model") ?? models[0]?.name ?? "";
	const set = (key: string, value: string) =>
		setParams(
			(now) => {
				now.set(key, value);
				return now;
			},
			{ replace: true },
		);
	return {
		model,
		days,
		models: models.map((m) => m.name),
		/** A model's hue by name. */
		hue,
		setModel: (name: string) => set("model", name),
		setDays: (n: number) => set("days", String(n)),
	};
}

export function HealthPickers({
	scope,
}: {
	scope: ReturnType<typeof useHealthScope>;
}) {
	return (
		<>
			<DropdownMenu>
				<DropdownMenuTrigger asChild>
					<Button variant="outline" size="sm" disabled={!scope.models.length}>
						<span
							aria-hidden
							className="size-2 rounded-full"
							style={{ background: dataVar(scope.hue(scope.model)) }}
						/>
						Model: {scope.model || "none"} <ChevronDown />
					</Button>
				</DropdownMenuTrigger>
				<DropdownMenuContent align="end">
					{scope.models.map((m) => (
						<DropdownMenuItem key={m} onSelect={() => scope.setModel(m)}>
							{m}
						</DropdownMenuItem>
					))}
				</DropdownMenuContent>
			</DropdownMenu>
			<DropdownMenu>
				<DropdownMenuTrigger asChild>
					<Button variant="outline" size="sm">
						Last {scope.days} days <ChevronDown />
					</Button>
				</DropdownMenuTrigger>
				<DropdownMenuContent align="end">
					{WINDOWS.map((n) => (
						<DropdownMenuItem key={n} onSelect={() => scope.setDays(n)}>
							Last {n} days
						</DropdownMenuItem>
					))}
				</DropdownMenuContent>
			</DropdownMenu>
		</>
	);
}

/** `10:02` today, `yesterday`, `2 Nov` before; `never` when the engine has no time. */
export function when(at: string | null | undefined): string {
	if (!at) return "never";
	const date = new Date(at);
	const yesterday = new Date();
	yesterday.setDate(yesterday.getDate() - 1);
	if (date.toDateString() === new Date().toDateString()) return clock(at);
	if (date.toDateString() === yesterday.toDateString()) return "yesterday";
	return date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** `grace 3,102 · hubs 980 · 4 more`; `—` when no one called. */
export function callersText(callers: TopCallers): string {
	if (!callers.top.length) return "—";
	const top = callers.top.map((c) => `${c.name} ${c.runs.toLocaleString()}`);
	return [...top, ...(callers.more ? [`${callers.more} more`] : [])].join(
		" · ",
	);
}

/** An engine share, 0 to 1, as a whole percent. */
export const percent = (share: number) => `${Math.round(share * 100)}%`;
