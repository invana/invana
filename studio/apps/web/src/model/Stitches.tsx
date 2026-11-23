/**
 * Stitches: links between two models of the Graph. Given a model, only the
 * stitches touching it are listed (the model page's Stitches tab); without
 * one, every stitch in the Graph and the anchors the data suggests (the
 * Stitches page). Modellers and admins declare a stitch in a modal, toggle whether queries
 * may cross it, and delete it; a removed stitch stays listed, for history.
 */
import { Switch } from "@invana/forms";
import {
	Badge,
	Button,
	EmptyState,
	Eyebrow,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { DeclareStitchDialog } from "./DeclareStitchDialog";
import {
	type StitchInfo,
	type StitchInput,
	useStitch,
	useStitches,
	useStitchSuggestions,
} from "./queries";

function joinsOn(s: StitchInfo): string {
	if (s.kind === "anchor")
		return `${s.from_property} = ${s.to_property}${s.match === "case_insensitive" ? " (any case)" : ""}`;
	return s.name === s.type ? (s.type ?? "") : `${s.name} (${s.type})`;
}

export function Stitches({ graph, model }: { graph: string; model?: string }) {
	const { canModel } = useRole();
	const stitches = useStitches(graph);
	const edit = useStitch(graph);
	const [suggesting, setSuggesting] = useState(false);
	const suggestions = useStitchSuggestions(graph, suggesting);
	const [declaring, setDeclaring] = useState<Partial<StitchInput> | null>(null);

	if (stitches.isPending)
		return (
			<div className="flex justify-center p-6">
				<Spinner />
			</div>
		);
	if (stitches.isError)
		return (
			<p role="alert" className="text-destructive text-sm">
				{problemMessage(stitches.error)}
			</p>
		);

	const shown = stitches.data.filter(
		(s) =>
			model === undefined || s.from_model === model || s.to_model === model,
	);

	return (
		<div className="flex flex-col gap-4">
			<div className="flex items-center gap-2">
				<Eyebrow className="flex-1">Stitches · {shown.length}</Eyebrow>
				{model === undefined && canModel && (
					<Button
						variant="outline"
						size="sm"
						onClick={() => setSuggesting(true)}
						disabled={suggesting && suggestions.isFetching}
					>
						Suggest anchors
					</Button>
				)}
				{canModel && (
					<Button
						size="sm"
						onClick={() =>
							setDeclaring(model ? { from_model: model } : { kind: "anchor" })
						}
					>
						<Plus /> Declare a stitch
					</Button>
				)}
			</div>
			{edit.isError && (
				<p role="alert" className="text-destructive text-sm">
					{problemMessage(edit.error)}
				</p>
			)}

			{shown.length === 0 ? (
				<EmptyState
					title="No stitches"
					description="A stitch says two types in different models are the same thing, or joins them with a relationship."
				/>
			) : (
				<div className="rounded-control border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Kind</TableHead>
								<TableHead>From</TableHead>
								<TableHead>To</TableHead>
								<TableHead>Joins on</TableHead>
								<TableHead>Crossable</TableHead>
								<TableHead />
							</TableRow>
						</TableHeader>
						<TableBody>
							{shown.map((s) => (
								<TableRow key={s.id}>
									<TableCell>
										<Badge tone={s.state === "removed" ? "muted" : "info"}>
											{s.state === "removed" ? "removed" : s.kind}
										</Badge>
									</TableCell>
									<TableCell className="font-semibold">
										{s.from_model}.{s.from_type}
									</TableCell>
									<TableCell className="font-semibold">
										{s.to_model}.{s.to_type}
									</TableCell>
									<TableCell className="font-mono">{joinsOn(s)}</TableCell>
									<TableCell>
										<Switch
											aria-label={`Crossable: ${s.from_type} to ${s.to_type}`}
											checked={s.crossable}
											disabled={!canModel || s.state === "removed"}
											onCheckedChange={(on) =>
												edit.mutate({
													op: "change",
													id: s.id,
													body: { crossable: on },
												})
											}
										/>
									</TableCell>
									<TableCell className="text-right">
										{canModel && (
											<Button
												variant="ghost"
												size="icon-xs"
												aria-label={`Delete the stitch ${s.from_type} to ${s.to_type}`}
												onClick={() => edit.mutate({ op: "delete", id: s.id })}
											>
												<Trash2 />
											</Button>
										)}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			)}

			{suggesting && (
				<section className="flex flex-col gap-2">
					<Eyebrow>Suggested anchors</Eyebrow>
					{suggestions.isPending ? (
						<Spinner />
					) : suggestions.isError ? (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(suggestions.error)}
						</p>
					) : suggestions.data.length === 0 ? (
						<p className="text-muted-foreground text-sm">
							No key values match across models.
						</p>
					) : (
						<ul className="flex flex-col gap-1 text-sm">
							{suggestions.data.map((g) => (
								<li
									key={`${g.from_model}.${g.from_type}:${g.to_model}.${g.to_type}`}
									className="flex items-center gap-2"
								>
									<span className="flex-1">
										<span className="font-semibold">
											{g.from_model}.{g.from_type}.{g.from_property}
										</span>{" "}
										={" "}
										<span className="font-semibold">
											{g.to_model}.{g.to_type}.{g.to_property}
										</span>{" "}
										<span className="text-muted-foreground">
											· {g.matched} of {g.from_sampled} and {g.to_sampled}{" "}
											sampled values match
										</span>
									</span>
									{canModel && (
										<Button
											variant="outline"
											size="xs"
											onClick={() =>
												setDeclaring({
													kind: "anchor",
													from_model: g.from_model,
													from_type: g.from_type,
													from_property: g.from_property,
													to_model: g.to_model,
													to_type: g.to_type,
													to_property: g.to_property,
												})
											}
										>
											Declare
										</Button>
									)}
								</li>
							))}
						</ul>
					)}
				</section>
			)}

			{declaring && (
				<DeclareStitchDialog
					graph={graph}
					start={declaring}
					onClose={() => setDeclaring(null)}
				/>
			)}
		</div>
	);
}
