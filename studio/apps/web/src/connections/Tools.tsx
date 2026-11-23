/**
 * A tool connection's tools: each with a read or write badge and, for admins,
 * a switch that allows it and Try, which calls it from a form built from its
 * input schema and shows the result. Read tools are allowed by default; the
 * engine records every call.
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
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { type FormEvent, useState } from "react";
import { type ToolInfo, useAllowTools, useCallTool, useTools } from "./queries";

interface Property {
	type?: string;
	title?: string;
	description?: string;
}

interface Schema {
	properties?: Record<string, Property>;
	required?: string[];
}

function Mark({ tool }: { tool: ToolInfo }) {
	if (tool.destructive) return <Badge tone="destructive">Destructive</Badge>;
	if (tool.read_only) return <Badge tone="info">Read</Badge>;
	return <Badge tone="warning">Write</Badge>;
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
	const properties = Object.entries(schema.properties ?? {});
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
						<DialogTitle>Try {tool.title ?? tool.name}</DialogTitle>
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
										placeholder={property.type === "array" ? "[]" : "{}"}
										value={values[name] ?? ""}
										onChange={(e) =>
											setValues({ ...values, [name]: e.target.value })
										}
									/>
								) : (
									<Input
										id={`arg-${name}`}
										type={
											property.type === "number" || property.type === "integer"
												? "number"
												: "text"
										}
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

export function Tools({ id, admin }: { id: string; admin: boolean }) {
	const tools = useTools(id);
	const allow = useAllowTools(id);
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
	const allowed = tools.data.tools.filter((t) => t.allowed).map((t) => t.name);
	const toggle = (tool: ToolInfo, on: boolean) =>
		allow.mutate(
			on ? [...allowed, tool.name] : allowed.filter((n) => n !== tool.name),
		);

	return (
		<Card>
			<CardHeader>
				<CardTitle>Tools</CardTitle>
				<CardDescription>
					{tools.data.defaults
						? "Read tools are allowed; write tools stay off until an admin allows them."
						: "An admin chose which tools may be called."}
				</CardDescription>
			</CardHeader>
			<CardContent className="flex flex-col gap-3">
				{allow.isError && (
					<p role="alert" className="text-destructive">
						{problemMessage(allow.error)}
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
								<TableHead>Allowed</TableHead>
								{admin && <TableHead className="text-right" />}
							</TableRow>
						</TableHeader>
						<TableBody>
							{tools.data.tools.map((tool) => (
								<TableRow key={tool.name}>
									<TableCell>
										<div className="font-medium">{tool.title ?? tool.name}</div>
										<div className="text-muted-foreground">
											{tool.description}
										</div>
									</TableCell>
									<TableCell>
										<Mark tool={tool} />
									</TableCell>
									<TableCell>
										<Switch
											aria-label={`Allow ${tool.name}`}
											checked={tool.allowed}
											disabled={!admin || allow.isPending}
											onCheckedChange={(on) => toggle(tool, on)}
										/>
									</TableCell>
									{admin && (
										<TableCell className="text-right">
											<Button
												size="sm"
												variant="outline"
												disabled={!tool.allowed}
												aria-label={`Try ${tool.name}`}
												onClick={() => setTrying(tool)}
											>
												Try
											</Button>
										</TableCell>
									)}
								</TableRow>
							))}
						</TableBody>
					</Table>
				)}
				{admin && !tools.data.defaults && (
					<Button
						size="sm"
						variant="ghost"
						className="self-start"
						disabled={allow.isPending}
						onClick={() => allow.mutate(null)}
					>
						Back to the defaults
					</Button>
				)}
			</CardContent>
			{trying && <Try id={id} tool={trying} onClose={() => setTrying(null)} />}
		</Card>
	);
}
