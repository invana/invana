/**
 * The pieces every Access policy page shares, each a composition of kit parts.
 *
 * | Piece | Shows |
 * |---|---|
 * | `KIND` | a destination's or sees-nothing item's kind in words |
 * | `DestinationChip` | an LLM provider or MCP server: its name, kind, and Private or Cloud |
 * | `AgentChip` | an agent, by name |
 * | `PolicyChip` | a policy, by name; opens it when `onOpen` is given |
 * | `Suggested` | the **suggested** mark on a drafted row, with the words it came from |
 * | `ChoiceList` | a checkbox card per thing a policy may cover: a model, a file store, an MCP server |
 * | `StepPanel` | one bordered part of an Access page: its eyebrow (`1 · Which models`), a hint, its body |
 * | `AccessHeader` | a page's header strip: its icon, name, one muted line, its actions |
 * | `StripTabs` | a page's tabs, underlined, each with a muted count (`Models 1 model`) |
 * | `Note` | one bordered line of help or warning, with its icon |
 * | `RemovableChip` | a thing a policy covers, with × to drop it: `Sees case-files › CaseFiles ×` |
 * | `ChoiceDialog` | a `ChoiceList` in a modal, for a policy tab's **+ Add** |
 * | `modelLabel` | `Graph › Model` |
 */

import { Checkbox } from "@invana/forms";
import {
	Badge,
	Button,
	cn,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Eyebrow,
	ResourceChip,
	Tabs,
	TabsList,
	TabsTrigger,
	Tooltip,
	TooltipContent,
	TooltipTrigger,
} from "@invana/ui";
import { Bot, Server, Shield, X } from "lucide-react";
import type { ReactNode } from "react";

export const KIND: Record<string, string> = {
	agent: "agent",
	llm: "LLM provider",
	mcp: "MCP server",
};

export const modelLabel = (graph: string, model: string) =>
	`${graph} › ${model}`;

export function DestinationChip({
	name,
	kind,
	isPrivate,
}: {
	name: string;
	/** `llm` or `mcp`; unknown when the engine does not say. */
	kind?: string;
	isPrivate?: boolean | null;
}) {
	return (
		<ResourceChip
			icon={<Server className="size-3" aria-hidden />}
			name={name}
			kind={kind ? KIND[kind] : undefined}
			tag={
				isPrivate == null
					? undefined
					: {
							label: isPrivate ? "Private" : "Cloud",
							tone: isPrivate ? "success" : "info",
						}
			}
		/>
	);
}

export function AgentChip({ name }: { name: string }) {
	return (
		<ResourceChip
			icon={<Bot className="size-3" aria-hidden />}
			name={name}
			kind="agent"
		/>
	);
}

export function PolicyChip({
	name,
	onOpen,
}: {
	name: string;
	onOpen?: () => void;
}) {
	return (
		<ResourceChip
			icon={<Shield className="size-3" aria-hidden />}
			name={name}
			kind="policy"
			onOpen={onOpen}
		/>
	);
}

/** A drafted row's mark, with the words in the instructions it came from. */
export function Suggested({ why }: { why: string | undefined }) {
	if (why === undefined) return null;
	return (
		<Tooltip>
			<TooltipTrigger asChild>
				<Badge variant="soft" size="xs" tone="info">
					suggested
				</Badge>
			</TooltipTrigger>
			{why && <TooltipContent>“{why}”</TooltipContent>}
		</Tooltip>
	);
}

export interface Choice {
	id: string;
	label: ReactNode;
	/** One muted fact after the label: `S3`, `4 tools`. */
	hint?: ReactNode;
	/** The words a drafted choice came from; `undefined` when it was not suggested. */
	why?: string;
	checked: boolean;
}

export function ChoiceList({
	choices,
	onToggle,
	empty,
}: {
	choices: Choice[];
	/** Left out: read-only. */
	onToggle?: (id: string, on: boolean) => void;
	empty: string;
}) {
	if (choices.length === 0)
		return <p className="text-muted-foreground text-sm">{empty}</p>;
	return (
		<ul className="flex flex-col gap-2">
			{choices.map((c) => {
				const id = `choice-${c.id}`;
				return (
					<li key={c.id}>
						<label
							htmlFor={id}
							className={cn(
								"grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2.5 rounded-control border px-2.5 py-2",
								c.checked && "border-primary bg-secondary",
								onToggle && "cursor-pointer",
							)}
						>
							<Checkbox
								id={id}
								checked={c.checked}
								disabled={!onToggle}
								onCheckedChange={(on) => onToggle?.(c.id, on === true)}
							/>
							<span className="flex min-w-0 flex-col gap-0.5">
								<span className="truncate font-semibold">{c.label}</span>
								{c.hint && (
									<span className="truncate text-muted-foreground text-sm">
										{c.hint}
									</span>
								)}
							</span>
							<Suggested why={c.why} />
						</label>
					</li>
				);
			})}
		</ul>
	);
}

