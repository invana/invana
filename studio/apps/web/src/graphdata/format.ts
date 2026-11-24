/** How a stored value reads in Graph Data: a point as `lat, lon`, a list joined, no value said so. */
export function shown(value: unknown): string {
	if (value === null || value === undefined || value === "") return "No value";
	if (Array.isArray(value)) return value.map(shown).join(" | ");
	if (typeof value === "object") {
		const point = value as { lat?: number; lon?: number };
		if (typeof point.lat === "number" && typeof point.lon === "number")
			return `${point.lat}, ${point.lon}`;
		return JSON.stringify(value);
	}
	return String(value);
}

/** A count with its noun: `1 value`, `3 values`. */
export function counted(n: number, one: string, many = `${one}s`): string {
	return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

/** A moment as a reader says it: `Today 10:02`, `Yesterday 17:12`, or the date. */
export function when(iso: string | null | undefined): string {
	if (!iso) return "—";
	const at = new Date(iso);
	const time = at.toLocaleTimeString(undefined, {
		hour: "2-digit",
		minute: "2-digit",
	});
	const days = Math.floor(
		(startOfDay(new Date()) - startOfDay(at)) / 86_400_000,
	);
	if (days === 0) return `Today ${time}`;
	if (days === 1) return `Yesterday ${time}`;
	return `${at.toLocaleDateString()} ${time}`;
}

function startOfDay(d: Date): number {
	return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}
