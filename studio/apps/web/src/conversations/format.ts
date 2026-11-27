/** How the engine's figures read in a row: formatting only, never a sum or a guess. */

/** `0.2 s`, `22 s`, `1 m 14 s`. */
export function took(ms: number): string {
	const s = ms / 1000;
	if (s < 10) return `${s.toFixed(1)} s`;
	if (s < 100) return `${Math.round(s)} s`;
	return `${Math.floor(s / 60)} m ${Math.round(s % 60)} s`;
}

/** `48.2k`, `412`. */
export function count(n: number): string {
	return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

/** `48.2k in · 3.9k out`. */
export function tokens(inn: number, out: number): string {
	return `${count(inn)} in · ${count(out)} out`;
}
