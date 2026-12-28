/**
 * New World and Edit World, one modal in four tabs:
 *
 * | Tab | Sets |
 * |---|---|
 * | Models and types | name, description, the models it sees and the types it hides (`WorldModelsTab`) |
 * | Time and place | each type's time and region fields, the window, box and regions (`WorldPlaceTab`) |
 * | Conditions | per type, a tree of All and Any groups of filters (`WorldConditionsTab`) |
 * | Neighbourhood | a seed, hops, direction and edge types, and the members (`WorldNeighbourhoodTab`) |
 *
 * Every tab edits one draft; the engine counts it as it settles (records per
 * type, a neighbourhood's seeds and members) and refuses one that does not fit,
 * shown above the footer. Nothing is saved until Save.
 *
 * Where a publish took away something the World filters on (`broken`), a save
 * keeps it unless another filter is chosen for that type, or "Remove the filters
 * that use what is gone" is ticked.
 *
 * Given a `seed` (a node right-clicked in Explore), it opens on Neighbourhood
 * with that node as the seed; given `onSaved`, saving hands over the new name
 * instead of opening the World's page.
 */

import { Checkbox, Label } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogBody,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Tabs,
	TabsContent,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { useState } from "react";
import { useNavigate } from "react-router";
import { count } from "@/app/PageTitle";
import { ProblemAlert } from "@/app/ProblemAlert";
import { useEdgeCounts, useRecordCounts } from "@/graphdata/queries";
import { modelPaths } from "./paths";
import {
	useFieldCandidates,
	useGlobalModel,
	useWorldEdit,
	useWorldPreview,
	type WorldSummary,
} from "./queries";
import { WorldConditionsTab } from "./WorldConditionsTab";
import { WorldModelsTab } from "./WorldModelsTab";
import { WorldNeighbourhoodTab } from "./WorldNeighbourhoodTab";
import { WorldPlaceTab } from "./WorldPlaceTab";
import {
	bodyOf,
	changesOf,
	type Draft,
	draftAround,
	draftOf,
	previewOf,
	shownTypes,
	type WorldSeed,
} from "./worldDraft";

type Tab = "models" | "place" | "conditions" | "neighbourhood";

