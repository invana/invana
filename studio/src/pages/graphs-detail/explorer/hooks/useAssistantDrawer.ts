/**
 * The assistant drawer's own URL state (`?ai=`).
 *
 * **Two axes, two params.** The left panel lives in `?settings=` and the thread
 * lives in `?ai=` — they are independent, which is the proof they were never
 * peers (docs/for-developers/modules/explore/features/the-assistant-drawer.md).
 * Before this, asking meant giving up whatever panel you had open; now the
 * drawer opens over the right side and the page stays where it was.
 *
 * `?ai=` carries the open session, or `1` for the list. That is what makes a
 * thread linkable: paste the URL and land in the same conversation, on the same
 * panel, looking at the same canvas.
 */

import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";

const PARAM = "ai";

export interface AssistantDrawer {
	isOpen: boolean;
	/** The open session, when the drawer is on a thread rather than the list. */
	sessionId: string | null;
	open: (sessionId?: string | null) => void;
	close: () => void;
	toggle: () => void;
}

export function useAssistantDrawer(): AssistantDrawer {
	const [params, setParams] = useSearchParams();
	const raw = params.get(PARAM);
	const isOpen = raw !== null;
	const sessionId = raw && raw !== "1" ? raw : null;

	const set = useCallback(
		(value: string | null) => {
			const next = new URLSearchParams(params);
			if (value === null) next.delete(PARAM);
			else next.set(PARAM, value);
			setParams(next, { replace: true });
		},
		[params, setParams],
	);

	return {
		isOpen,
		sessionId,
		open: useCallback((id?: string | null) => set(id ?? "1"), [set]),
		close: useCallback(() => set(null), [set]),
		toggle: useCallback(() => set(isOpen ? null : "1"), [isOpen, set]),
	};
}
