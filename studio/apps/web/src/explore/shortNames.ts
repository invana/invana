/**
 * How a row reads: `route → airport`, not `AirRoutes.route → AirRoutes.airport`. The far type keeps its model when it
 * is another model's (a stitch's end); a stitch's name has no model to drop.
 */
export function shortNames(
	via: string,
	to: string,
): { name: string; to: string } {
	const dot = via.indexOf(".");
	if (dot < 0) return { name: via, to };
	const model = via.slice(0, dot);
	return {
		name: via.slice(dot + 1),
		to: to.startsWith(`${model}.`) ? to.slice(model.length + 1) : to,
	};
}
