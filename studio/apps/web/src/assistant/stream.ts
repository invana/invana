/**
 * A turn's server-sent events read off its response: the assistant's turns and an agent's runs alike. Pure, with no
 * session or client of its own, so the reading is tested on its own.
 */
import type { TurnEvent } from "./queries";

/**
 * A turn's events off its response, as they arrive: an assistant turn's and an agent's run alike. The engine ends
 * every stream with `done` or `error`; one that ends without either (a proxy, a dropped connection) throws, so the
 * turn fails in place rather than staying `running`.
 */
export async function* turnEvents(
	response: Response,
): AsyncGenerator<TurnEvent> {
	if (!response.body) throw new Error("The answer stopped arriving.");
	const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
	let buffer = "";
	let ended = false;
	for (;;) {
		const { value, done } = await reader.read();
		if (done) break;
		buffer += value;
		let end = buffer.indexOf("\n\n");
		while (end >= 0) {
			const event = parse(buffer.slice(0, end));
			buffer = buffer.slice(end + 2);
			if (event) {
				ended ||= event.event === "done" || event.event === "error";
				yield event;
			}
			end = buffer.indexOf("\n\n");
		}
	}
	if (!ended) throw new Error("The answer stopped arriving.");
}

/** One `event: …` / `data: …` frame. */
function parse(frame: string): TurnEvent | undefined {
	let name = "";
	let data = "";
	for (const line of frame.split("\n")) {
		if (line.startsWith("event: ")) name = line.slice(7);
		else if (line.startsWith("data: ")) data += line.slice(6);
	}
	if (!name || !data) return undefined;
	return { event: name, data: JSON.parse(data) } as TurnEvent;
}
