/**
 * A type's History tab: every edit to it across the model's versions, newest
 * first, by lineage key so a rename keeps its history. Each row names its
 * version (a draft says so), when it was made, who made it, what changed and
 * what it was and became. The engine returns the rows; this words them.
 */
import {
	Avatar,
	AvatarFallback,
	Badge,
	EmptyState,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { ago } from "@/app/ago";
import { ErrorAlert, Loading } from "@/app/states";
import { when } from "./Health";
import { describeChange, Who } from "./history";
import { type DraftChange, useTypeHistory } from "./queries";

type Fields = Record<string, unknown>;

/** A value as a reader says it: a constraint as `≥ 1900-01-01` or `one of a, b`, else its text; `—` when empty. */
function show(key: string, v: unknown): string {
	if (v == null || v === "") return "—";
	if (key === "constraint" && typeof v === "object") {
		const c = v as { min?: unknown; max?: unknown; values?: unknown };
		const parts = [
			c.min != null && `≥ ${c.min}`,
			c.max != null && `≤ ${c.max}`,
			Array.isArray(c.values) &&
				c.values.length > 0 &&
				`one of ${c.values.join(", ")}`,
		].filter(Boolean);
		return parts.join(" · ") || "—";
	}
	return typeof v === "object" ? JSON.stringify(v) : String(v);
}

/** What an edit changed, as `index none` / `constraint ≥ 1900-01-01` per changed field. */
function was(c: DraftChange): { was: string; became: string } {
	const before = (c.before ?? {}) as Fields;
	const after = (c.after ?? {}) as Fields;
	if (c.kind === "property" && c.op !== "change")
		return {
			was: c.before ? show("range", before.range ?? "string") : "—",
			became: c.after ? show("range", after.range ?? "string") : "—",
		};
	if (c.op === "add" || c.op === "remove") return { was: "—", became: "—" };
	const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])]
		.filter((k) => k !== "properties" && k !== "key")
		.filter((k) => JSON.stringify(before[k]) !== JSON.stringify(after[k]));
	const words = (of: Fields) =>
		keys.map((k) => `${k} ${show(k, of[k])}`).join(" · ") || "—";
	return { was: words(before), became: words(after) };
}

export function TypeHistory({
	graph,
	model,
	typeKey,
}: {
	graph: string;
	model: string;
	typeKey: string;
}) {
	const history = useTypeHistory(graph, model, typeKey);
	if (history.isPending) return <Loading />;
	if (history.isError)
		return (
			<ErrorAlert
				error={history.error}
				onRetry={() => void history.refetch()}
			/>
		);
	if (history.data.length === 0)
		return (
			<EmptyState
				title="No edits recorded"
				description="Edits made to this type in a draft show here, with who made them."
			/>
		);
	return (
		<>
			<div className="overflow-x-auto">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Version</TableHead>
							<TableHead>When</TableHead>
							<TableHead>Who</TableHead>
							<TableHead>Change</TableHead>
							<TableHead>Was</TableHead>
							<TableHead>Became</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{history.data.map((c) => {
							const words = describeChange(c);
							const delta = was(c);
							return (
								<TableRow key={c.id}>
									<TableCell>
										<Badge
											tone={c.version_state === "draft" ? "warning" : "success"}
										>
											v{c.version}
											{c.version_state === "draft" ? " draft" : ""}
										</Badge>
									</TableCell>
									<TableCell className="text-muted-foreground text-sm">
										{ago(c.created_at)}
										{c.published_at &&
											` · v${c.version} published ${when(c.published_at)}`}
									</TableCell>
									<TableCell>
										<span className="inline-flex items-center gap-2">
											<Avatar size="xs">
												<AvatarFallback className="font-semibold">
													{(c.actor ?? "?").trim().charAt(0).toUpperCase() ||
														"?"}
												</AvatarFallback>
											</Avatar>
											<Who
												name={c.actor}
												apiKey={c.actor_kind === "api_key"}
												assistant={c.proposal_id != null}
											/>
										</span>
									</TableCell>
									<TableCell>{words.what}</TableCell>
									<TableCell className="text-muted-foreground">
										{delta.was}
									</TableCell>
									<TableCell>{delta.became}</TableCell>
								</TableRow>
							);
						})}
					</TableBody>
				</Table>
			</div>
			<p className="text-muted-foreground text-sm">
				Every edit to this type across its versions, by lineage key, so a rename
				keeps its history. A status or a tag is a draft change, published like
				any other.
			</p>
		</>
	);
}
