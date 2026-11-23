/**
 * The Graph's guardrails: what may never leave it, or leaves it masked. Each is
 * in force in every World. The table shows how many properties each matches in
 * the active versions; one that matches nothing (after a rename) is marked.
 * Admins add and edit one in a modal, and delete it.
 */
import { Input, Label } from "@invana/forms";
import {
	Badge,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	EmptyState,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
	ToggleGroup,
	ToggleGroupItem,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useParams } from "react-router";
import {
	type GuardrailInfo,
	type GuardrailInput,
	useGuardrailEdit,
	useGuardrails,
} from "./queries";

const RULES: Record<GuardrailInput["rule"], string> = {
	never_leaves: "Never leaves",
	masked: "Masked",
};

function GuardrailDialog({
	graph,
	rail,
	onClose,
}: {
	graph: string;
	/** The guardrail to edit; left out, the modal adds one. */
	rail?: GuardrailInfo;
	onClose: () => void;
}) {
	const edit = useGuardrailEdit(graph);
	const [name, setName] = useState(rail?.name ?? "");
	const [rule, setRule] = useState<GuardrailInput["rule"]>(
		rail?.rule ?? "never_leaves",
	);
	const [target, setTarget] = useState(rail?.target ?? "");

	const submit = (event: FormEvent) => {
		event.preventDefault();
		const body = { name: name.trim(), rule, target: target.trim() };
		edit.mutate(
			rail ? { op: "change", id: rail.id, body } : { op: "create", body },
			{ onSuccess: onClose },
		);
	};

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-lg">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>
							{rail ? `Edit ${rail.name}` : `New guardrail in ${graph}`}
						</DialogTitle>
						<DialogDescription>
							In force at once, in every World of {graph}.
						</DialogDescription>
					</DialogHeader>
					<div className="grid gap-1.5">
						<Label htmlFor="rail-name">Name</Label>
						<Input
							id="rail-name"
							value={name}
							onChange={(e) => setName(e.target.value)}
							placeholder="personal data"
							autoFocus
						/>
					</div>
					<div className="grid gap-1.5">
						<span className="text-sm">Rule</span>
						<ToggleGroup
							type="single"
							value={rule}
							onValueChange={(v) => v && setRule(v as GuardrailInput["rule"])}
							className="justify-start"
						>
							{Object.entries(RULES).map(([value, label]) => (
								<ToggleGroupItem key={value} value={value}>
									{label}
								</ToggleGroupItem>
							))}
						</ToggleGroup>
						<p className="text-muted-foreground text-sm">
							{rule === "never_leaves"
								? "Never returned, and a query may not filter on it."
								: "Returned as •••; a query may still filter on it."}
						</p>
					</div>
					<div className="grid gap-1.5">
						<Label htmlFor="rail-target">Target</Label>
						<Input
							id="rail-target"
							value={target}
							onChange={(e) => setTarget(e.target.value)}
							placeholder="Fleet.Operator.email"
							aria-describedby="rail-target-hint"
							className="font-mono"
						/>
						<p id="rail-target-hint" className="text-muted-foreground text-sm">
							Model.Type.property, *.property on every type, or Model.Type for
							all of a type.
						</p>
					</div>
					{edit.error && (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(edit.error)}
						</p>
					)}
					<DialogFooter>
						<Button type="button" variant="outline" onClick={onClose}>
							Cancel
						</Button>
						<Button
							type="submit"
							disabled={!name.trim() || !target.trim() || edit.isPending}
						>
							{rail ? "Save" : "Add guardrail"}
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}

export function GuardrailsPage() {
	const { graph = "" } = useParams();
	const { user } = useAuth();
	const admin = user?.role === "admin";
	const rails = useGuardrails(graph);
	const edit = useGuardrailEdit(graph);
	const [open, setOpen] = useState<GuardrailInfo | "new" | null>(null);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<div className="flex items-start gap-4">
				<div className="flex flex-1 flex-col gap-1">
					<h1 className="font-semibold">Guardrails</h1>
					<p className="text-muted-foreground">
						What may never leave {graph}, or leaves it masked. Every guardrail
						is in force in every World.
					</p>
				</div>
				{admin && (
					<Button size="sm" onClick={() => setOpen("new")}>
						<Plus /> New guardrail
					</Button>
				)}
			</div>
			{rails.isPending && <Spinner />}
			{rails.isError && (
				<p role="alert" className="text-destructive">
					{problemMessage(rails.error)}
				</p>
			)}
			{rails.data?.length === 0 && (
				<EmptyState
					title="No guardrails yet"
					description="Every property a query reaches leaves as it is stored."
				/>
			)}
			{rails.data && rails.data.length > 0 && (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Name</TableHead>
							<TableHead>Rule</TableHead>
							<TableHead>Target</TableHead>
							<TableHead>Matches</TableHead>
							{admin && <TableHead className="w-20" />}
						</TableRow>
					</TableHeader>
					<TableBody>
						{rails.data.map((r) => (
							<TableRow key={r.id}>
								<TableCell className="font-semibold">{r.name}</TableCell>
								<TableCell>
									<Badge
										tone={r.rule === "never_leaves" ? "destructive" : "info"}
									>
										{RULES[r.rule]}
									</Badge>
								</TableCell>
								<TableCell className="font-mono">{r.target}</TableCell>
								<TableCell>
									{r.matches === 0 ? (
										<Badge tone="warning">matches nothing</Badge>
									) : (
										`${r.matches} ${r.matches === 1 ? "property" : "properties"}`
									)}
								</TableCell>
								{admin && (
									<TableCell className="flex gap-1">
										<Button
											variant="ghost"
											size="icon-xs"
											aria-label={`Edit ${r.name}`}
											onClick={() => setOpen(r)}
										>
											<Pencil />
										</Button>
										<Button
											variant="ghost"
											size="icon-xs"
											aria-label={`Delete ${r.name}`}
											disabled={edit.isPending}
											onClick={() => edit.mutate({ op: "delete", id: r.id })}
										>
											<Trash2 />
										</Button>
									</TableCell>
								)}
							</TableRow>
						))}
					</TableBody>
				</Table>
			)}
			{open && (
				<GuardrailDialog
					graph={graph}
					rail={open === "new" ? undefined : open}
					onClose={() => setOpen(null)}
				/>
			)}
		</div>
	);
}
