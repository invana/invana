/**
 * The World dialog's fourth tab, **Neighbourhood**: a World may grow from a
 * node — a seed type and the condition its seeds hold, how many hops (1 to 5 one
 * way, 1 or 2 both ways), which way, and the edge types a step may take. The
 * engine counts the seeds and the members of the draft; more than 5,000 members
 * is too large, and the dialog will not save it.
 */
import {
	Checkbox,
	ConditionBuilder,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	Switch,
} from "@invana/forms";
import { SegmentedControl, StatusDot } from "@invana/ui";
import { count } from "@/app/PageTitle";
import { conditionProperties } from "./conditions";
import type { WorldPreview } from "./queries";
import { FieldLine } from "./WorldModelsTab";
import type { Draft, Neighbourhood, ShownType } from "./worldDraft";

const HOPS = { out: 5, in: 5, both: 2 } as const;
const CAP = "5,000";

export function WorldNeighbourhoodTab({
	draft,
	update,
	shown,
	edgeTotals,
	preview,
}: {
	draft: Draft;
	update: (patch: Partial<Draft>) => void;
	shown: ShownType[];
	/** Per edge type, `Model.edge`, how many edges the Graph holds. */
	edgeTotals: Record<string, number>;
	preview: WorldPreview | undefined;
}) {
	const seeds = shown.filter(
		(t) => t.kind === "node" && !("abstract" in t.shape && t.shape.abstract),
	);
	const edges = shown.filter((t) => t.kind === "edge");
	const n = draft.neighbourhood;
	const set = (patch: Partial<Neighbourhood>) =>
		n && update({ neighbourhood: { ...n, ...patch } });
	const grow = (on: boolean) =>
		update({
			neighbourhood:
				on && seeds[0]
					? {
							seed: { type: `${seeds[0].model}.${seeds[0].name}` },
							hops: 1,
							direction: "both",
							via: edges[0] ? [`${edges[0].model}.${edges[0].name}`] : [],
						}
					: null,
		});
	const seed = seeds.find((t) => `${t.model}.${t.name}` === n?.seed.type);

	return (
		<div className="flex flex-col gap-3.5">
			<div className="flex items-center gap-2.5">
				<Switch
					id="grow"
					checked={n !== null}
					disabled={seeds.length === 0}
					onCheckedChange={grow}
				/>
				<Label htmlFor="grow" className="font-semibold">
					Grow from a node
				</Label>
				<span className="text-muted-foreground text-sm">
					{seeds.length
						? "the World holds the seed and what lies within a few hops of it"
						: "pick the models this World sees first"}
				</span>
			</div>
			{n && (
				<>
					<FieldLine label="Seed">
						<Select
							value={n.seed.type}
							onValueChange={(type) => set({ seed: { type } })}
						>
							<SelectTrigger
								triggerSize="sm"
								aria-label="Seed type"
								className="w-56"
							>
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								{seeds.map((t) => (
									<SelectItem
										key={`${t.model}.${t.name}`}
										value={`${t.model}.${t.name}`}
									>
										{t.model} · {t.name}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						{seed && (
							<ConditionBuilder
								label="seed conditions"
								properties={conditionProperties(seed.shape.properties)}
								value={n.seed.where ?? null}
								onChange={(where) =>
									set({ seed: { type: n.seed.type, where } })
								}
							/>
						)}
						<span className="text-muted-foreground text-sm">
							With no condition, every {seed?.name ?? "node"} is a seed.
						</span>
					</FieldLine>
					<FieldLine label="Hops">
						<div className="flex items-center gap-2">
							<SegmentedControl
								size="sm"
								className="shrink-0"
								aria-label="Hops"
								value={String(n.hops)}
								onValueChange={(hops) => set({ hops: Number(hops) })}
								options={[1, 2, 3, 4, 5].map((h) => ({
									value: String(h),
									label: String(h),
									disabled: h > HOPS[n.direction],
								}))}
							/>
							<span className="text-muted-foreground text-sm">
								up to 5 one way (Out or In); up to 2 for Both, where each hop
								fans out to every neighbour
							</span>
						</div>
					</FieldLine>
					<FieldLine label="Direction">
						<div className="flex items-center gap-2">
							<SegmentedControl
								size="sm"
								className="shrink-0"
								aria-label="Direction"
								value={n.direction}
								onValueChange={(direction) => {
									const way = direction as Neighbourhood["direction"];
									set({ direction: way, hops: Math.min(n.hops, HOPS[way]) });
								}}
								options={[
									{ value: "out", label: "Out" },
									{ value: "in", label: "In" },
									{ value: "both", label: "Both" },
								]}
							/>
							<span className="text-muted-foreground text-sm">
								Out: what it reaches · In: what reaches it
							</span>
						</div>
					</FieldLine>
					<FieldLine label="Through">
						{edges.map((t) => {
							const name = `${t.model}.${t.name}`;
							const id = `through-${name}`;
							const on = n.via.includes(name);
							const ends =
								"source" in t.shape
									? `${t.shape.source} → ${t.shape.target}`
									: "";
							return (
								<div key={name} className="flex items-center gap-2 py-1">
									<Checkbox
										id={id}
										checked={on}
										onCheckedChange={(checked) =>
											set({
												via:
													checked === true
														? [...n.via, name]
														: n.via.filter((v) => v !== name),
											})
										}
									/>
									<Label htmlFor={id} className="font-semibold">
										{t.name}
									</Label>
									<span className="text-muted-foreground text-sm">
										{ends}
										{name in edgeTotals &&
											` · ${edgeTotals[name].toLocaleString()}`}
									</span>
								</div>
							);
						})}
						<span className="text-muted-foreground text-sm">
							At least one. Only these edge types connect members, and only
							edges between members are in the World.
						</span>
					</FieldLine>
					<section
						aria-label="Members"
						aria-live="polite"
						className="flex flex-col gap-2 rounded-control border bg-background px-3.5 py-3"
					>
						{preview?.too_large ? (
							<div role="alert" className="flex items-center gap-2.5">
								<StatusDot tone="warning" size="xs" />
								<span>
									<span className="font-semibold text-warning">
										More than {CAP} members
									</span>{" "}
									<span className="text-muted-foreground">
										· every read would be refused (world.too_large). Take fewer
										hops, one direction or fewer edge types.
									</span>
								</span>
							</div>
						) : preview?.seeds === 0 ? (
							<div className="flex items-center gap-2.5">
								<StatusDot tone="muted" size="xs" />
								<span>
									<span className="font-semibold">0 seeds</span>{" "}
									<span className="text-muted-foreground text-sm">
										· no {seed?.name ?? "node"} holds the seed's conditions, so
										this World would see nothing. You can still save it.
									</span>
								</span>
							</div>
						) : preview?.members != null ? (
							<div className="flex items-center gap-2.5">
								<StatusDot tone="success" size="xs" />
								<span>
									<span className="font-semibold">
										{count(preview.members, "member")}
									</span>{" "}
									<span className="text-muted-foreground text-sm">
										· {count(preview.seeds ?? 0, "seed")} · the cap is {CAP}{" "}
										members
									</span>
								</span>
							</div>
						) : (
							<span className="text-muted-foreground text-sm">Counting…</span>
						)}
					</section>
				</>
			)}
		</div>
	);
}
