/**
 * The head both Activity pages share: the title and lead, the window (in the address as `when`), the page's
 * own actions, and the Dashboard · Events tabs with how many steps the window holds.
 *
 *     const when = useWindow();
 *     <ActivityHeader tab="events" lead="every step of every run" when={when} actions={…} />
 *
 * `refusalWords` says a refusal's reason as the Dashboard and Events word it.
 */

import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import type { ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { PageHeader, StripTabs } from "@/app/pageParts";
import { useSummary, WINDOWS, type Window } from "./activityQueries";
import { accessPaths } from "./paths";

/** The window in the address; Today when it names none. */
export function useWindow(): Window {
	const [params] = useSearchParams();
	const when = params.get("when");
	return WINDOWS.find((w) => w.value === when)?.value ?? "today";
}

/** The window's name in a sentence: `today`, `in 7 days`. */
export function windowWords(when: Window): string {
	return when === "today"
		? "today"
		: `in ${WINDOWS.find((w) => w.value === when)?.label}`;
}

const REFUSALS: Record<string, string> = {
	"access.no_job": "The agent has no job",
	"access.no_cap": "The destination has no cap",
	"access.field": "Field is hidden",
	"access.path": "Path is None",
	"access.tool_denied": "Tool denied",
	"access.tool_ask": "No one to ask",
	"access.request_denied": "The person denied it",
	"access.request_expired": "Not decided in time",
	"access.leak": "A value would leak",
	"access.log_unavailable": "The step log was unavailable",
};

/** A refusal's reason in words; one the cap held is the destination's. */
export function refusalWords(code: string | null, side?: string | null) {
	if (side === "cap" && code !== "access.no_cap")
		return "Capped by destination";
	return (code && REFUSALS[code]) ?? code ?? "Refused";
}

export function ActivityHeader({
	tab,
	lead,
	when,
	actions,
}: {
	tab: "dashboard" | "events";
	lead: string;
	when: Window;
	/** The page's own controls, before the window. */
	actions?: ReactNode;
}) {
	const navigate = useNavigate();
	const [params, setParams] = useSearchParams();
	const summary = useSummary(when, "");

	const setWhen = (next: string) =>
		setParams(
			(now) => {
				const p = new URLSearchParams(now);
				if (next === "today") p.delete("when");
				else p.set("when", next);
				p.delete("page");
				return p;
			},
			{ replace: true },
		);

	/** The other tab keeps the window. */
	const open = (next: string) => {
		const keep = params.get("when");
		const to =
			next === "events" ? accessPaths.events() : accessPaths.activity();
		navigate(keep ? `${to}?when=${keep}` : to);
	};

	return (
		<>
			<PageHeader
				icon={null}
				title="Activity"
				lead={lead}
				actions={
					<>
						<Select value={when} onValueChange={setWhen}>
							<SelectTrigger aria-label="When" className="w-32">
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								{WINDOWS.map((w) => (
									<SelectItem key={w.value} value={w.value}>
										{w.label}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						{actions}
					</>
				}
			/>
			<StripTabs
				value={tab}
				onValueChange={open}
				tabs={[
					{ key: "dashboard", label: "Dashboard" },
					{
						key: "events",
						label: "Events",
						count:
							summary.data &&
							`${summary.data.totals.steps.toLocaleString()} ${windowWords(when)}`,
					},
				]}
			/>
		</>
	);
}
