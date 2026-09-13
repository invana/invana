/**
 * Declaring a link — and, for an anchor, counting what the rule resolves first.
 *
 * The preview is the point of this dialog. An identity rule that matches nothing
 * is a rule that is wrong, and finding that out *after* declaring means finding
 * it out through a question that quietly returns less than it should. So the
 * count comes back before the link exists (stitch-models.md journey), and a zero
 * says so in words: the rule is wrong, not the data.
 *
 * Only published versions appear in the pickers — a link has to point at
 * something immutable (ST8).
 */

import {
	useDeclareLinkMutation,
	useModelsQuery,
	usePreviewAnchorMutation,
} from "@/hooks/queries/useModels";
import { modelsApi } from "@/services/api/models";
import type { AnchorPreview, LinkKind } from "@/types/models";
import {
	Input,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogHeader,
	DialogTitle,
	Spinner,
} from "@invana/ui";
import { useQueries } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

interface Props {
	kind: LinkKind | null;
	username: string;
	graphSlug: string;
	/**
	 * The side you already had selected, as `${versionId}::${typeName}`.
	 *
	 * Declaring starts from a type you are looking at in the Modeller, so one
	 * half of the link is always known. Asking for it again from an empty
	 * dropdown is asking the user to re-answer a question they just answered.
	 */
	sourceKey?: string;
	/**
	 * The other side, when the gesture already named it — dragging a type onto
	 * another frame answers both halves (ST19), and re-asking for one of them
	 * from an empty dropdown is the same sin as re-asking for the source.
	 */
	targetKey?: string;
	onClose: () => void;
}

