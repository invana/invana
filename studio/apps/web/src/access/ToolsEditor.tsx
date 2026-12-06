/**
 * What a policy's agents may do with each tool: **Allow** runs it, **Ask** waits for the person, **Deny**
 * refuses it. The policy's Tools tab and the New policy wizard's third step both edit with it.
 *
 *     <ToolsEditor value={draft} onChange={setDraft} layout="tab" why={suggestion.why} />
 *
 * An MCP server's tools: a server just added starts with every tool at Deny, and is held here until one is
 * named. A tool off in Settings is off for everyone, so it reads Deny here and cannot be changed. A
 * suggestion starts at Deny. Invana's own tools, by skill (the tab only): each is Allow until the policy
 * names it; setting one back to Allow drops its name. Without `onChange` every control is read-only.
 */

import {
	Badge,
	Button,
	linkVariants,
	SegmentedControl,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Plus, Server, Sparkles } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { useSkills } from "@/agents/queries";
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
	TOOL_MODES,
	type ToolMode,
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

/** Why a suggested tool starts at Deny: at the foot of the Tools step's last panel. */
const STARTS_AT_DENY = (
	<span className="text-muted-foreground text-sm">
		A suggestion starts at Deny: a tool can send data out, so you pick Allow, or
		Ask to approve each call.
	</span>
);

type Mode = ToolMode;

/** A tool's mode in the policy: as named, else Allow for Invana's own (`connection` null) and Deny for an MCP tool. */
function modeOf(
	value: PolicyIn,
	connection: string | null,
	tool: string,
): Mode {
	const named = value.tools.find(
		(t) => (t.connection_id ?? null) === connection && t.tool === tool,
	);
	return named?.mode ?? (connection === null ? "allow" : "deny");
}

/** The policy with one tool's mode set; Invana's own tool set to Allow is no longer named, as Allow is its default. */
function withMode(
	value: PolicyIn,
	connection: string | null,
	tool: string,
	mode: Mode,
): PolicyIn {
	const same = (t: PolicyIn["tools"][number]) =>
		(t.connection_id ?? null) === connection && t.tool === tool;
	if (connection === null && mode === "allow")
		return { ...value, tools: value.tools.filter((t) => !same(t)) };
	return {
		...value,
		tools: value.tools.some(same)
			? value.tools.map((t) => (same(t) ? { ...t, mode } : t))
			: [...value.tools, { connection_id: connection, tool, mode }],
	};
}

/**
 * Allow · Ask · Deny for one tool, the kit's three-way control. `held`: off in Settings, so it reads Deny and
 * cannot be changed here. Without `onChange` it is read-only.
 */
function ModeControl({
	tool,
	mode,
	held = false,
	onChange,
}: {
	tool: string;
	mode: Mode;
	held?: boolean;
	onChange?: (mode: Mode) => void;
}) {
	return (
		<SegmentedControl
			aria-label={`Mode for ${tool}`}
			size="xs"
			options={
				held ? TOOL_MODES.map((o) => ({ ...o, disabled: true })) : TOOL_MODES
			}
			value={held ? "deny" : mode}
			readOnly={!onChange}
			onValueChange={(next) => onChange?.(next as Mode)}
		/>
	);
}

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
							foot={i === shown.length - 1 ? STARTS_AT_DENY : undefined}
						/>
					))}
					{shown.length === 0 && (
						<StepPanel title="2 · Tools">
							<span className="text-muted-foreground text-sm">
								pick a server first
							</span>
							{STARTS_AT_DENY}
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
							note="A server added starts with every tool at Deny."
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
						· a server's tool starts at Deny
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
				<InvanaTools value={value} onChange={onChange} />
			</div>
			<div className="flex flex-col gap-4">
				<StepPanel title="What a call may carry">
					<span className="text-sm">
						No more than the Models tab allows, and no more than the server's
						cap. A stand-in such as PERSON_1 is swapped back only for a field
						Readable on both; a Masked name stays a stand-in in the call.
					</span>
				</StepPanel>
				<StepPanel title="Settings, this policy, the cap">
					<dl className="flex flex-col text-sm">
						{[
							["Settings", "on or off, for Studio and agents alike"],
							[
								"This policy",
								"Allow runs it · Ask waits for you · Deny refuses",
							],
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
						The strictest wins: off in Settings is Deny.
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
					<TableHead>Mode</TableHead>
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
							<ModeControl
								tool={t.name}
								mode={modeOf(value, server.id, t.name)}
								held={!t.on}
								onChange={
									onChange &&
									((mode) => onChange(withMode(value, server.id, t.name, mode)))
								}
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

/**
 * Invana's own tools, by skill: each Allow until the policy names it Ask or Deny. A tool in more than one skill
 * (`propose`) is one row, its skills listed.
 */
function InvanaTools({
	value,
	onChange,
}: {
	value: PolicyIn;
	onChange?: (next: PolicyIn) => void;
}) {
	const skills = useSkills();
	if (skills.isPending) return <Loading />;
	if (skills.isError) return <ErrorAlert error={skills.error} />;
	const tools = new Map<string, string[]>();
	for (const s of skills.data)
		for (const { name } of s.tools)
			tools.set(name, [...(tools.get(name) ?? []), s.name]);
	return (
		<StepPanel
			title={
				<span className="flex items-center gap-2">
					<Sparkles aria-hidden className="size-3.5 text-primary" />
					Invana · its own tools
				</span>
			}
			hint="Allow until this policy names one"
		>
			<div className="overflow-x-auto border">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Tool</TableHead>
							<TableHead>Mode</TableHead>
							<TableHead>Skill</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{[...tools].map(([tool, of]) => (
							<TableRow key={tool}>
								<TableCell className="font-mono">{tool}</TableCell>
								<TableCell>
									<ModeControl
										tool={tool}
										mode={modeOf(value, null, tool)}
										onChange={
											onChange &&
											((mode) => onChange(withMode(value, null, tool, mode)))
										}
									/>
								</TableCell>
								<TableCell className="font-mono text-muted-foreground text-sm">
									{of.join(" · ")}
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			</div>
		</StepPanel>
	);
}
