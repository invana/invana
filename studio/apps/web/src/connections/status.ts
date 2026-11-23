/**
 * How a connection's last check reads: its dot, its words, and how long ago.
 * The engine stores the check; Studio only formats it.
 */
import type { Connection } from "./queries";

type LastCheck = Connection["last_check"];

export function checkTone(check: LastCheck): "success" | "error" | "queued" {
	if (!check) return "queued";
	return check.ok ? "success" : "error";
}

export function checkLabel(check: LastCheck): string {
	if (!check) return "Not checked yet";
	return check.ok ? "Reachable" : "Unreachable";
}

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
	["second", 60],
	["minute", 60],
	["hour", 24],
	["day", 30],
	["month", 12],
	["year", Number.POSITIVE_INFINITY],
];

/** "2 minutes ago", from an ISO time. */
export function ago(iso: string, now = Date.now()): string {
	let value = (new Date(iso).getTime() - now) / 1000;
	for (const [unit, size] of STEPS) {
		if (Math.abs(value) < size) return relative.format(Math.round(value), unit);
		value /= size;
	}
	return relative.format(Math.round(value), "year");
}

/** "12 ms". */
export const ms = (value: number) => `${Math.round(value)} ms`;