export function WorldDialog({
	graph,
	world,
	broken = [],
	seed,
	open,
	onOpenChange,
	onSaved,
}: {
	graph: string;
	/** The World to edit; left out, the modal creates one. */
	world?: WorldSummary;
	/** What the World filters on that the published models no longer have. */
	broken?: string[];
	/** A new World grows from this node, and the modal opens on Neighbourhood. */
	seed?: WorldSeed;
	open: boolean;
	onOpenChange: (open: boolean) => void;
	/** Called with the saved World's name in place of opening its page. */
	onSaved?: (name: string) => void;
}) {
	const navigate = useNavigate();
	const edit = useWorldEdit(graph);
	const global = useGlobalModel(graph);
	const [tab, setTab] = useState<Tab>(seed ? "neighbourhood" : "models");
	const [draft, setDraft] = useState<Draft>(() =>
		seed ? draftAround(seed) : draftOf(world),
	);
	const [dropGone, setDropGone] = useState(false);
	const update = (patch: Partial<Draft>) =>
		setDraft((now) => ({ ...now, ...patch }));

	const published = (global.data?.models ?? []).filter((m) => m.active_version);
	const shown = shownTypes(draft, published);
	const candidates = useFieldCandidates(graph, draft.models);
	const body = bodyOf(draft);
	const preview = useWorldPreview(graph, previewOf(draft, world, broken));
	const totals = useRecordCounts(graph);
	const edgeTotals = useEdgeCounts(graph, "default");

	const total = new Map(
		(totals.data ?? []).map((t) => [`${t.model}.${t.type}`, t.count]),
	);
	const left = Object.fromEntries(
		(preview.data?.types ?? []).map((t) => {
			const name = `${t.model}.${t.type}`;
			const all = total.get(name);
			return [
				name,
				all === undefined
					? `${t.count.toLocaleString()} left`
					: `${t.count.toLocaleString()} of ${all.toLocaleString()}`,
			];
		}),
	);
	const hiddenTypes = draft.hidden.length;
	const footer: Record<Tab, string> = {
		models: `${draft.models.length} of ${count(published.length, "model")} · ${count(hiddenTypes, "type")} hidden`,
		place: "Counted by the engine as you edit",
		conditions: "Counted by the engine as you edit",
		neighbourhood: "Conditions and time and place still apply to the members",
	};
	const tooLarge = preview.data?.too_large === true;

	const save = () =>
		edit.mutate(
			world
				? {
						op: "change",
						world: world.name,
						body: {
							...changesOf(world, draft),
							...(dropGone && { drop_gone: true }),
						},
					}
				: { op: "create", body },
			{
				onSuccess: (saved) => {
					onOpenChange(false);
					if (!saved) return;
					if (onSaved) onSaved(saved.name);
					else navigate(modelPaths.world(graph, saved.name));
				},
			},
		);

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent closeButton className="sm:max-w-5xl">
				<DialogHeader>
					<DialogTitle>
						{world ? `Edit World · ${world.name}` : `New World in ${graph}`}
					</DialogTitle>
					<DialogDescription>
						Changes apply to every read in this World, and are one line in the
						Graph's History.
					</DialogDescription>
				</DialogHeader>
				<Tabs
					value={tab}
					onValueChange={(v) => setTab(v as Tab)}
					variant="underline"
					className="flex min-h-0 flex-1 flex-col"
				>
					<TabsList aria-label="World settings">
						<TabsTrigger value="models">Models and types</TabsTrigger>
						<TabsTrigger value="place">Time and place</TabsTrigger>
						<TabsTrigger value="conditions">Conditions</TabsTrigger>
						<TabsTrigger value="neighbourhood">Neighbourhood</TabsTrigger>
					</TabsList>
					<DialogBody className="py-4">
						<TabsContent value="models">
							<WorldModelsTab
								draft={draft}
								update={update}
								published={published}
								loading={global.isPending}
							/>
						</TabsContent>
						<TabsContent value="place">
							<WorldPlaceTab
								draft={draft}
								update={update}
								candidates={candidates.data ?? []}
								loading={candidates.isLoading}
								shown={shown}
							/>
						</TabsContent>
						<TabsContent value="conditions">
							<WorldConditionsTab
								draft={draft}
								update={update}
								shown={shown}
								left={left}
							/>
						</TabsContent>
						<TabsContent value="neighbourhood">
							<WorldNeighbourhoodTab
								draft={draft}
								update={update}
								shown={shown}
								edgeTotals={Object.fromEntries(
									(edgeTotals.data ?? []).map((e) => [
										`${e.model}.${e.type}`,
										e.count,
									]),
								)}
								preview={preview.data}
							/>
						</TabsContent>
					</DialogBody>
				</Tabs>
				{broken.length > 0 && (
					<div className="flex min-h-7 flex-wrap items-center gap-2">
						<Checkbox
							id="drop-gone"
							checked={dropGone}
							onCheckedChange={(on) => setDropGone(on === true)}
						/>
						<Label htmlFor="drop-gone">
							Remove the filters that use what is gone: {broken.join(", ")}
						</Label>
						<p className="w-full text-muted-foreground text-sm">
							The counts here leave out what is gone.
						</p>
					</div>
				)}
				{(preview.error || edit.error) && (
					<div>
						<ProblemAlert error={edit.error ?? preview.error} />
					</div>
				)}
				<DialogFooter className="items-center">
					<span className="grow text-muted-foreground text-sm">
						{footer[tab]}
					</span>
					<Button
						type="button"
						variant="ghost"
						size="sm"
						onClick={() => onOpenChange(false)}
					>
						Cancel
					</Button>
					<Button
						type="button"
						size="sm"
						onClick={save}
						disabled={!draft.name.trim() || tooLarge || edit.isPending}
					>
						{world ? "Save World" : "Create World"}
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
