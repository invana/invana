/**
 * Which tools of the person's MCP servers a policy's agents may call. The policy's Tools tab and the New
 * policy wizard's third step both edit with it.
 *
 *     <ToolsEditor value={draft} onChange={setDraft} layout="tab" why={suggestion.why} />
 *
 * A tool not switched on is Hidden; a server just added starts with every tool off and is held here until
 * one is switched on. A tool off in Settings is off for everyone, so its switch here is off too. A
 * suggestion is never switched on for the person. Without `onChange` every switch is read-only.
 */

import { Switch } from "@invana/forms";
import {
	Badge,
	Button,
	linkVariants,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Plus, Server } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { PolicyName } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import {
	type Connection,
	useConnections,
	useTools,
} from "@/connections/queries";
import {
	ChoiceList,
	ChoicePopover,
	PlaceTag,
	RemovableChip,
	StepPanel,
	Suggested,
} from "./parts";
import { accessPaths } from "./paths";
import { type PolicyIn, useOverview, usePolicies } from "./queries";

const VERB: Record<string, string> = {
	read: "Read",
	create: "Create",
	update: "Update",
	delete: "Delete",
};

/** A verb's colour: reading is muted, making is a warning, deleting is destructive. */
const VERB_TONE: Record<string, "muted" | "warning" | "destructive"> = {
	read: "muted",
	create: "warning",
	update: "warning",
	delete: "destructive",
};

/** Why a suggested tool is left off: at the foot of the Tools step's last panel. */
const NEVER_ON = (
	<span className="text-muted-foreground text-sm">
		A suggestion is never switched on for you: a tool can send data out, so you
		switch it on.
	</span>
);

interface Props {
	value: PolicyIn;
	/** Left out: read-only. */
	onChange?: (next: PolicyIn) => void;
	layout: "tab" | "steps";
	/** `server/tool` → the words a drafted tool came from. */
	why?: Record<string, string>;
}

export function ToolsEditor({ value, onChange, layout, why }: Props) {
	const connections = useConnections();
	const overview = useOverview();
	const policies = usePolicies();
	const [added, setAdded] = useState<string[]>([]);
	if (connections.isPending) return <Loading />;
	if (connections.isError) return <ErrorAlert error={connections.error} />;

	const servers = connections.data.filter((c) => c.category === "tools");
	const shown = servers.filter(
		(s) =>
			added.includes(s.id) || value.tools.some((t) => t.connection_id === s.id),
	);
	const toggle = (id: string, on: boolean) => {
		if (on) return setAdded([...added, id]);
		setAdded(added.filter((a) => a !== id));
		onChange?.({
			...value,
			tools: value.tools.filter((t) => t.connection_id !== id),
		});
	};
	const suggested = (s: Connection) => {
		const hit = why
			? Object.keys(why).find((k) => k.startsWith(`${s.name}/`))
			: undefined;
		return hit ? why?.[hit] : undefined;
	};
	// "Cloud · cap Cloud safe": where a call goes, and the most it may carry.
	const reach = (s: Connection) => {
		const dest = overview.data?.destinations.find((d) => d.id === s.id);
		const cap = dest?.cap_id
			? policies.data?.find((p) => p.id === dest.cap_id)?.name
			: undefined;
		return `${dest?.private ? "Private" : "Cloud"} · ${cap ? `cap ${cap}` : "sees nothing"}`;
	};
	const choices = (
		<ChoiceList
			empty="You have no MCP server connected."
			choices={servers.map((s) => ({
				id: s.id,
				label: s.name,
				hint: reach(s),
				why: suggested(s),
				checked: shown.includes(s),
			}))}
			onToggle={onChange && toggle}
		/>
	);

	if (layout === "steps")
		return (
			<div className="grid grid-cols-[400px_minmax(0,1fr)] items-start gap-5">
				<StepPanel title="1 · Which MCP servers">{choices}</StepPanel>
				<div className="flex min-w-0 flex-col gap-4">
					{shown.map((s, i) => (
						<ServerSection
							key={s.id}
							server={s}
							value={value}
							onChange={onChange}
							why={why}
							steps
							foot={i === shown.length - 1 ? NEVER_ON : undefined}
						/>
					))}
					{shown.length === 0 && (
						<StepPanel title="2 · Tools">
							<span className="text-muted-foreground text-sm">
								pick a server first
							</span>
							{NEVER_ON}
						</StepPanel>
					)}
				</div>
			</div>
		);

	return (
		<div className="grid grid-cols-[minmax(0,1fr)_400px] items-start gap-5">
			<div className="flex min-w-0 flex-col gap-4">
				<div className="flex flex-wrap items-center gap-2">
					<span>May call tools on</span>
					{shown.map((s) => (
						<RemovableChip
							key={s.id}
							icon={<Server aria-hidden />}
							label={s.name}
							onRemove={onChange && (() => toggle(s.id, false))}
						/>
					))}
					{onChange && (
						<ChoicePopover
							title="Add an MCP server"
							note="A server added starts with every tool off."
							trigger={
								<Button size="sm" variant="outline">
									<Plus />
									Add an MCP server
								</Button>
							}
						>
							{choices}
						</ChoicePopover>
					)}
					<span className="text-muted-foreground">
						· a tool not switched on is Hidden
					</span>
				</div>
				{shown.map((s) => (
					<ServerSection
						key={s.id}
						server={s}
						value={value}
						onChange={onChange}
						why={why}
						steps={false}
					/>
				))}
			</div>
			<div className="flex flex-col gap-4">
				<StepPanel title="What a call may carry">
					<span className="text-sm">
						No more than the Models tab allows, and no more than the server's
						cap. A stand-in such as PERSON_1 is swapped back only for a field
						Readable on both; a Masked name stays a stand-in in the call.
					</span>
				</StepPanel>
				<StepPanel title="Three switches, one call">
					<dl className="flex flex-col text-sm">
						{[
							["Settings", "is the tool on in this install? (admin)"],
							["This policy", "may these agents call it?"],
							["The server's cap", "what may a call to it carry?"],
						].map(([what, asks]) => (
							<div
								key={what}
								className="grid grid-cols-[110px_minmax(0,1fr)] gap-2 border-b py-1.5 last:border-b-0"
							>
								<dt className="text-muted-foreground">{what}</dt>
								<dd>{asks}</dd>
							</div>
						))}
					</dl>
					<span className="text-muted-foreground text-sm">
						A call goes through only when all three allow it.
					</span>
				</StepPanel>
			</div>
		</div>
	);
}

