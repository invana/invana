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

/** A type without its model, as the right-click menus show it: `airport`, not `AirRoutes.airport`. */
export function typeName(type: string): string {
	const dot = type.indexOf(".");
	return dot < 0 ? type : type.slice(dot + 1);
}
