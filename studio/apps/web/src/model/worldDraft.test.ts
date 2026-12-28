import { describe, expect, it } from "vitest";
import type { WorldSummary } from "./queries";
import { changesOf, draftOf, previewOf } from "./worldDraft";

/** A World whose time field names a property a publish removed. */
const world = {
	name: "narrow",
	description: "",
	models: ["Places"],
	hidden: [],
	fields: [
		{
			model: "Places",
			type: "Port",
			field: "time",
			property: "opened",
			ok: false,
		},
	],
	window_from: null,
	window_to: "1947-12-31T23:59:59Z",
	bbox: [1, 2, 3, 4],
	regions: [],
	include_missing: false,
	conditions: {},
	neighbourhood: null,
} as unknown as WorldSummary;

describe("changesOf", () => {
	it("leaves out what was not changed, so a gone filter stays", () => {
		const draft = { ...draftOf(world), description: "renamed" };
		expect(changesOf(world, draft)).toEqual({ description: "renamed" });
	});

	it("sends a changed part whole, a cleared box included", () => {
		const draft = draftOf(world);
		draft.box = { south: "", west: "", north: "", east: "" };
		draft.fields = [
			{ model: "Places", type: "Port", field: "region", property: "zone" },
		];
		expect(changesOf(world, draft)).toEqual({
			fields: draft.fields,
			set_bbox: true,
			bbox: null,
		});
	});
});

describe("previewOf", () => {
	const zone = { property: "zone", op: "eq", value: "eu" };
	const stored = {
		...world,
		conditions: { "Places.Port": zone, "Places.Hub": zone },
	} as unknown as WorldSummary;

	it("leaves a gone condition out of the count, and keeps it in the draft", () => {
		const draft = draftOf(stored);
		const counted = previewOf(draft, stored, ["Places.Port.zone"]);
		expect(Object.keys(counted.conditions ?? {})).toEqual(["Places.Hub"]);
		expect(changesOf(stored, draft)).toEqual({});
	});

	it("counts a condition the person changed, so the engine says what is wrong", () => {
		const draft = draftOf(stored);
		draft.conditions = { "Places.Port": { ...zone, value: "us" } } as never;
		const counted = previewOf(draft, stored, ["Places.Port.zone"]);
		expect(Object.keys(counted.conditions ?? {})).toEqual(["Places.Port"]);
	});
});
