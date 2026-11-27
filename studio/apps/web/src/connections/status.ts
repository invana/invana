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

const relativeShort = new Intl.RelativeTimeFormat(undefined, {
	numeric: "auto",
	style: "short",
});

/** `ago` in the short style, for a table cell: "24 min. ago". */
export function agoShort(iso: string, now = Date.now()): string {
	let value = (new Date(iso).getTime() - now) / 1000;
	for (const [unit, size] of STEPS) {
		if (Math.abs(value) < size)
			return relativeShort.format(Math.round(value), unit);
		value /= size;
	}
	return relativeShort.format(Math.round(value), "year");
}

const grouped = new Intl.NumberFormat();
const compact = new Intl.NumberFormat(undefined, {
	notation: "compact",
	maximumFractionDigits: 1,
});

/** "12 ms", "10,000 ms". */
export const ms = (value: number) => `${grouped.format(Math.round(value))} ms`;

/** A count that stays short as it grows: "523", "15.6K", "1.2M". Under 1,000 it is exact. */
export const short = (value: number) =>
	Math.abs(value) < 1000 ? grouped.format(value) : compact.format(value);

/** A duration that stays short: "250 ms", "10 s", "1.5 s", "1.2 min". */
export function shortMs(value: number): string {
	if (value < 1000) return ms(value);
	const seconds = Math.round(value / 100) / 10;
	if (seconds < 60) return `${compact.format(seconds)} s`;
	return `${compact.format(Math.round(value / 6000) / 10)} min`;
}
