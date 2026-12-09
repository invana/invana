/**
 * The row a refusal sent the person to: the switch that blocked them, marked and scrolled into view once the rows
 * are there. The ref goes on the marked row only.
 *
 *     const marked = useMarked(tools.data);
 *     <TableRow ref={mark === tool.name ? marked : undefined} className={mark === tool.name ? "bg-accent" : ""}>
 */
import { useEffect, useRef } from "react";

export function useMarked(rows: unknown) {
	const row = useRef<HTMLTableRowElement>(null);
	useEffect(() => {
		if (rows) row.current?.scrollIntoView({ block: "center" });
	}, [rows]);
	return row;
}
