/**
 * New model: start blank, from a starter, or from a LinkML file. Each opens as
 * a draft (v1), so nothing is live until it is published.
 */
import { Input, Label, Textarea } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	ToggleGroup,
	ToggleGroupItem,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { modelPaths } from "./paths";
import { useCreateModel, useStarters } from "./queries";

type From = "blank" | "starter" | "linkml";

export function NewModelDialog({
	graph,
	open,
	onOpenChange,
}: {
	graph: string;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	const navigate = useNavigate();
	const create = useCreateModel(graph);
	const starters = useStarters(graph);
	const [from, setFrom] = useState<From>("blank");
	const [name, setName] = useState("");
	const [description, setDescription] = useState("");
	const [starter, setStarter] = useState("");
	const [linkml, setLinkml] = useState("");

	const ready =
		(from === "blank" && name.trim() !== "") ||
		(from === "starter" && starter !== "") ||
		(from === "linkml" && linkml !== "");

	const submit = (event: FormEvent) => {
		event.preventDefault();
		const input =
			from === "blank"
				? { from, name: name.trim(), description }
				: from === "starter"
					? { from, starter }
					: { from, linkml };
		create.mutate(input, {
			onSuccess: (model) => {
				onOpenChange(false);
				navigate(modelPaths.model(graph, model.name));
			},
		});
	};

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-xl">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>New model in {graph}</DialogTitle>
						<DialogDescription>
							It opens as a draft. Nothing is live until you publish v1.
						</DialogDescription>
					</DialogHeader>

					<ToggleGroup
						type="single"
						value={from}
						onValueChange={(v) => v && setFrom(v as From)}
						className="justify-start"
					>
						<ToggleGroupItem value="blank">Blank</ToggleGroupItem>
						<ToggleGroupItem value="starter">A starter</ToggleGroupItem>
						<ToggleGroupItem value="linkml">A LinkML file</ToggleGroupItem>
					</ToggleGroup>

					{from === "blank" && (
						<div className="grid gap-3">
							<div className="grid gap-1.5">
								<Label htmlFor="model-name">Name</Label>
								<Input
									id="model-name"
									value={name}
									onChange={(e) => setName(e.target.value)}
									placeholder="AirRoutes"
									aria-describedby="model-name-hint"
									autoFocus
								/>
								<p
									id="model-name-hint"
									className="text-muted-foreground text-sm"
								>
									Letters, digits and _, with no spaces.
								</p>
							</div>
							<div className="grid gap-1.5">
								<Label htmlFor="model-description">Description</Label>
								<Textarea
									id="model-description"
									value={description}
									onChange={(e) => setDescription(e.target.value)}
									placeholder="What this model describes"
								/>
							</div>
						</div>
					)}

					{from === "starter" && (
						<fieldset className="grid gap-2">
							<legend className="sr-only">Starter</legend>
							{starters.data?.map((s) => (
								<label
									key={s.name}
									className="flex cursor-pointer gap-3 rounded-control border p-3 has-[:checked]:border-primary has-[:checked]:bg-secondary"
								>
									<input
										type="radio"
										name="starter"
										value={s.name}
										checked={starter === s.name}
										onChange={() => setStarter(s.name)}
										className="accent-primary"
									/>
									<span className="flex flex-col gap-0.5">
										<span className="font-semibold">{s.title}</span>
										<span className="text-muted-foreground text-sm">
											{s.description}
										</span>
									</span>
								</label>
							))}
						</fieldset>
					)}

					{from === "linkml" && (
						<div className="grid gap-1.5">
							<Label htmlFor="model-file">LinkML schema (.yaml)</Label>
							<Input
								id="model-file"
								type="file"
								accept=".yaml,.yml"
								onChange={async (e) =>
									setLinkml((await e.target.files?.[0]?.text()) ?? "")
								}
							/>
							<p className="text-muted-foreground text-sm">
								Classes become node types; a class that represents a
								relationship becomes an edge type.
							</p>
						</div>
					)}

					{create.isError && (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(create.error)}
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
						<Button type="submit" disabled={!ready || create.isPending}>
							Create draft
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
