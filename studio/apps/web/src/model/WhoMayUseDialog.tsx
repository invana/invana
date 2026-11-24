/**
 * Who may use a World, the default World included: the roles and the people
 * granted it. Admins use every World, so Admin is shown ticked and fixed.
 * Anyone else is refused the World: each read answers world.denied and is
 * recorded. Saved on its own, apart from what the World sees.
 */
import { Checkbox, Input, Label } from "@invana/forms";
import {
	Badge,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Eyebrow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { X } from "lucide-react";
import { type FormEvent, useState } from "react";
import {
	usePeople,
	useWorldAccessEdit,
	type WorldAccess,
	type WorldAccessInput,
} from "./queries";

type GrantedRole = WorldAccessInput["roles"] extends (infer R)[] | undefined
	? R
	: never;

const ROLES: { role: GrantedRole; label: string }[] = [
	{ role: "analyst", label: "Analyst" },
	{ role: "modeller", label: "Modeller" },
];

/** Who may use a World, in a line: `Analysts, Modellers, Admins · 1 person`. */
export function accessLine(access: WorldAccess): string {
	const roles = [
		...ROLES.filter((r) => access.roles.includes(r.role)).map(
			(r) => `${r.label}s`,
		),
		"Admins",
	].join(", ");
	const n = access.users.length;
	return n ? `${roles} · ${n} ${n === 1 ? "person" : "people"}` : roles;
}

export function WhoMayUseDialog({
	graph,
	world,
	access,
	open,
	onOpenChange,
}: {
	graph: string;
	/** The World's name, `default` for the default World. */
	world: string;
	access: WorldAccess;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	const edit = useWorldAccessEdit(graph);
	const [roles, setRoles] = useState<GrantedRole[]>(
		access.roles.filter((r): r is GrantedRole => r !== "admin"),
	);
	const [people, setPeople] = useState(access.users);
	const [search, setSearch] = useState("");
	const found = usePeople(search);
	const isDefault = world === "default";
	const offered = (found.data?.users ?? []).filter(
		(u) => u.role !== "admin" && !people.some((p) => p.username === u.username),
	);

	const submit = (event: FormEvent) => {
		event.preventDefault();
		edit.mutate(
			{ world, body: { roles, users: people.map((p) => p.username) } },
			{ onSuccess: () => onOpenChange(false) },
		);
	};

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-lg">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>
							Who may use {isDefault ? "the default World" : world}
						</DialogTitle>
						<DialogDescription>
							{isDefault
								? "A new Graph grants the default World to every role. Narrowed here, those left out are refused it."
								: "A new World lists no one, so only admins use it until it is granted."}
						</DialogDescription>
					</DialogHeader>

					<fieldset className="flex flex-col gap-2">
						<legend>
							<Eyebrow>Roles</Eyebrow>
						</legend>
						{ROLES.map(({ role, label }) => (
							<div key={role} className="flex items-center gap-2 text-sm">
								<Checkbox
									id={`access-${role}`}
									checked={roles.includes(role)}
									onCheckedChange={(on) =>
										setRoles((now) =>
											on === true
												? [...now, role]
												: now.filter((r) => r !== role),
										)
									}
								/>
								<Label htmlFor={`access-${role}`}>{label}</Label>
							</div>
						))}
						<div className="flex items-center gap-2 text-sm">
							<Checkbox id="access-admin" checked disabled />
							<Label htmlFor="access-admin">Admin</Label>
							<span className="text-muted-foreground">always</span>
						</div>
					</fieldset>

					<fieldset className="flex flex-col gap-2">
						<legend>
							<Eyebrow>People, whatever their role</Eyebrow>
						</legend>
						{people.length > 0 && (
							<ul
								aria-label="People granted"
								className="flex flex-wrap gap-1.5"
							>
								{people.map((p) => (
									<li key={p.username}>
										<Badge variant="outline" className="gap-1">
											{p.display_name || p.username} · {p.role}
											<Button
												type="button"
												variant="ghost"
												size="icon-xs"
												aria-label={`Remove ${p.username}`}
												onClick={() =>
													setPeople((now) =>
														now.filter((x) => x.username !== p.username),
													)
												}
											>
												<X />
											</Button>
										</Badge>
									</li>
								))}
							</ul>
						)}
						<Input
							aria-label="Add a person"
							placeholder="Add a person: name, username or email"
							value={search}
							onChange={(e) => setSearch(e.target.value)}
						/>
						{offered.length > 0 && (
							<ul aria-label="People found" className="flex flex-col">
								{offered.map((u) => (
									<li key={u.username}>
										<Button
											type="button"
											variant="ghost"
											size="sm"
											className="w-full justify-start"
											onClick={() => {
												setPeople((now) => [
													...now,
													{
														username: u.username,
														display_name: u.display_name,
														role: u.role,
													},
												]);
												setSearch("");
											}}
										>
											{u.display_name || u.username}
											<span className="text-muted-foreground">
												{u.username} · {u.role}
											</span>
										</Button>
									</li>
								))}
							</ul>
						)}
					</fieldset>

					<p className="text-muted-foreground text-sm">
						Anyone else is refused this World: each read answers world.denied
						and is recorded.
					</p>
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
						<Button type="submit" disabled={edit.isPending}>
							Save who may use it
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
