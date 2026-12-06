/**
 * The four built-in assistants and the routes that pick them: the page the
 * person is on picks which built-in the panel talks to. Explore and Model talk
 * in the open Graph; Access and Agents on none. Anywhere else the panel is off.
 *
 *     builtinOf("/g/airways/model/records/Air/airport");  // "model"
 *     builtinOf("/");                                       // null: the Assistant button is off
 *
 * The route map is exported so a package's pages join it.
 */

export type BuiltinKey = "explore" | "model" | "access" | "agents";

/** Each built-in: its product's name, what it does in a few words, and whether it talks in a Graph. */
export const BUILTINS: Record<
	BuiltinKey,
	{ product: string; does: string; inGraph: boolean }
> = {
	explore: {
		product: "Explore",
		does: "answers on boards and records",
		inGraph: true,
	},
	model: {
		product: "Model",
		does: "reads models, proposes changes",
		inGraph: true,
	},
	access: {
		product: "Access",
		does: "explains who sees what, proposes policies",
		inGraph: false,
	},
	agents: {
		product: "Agents",
		does: "explains runs, proposes agents",
		inGraph: false,
	},
};

/** The routes the panel answers on, first match wins: a Graph's records and data are under Model. */
export const ASSISTANT_ROUTES: { path: RegExp; builtin: BuiltinKey }[] = [
	{ path: /^\/g\/[^/]+\/explore(\/|$)/, builtin: "explore" },
	{ path: /^\/g\/[^/]+\/model(\/|$)/, builtin: "model" },
	{ path: /^\/access(\/|$)/, builtin: "access" },
	{ path: /^\/agents(\/|$)/, builtin: "agents" },
];

/** The built-in the panel talks to on this path; null where the Assistant button is off. */
export function builtinOf(pathname: string): BuiltinKey | null {
	return ASSISTANT_ROUTES.find((r) => r.path.test(pathname))?.builtin ?? null;
}
