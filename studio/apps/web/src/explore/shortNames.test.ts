import { describe, expect, it } from "vitest";
import { shortNames } from "./shortNames";

describe("shortNames", () => {
	it("drops the model the edge type and its far end share", () => {
		expect(shortNames("AirRoutes.route", "AirRoutes.airport")).toEqual({
			name: "route",
			to: "airport",
		});
	});

	it("keeps another model's far end and a stitch's name whole", () => {
		expect(shortNames("SERVED_BY", "Carriers.airline")).toEqual({
			name: "SERVED_BY",
			to: "Carriers.airline",
		});
	});
});
