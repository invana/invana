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

function startOfDay(d: Date): number {
	return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}
