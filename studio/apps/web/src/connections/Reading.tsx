/** What a tab shows while its read is in flight, or the engine's error when it failed; never empty. */
import { ErrorAlert, Loading } from "@/app/states";

export function Reading({ error }: { error?: unknown }) {
	return error ? <ErrorAlert error={error} /> : <Loading />;
}
