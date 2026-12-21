/** How long ago an engine timestamp was, as a reader says it: `just now`, `3 min ago`, `2 h ago`, `yesterday`, `3 days ago`, or the date. */
export function ago(iso: string, now: Date = new Date()): string {
	const at = new Date(iso);
	const minutes = Math.floor((now.getTime() - at.getTime()) / 60_000);
	if (minutes < 1) return "just now";
	if (minutes < 60) return `${minutes} min ago`;
	if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} h ago`;
	const days = Math.round((startOfDay(now) - startOfDay(at)) / 86_400_000);
	if (days <= 1) return "yesterday";
	if (days < 7) return `${days} days ago`;
	return at.toLocaleDateString();
}

/** When an engine timestamp was, as a list or a line says it: `Today 10:02`, `Yesterday 17:12`, `Mon 16:20` within the week, else `12 Nov 2026`; in the reader's time zone. */
export function when(iso: string, now: Date = new Date()): string {
	const at = new Date(iso);
	const days = Math.round((startOfDay(now) - startOfDay(at)) / 86_400_000);
	if (days === 0) return `Today ${clock(iso)}`;
	if (days === 1) return `Yesterday ${clock(iso)}`;
	if (days > 1 && days < 7)
		return `${at.toLocaleDateString("en-GB", { weekday: "short" })} ${clock(iso)}`;
	return at.toLocaleDateString("en-GB", {
		day: "numeric",
		month: "short",
		year: "numeric",
	});
}

/** The time of day of an engine timestamp on a 24-hour clock: `10:02`, or `10:01:48` with `seconds`. */
export function clock(iso: string, seconds = false): string {
	const at = new Date(iso);
	const two = (n: number) => String(n).padStart(2, "0");
	const hm = `${two(at.getHours())}:${two(at.getMinutes())}`;
	return seconds ? `${hm}:${two(at.getSeconds())}` : hm;
}

function startOfDay(d: Date): number {
	return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** `when` in lowercase mid-sentence, as a line says it: `published by Priya · today 10:14`, `yesterday 17:12`, else as `when`. */
export function whenLower(iso: string, now: Date = new Date()): string {
	const text = when(iso, now);
	return text.startsWith("Today ") || text.startsWith("Yesterday ")
		? text.charAt(0).toLowerCase() + text.slice(1)
		: text;
}
