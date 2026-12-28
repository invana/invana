import { describe, expect, it } from "vitest";
import type { Policy } from "@/agents/queries";
import type { Gain } from "./queries";
import {
	type Change,
	changesSince,
	gainsNothing,
	gainWords,
	heldWords,
	marks,
	notGained,
	places,
	raisedCap,
	reachWords,
	warning,
} from "./raising";

const SHEETS = "cases/**/sheet.pdf";

const cap: Policy = {
	id: "cap",
	name: "Cloud safe",
	note: "",
	builtin: false,
	version: 3,
	models: [{ graph: "g", model: "Case", default_level: "metadata_only" }],
	fields: [{ graph: "g", target: "Case.File.text", level: "masked" }],
	records: [],
	paths: [
		{ connection_id: "store", path: SHEETS, access: "none" },
		{ connection_id: "store", path: "cases/sealed/**", access: "none" },
	],
	tools: [],
	attached: ["cloud", "chat", "search"].map((name) => ({
		kind: "cap",
		agent_id: null,
		connection_id: name,
		name,
		destination_kind: name === "cloud" ? "llm" : "mcp",
		private: false,
	})),
	graphs: ["g"],
	changed_by: null,
	updated_at: "2026-01-01T00:00:00Z",
};

const path = (more: Partial<Gain["paths"][number]> = {}) => ({
	connection_id: "store",
	path: SHEETS,
	job_path: SHEETS,
	part: false,
	files: 318,
	more_files: false,
	...more,
});

const gain = (agent: string, to: string, more: Partial<Gain> = {}): Gain => ({
	agent_id: agent,
	agent,
	destination_id: to,
	destination: to,
	kind: to === "cloud" || to === "home" ? "llm" : "mcp",
	private: to === "home",
	sends: "always",
	by_job: false,
	fields: [],
	more_fields: 0,
	paths: [],
	tools: [],
	held: [],
	more_held: 0,
	...more,
});

const other = { checked: false };

describe("the cap with a raise in place", () => {
	const change: Change = {
		fields: [
			{
				graph: "g",
				target: "Case.File.text",
				was: "masked",
				level: "readable",
			},
			{
				graph: "g",
				target: "Billing.Invoice.payer",
				was: "hidden",
				level: "masked",
			},
		],
		paths: [{ connection_id: "store", path: SHEETS }],
		closed: [{ connection_id: "store", path: "cases/sealed/**" }],
		kept: [],
		blocked: [],
	};

	it("changes only what is raised; a model it did not cover comes in Hidden, and another None stays", () => {
		const body = raisedCap(cap, change);
		expect(body.models).toEqual([
			...cap.models,
			{ graph: "g", model: "Billing", default_level: "hidden" },
		]);
		expect(body.fields).toEqual([
			{ graph: "g", target: "Case.File.text", level: "readable" },
			{ graph: "g", target: "Billing.Invoice.payer", level: "masked" },
		]);
		expect(body.paths).toEqual([
			{ connection_id: "store", path: "cases/sealed/**", access: "none" },
			{ connection_id: "store", path: SHEETS, access: "read" },
		]);
		expect(cap.models).toHaveLength(1);
	});

	it("saves each field kept shut as a Hidden row of its own", () => {
		const target = "Billing.Invoice.number";
		const body = raisedCap(cap, {
			...change,
			kept: [{ graph: "g", target, level: "hidden" }],
		});
		expect(body.fields).toContainEqual({ graph: "g", target, level: "hidden" });
	});
});

describe("what an agent gains", () => {
	it("says why it gains a path: what it needs, a wider job, or a job that reads part of it", () => {
		const wide = path({ job_path: "cases/**" });
		const part = path({ job_path: "cases/2026/**", part: true, files: 84 });
		expect(
			gainWords(gain("a", "cloud", { paths: [path()] }), { checked: true }),
		).toBe("318 files: what it needs");
		expect(gainWords(gain("a", "cloud", { paths: [wide] }), other)).toBe(
			"318 files: its job reads cases/**, so it gains them too",
		);
		expect(gainWords(gain("a", "cloud", { paths: [part] }), other)).toBe(
			"84 files: its job reads only cases/2026/**",
		);
		expect(
			gainWords(gain("a", "home", { paths: [path()], by_job: true }), other),
		).toBe("318 files, through its job");
	});

	it("at an MCP server, says it is its tool calls after a read", () => {
		expect(gainWords(gain("a", "chat", { paths: [path()] }), other)).toBe(
			"tool calls after reading one of 318 files",
		);
	});

	it("never reads a failed or partial count as nothing", () => {
		const say = (more: Partial<Gain["paths"][number]>, to = "cloud") =>
			gainWords(gain("a", to, { paths: [path(more)] }), { checked: true });
		expect(say({ files: null })).toBe("files, not counted: what it needs");
		expect(say({ files: null }, "chat")).toBe(
			"tool calls after reading a file, not counted",
		);
		expect(say({ more_files: true })).toBe("at least 318 files: what it needs");
		expect(say({ files: 0, more_files: true })).toBe(
			"none among the files listed, but there may be more: what it needs",
		);
		expect(say({ files: 0 })).toBe("0 files: what it needs");
	});

	it("names each field at its level, and a whole model by its count", () => {
		const f = (target: string, level: "readable" | "masked") => ({
			graph: "g",
			target,
			level,
		});
		const one = gain("a", "cloud", {
			fields: [f("Case.File.text", "readable")],
			paths: [path()],
		});
		expect(gainWords(one, { checked: true })).toBe(
			"File.text Readable and 318 files: what it needs",
		);
		const model = gain("a", "cloud", {
			fields: [
				f("Billing.Invoice.number", "readable"),
				f("Billing.Invoice.amount", "readable"),
				f("Billing.Invoice.payer", "masked"),
			],
		});
		expect(gainWords(model, { checked: true })).toBe(
			"3 fields of Billing, Invoice.payer Masked: what it needs",
		);
	});
});

