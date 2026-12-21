import { describe, expect, it } from "vitest";
import { turnEvents } from "./stream";

/** A response carrying `frames` as the engine's server-sent events. */
const stream = (...frames: string[]) =>
	new Response(frames.map((f) => `${f}\n\n`).join(""));

async function read(response: Response) {
	const seen: string[] = [];
	for await (const e of turnEvents(response)) seen.push(e.event);
	return seen;
}

describe("turnEvents", () => {
	it("yields a turn's events through its done", async () => {
		const done = stream(
			'event: step\ndata: {"name":"read_global_model"}',
			'event: done\ndata: {"n":1,"state":"answered"}',
		);

		expect(await read(done)).toEqual(["step", "done"]);
	});

	it("fails a stream that ends without done or error, rather than leaving the turn running", async () => {
		const cut = stream('event: step\ndata: {"name":"read_global_model"}');

		await expect(read(cut)).rejects.toThrow("The answer stopped arriving.");
	});
});
