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
import {
	EVENT_WINDOWS,
	type EventWindow,
	useStepCount,
	WINDOWS,
	type Window,
} from "./activityQueries";
import { accessPaths } from "./paths";

/** The Dashboard's window in the address; Today when it names none it offers. */
export function useWindow(): Window {
	const [params] = useSearchParams();
	const when = params.get("when");
	return WINDOWS.find((w) => w.value === when)?.value ?? "today";
}

/** Events' window in the address, which may be longer than the Dashboard's; Today when it names none. */
export function useEventWindow(): EventWindow {
	const [params] = useSearchParams();
	const when = params.get("when");
	return EVENT_WINDOWS.find((w) => w.value === when)?.value ?? "today";
}

/** The window's name in a sentence: `today`, `in 7 days`, `in all`. */
export function windowWords(when: EventWindow): string {
	if (when === "today") return "today";
	if (when === "all") return "in all";
	return `in ${EVENT_WINDOWS.find((w) => w.value === when)?.label}`;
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
	when: EventWindow;
	/** The page's own controls, before the window. */
	actions?: ReactNode;
}) {
	const navigate = useNavigate();
	const [params, setParams] = useSearchParams();
	const steps = useStepCount(when);
	const windows = tab === "events" ? EVENT_WINDOWS : WINDOWS;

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

	/** The other tab keeps the window, when it offers it. */
	const open = (next: string) => {
		const offered = next === "events" ? EVENT_WINDOWS : WINDOWS;
		const keep = offered.find((w) => w.value === params.get("when"))?.value;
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
								{windows.map((w) => (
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
							steps.data != null &&
							`${steps.data.toLocaleString()} ${windowWords(when)}`,
					},
				]}
			/>
		</>
	);
}