/** One bordered part of a New policy step, under its eyebrow: `1 · Which models · every Graph`. */
export function StepPanel({
	title,
	hint,
	aside,
	children,
}: {
	title: ReactNode;
	/** One muted line under the title: what is left out. */
	hint?: ReactNode;
	/** At the eyebrow's right: a control that applies to the whole panel. */
	aside?: ReactNode;
	children: ReactNode;
}) {
	return (
		<section className="flex min-w-0 flex-col gap-2 border bg-card px-4 py-3.5">
			<div className="flex flex-wrap items-center gap-2">
				<Eyebrow>{title}</Eyebrow>
				{aside && <span className="ml-auto">{aside}</span>}
			</div>
			{hint && <span className="text-muted-foreground text-sm">{hint}</span>}
			{children}
		</section>
	);
}

/**
 * A tab's **+ Add**: the choices in a modal; each toggle applies at once, Done closes it. With `action`, a
 * pick applies only on that button, so the footer is Cancel and the action instead.
 */
export function ChoiceDialog({
	title,
	note,
	onClose,
	action,
	children,
}: {
	title: string;
	/** What a choice added starts at. */
	note: string;
	onClose: () => void;
	/** The button that applies the pick; none: each choice applies as it is toggled. */
	action?: ReactNode;
	children: ReactNode;
}) {
	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<DialogHeader>
					<DialogTitle>{title}</DialogTitle>
					<DialogDescription>{note}</DialogDescription>
				</DialogHeader>
				{children}
				<DialogFooter>
					{action ? (
						<>
							<Button variant="outline" onClick={onClose}>
								Cancel
							</Button>
							{action}
						</>
					) : (
						<Button onClick={onClose}>Done</Button>
					)}
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}

/** A time the engine stored: the time alone today, else the date and time. */
export function when(iso: string) {
	const at = new Date(iso);
	return at.toDateString() === new Date().toDateString()
		? at.toLocaleTimeString(undefined, { timeStyle: "short" })
		: at.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** A page's header strip: its icon, name, one muted line, and its actions at the right. */
export function AccessHeader({
	/** Left out: the shield; `null`: none. */
	icon,
	title,
	lead,
	actions,
}: {
	icon?: ReactNode;
	title: ReactNode;
	lead?: ReactNode;
	actions?: ReactNode;
}) {
	return (
		<header className="flex min-h-[52px] shrink-0 flex-wrap items-center gap-2.5 border-b bg-card px-6 py-2.5 [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-muted-foreground">
			{icon === undefined ? <Shield aria-hidden /> : icon}
			<h1 className="font-semibold text-[22px]">{title}</h1>
			{lead && <span className="text-muted-foreground text-sm">{lead}</span>}
			<span className="flex-1" />
			{actions && <span className="flex items-center gap-2">{actions}</span>}
		</header>
	);
}

export interface StripTab {
	key: string;
	label: ReactNode;
	/** Muted after the label: `1 model`, `3 tools`. */
	count?: ReactNode;
}

/**
 * A page's tabs, underlined, as the boards draw them. The kit's `Tabs` has no underline variant yet, so the
 * strip is styled here; it moves to the kit as `variant="underline"` once kit releases resume.
 */
export function StripTabs({
	tabs,
	value,
	onValueChange,
}: {
	tabs: StripTab[];
	value: string;
	onValueChange: (key: string) => void;
}) {
	return (
		<Tabs value={value} onValueChange={onValueChange}>
			<TabsList className="h-control-lg w-full shrink-0 justify-start rounded-none border-b bg-card p-0 px-4">
				{tabs.map((t) => (
					<TabsTrigger
						key={t.key}
						value={t.key}
						className="h-control-lg gap-2 rounded-none px-3.5 data-[state=active]:bg-transparent data-[state=active]:font-semibold data-[state=active]:text-foreground data-[state=active]:shadow-[inset_0_-2px_0_var(--color-primary)] data-[state=active]:ring-0"
					>
						<span>{t.label}</span>
						{t.count !== undefined && (
							<span className="font-normal text-muted-foreground text-sm">
								{t.count}
							</span>
						)}
					</TabsTrigger>
				))}
			</TabsList>
		</Tabs>
	);
}

/** One bordered line of help or warning, with its icon. */
export function Note({
	icon,
	children,
}: {
	icon: ReactNode;
	children: ReactNode;
}) {
	return (
		<div className="flex items-start gap-2 border px-3 py-2 text-muted-foreground text-sm [&>svg]:size-3.5 [&>svg]:shrink-0">
			{icon}
			<span>{children}</span>
		</div>
	);
}

/** A thing a policy covers, with × to drop it: `case-files › CaseFiles ×`. */
export function RemovableChip({
	icon,
	label,
	hint,
	onRemove,
}: {
	icon?: ReactNode;
	label: ReactNode;
	hint?: ReactNode;
	/** Left out: read-only, no ×. */
	onRemove?: () => void;
}) {
	return (
		<span className="inline-flex h-7 items-center gap-1.5 rounded-control border border-primary bg-secondary px-2.5 [&>svg]:size-3.5 [&>svg]:text-muted-foreground">
			{icon}
			<b>{label}</b>
			{hint && <span className="text-muted-foreground text-sm">{hint}</span>}
			{onRemove && (
				<button
					type="button"
					aria-label={`Drop ${typeof label === "string" ? label : "it"}`}
					className="text-muted-foreground hover:text-foreground"
					onClick={onRemove}
				>
					<X className="size-3.5" />
				</button>
			)}
		</span>
	);
}