function ServerSection({
	server,
	value,
	onChange,
	why,
	steps,
	foot,
}: {
	server: Connection;
	value: PolicyIn;
	onChange?: (next: PolicyIn) => void;
	why?: Record<string, string>;
	steps: boolean;
	/** A muted line at the panel's foot. */
	foot?: ReactNode;
}) {
	const tools = useTools(server.id);
	const overview = useOverview();
	const policies = usePolicies();
	const dest = overview.data?.destinations.find((d) => d.id === server.id);
	const cap = dest?.cap_id
		? policies.data?.find((p) => p.id === dest.cap_id)?.name
		: undefined;
	const on = (tool: string) =>
		value.tools.some(
			(t) => t.connection_id === server.id && t.tool === tool && t.on,
		);
	const set = (tool: string, next: boolean) => {
		const listed = value.tools.some(
			(t) => t.connection_id === server.id && t.tool === tool,
		);
		onChange?.({
			...value,
			tools: listed
				? value.tools.map((t) =>
						t.connection_id === server.id && t.tool === tool
							? { ...t, on: next }
							: t,
					)
				: [...value.tools, { connection_id: server.id, tool, on: next }],
		});
	};

	const table = tools.isPending ? (
		<Loading />
	) : tools.isError ? (
		<ErrorAlert error={tools.error} />
	) : (
		<Table>
			<TableHeader>
				<TableRow>
					<TableHead>Tool</TableHead>
					<TableHead>Verb</TableHead>
					{!steps && <TableHead>Does</TableHead>}
					<TableHead>May call</TableHead>
					<TableHead />
				</TableRow>
			</TableHeader>
			<TableBody>
				{tools.data.tools.map((t) => (
					<TableRow key={t.name}>
						<TableCell className="font-mono">{t.name}</TableCell>
						<TableCell>
							<Badge
								variant="outline"
								size="sm"
								tone={VERB_TONE[t.kind] ?? "warning"}
							>
								{VERB[t.kind] ?? t.kind}
							</Badge>
						</TableCell>
						{!steps && (
							<TableCell className="text-muted-foreground text-sm">
								{t.title || t.description}
							</TableCell>
						)}
						<TableCell>
							<Switch
								aria-label={`May call ${t.name}`}
								checked={t.on && on(t.name)}
								disabled={!onChange || !t.on}
								onCheckedChange={(next) => set(t.name, next)}
							/>
						</TableCell>
						<TableCell className="text-sm">
							{t.on ? (
								<Suggested why={why?.[`${server.name}/${t.name}`]} />
							) : (
								<span className="text-muted-foreground">
									off for everyone in{" "}
									<Link
										className={linkVariants()}
										to={{
											search: `?settings=connections/${server.id}/tools`,
										}}
									>
										Settings › {server.name} › Tools
									</Link>
								</span>
							)}
						</TableCell>
					</TableRow>
				))}
				{tools.data.tools.length === 0 && (
					<TableRow>
						<TableCell colSpan={5} className="text-muted-foreground">
							{server.name} offers no tools.
						</TableCell>
					</TableRow>
				)}
			</TableBody>
		</Table>
	);

	if (steps)
		return (
			<StepPanel title={`2 · Tools in ${server.name}`}>
				<div className="overflow-x-auto border">{table}</div>
				{foot}
			</StepPanel>
		);
	return (
		<StepPanel
			title={
				<span className="flex items-center gap-2">
					{server.name} · MCP server
					{dest && <PlaceTag isPrivate={dest.private} />}
				</span>
			}
			aside={
				dest &&
				(cap ? (
					<span className="flex items-center gap-1.5 text-sm">
						<span className="text-muted-foreground">cap</span>
						<PolicyName name={cap} to={accessPaths.policy(dest.cap_id ?? "")} />
					</span>
				) : (
					<Badge variant="soft" size="sm" tone="warning">
						sees nothing
					</Badge>
				))
			}
		>
			<div className="overflow-x-auto border">{table}</div>
		</StepPanel>
	);
}
