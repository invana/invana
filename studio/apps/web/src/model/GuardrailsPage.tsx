/**
 * The Graph's guardrails: what may never leave it, or leaves it masked. Each is
 * in force in every World. The table shows each one's target, rule, how many
 * properties it matches in the active versions (one that matches nothing after
 * a rename is flagged) and when it changed. Admins add and edit one in a
 * modal, which shows what the target matches as it is typed and refuses one
 * that matches nothing; they delete one from its row.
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
	StatusDot,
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
import { useRole } from "@invana-studio/auth";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { askA, ErrorAlert, Loading } from "@/app/states";
import {
	type GuardrailInfo,
	type GuardrailInput,
	useGuardrailEdit,
	useGuardrailMatches,
	useGuardrails,
} from "./queries";

const RULES: Record<GuardrailInput["rule"], string> = {
	never_leaves: "Never leaves",
	masked: "Masked",
};

export function GuardrailDialog({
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
	const matches = useGuardrailMatches(graph, target);
	const found = matches.data;
	const settled = found?.target === target.trim();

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
					{found && settled && (
						<div
							role="status"
							aria-label="What it matches"
							className="flex flex-col gap-1 rounded-control border p-3 text-sm"
						>
							<span className="flex items-center gap-2 font-semibold">
								<StatusDot tone={found.problem ? "error" : "success"} />
								{found.problem
									? "Matches nothing"
									: `Matches ${found.matches.length} ${found.matches.length === 1 ? "property" : "properties"}`}
							</span>
							<span className="text-muted-foreground">
								{found.problem ?? found.matches.join(", ")}
							</span>
						</div>
					)}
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
							disabled={
								!name.trim() || !settled || !!found?.problem || edit.isPending
							}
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
	const { isAdmin: admin } = useRole();
	const rails = useGuardrails(graph);
	const edit = useGuardrailEdit(graph);
	const [open, setOpen] = useState<GuardrailInfo | "new" | null>(null);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Guardrails"
				lead={[
					rails.data ? count(rails.data.length, "guardrail") : null,
					`What may never leave ${graph}, or leaves it masked. In force in every World, the default included; no World can lift one.`,
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<Button
						size="sm"
						disabled={!admin}
						title={admin ? undefined : String(askA("admin", "add a guardrail"))}
						onClick={() => setOpen("new")}
					>
						<Plus /> New guardrail
					</Button>
				}
			/>
			{rails.isPending && <Loading />}
			{rails.isError && (
				<ErrorAlert error={rails.error} onRetry={() => void rails.refetch()} />
			)}
			{edit.isError && (
				<ErrorAlert error={edit.error} title="That didn't work" />
			)}
			{rails.data?.length === 0 && (
				<EmptyState
					title="No guardrails"
					description={`Every property may leave the Graph in any World. ${
						admin
							? "Add one to keep a property in, or to show it masked."
							: askA("admin", "add one")
					}`}
					actions={
						admin && (
							<Button size="sm" onClick={() => setOpen("new")}>
								New guardrail
							</Button>
						)
					}
				/>
			)}
			{rails.data && rails.data.length > 0 && (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Name</TableHead>
							<TableHead>Target</TableHead>
							<TableHead>Rule</TableHead>
							<TableHead>Matches</TableHead>
							<TableHead>Changed</TableHead>
							{admin && <TableHead className="w-20" />}
						</TableRow>
					</TableHeader>
					<TableBody>
						{rails.data.map((r) => (
							<TableRow key={r.id}>
								<TableCell className="font-semibold">{r.name}</TableCell>
								<TableCell className="font-mono">{r.target}</TableCell>
								<TableCell>
									<Badge
										tone={r.rule === "never_leaves" ? "destructive" : "warning"}
									>
										{RULES[r.rule]}
									</Badge>
								</TableCell>
								<TableCell>
									{r.matches === 0 ? (
										<Badge tone="warning">matches nothing</Badge>
									) : (
										`${r.matches} ${r.matches === 1 ? "property" : "properties"}`
									)}
								</TableCell>
								<TableCell className="text-muted-foreground">
									{new Date(r.updated_at).toLocaleDateString(undefined, {
										day: "numeric",
										month: "short",
									})}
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
