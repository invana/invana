import { QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { queryClient } from "@/app/query";
import {
	type BoardRead,
	boardKeys,
	useBoardReads,
	useReadPanels,
} from "./queries";

const key = boardKeys.read("g", "b1", "default");
const answer = (panels: string[]) =>
	({ board: "b1", panels: panels.map((panel) => ({ panel })) }) as BoardRead;
const shown = () =>
	queryClient.getQueryData<BoardRead>(key)?.panels.map((p) => p.panel);
const settle = () => vi.advanceTimersByTimeAsync(100);

type ReadPanels = ReturnType<typeof useReadPanels>;

function Page({ hold }: { hold: (readPanels: ReadPanels) => void }) {
	useBoardReads("g", ["b1"], "default");
	hold(useReadPanels("g"));
	return null;
}

/** The board's page, open: its read is watched as a mounted page watches it, until `close`. */
function openBoard() {
	let readPanels: ReadPanels | undefined;
	const hold = (held: ReadPanels) => {
		readPanels = held;
	};
	renderToString(
		createElement(
			QueryClientProvider,
			{ client: queryClient },
			createElement(Page, { hold }),
		),
	);
	const query = queryClient.getQueryCache().find({ queryKey: key });
	if (!query) throw new Error("the board has no read");
	const observer = new QueryObserver(queryClient, {
		...query.options,
		queryKey: key,
	});
	return {
		close: observer.subscribe(() => undefined),
		readPanels: readPanels as unknown as ReadPanels,
	};
}

describe("a board closed and opened again", () => {
	let fullReads = 0;
	/** Lets the engine answer the follow-up's read of one panel. */
	let answerPanel: () => void = () => undefined;

	beforeEach(() => {
		vi.useFakeTimers();
		fullReads = 0;
		vi.stubGlobal("fetch", async (input: Request) => {
			const panels = new URL(input.url).searchParams.getAll("panel");
			if (panels.length) {
				await new Promise<void>((resolve) => {
					answerPanel = resolve;
				});
				return Response.json(answer(panels));
			}
			fullReads += 1;
			return Response.json(answer(["table", "map"]));
		});
	});

	afterEach(() => {
		queryClient.clear();
		vi.useRealTimers();
		vi.unstubAllGlobals();
	});

	it("reads every panel again", async () => {
		const first = openBoard();
		await settle();
		expect(fullReads).toBe(1);
		first.close();
		await settle();

		const again = openBoard();
		await settle();
		expect(fullReads).toBe(2);
		expect(shown()).toEqual(["table", "map"]);
		again.close();
	});

	it("reads every panel again after a panel's read landed while it was closed", async () => {
		const first = openBoard();
		await settle();
		const followUp = first.readPanels.mutateAsync({
			board: "b1",
			world: "default",
			panels: ["map"],
		});
		await settle();
		first.close();
		await settle();
		answerPanel();
		await followUp;
		expect(shown()).toBeUndefined();

		const again = openBoard();
		await settle();
		expect(fullReads).toBe(2);
		expect(shown()).toEqual(["table", "map"]);
		again.close();
	});
});
