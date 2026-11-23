/**
 * Add or edit one property of a type in the draft: its range, the key it maps
 * to in the database, its flags, the index publishing creates, and the role a
 * World's window (time) or regions (geo) read it as.
 */
import {
	Input,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	Switch,
} from "@invana/forms";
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
import { type FormEvent, useEffect, useState } from "react";
import { newProperty, type Property } from "./queries";

const RANGES = [
	"string",
	"int",
	"float",
	"bool",
	"date",
	"datetime",
	"point",
	"money",
	"enum",
] as const;
const INDEXES = ["none", "range", "text", "point"] as const;
const FLAGS = [
	["key", "Key"],
	["required", "Required"],
	["unique", "Unique"],
	["multivalued", "Many values"],
] as const;

export function PropertyDialog({
	owner,
	initial,
	open,
	onOpenChange,
	onSave,
	pending,
	error,
}: {
	owner: string;
	/** The property being edited; `null` adds one. */
	initial: Property | null;
	open: boolean;
	onOpenChange: (open: boolean) => void;
	onSave: (property: Property) => void;
	pending: boolean;
	error: string | null;
}) {
	const [p, setP] = useState<Property>(newProperty({ name: "" }));
	const [values, setValues] = useState("");

	useEffect(() => {
		if (!open) return;
		setP(initial ?? newProperty({ name: "" }));
		setValues((initial?.values ?? []).join(", "));
	}, [open, initial]);

	const set = (patch: Partial<Property>) =>
		setP((now: Property) => ({ ...now, ...patch }));
	const submit = (event: FormEvent) => {
		event.preventDefault();
		const enumValues = values
			.split(",")
			.map((v) => v.trim())
			.filter(Boolean);
		onSave({
			...p,
			name: p.name.trim(),
			property: p.property?.trim() || null,
			values: p.range === "enum" ? enumValues : [],
		});
	};

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-lg">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>
							{initial
								? `Edit property · ${owner}.${initial.name}`
								: `New property on ${owner}`}
						</DialogTitle>
						<DialogDescription>
							Saved to the draft; nothing changes until it is published.
						</DialogDescription>
					</DialogHeader>

					<div className="grid grid-cols-2 gap-3">
						<div className="grid gap-1.5">
							<Label htmlFor="prop-name">Name</Label>
							<Input
								id="prop-name"
								value={p.name}
								onChange={(e) => set({ name: e.target.value })}
								autoFocus
							/>
						</div>
						<div className="grid gap-1.5">
							<Label htmlFor="prop-db">Property in DB</Label>
							<Input
								id="prop-db"
								value={p.property ?? ""}
								placeholder={p.name || "same as name"}
								onChange={(e) => set({ property: e.target.value })}
							/>
						</div>
						<div className="grid gap-1.5">
							<Label htmlFor="prop-range">Range</Label>
							<Select
								value={p.range ?? "string"}
								onValueChange={(v) => set({ range: v as Property["range"] })}
							>
								<SelectTrigger id="prop-range">
									<SelectValue />
								</SelectTrigger>
								<SelectContent>
									{RANGES.map((r) => (
										<SelectItem key={r} value={r}>
											{r}
										</SelectItem>
									))}
								</SelectContent>
							</Select>
						</div>
						<div className="grid gap-1.5">
							<Label htmlFor="prop-index">Index</Label>
							<Select
								value={p.index ?? "none"}
								onValueChange={(v) => set({ index: v as Property["index"] })}
							>
								<SelectTrigger id="prop-index">
									<SelectValue />
								</SelectTrigger>
								<SelectContent>
									{INDEXES.map((i) => (
										<SelectItem key={i} value={i}>
											{i}
										</SelectItem>
									))}
								</SelectContent>
							</Select>
						</div>
					</div>
					{(p.key || p.unique) && (
						<p className="text-muted-foreground text-sm">
							A key or unique property gets a uniqueness constraint, which
							serves as its range index.
						</p>
					)}

					{p.range === "enum" && (
						<div className="grid gap-1.5">
							<Label htmlFor="prop-values">Values, comma separated</Label>
							<Input
								id="prop-values"
								value={values}
								onChange={(e) => setValues(e.target.value)}
							/>
						</div>
					)}

					<div className="grid gap-1.5">
						<span className="text-sm">Role</span>
						<ToggleGroup
							type="single"
							value={p.role ?? "none"}
							onValueChange={(v) => v && set({ role: v as Property["role"] })}
							className="justify-start"
						>
							<ToggleGroupItem value="none">none</ToggleGroupItem>
							<ToggleGroupItem value="time">time</ToggleGroupItem>
							<ToggleGroupItem value="geo">geo</ToggleGroupItem>
						</ToggleGroup>
						<p className="text-muted-foreground text-sm">
							A World's time window filters on a time property; its regions on a
							geo one.
						</p>
					</div>

					<div className="grid grid-cols-2 gap-2">
						{FLAGS.map(([flag, label]) => (
							<div key={flag} className="flex items-center gap-2">
								<Switch
									id={`prop-${flag}`}
									checked={Boolean(p[flag])}
									onCheckedChange={(on) => set({ [flag]: on })}
								/>
								<Label htmlFor={`prop-${flag}`}>{label}</Label>
							</div>
						))}
					</div>

					{error && (
						<p role="alert" className="text-destructive text-sm">
							{error}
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
						<Button type="submit" disabled={!p.name.trim() || pending}>
							Save to draft
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
