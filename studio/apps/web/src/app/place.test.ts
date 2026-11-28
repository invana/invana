import { describe, expect, it } from "vitest";
import { type Place, type PlaceIn, placeFromPath, placePath } from "./place";

const BOARD = "7f1c2a9e-0000-4000-8000-000000000001";
const LOAD = "7f1c2a9e-0000-4000-8000-000000000002";
const TYPE = { key: "7f1c2a9e-0000-4000-8000-000000000003", name: "airport" };
const DEFAULT = { id: null, name: "default" };

function place(over: Partial<Place>): Place {
	return {
		area: "model",
		section: "global_model",
		board: null,
		model: null,
		type: null,
		record: null,
		load: null,
		world: DEFAULT,
		label: "",
		visited_at: "2026-11-26T10:00:00Z",
		since: null,
		...over,
	};
}

/** Each section: the engine's place, its path, and the place Studio puts back. */
const CASES: [Place, string, PlaceIn][] = [
	[
		place({ area: "explore", section: "explore" }),
		"/g/airways/explore",
		{ area: "explore", section: "explore" },
	],
	[
		place({ area: "explore", section: "board", board: BOARD }),
		`/g/airways/explore/boards/${BOARD}`,
		{ area: "explore", section: "board", board: BOARD },
	],
	[
		place({ section: "global_model" }),
		"/g/airways/model",
		{ area: "model", section: "global_model" },
	],
	[
		place({ section: "database" }),
		"/g/airways/model/database",
		{ area: "model", section: "database" },
	],
	[
		place({ section: "usage" }),
		"/g/airways/model/usage",
		{ area: "model", section: "usage" },
	],
	[
		place({ section: "performance" }),
		"/g/airways/model/performance",
		{ area: "model", section: "performance" },
	],
	[
		place({ section: "guardrails" }),
		"/g/airways/model/guardrails",
		{ area: "model", section: "guardrails" },
	],
	[
		place({ section: "model", model: "AirRoutes" }),
		"/g/airways/model/models/AirRoutes",
		{ area: "model", section: "model", model: "AirRoutes" },
	],
	[
		place({ section: "type", model: "AirRoutes", type: TYPE }),
		`/g/airways/model/models/AirRoutes/types/${TYPE.key}`,
		{ area: "model", section: "type", model: "AirRoutes", type: TYPE.key },
	],
	[
		place({ section: "records" }),
		"/g/airways/model/records",
		{ area: "model", section: "records" },
	],
	[
		place({ section: "type_records", model: "AirRoutes", type: TYPE }),
		"/g/airways/model/records/AirRoutes/airport",
		{
			area: "model",
			section: "type_records",
			model: "AirRoutes",
			type: "airport",
		},
	],
	[
		place({
			section: "record",
			model: "AirRoutes",
			type: TYPE,
			record: "LH R/1",
		}),
		"/g/airways/model/records/AirRoutes/airport/LH%20R%2F1",
		{
			area: "model",
			section: "record",
			model: "AirRoutes",
			type: "airport",
			record: "LH R/1",
		},
	],
	[
		place({ section: "loads" }),
		"/g/airways/model/loads",
		{ area: "model", section: "loads" },
	],
	[
		place({ section: "load", load: LOAD }),
		`/g/airways/model/loads/${LOAD}`,
		{ area: "model", section: "load", load: LOAD },
	],
	[
		place({ section: "world", world: { id: "w1", name: "EU" } }),
		"/g/airways/model/worlds/EU",
		{ area: "model", section: "world", world: "EU" },
	],
];

describe("place ↔ route", () => {
	it.each(CASES)("round-trips %#", (from, path, back) => {
		expect(placePath("airways", from)).toBe(path);
		expect(placeFromPath(path)).toEqual({ graph: "airways", place: back });
	});

	it("keeps the World in use on the way out and in", () => {
		const eu = { id: "w1", name: "EU" };
		const path = placePath(
			"airways",
			place({ section: "guardrails", world: eu }),
		);
		expect(path).toBe("/g/airways/model/guardrails?world=EU");
		expect(placeFromPath("/g/airways/model/guardrails", "EU")?.place).toEqual({
			area: "model",
			section: "guardrails",
			world: "EU",
		});
	});

	it("opens Explore when there is no place", () => {
		expect(placePath("airways", null)).toBe("/g/airways/explore");
	});

	it("falls back to the section above a missing ref", () => {
		expect(
			placePath("airways", place({ area: "explore", section: "board" })),
		).toBe("/g/airways/explore");
		expect(
			placePath("airways", place({ section: "type", model: "AirRoutes" })),
		).toBe("/g/airways/model/models/AirRoutes");
		expect(placePath("airways", place({ section: "load" }))).toBe(
			"/g/airways/model/loads",
		);
	});

	it("puts nothing outside a Graph's Explore and Model pages", () => {
		expect(placeFromPath("/")).toBeNull();
		expect(placeFromPath("/g/airways")).toBeNull();
		expect(placeFromPath("/g/airways/model/nowhere")).toBeNull();
	});
});
