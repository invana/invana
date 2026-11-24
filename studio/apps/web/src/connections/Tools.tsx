/**
 * A connection's tools: each with its verb (Read, Create, Update, Delete) and a
 * switch per role (Analyst, Modeller, Admin), which admins change; a tool that
 * says it cannot be undone carries a Destructive warning.
 * A row opens to what the tool covers on the connector and the features that
 * use it. A tool called by name has Try, for a role it allows, which calls it
 * from a form built from its input schema and shows the result. The engine
 * records every call.
 */

import { Checkbox, Input, Label, Switch, Textarea } from "@invana/forms";
import {
	Badge,
	Button,
	Card,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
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
import { useAuth } from "@invana-studio/auth";
import { ChevronDown, ChevronRight } from "lucide-react";
import { type FormEvent, Fragment, useState } from "react";
import {
	type Role,
	type ToolInfo,
	useCallTool,
	useToolAccess,
	useTools,
} from "./queries";
import { ago } from "./status";

const ROLES: { role: Role; title: string }[] = [
	{ role: "analyst", title: "Analysts" },
	{ role: "modeller", title: "Modellers" },
	{ role: "admin", title: "Admins" },
];

const KINDS: Record<
	ToolInfo["kind"],
	{ text: string; tone: "info" | "warning" | "destructive" }
> = {
	read: { text: "Read", tone: "info" },
	create: { text: "Create", tone: "warning" },
	update: { text: "Update", tone: "warning" },
	delete: { text: "Delete", tone: "destructive" },
};

interface Property {
	type?: string;
	format?: string;
	title?: string;
	description?: string;
	default?: unknown;
	anyOf?: Property[];
}

interface Schema {
	properties?: Record<string, Property>;
	required?: string[];
}

/** A property with an optional value (`anyOf` with null) read as the type it holds when set. */
function resolve(property: Property): Property {
	const held = property.anyOf?.find((p) => p.type !== "null");
	return held
		? { ...held, ...property, type: held.type, format: held.format }
		: property;
}

function inputType(property: Property): string {
	if (property.type === "number" || property.type === "integer")
		return "number";
	if (property.format === "date") return "date";
	if (property.format === "date-time") return "datetime-local";
	return "text";
}

/** A property's default, shown as the field's placeholder. */
function placeholder(property: Property): string | undefined {
	if (property.default === undefined || property.default === null)
		return undefined;
	return typeof property.default === "object"
		? JSON.stringify(property.default)
		: String(property.default);
}

/** A form value as the JSON the tool's schema asks for; objects and lists are typed as JSON. */
function parse(type: string | undefined, text: string): unknown {
	if (type === "number" || type === "integer") return Number(text);
	if (type === "object" || type === "array") return JSON.parse(text);
	return text;
}

function Try({
	id,
	tool,
	onClose,
}: {
	id: string;
	tool: ToolInfo;
	onClose: () => void;
}) {
	const schema = tool.input_schema as Schema;
	const properties = Object.entries(schema.properties ?? {}).map(
		([name, property]) => [name, resolve(property)] as const,
	);
	const [values, setValues] = useState<Record<string, string>>({});
	const [flags, setFlags] = useState<Record<string, boolean>>({});
	const [invalid, setInvalid] = useState<string | null>(null);
	const call = useCallTool(id);

	const submit = (event: FormEvent) => {
		event.preventDefault();
		const args: Record<string, unknown> = {};
		try {
			for (const [name, property] of properties) {
				if (property.type === "boolean") args[name] = flags[name] ?? false;
				else if (values[name]) args[name] = parse(property.type, values[name]);
			}
		} catch {
			setInvalid("An object or list field is not valid JSON.");
			return;
		}
		setInvalid(null);
		call.mutate({ name: tool.name, arguments: args });
	};

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-xl">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>Try {tool.title}</DialogTitle>
						<DialogDescription>
							{tool.description || "Call this tool with the values below."}
						</DialogDescription>
					</DialogHeader>
					{properties.map(([name, property]) => {
						const label = `${property.title ?? name}${schema.required?.includes(name) ? " *" : ""}`;
						if (property.type === "boolean") {
							return (
								<div key={name} className="flex items-center gap-2">
									<Checkbox
										id={`arg-${name}`}
										checked={flags[name] ?? false}
										onCheckedChange={(checked) =>
											setFlags({ ...flags, [name]: checked === true })
										}
									/>
									<Label htmlFor={`arg-${name}`}>{label}</Label>
								</div>
							);
						}
						const json =
							property.type === "object" || property.type === "array";
						return (
							<div key={name} className="flex flex-col gap-1.5">
								<Label htmlFor={`arg-${name}`}>{label}</Label>
								{json ? (
									<Textarea
										id={`arg-${name}`}
										className="font-mono"
										placeholder={
											placeholder(property) ??
											(property.type === "array" ? "[]" : "{}")
										}
										value={values[name] ?? ""}
										onChange={(e) =>
											setValues({ ...values, [name]: e.target.value })
										}
									/>
								) : (
									<Input
										id={`arg-${name}`}
										type={inputType(property)}
										placeholder={placeholder(property)}
										value={values[name] ?? ""}
										onChange={(e) =>
											setValues({ ...values, [name]: e.target.value })
										}
									/>
								)}
								{property.description && (
									<p className="text-xs text-muted-foreground">
										{property.description}
									</p>
								)}
							</div>
						);
					})}
					{(invalid || call.isError) && (
						<p role="alert" className="text-destructive">
							{invalid ?? problemMessage(call.error)}
						</p>
					)}
					{call.data && (
						<section aria-label="Result" className="flex flex-col gap-2">
							{call.data.is_error && (
								<Badge tone="destructive" className="self-start">
									The tool refused
								</Badge>
							)}
							{call.data.content.map((part, index) => (
								<pre
									// biome-ignore lint/suspicious/noArrayIndexKey: parts have no identity but their order
									key={index}
									className="max-h-64 overflow-auto rounded-md bg-muted p-3 font-mono text-xs"
								>
									{part.type === "json"
										? JSON.stringify(part.data, null, 2)
										: part.text}
								</pre>
							))}
						</section>
					)}
					<DialogFooter>
						<Button type="button" variant="outline" onClick={onClose}>
							Close
						</Button>
						<Button type="submit" disabled={call.isPending}>
							{call.isPending ? "Calling…" : "Call"}
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}

function Opened({ tool }: { tool: ToolInfo }) {
	return (
		<div className="grid gap-6 py-1 pl-8 md:grid-cols-2">
			<div className="flex flex-col gap-1.5">
				<Eyebrow>Covers</Eyebrow>
				{tool.covers.map((c) => (
					<div key={c.method} className="flex items-baseline gap-2">
						<code className="rounded-sm bg-muted px-1.5 font-mono text-xs">
							{c.method}
						</code>
						<span className="text-muted-foreground">{c.summary}</span>
					</div>
				))}
			</div>
			<div className="flex flex-col gap-1.5">
				<Eyebrow>Used by</Eyebrow>
				{tool.used_by.length === 0 ? (
					<span className="text-muted-foreground">No feature yet.</span>
				) : (
					tool.used_by.map((f) => (
						<div key={f.feature} className="flex items-baseline gap-2">
							<span>{f.title}</span>
							{f.also_needs.length > 0 && (
								<span className="text-muted-foreground">
									with {f.also_needs.join(", ")}
								</span>
							)}
						</div>
					))
				)}
			</div>
		</div>
	);
}

export function Tools({ id, admin }: { id: string; admin: boolean }) {
	const { user } = useAuth();
	const tools = useTools(id);
	const access = useToolAccess(id);
	const [open, setOpen] = useState<string | null>(null);
	const [trying, setTrying] = useState<ToolInfo | null>(null);

	if (tools.isPending) {
		return (
			<div className="flex justify-center p-10">
				<Spinner />
			</div>
		);
	}
	if (tools.isError) {
		return (
			<p role="alert" className="text-destructive">
				{problemMessage(tools.error)}
			</p>
		);
	}
	const toggle = (tool: ToolInfo, role: Role, on: boolean) => {
		const roles = ROLES.map((r) => r.role).filter((r) =>
			r === role ? on : tool.roles[r],
		);
		access.mutate({ [tool.name]: roles });
	};
	const changed = tools.data.tools.some((t) => !t.defaults);
	const opens = (tool: ToolInfo) =>
		tool.covers.length > 0 || tool.used_by.length > 0;

	return (
		<Card>
			<CardHeader className="flex flex-row items-start gap-3">
				<div className="flex flex-1 flex-col gap-1.5">
					<CardTitle>Tools</CardTitle>
					<CardDescription>
						Which roles may call each tool. Open a tool to see what it covers
						and which features need it.
						{tools.data.changed &&
							` Changed by ${tools.data.changed.by ?? "a deleted user"}, ${ago(tools.data.changed.at)}.`}
					</CardDescription>
				</div>
				{admin && changed && (
					<Button
						size="sm"
						variant="ghost"
						disabled={access.isPending}
						onClick={() => access.mutate(null)}
					>
						Back to the defaults
					</Button>
				)}
			</CardHeader>
			<CardContent className="flex flex-col gap-3">
				{access.isError && (
					<p role="alert" className="text-destructive">
						{problemMessage(access.error)}
					</p>
				)}
				{tools.data.tools.length === 0 ? (
					<p className="text-muted-foreground">
						This connection offers no tools.
					</p>
				) : (
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Tool</TableHead>
								<TableHead>Kind</TableHead>
								{ROLES.map((r) => (
									<TableHead key={r.role}>{r.title.slice(0, -1)}</TableHead>
								))}
								<TableHead className="text-right" />
							</TableRow>
						</TableHeader>
						<TableBody>
							{tools.data.tools.map((tool) => {
								const opened = open === tool.name;
								const mine = user ? tool.roles[user.role] : false;
								return (
									<Fragment key={tool.name}>
										<TableRow>
											<TableCell>
												<div className="flex items-start gap-2">
													{opens(tool) ? (
														<Button
															size="icon"
															variant="ghost"
															className="size-6"
															aria-expanded={opened}
															aria-label={`${opened ? "Close" : "Open"} ${tool.title}`}
															onClick={() => setOpen(opened ? null : tool.name)}
														>
															{opened ? <ChevronDown /> : <ChevronRight />}
														</Button>
													) : (
														<span className="size-6 shrink-0" />
													)}
													<div>
														<div className="font-medium">{tool.title}</div>
														<div className="text-muted-foreground">
															{tool.description}
														</div>
													</div>
												</div>
											</TableCell>
											<TableCell>
												<div className="flex flex-wrap gap-1">
													<Badge tone={KINDS[tool.kind].tone}>
														{KINDS[tool.kind].text}
													</Badge>
													{tool.destructive && (
														<Badge
															tone="destructive"
															title="This tool says what it does cannot be undone"
														>
															Destructive
														</Badge>
													)}
												</div>
											</TableCell>
											{ROLES.map((r) => (
												<TableCell key={r.role}>
													<Switch
														aria-label={`${tool.title} for ${r.title}`}
														checked={tool.roles[r.role]}
														disabled={!admin || access.isPending}
														onCheckedChange={(on) => toggle(tool, r.role, on)}
													/>
												</TableCell>
											))}
											<TableCell className="text-right">
												{tool.by_name && (
													<Button
														size="sm"
														variant="outline"
														disabled={!mine}
														aria-label={`Try ${tool.title}`}
														onClick={() => setTrying(tool)}
													>
														Try
													</Button>
												)}
											</TableCell>
										</TableRow>
										{opened && (
											<TableRow>
												<TableCell colSpan={ROLES.length + 3}>
													<Opened tool={tool} />
												</TableCell>
											</TableRow>
										)}
									</Fragment>
								);
							})}
						</TableBody>
					</Table>
				)}
				<p className="text-muted-foreground">
					A tool with every switch off cannot be called. Destructive marks a
					tool that says what it does cannot be undone.
				</p>
			</CardContent>
			{trying && <Try id={id} tool={trying} onClose={() => setTrying(null)} />}
		</Card>
	);
}