describe("why an agent gains nothing, or not all of it", () => {
	const text = {
		target: "Case.File.text",
		by: "job" as const,
		policy: "Job",
		level: "hidden" as const,
	};
	const files = {
		target: null,
		by: "job" as const,
		policy: "Job",
		level: "none" as const,
	};

	it("names its job, the destination's cap, or that it has no job", () => {
		const say = (held: Gain["held"], to = "chat") =>
			heldWords(gain("a", to, { held }));
		expect(say([files, text])).toBe(
			"its job reads no files, and keeps File.text Hidden",
		);
		expect(say([{ ...text, target: "Billing" }])).toBe(
			"its job gives no field of Billing",
		);
		expect(
			say([{ ...files, by: "cap", policy: "Metadata only" }], "home"),
		).toBe("Metadata only, the cap of home, sends no files");
		expect(
			say([{ target: null, by: "no_job", policy: null, level: null }]),
		).toBe("it has no job, so it sees nothing");
	});

	it("beside a gain, says what is not gained", () => {
		const g = gain("a", "cloud", {
			paths: [path()],
			held: [{ ...text, level: "metadata_only" }],
		});
		expect(notGained(g)).toEqual([
			"not File.text: its job keeps it Metadata only",
		]);
		expect(notGained(gain("a", "cloud", { held: [text] }))).toEqual([]);
	});
});

describe("the list", () => {
	it("has every destination the cap is on, the agent checked first, then where it is only a job", () => {
		const rows = [
			gain("assistant", "cloud", { paths: [path()] }),
			gain("clerk", "home", { by_job: true }),
			gain("summariser", "cloud", { paths: [path()] }),
		];
		expect(
			places(cap, rows, "summariser").map((p) => [
				p.name,
				p.rows.map((g) => g.agent),
			]),
		).toEqual([
			["cloud", ["summariser", "assistant"]],
			["chat", []],
			["search", []],
			["home", ["clerk"]],
		]);
	});

	it("marks a fallback, an earlier conversation and a job, and nothing when it always sends", () => {
		expect(marks(gain("a", "cloud"), "Cloud safe")).toEqual([]);
		expect(
			marks(gain("a", "cloud", { sends: "earlier" }), "Cloud safe", "home"),
		).toEqual(["only in conversations started before it moved to home"]);
		expect(
			marks(
				gain("a", "home", { sends: "fallback", by_job: true }),
				"Cloud safe",
			),
		).toEqual(["Cloud safe is its job", "only falls back there"]);
	});

	it("says one raise reaches every destination, and the agent whose job it is", () => {
		expect(reachWords(cap)).toBe(
			"Cloud safe caps cloud, chat and search. Raising it raises it for all three.",
		);
		const both: Policy = {
			...cap,
			attached: [
				...cap.attached,
				{ kind: "job", agent_id: "clerk", name: "clerk" },
			],
		};
		expect(reachWords(both)).toBe(
			"Cloud safe caps cloud, chat and search. It is also the job of clerk. Raising it raises it for all three, and for clerk wherever it sends.",
		);
	});

	it("warns of the other agents at Cloud, never of the one checked or of a Private place", () => {
		const rows = [
			gain("summariser", "cloud", { paths: [path()] }),
			gain("assistant", "cloud", { paths: [path()] }),
			gain("assistant", "chat", { paths: [path()] }),
			gain("assistant", "search", { paths: [path()] }),
			gain("clerk", "home", { paths: [path()], by_job: true }),
		];
		expect(warning(rows, "summariser")?.words).toBe(
			"assistant would start sending these files to cloud, and could call chat and search after reading one, and a call may carry it. All three are Cloud.",
		);
		expect(warning(rows.slice(0, 1), "summariser")).toBeNull();
	});
});

describe("what changed since the list was shown", () => {
	const old = [
		gain("assistant", "cloud", { paths: [path({ job_path: "cases/**" })] }),
		gain("reminder", "chat"),
	];

	it("marks an agent that now sends there, and names one that no longer gains", () => {
		const joined = gain("digest", "cloud", { paths: [path({ part: true })] });
		const now = [gain("assistant", "cloud"), gain("reminder", "chat"), joined];
		const { fresh, words } = changesSince(old, now);
		expect([...fresh]).toEqual(["digest cloud"]);
		expect(words).toEqual([
			"digest now sends to cloud too.",
			"assistant no longer gains at cloud.",
		]);
	});

	it("does not call another file count a change", () => {
		const now = old.map((g) => ({
			...g,
			paths: g.paths.map((p) => ({ ...p, files: 319 })),
		}));
		expect(changesSince(old, now).words).toEqual([]);
		expect(now.map(gainsNothing)).toEqual([false, true]);
	});
});
