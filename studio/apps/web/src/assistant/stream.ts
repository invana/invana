/**
 * A turn's server-sent events read off its response: the assistant's turns and an agent's runs alike. Pure, with no
 * session or client of its own, so the reading is tested on its own.
 */
import { NoAnswerError } from "@invana-studio/api-client";
import type { TurnEvent } from "./queries";

/**
 * A turn's events off its response, as they arrive: an assistant turn's and an agent's run alike. The engine ends
 * every stream with `done` or `error`; one that breaks off or ends without either (the engine gone, a proxy) is an
 * answer that stopped arriving: it throws `NoAnswerError` and tells `onNoAnswer`, so the turn fails in place and
 * the engine's health is asked, as for any call with no answer.
 */
export async function* turnEvents(
	response: Response,
	onNoAnswer?: () => void,
): AsyncGenerator<TurnEvent> {
	const stopped = (cause?: unknown) => {
		onNoAnswer?.();
		return new NoAnswerError(
			cause ?? new Error(STOPPED),
			response.headers.get("X-Request-ID"),
		);
	};
	if (!response.body) throw stopped();
	const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
	let buffer = "";
	let ended = false;
	for (;;) {
		let read: ReadableStreamReadResult<string>;
		try {
			read = await reader.read();
		} catch (error) {
			throw stopped(error);
		}
		const { value, done } = read;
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
	if (!ended) throw stopped();
}

/** What a turn whose answer stopped arriving says first. */
export const STOPPED = "The answer stopped arriving.";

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