export function DeclareStitchDialog({
	kind,
	username,
	graphSlug,
	sourceKey: presetSource,
	targetKey: presetTarget,
	onClose,
}: Props) {
	const [sourceKey, setSourceKey] = useState(presetSource ?? "");
	const [targetKey, setTargetKey] = useState(presetTarget ?? "");
	const [identity, setIdentity] = useState("");
	const [edgeType, setEdgeType] = useState("");
	const [preview, setPreview] = useState<AnchorPreview | null>(null);

	const models = useModelsQuery(username, graphSlug);
	const published = (models.data ?? []).filter(
		(m) => m.origin !== "introspected" && m.active_version,
	);

	// The types each published version holds, so both pickers name real types.
	const versions = useQueries({
		queries: published.map((model) => ({
			queryKey: ["models", username, graphSlug, model.id, "active-version"],
			queryFn: () => modelsApi.getActiveVersion(username, graphSlug, model.id),
		})),
	});

	const options = useMemo(() => {
		const out: {
			key: string;
			label: string;
			versionId: string;
			type: string;
		}[] = [];
		published.forEach((model, i) => {
			const version = versions[i]?.data;
			if (!version) return;
			for (const nt of version.node_types ?? []) {
				out.push({
					key: `${version.id}::${nt.name}`,
					label: `${model.name}.${nt.name}`,
					versionId: version.id,
					type: nt.name,
				});
			}
		});
		return out;
	}, [published, versions]);

	const source = options.find((o) => o.key === sourceKey) ?? null;
	const target = options.find((o) => o.key === targetKey) ?? null;

	// Reopening from a different type must re-seed the source; the dialog is
	// kept mounted, so state does not reset on its own.
	useEffect(() => {
		if (kind !== null) {
			setSourceKey(presetSource ?? "");
			setTargetKey(presetTarget ?? "");
		}
	}, [kind, presetSource, presetTarget]);

	const declare = useDeclareLinkMutation(username, graphSlug);
	const runPreview = usePreviewAnchorMutation(username, graphSlug);

	const reset = () => {
		setSourceKey(presetSource ?? "");
		setTargetKey(presetTarget ?? "");
		setIdentity("");
		setEdgeType("");
		setPreview(null);
	};

	const ready =
		!!source &&
		!!target &&
		(kind === "anchor"
			? identity.trim().length > 0
			: edgeType.trim().length > 0);

	return (
		<Dialog
			open={kind !== null}
			onOpenChange={(next) => {
				if (!next) {
					reset();
					onClose();
				}
			}}
		>
			<DialogContent className="max-w-lg">
				<DialogHeader>
					<DialogTitle>
						{kind === "anchor"
							? "Declare an anchor"
							: "Declare a relationship link"}
					</DialogTitle>
					<DialogDescription>
						{kind === "anchor"
							? "Two types, one entity — matched on a property you name. Both nodes stay; nothing is merged."
							: "An edge type between two models. Its records arrive in a dataset, like any other data."}
					</DialogDescription>
				</DialogHeader>

				{models.isLoading ? (
					<Spinner />
				) : options.length < 2 ? (
					<p className="text-sm text-muted-foreground">
						A link binds two <em>published</em> versions. Publish at least two
						models first — a draft cannot be stitched.
					</p>
				) : (
					<div className="space-y-3">
						<TypePicker
							label="Source"
							value={sourceKey}
							options={options}
							onChange={(v) => {
								setSourceKey(v);
								setPreview(null);
							}}
						/>
						<TypePicker
							label="Target"
							value={targetKey}
							options={options}
							onChange={(v) => {
								setTargetKey(v);
								setPreview(null);
							}}
						/>

						{kind === "anchor" ? (
							<div>
								<Label>Identity property</Label>
								<Input
									value={identity}
									onChange={(e: { target: { value: string } }) => {
										setIdentity(e.target.value);
										setPreview(null);
									}}
									placeholder="nse_symbol"
								/>
								<p className="mt-1 text-xs text-muted-foreground">
									Which property decides they are the same — never a similarity
									score.
								</p>
							</div>
						) : (
							<div>
								<Label>Edge type</Label>
								<Input
									value={edgeType}
									onChange={(e: { target: { value: string } }) =>
										setEdgeType(e.target.value)
									}
									placeholder="MENTIONS"
								/>
							</div>
						)}

						{kind === "anchor" && source && target && identity ? (
							<div className="rounded-sm border px-3 py-2">
								<div className="flex items-center justify-between">
									<span className="text-sm font-medium">Preview</span>
									<Button
										size="sm"
										variant="outline"
										disabled={runPreview.isPending}
										onClick={() =>
											runPreview.mutate(
												{
													source_type: source.type,
													target_type: target.type,
													identity_property: identity.trim(),
												},
												{ onSuccess: (result) => setPreview(result) },
											)
										}
									>
										{runPreview.isPending ? "Counting…" : "How many resolve?"}
									</Button>
								</div>
								{preview ? (
									<div className="mt-2 space-y-1 text-sm">
										<p className="tabular-nums">
											{preview.resolved} resolve · {preview.unresolved_source}{" "}
											unmatched on {source.type} · {preview.unresolved_target}{" "}
											on {target.type}
										</p>
										<p
											className={
												preview.resolved === 0
													? "text-sm text-warning"
													: "text-sm text-muted-foreground"
											}
										>
											{preview.verdict}
										</p>
									</div>
								) : (
									<p className="mt-1 text-xs text-muted-foreground">
										Counted against the bound database, before anything is
										declared.
									</p>
								)}
							</div>
						) : null}
					</div>
				)}

				<div className="flex justify-end gap-2">
					<Button variant="ghost" onClick={onClose}>
						Cancel
					</Button>
					<Button
						disabled={!ready || declare.isPending}
						onClick={() => {
							if (!source || !target || !kind) return;
							declare.mutate(
								{
									kind,
									source_version_id: source.versionId,
									source_type: source.type,
									target_version_id: target.versionId,
									target_type: target.type,
									identity_property: kind === "anchor" ? identity.trim() : null,
									edge_type: kind === "relationship" ? edgeType.trim() : null,
								},
								{
									onSuccess: () => {
										reset();
										onClose();
									},
								},
							);
						}}
					>
						Declare
					</Button>
				</div>
			</DialogContent>
		</Dialog>
	);
}

function TypePicker({
	label,
	value,
	options,
	onChange,
}: {
	label: string;
	value: string;
	options: { key: string; label: string }[];
	onChange: (value: string) => void;
}) {
	return (
		<div>
			<Label>{label}</Label>
			<Select value={value} onValueChange={onChange}>
				<SelectTrigger>
					<SelectValue placeholder="Pick a published type" />
				</SelectTrigger>
				<SelectContent>
					{options.map((o) => (
						<SelectItem key={o.key} value={o.key}>
							{o.label}
						</SelectItem>
					))}
				</SelectContent>
			</Select>
		</div>
	);
}
