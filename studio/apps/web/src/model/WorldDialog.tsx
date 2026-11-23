/**
 * New World and Edit World, one modal: its name, description, the models it
 * sees and, under each seen model, the node and edge types it hides. The
 * types listed are the model's active version, the only one a World reads.
 * The window and regions filter every type with a time or geo property.
 */
import { Checkbox, Input, Label, Textarea } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Eyebrow,
	Spinner,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { modelPaths } from "./paths";
import { useGlobalModel, useWorldEdit, type WorldSummary } from "./queries";

type Hidden = { model: string; type: string };
const same = (a: Hidden) => (b: Hidden) =>
	a.model === b.model && a.type === b.type;

export function WorldDialog({
	graph,
	world,
	open,
	onOpenChange,
}: {
	graph: string;
	/** The World to edit; left out, the modal creates one. */
	world?: WorldSummary;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	const navigate = useNavigate();
	const edit = useWorldEdit(graph);
	const global = useGlobalModel(graph);
	const [name, setName] = useState(world?.name ?? "");
	const [description, setDescription] = useState(world?.description ?? "");
	const [models, setModels] = useState<string[]>(world?.models ?? []);
	const [hidden, setHidden] = useState<Hidden[]>(
		world?.hidden.map(({ model, type }) => ({ model, type })) ?? [],
	);
	const [windowFrom, setWindowFrom] = useState(world?.window_from ?? "");
	const [windowTo, setWindowTo] = useState(world?.window_to ?? "");
	const [regions, setRegions] = useState(world?.regions.join(", ") ?? "");
	const published = (global.data?.models ?? []).filter((m) => m.active_version);

	const see = (model: string, on: boolean) => {
		setModels((now) => (on ? [...now, model] : now.filter((m) => m !== model)));
		if (!on) setHidden((now) => now.filter((h) => h.model !== model));
	};
	const hide = (h: Hidden, on: boolean) =>
		setHidden((now) => (on ? [...now, h] : now.filter((x) => !same(h)(x))));

	const submit = (event: FormEvent) => {
		event.preventDefault();
		const body = {
			name: name.trim(),
			description,
			models,
			hidden,
			window_from: windowFrom || null,
			window_to: windowTo || null,
			regions: regions
				.split(",")
				.map((r) => r.trim())
				.filter(Boolean),
		};
		edit.mutate(
			world
				? {
						op: "change",
						world: world.name,
						body: { ...body, clear_window: true },
					}
				: { op: "create", body },
			{
				onSuccess: (saved) => {
					onOpenChange(false);
					if (saved) navigate(modelPaths.world(graph, saved.name));
				},
			},
		);
	};

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-xl">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>
							{world ? `Edit ${world.name}` : `New World in ${graph}`}
						</DialogTitle>
						<DialogDescription>
							A World sees the models you tick and nothing else, less the types
							you hide.
						</DialogDescription>
					</DialogHeader>

					<div className="grid gap-3">
						<div className="grid gap-1.5">
							<Label htmlFor="world-name">Name</Label>
							<Input
								id="world-name"
								value={name}
								onChange={(e) => setName(e.target.value)}
								placeholder="operations"
								aria-describedby="world-name-hint"
								autoFocus
							/>
							<p id="world-name-hint" className="text-muted-foreground text-sm">
								Lowercase letters, digits, _ and -.
							</p>
						</div>
						<div className="grid gap-1.5">
							<Label htmlFor="world-description">Description</Label>
							<Textarea
								id="world-description"
								value={description}
								onChange={(e) => setDescription(e.target.value)}
								placeholder="Who works in this World, and on what"
							/>
						</div>
						<div className="grid grid-cols-2 gap-3">
							<div className="grid gap-1.5">
								<Label htmlFor="world-from">Window from</Label>
								<Input
									id="world-from"
									type="date"
									value={windowFrom}
									onChange={(e) => setWindowFrom(e.target.value)}
								/>
							</div>
							<div className="grid gap-1.5">
								<Label htmlFor="world-to">Window to</Label>
								<Input
									id="world-to"
									type="date"
									value={windowTo}
									onChange={(e) => setWindowTo(e.target.value)}
								/>
							</div>
						</div>
						<div className="grid gap-1.5">
							<Label htmlFor="world-regions">Regions</Label>
							<Input
								id="world-regions"
								value={regions}
								onChange={(e) => setRegions(e.target.value)}
								placeholder="GB, IE"
								aria-describedby="world-regions-hint"
							/>
							<p
								id="world-regions-hint"
								className="text-muted-foreground text-sm"
							>
								The window filters every type with a time property, the regions
								every type with a geo property; leave them empty for no filter.
							</p>
						</div>
					</div>

					<fieldset className="flex max-h-[45vh] flex-col gap-3 overflow-auto">
						<legend className="pb-1.5 text-sm">Models it sees</legend>
						{global.isPending && <Spinner />}
						{published.length === 0 && !global.isPending && (
							<p className="text-muted-foreground text-sm">
								No published models yet.
							</p>
						)}
						{published.map((m) => {
							const seen = models.includes(m.name);
							const types = [
								...(m.active_version?.node_types ?? []).map((t) => ({
									name: t.name,
									kind: "node type",
								})),
								...(m.active_version?.edge_types ?? []).map((e) => ({
									name: e.name,
									kind: "edge type",
								})),
							];
							return (
								<div key={m.id} className="flex flex-col gap-1.5">
									<div className="flex items-center gap-2 text-sm">
										<Checkbox
											id={`see-${m.name}`}
											checked={seen}
											onCheckedChange={(on) => see(m.name, on === true)}
										/>
										<Label htmlFor={`see-${m.name}`} className="flex-1">
											{m.name}
										</Label>
										<span className="text-muted-foreground">
											v{m.active} · {types.length} types
										</span>
									</div>
									{seen && types.length > 0 && (
										<div className="ml-6 flex flex-col gap-1">
											<Eyebrow>Hide</Eyebrow>
											{types.map((t) => {
												const h = { model: m.name, type: t.name };
												const id = `hide-${m.name}-${t.name}`;
												return (
													<div
														key={id}
														className="flex items-center gap-2 text-sm"
													>
														<Checkbox
															id={id}
															checked={hidden.some(same(h))}
															onCheckedChange={(on) => hide(h, on === true)}
														/>
														<Label htmlFor={id} className="flex-1">
															{t.name}
														</Label>
														<span className="text-muted-foreground">
															{t.kind}
														</span>
													</div>
												);
											})}
										</div>
									)}
								</div>
							);
						})}
					</fieldset>

					{edit.error && (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(edit.error)}
						</p>
					)}
					<DialogFooter>
						<Button
							type="button"
							variant="outline"
							onClick={() => onOpenChange(false)}
						>
							Cancel
						</Button>
						<Button type="submit" disabled={!name.trim() || edit.isPending}>
							{world ? "Save" : "Create World"}
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
