import {
	QueryClient,
	QueryClientProvider,
	QueryObserver,
} from "@tanstack/react-query";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { queryClient } from "@/app/query";
import { connection } from "@/app/session";
import {
	type BoardOut,
	type BoardRead,
	boardKeys,
	useBoardReads,
	useReadPanels,
} from "./queries";
import { toKitBoard } from "./toKit";

type ReadPanels = ReturnType<typeof useReadPanels>;

function Page({ hold }: { hold: (readPanels: ReadPanels) => void }) {
	hold(useReadPanels("g"));
	return null;
}

/** `useReadPanels` as the page holds it, on `client`. */
function readPanelsOn(client: QueryClient) {
	let held: ReadPanels | undefined;
	const hold = (readPanels: ReadPanels) => {
		held = readPanels;
	};
	renderToString(
		createElement(
			QueryClientProvider,
			{ client },
			createElement(Page, { hold }),
		),
	);
	return held as ReadPanels;
}

const at = "2026-12-16T10:00:00Z";
const world = { id: null, name: "default" };
const panel = (id: string) => ({
	panel: id,
	status: "ok",
	world,
	read_at: at,
	took_ms: 1,
	nodes: [],
	edges: [],
	rows: [],
});
const read = (ids: string[], basemap: string | null) =>
	({
		board: "b1",
		world,
		read_at: at,
		stale_at: at,
		panels: ids.map(panel),
		map_basemap: basemap,
	}) as unknown as BoardRead;

function Reads({ boards }: { boards: string[] }) {
	useBoardReads("g", boards, "default");
	return null;
}

/** The open boards' reads as the page holds them: on the app's client, each watched as a mounted page watches it. */
function openBoards(boards: string[]) {
	renderToString(
		createElement(
			QueryClientProvider,
			{ client: queryClient },
			createElement(Reads, { boards }),
		),
	);
	return boards.map((board) => {
		const query = queryClient
			.getQueryCache()
			.find({ queryKey: boardKeys.read("g", board, "default") });
		if (!query) throw new Error(`no read for ${board}`);
		const observer = new QueryObserver(queryClient, {
			...query.options,
			queryKey: query.queryKey,
		});
		return { observer, close: observer.subscribe(() => undefined) };
	});
}

describe("open boards after an outage", () => {
	afterEach(() => {
		queryClient.clear();
		vi.useRealTimers();
		vi.unstubAllGlobals();
	});

	it("are not read again when the engine answers, until Refresh", async () => {
		vi.useFakeTimers();
		let up = true;
		const reads: string[] = [];
		vi.stubGlobal("fetch", async (input: Request | string) => {
			if (!up) throw new TypeError("Failed to fetch");
			const url = typeof input === "string" ? input : input.url;
			const board = url.match(/\/boards\/([^/]+)\/read/)?.[1];
			if (board) reads.push(board);
			return Response.json(read(["table"], null));
		});
		const open = openBoards(["b1", "b2"]);
		await vi.advanceTimersByTimeAsync(100);
		expect(reads.sort()).toEqual(["b1", "b2"]);

		up = false;
		connection.report();
		await vi.advanceTimersByTimeAsync(2_000);
		expect(connection.get().outage).toBe("engine");
		up = true;
		connection.tryNow();
		await vi.advanceTimersByTimeAsync(100);
		expect(connection.get().outage).toBeNull();
		expect(reads).toHaveLength(2);

		// Refresh still reads.
		void open[0]?.observer.refetch();
		await vi.advanceTimersByTimeAsync(100);
		expect(reads.slice(2)).toEqual(["b1"]);
		for (const board of open) board.close();
	});
});

describe("a map added to an open board", () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it("is drawn with the operator's setting of no map service, without a refresh", async () => {
		// The engine's answer for the added panel alone; the board had no map when it was first read.
		vi.stubGlobal("fetch", async () => Response.json(read(["map"], "none")));
		const client = new QueryClient();
		const key = boardKeys.read("g", "b1", "default");
		client.setQueryData(key, read(["table"], null));

		await readPanelsOn(client).mutateAsync({
			board: "b1",
			world: "default",
			panels: ["map"],
		});

		const folded = client.getQueryData<BoardRead>(key);
		expect(folded?.panels.map((p) => p.panel)).toEqual(["table", "map"]);

		const board = {
			id: "b1",
			title: "Hubs",
			world,
			spec: {
				rows: [
					{ panels: [{ id: "table", kind: "table" }] },
					{ panels: [{ id: "map", kind: "map" }] },
				],
			},
		} as unknown as BoardOut;
		const drawn = toKitBoard(board, {
			read: folded,
			reading: false,
			now: 0,
			keys: new Map(),
			colourOf: () => undefined,
			marks: {},
		});
		const map = drawn.rows[1]?.panels[0] as { options: object };
		const { options } = map;
		expect(options).toMatchObject({ basemap: "none" });
		expect(options).not.toHaveProperty("styleUrl");
	});
});
