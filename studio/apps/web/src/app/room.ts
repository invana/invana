/**
 * The assistant's width, and how the frame makes room for it — [Shell › Main content and the assistant].
 *
 * | Name | Is |
 * |---|---|
 * | `MIN_MAIN` | the narrowest the main content gets: dragging the assistant wider folds columns instead |
 * | `assistantBounds` | the panel's narrowest, first-open and widest width for a window |
 * | `makeRoom` | what to fold, or bring back, for the main content's width now |
 * | `useAssistantWidth` | the width kept per user, and a setter that keeps a new one |
 */
import { useAuth } from "@invana-studio/auth";
import { useCallback, useEffect, useState } from "react";

/** The narrowest the main content gets, in px. */
export const MIN_MAIN = 640;
/** The views column open and folded, and the tree column, in px: what folding each gives back. */
export const RAIL_OPEN = 220;
export const RAIL_FOLDED = 56;
export const TREE = 280;

const ASSISTANT_MIN = 320;
const ASSISTANT_FIRST = 400;
const ASSISTANT_MAX = 960;

/** The assistant's widths for a window: never so wide that, with both columns folded, the main content is under `MIN_MAIN`. */
export function assistantBounds(windowWidth: number) {
	const max = Math.max(
		ASSISTANT_MIN,
		Math.min(ASSISTANT_MAX, windowWidth - RAIL_FOLDED - MIN_MAIN),
	);
	return { min: ASSISTANT_MIN, first: Math.min(ASSISTANT_FIRST, max), max };
}

/** What the frame folds on its own, so the person's own choice is never overwritten. */
export interface AutoFolded {
	tree: boolean;
	rail: boolean;
}

/** The frame's columns now, and the main content's width. */
export interface Room {
	main: number;
	treeShown: boolean;
	railOpen: boolean;
	auto: AutoFolded;
}

/**
 * The next auto-folded state. Under `MIN_MAIN` the tree column folds first, then the views column;
 * once there is room for a column again it comes back, the last folded first. Coming back needs the
 * column's own width on top of `MIN_MAIN`, so the frame does not fold and unfold in turn.
 */
export function makeRoom({
	main,
	treeShown,
	railOpen,
	auto,
}: Room): AutoFolded {
	if (main < MIN_MAIN) {
		if (treeShown) return { ...auto, tree: true };
		if (railOpen) return { ...auto, rail: true };
		return auto;
	}
	if (auto.rail && main >= MIN_MAIN + RAIL_OPEN - RAIL_FOLDED)
		return { ...auto, rail: false };
	if (auto.tree && !auto.rail && main >= MIN_MAIN + TREE)
		return { ...auto, tree: false };
	return auto;
}

/** The assistant's width, kept per user in this browser; first-open width when none is kept. */
export function useAssistantWidth(windowWidth: number) {
	const { user } = useAuth();
	const key = `invana.assistant.width.${user?.username ?? ""}`;
	const bounds = assistantBounds(windowWidth);
	const read = useCallback(() => {
		try {
			const kept = Number(localStorage.getItem(key));
			return kept > 0 ? kept : null;
		} catch {
			return null;
		}
	}, [key]);
	const [width, setWidth] = useState<number | null>(read);
	useEffect(() => setWidth(read()), [read]);
	const keep = useCallback(
		(next: number) => {
			const px = Math.round(next);
			setWidth(px);
			try {
				localStorage.setItem(key, String(px));
			} catch {
				// A private window keeps it for this visit only.
			}
		},
		[key],
	);
	const clamped = Math.min(
		bounds.max,
		Math.max(bounds.min, width ?? bounds.first),
	);
	return { width: clamped, bounds, keep };
}

/** The window's width, as it changes. */
export function useWindowWidth(): number {
	const [w, setW] = useState(() => window.innerWidth);
	useEffect(() => {
		const on = () => setW(window.innerWidth);
		window.addEventListener("resize", on);
		return () => window.removeEventListener("resize", on);
	}, []);
	return w;
}

/** An element's width as it changes; `0` until it is measured. */
export function useWidth<T extends HTMLElement>(): [
	(el: T | null) => void,
	number,
] {
	const [el, setEl] = useState<T | null>(null);
	const [width, setWidth] = useState(0);
	useEffect(() => {
		if (!el) return;
		// The border box: a panel's width includes its border, and so does a drag.
		const ro = new ResizeObserver(([entry]) =>
			setWidth(entry.borderBoxSize?.[0]?.inlineSize ?? entry.contentRect.width),
		);
		ro.observe(el);
		return () => ro.disconnect();
	}, [el]);
	return [setEl, width];
}
