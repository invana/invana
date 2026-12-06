/**
 * Where sign-in sends a person back: the whole URL `RequireAuth` turned them away from, its query and hash kept,
 * so a link that carries its state in the query (a consent request, a filtered page) survives signing in.
 *
 *   returnTo({ pathname: "/consent", search: "?request=x", hash: "" });   // "/consent?request=x"
 *   returnTo(undefined);                                                  // "/"
 */
import type { Location } from "react-router";

export function returnTo(
	from: Pick<Location, "pathname" | "search" | "hash"> | undefined,
): string {
	return from ? `${from.pathname}${from.search}${from.hash}` : "/";
}
