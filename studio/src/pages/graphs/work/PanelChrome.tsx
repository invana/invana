/**
 * The chrome every work panel shares (`Agents at Work` hi-fi, page 2).
 *
 * The wireframes give all five work surfaces — Projects · Tasks · Agents ·
 * Workflows · Skills — the same four-band skeleton, and the only thing that
 * changes between them is what goes *inside* each band:
 *
 * | Band | Component | What it carries |
 * |---|---|---|
 * | filters | {@link FilterChipRow} | `status ▾` `assignee ▾` … and the count on the right |
 * | body | the panel's own list | rows, tabs, detail |
 * | actions | {@link PanelActionBar} | one primary, then outlines, then a ghost pushed right |
 * | status | {@link PanelStatusBar} | the 28px line: where you are · live counts · the shortcut |
 *
 * Factoring them here is what keeps the five panels *looking* like one app:
 * before this, each grew its own footer and they drifted in height, weight and
 * order. Nothing in this file knows about any noun — that is the point.
 */

import { TabsList, TabsTrigger, cn } from "@invana/ui";
import { Bot, Check, ChevronRight, User, X } from "lucide-react";
import type { ElementType, ReactNode } from "react";

// ── Filters ──────────────────────────────────────────────────────────────────

export interface FilterChipOption {
	value: string;
	label: string;
}

/**
 * One `status ▾` chip. A `<select>` under a chip-shaped skin rather than a
 * popover: the wireframe's affordance is a chip with a caret, and the native
 * control brings keyboarding and mobile for free.
 */
export function FilterChip({
	label,
	value,
	options,
	onChange,
}: {
	label: string;
	value: string;
	options: FilterChipOption[];
	onChange: (value: string) => void;
}) {
	const active = value !== "";
	const current = options.find((o) => o.value === value);
	return (
		<span
			className={cn(
				// Same geometry as {@link DetailStatus} — square, 11px/600. A filter
				// and a status are both "a word about state", and the hi-fi draws them
				// identically; giving the filter its own pill shape would invent a
				// third chip nobody asked for.
				"relative inline-flex items-center gap-1 whitespace-nowrap border px-2.5 py-0.5 text-[11px] font-semibold leading-none",
				active
					? "border-primary/25 bg-primary/15 text-primary"
					: "border-border text-muted-foreground",
			)}
		>
			<span>{current ? current.label : label}</span>
			<span aria-hidden>▾</span>
			<select
				value={value}
				onChange={(e) => onChange(e.target.value)}
				aria-label={label}
				className="absolute inset-0 cursor-pointer opacity-0"
			>
				<option value="">{label}</option>
				{options.map((option) => (
					<option key={option.value} value={option.value}>
						{option.label}
					</option>
				))}
			</select>
		</span>
	);
}

/** A chip that toggles rather than selects — `show ephemeral`. */
export function ToggleChip({
	label,
	checked,
	onChange,
}: {
	label: string;
	checked: boolean;
	onChange: (checked: boolean) => void;
}) {
	return (
		<button
			type="button"
			onClick={() => onChange(!checked)}
			aria-pressed={checked}
			className={cn(
				"inline-flex items-center whitespace-nowrap border px-2.5 py-0.5 text-[11px] font-semibold leading-none",
				checked
					? "border-primary/25 bg-primary/15 text-primary"
					: "border-border text-muted-foreground hover:text-foreground",
			)}
		>
			{label}
		</button>
	);
}

/** The filter band: chips left, a count pushed right. */
export function FilterChipRow({
	children,
	count,
}: {
	children: ReactNode;
	count?: ReactNode;
}) {
	return (
		<div className="flex shrink-0 flex-wrap items-center gap-1.5 px-3 py-2 text-xs text-muted-foreground">
			{children}
			{count ? (
				<span className="ml-auto text-muted-foreground">{count}</span>
			) : null}
		</div>
	);
}

// ── Action bar ───────────────────────────────────────────────────────────────

export interface PanelAction {
	key: string;
	label: string;
	onClick: () => void;
	/** 14px lucide glyph, left of the label — the hi-fi labels every action. */
	icon?: ElementType;
	/** The one filled button. At most one per bar — the wireframes never show two. */
	primary?: boolean;
	/** Pushed to the right edge, drawn quiet — `Archive`, `Retire…`. */
	trailing?: boolean;
	disabled?: boolean;
	title?: string;
}

/**
 * The footer button row. Order is fixed by role, not by declaration: primary,
 * then outlines, then anything `trailing` after a spacer — so `Archive` sits at
 * the right edge on every panel without each one remembering to say so.
 */
export function PanelActionBar({ actions }: { actions: PanelAction[] }) {
	const lead = actions.filter((a) => !a.trailing);
	const trail = actions.filter((a) => a.trailing);
	if (!lead.length && !trail.length) return null;
	return (
		<div className="flex shrink-0 items-center gap-2 border-t px-3 py-2">
			{lead.map((action) => (
				<ActionButton key={action.key} action={action} />
			))}
			{trail.length ? <span className="flex-1" /> : null}
			{trail.map((action) => (
				<ActionButton key={action.key} action={action} ghost />
			))}
		</div>
	);
}

/**
 * The hi-fi's button: 32px tall, 12px/500 label, 2px corners, and a **ring**
 * rather than a border — `box-shadow: 0 0 0 1px …` keeps the fill flush to the
 * edge, which is what stops a row of three buttons reading as three boxes.
 */
function ActionButton({
	action,
	ghost,
}: {
	action: PanelAction;
	ghost?: boolean;
}) {
	const Icon = action.icon;
	const tone = action.primary
		? "bg-primary text-primary-foreground shadow-[0_0_0_1px_var(--color-primary)] hover:bg-primary/90"
		: ghost
			? "bg-transparent text-muted-foreground hover:text-foreground"
			: "bg-background text-foreground shadow-[0_0_0_1px_var(--color-border)] hover:bg-accent";
	return (
		<button
			type="button"
			onClick={action.onClick}
			disabled={action.disabled}
			title={action.title}
			className={cn(
				"inline-flex h-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-sm px-3 text-xs font-medium",
				tone,
				action.disabled && "pointer-events-none opacity-50",
			)}
		>
			{Icon ? <Icon className="h-3.5 w-3.5 shrink-0" /> : null}
			{action.label}
		</button>
	);
}

// ── Status bar ───────────────────────────────────────────────────────────────

/**
 * The panel's own 28px status line — *not* the canvas footer.
 *
 * `left` says where you are inside the panel (`Tasks · Plan`, with the current
 * one in foreground weight); `middle` carries live counts that would otherwise
 * make a user click each row to discover (`1 running · 1 needs input`); `right`
 * is the keyboard shortcut or the one-line rule for this surface.
 */
export function PanelStatusBar({
	left,
	middle,
	right,
}: {
	left?: ReactNode;
	middle?: ReactNode[];
	right?: ReactNode;
}) {
	return (
		<div className="flex h-7 shrink-0 items-center gap-3 border-t px-3 text-xs text-muted-foreground">
			{left}
			{(middle ?? []).map((item, i) => (
				// biome-ignore lint/suspicious/noArrayIndexKey: literal status fragments
				<span key={i}>{item}</span>
			))}
			{right ? <span className="ml-auto">{right}</span> : null}
		</div>
	);
}

/**
 * A live count in the status bar, coloured by what it is asking of you.
 *
 * The hi-fi tints these and nothing else on the line — `1 running` in the brand
 * green, `1 needs input` in amber — because the whole reason the counts are
 * here rather than discoverable by clicking each row is that one of them means
 * *you are the bottleneck*, and a monochrome line hides which.
 */
export function StatusCount({
	children,
	tone = "muted",
}: {
	children: ReactNode;
	tone?: "muted" | "primary" | "warning" | "success" | "danger";
}) {
	const tones: Record<string, string> = {
		muted: "text-muted-foreground",
		primary: "text-primary",
		warning: "text-warning",
		success: "text-success",
		danger: "text-destructive",
	};
	return <span className={tones[tone]}>{children}</span>;
}

/** One word in the status bar's `left` group; the current one is not muted. */
export function StatusCrumb({
	children,
	active,
	onClick,
}: {
	children: ReactNode;
	active?: boolean;
	onClick?: () => void;
}) {
	const className = cn(
		active ? "font-medium text-foreground" : "text-muted-foreground",
		onClick && "hover:text-foreground",
	);
	if (!onClick) return <span className={className}>{children}</span>;
	return (
		<button type="button" onClick={onClick} className={className}>
			{children}
		</button>
	);
}

// ── Chips ────────────────────────────────────────────────────────────────────

/**
 * A principal on a row — an agent or a person.
 *
 * The two are drawn differently on purpose: the wireframes tint agents and
 * leave people neutral, because "who is this waiting on?" is the question a
 * board is scanned for, and *agent vs human* is the answer that changes what
 * you do next.
 */
export function PrincipalChip({
	name,
	kind = "user",
	muted,
	onClick,
	title,
}: {
	name: ReactNode;
	kind?: "agent" | "user" | null;
	muted?: boolean;
	onClick?: () => void;
	title?: string;
}) {
	// The glyph is the point, not decoration: on a scanned board the icon reads
	// before the name does, so "an agent has this" lands without reading a word.
	const Icon = kind === "agent" ? Bot : User;
	const className = cn(
		"inline-flex h-[22px] max-w-[170px] items-center gap-1 rounded-sm px-2 text-xs",
		kind === "agent" ? "bg-info/10 text-info" : "bg-accent text-foreground",
		muted && "text-muted-foreground line-through",
		onClick && "hover:ring-1 hover:ring-primary/40",
	);
	const body = (
		<>
			<Icon className="h-3 w-3 shrink-0" aria-hidden />
			<span className="truncate">{name}</span>
		</>
	);
	if (!onClick)
		return (
			<span className={className} title={title}>
				{body}
			</span>
		);
	return (
		<button type="button" onClick={onClick} className={className} title={title}>
			{body}
		</button>
	);
}

// ── Tabs ─────────────────────────────────────────────────────────────────────

/**
 * The hi-fi's tab row: text on a hairline, the current one in the brand colour
 * over a 2px underline that sits *on* that hairline. Not a pill group — a pill
 * is a control you press, and these are places you are.
 *
 * Radix still does the work (these only restyle `TabsList` / `TabsTrigger`), so
 * keyboard behaviour and `TabsContent` pairing are unchanged.
 */
export function PanelTabsList({
	children,
	className,
}: {
	children: ReactNode;
	className?: string;
}) {
	return (
		<div className="shrink-0 px-3">
			<TabsList
				className={cn(
					"h-auto w-full justify-start gap-5 rounded-none border-b bg-transparent p-0",
					className,
				)}
			>
				{children}
			</TabsList>
		</div>
	);
}

export function PanelTab({
	value,
	children,
}: {
	value: string;
	children: ReactNode;
}) {
	return (
		<TabsTrigger
			value={value}
			className={cn(
				"-mb-px rounded-none border-b-2 border-transparent bg-transparent px-0.5 py-1.5 text-xs font-normal text-muted-foreground shadow-none",
				"data-[state=active]:border-primary data-[state=active]:bg-transparent data-[state=active]:text-primary data-[state=active]:shadow-none",
			)}
		>
			{children}
		</TabsTrigger>
	);
}

// ── Result tiles ─────────────────────────────────────────────────────────────

/**
 * One number a task's result claims, with its delta. Tiles rather than a
 * sentence because a metric is the thing a reviewer checks first, and a
 * paragraph makes them hunt for it.
 */
export function MetricTile({
	label,
	value,
	delta,
	deltaTone = "muted",
}: {
	label: string;
	value: ReactNode;
	delta?: ReactNode;
	deltaTone?: "muted" | "up" | "down";
}) {
	return (
		<div className="min-w-[104px] flex-1 rounded-sm border px-2.5 py-1.5">
			<div className="truncate text-sm text-muted-foreground">{label}</div>
			<div className="flex items-baseline gap-1.5">
				<span className="text-lg font-medium tabular-nums text-foreground">
					{value}
				</span>
				{delta ? (
					<span
						className={cn(
							"text-sm tabular-nums",
							deltaTone === "up" && "text-emerald-600 dark:text-emerald-400",
							deltaTone === "down" && "text-amber-600 dark:text-amber-400",
							deltaTone === "muted" && "text-muted-foreground",
						)}
					>
						{delta}
					</span>
				) : null}
			</div>
		</div>
	);
}

// ── Sections ─────────────────────────────────────────────────────────────────

/**
 * A labelled block inside a detail — `Brief`, `Bindings`, `Budget`, `Policy`.
 * The Agent surface is the one place a work panel *edits*, and it needs a
 * heading grammar the read-only {@link DetailRow} grammar deliberately lacks.
 */
export function PanelSection({
	title,
	hint,
	action,
	children,
}: {
	title: ReactNode;
	hint?: ReactNode;
	action?: ReactNode;
	children: ReactNode;
}) {
	return (
		<section className="border-b px-3 py-2.5 last:border-b-0">
			<div className="mb-1.5 flex items-baseline gap-2">
				<h3 className="text-sm font-medium uppercase tracking-wide text-muted-foreground">
					{title}
				</h3>
				{hint ? (
					<span className="truncate text-sm text-muted-foreground/80">
						{hint}
					</span>
				) : null}
				{action ? <span className="ml-auto">{action}</span> : null}
			</div>
			{children}
		</section>
	);
}

/** A label/value pair inside a {@link PanelSection} — `steps 12`, `$ 2.00`. */
export function FieldPill({
	label,
	children,
}: {
	label: string;
	children: ReactNode;
}) {
	return (
		<span className="inline-flex items-center gap-1.5 rounded-sm border px-2 py-1 text-sm">
			<span className="text-muted-foreground">{label}</span>
			<span className="font-medium text-foreground">{children}</span>
		</span>
	);
}

/**
 * `spawn ✓` / `unattended ✗` / `assignable —` — a policy read at a glance.
 *
 * **Three states, not two.** An agent's `policy` is a sparse dict: a key that
 * is absent means *the Atlas default applies*, which is a different fact from
 * *explicitly denied*. Rendering an unset key as `✗` would tell a reader this
 * agent has been forbidden something nobody ever decided about — and then a
 * Save would write that invention back as a real denial. The dash says
 * "inherited", the same way an empty budget field does.
 */
export function PolicyFlag({
	label,
	on,
	onToggle,
}: {
	label: string;
	/** `undefined` = not set on this agent; the Atlas default applies. */
	on: boolean | undefined;
	onToggle?: (next: boolean | undefined) => void;
}) {
	const body = (
		<>
			<span className="text-muted-foreground">{label}</span>
			{on === undefined ? (
				<span className="text-muted-foreground" title="not set — Atlas default">
					—
				</span>
			) : on ? (
				<Check className="h-3 w-3 text-success" aria-label="allowed" />
			) : (
				<X className="h-3 w-3 text-muted-foreground" aria-label="not allowed" />
			)}
		</>
	);
	const className =
		"inline-flex items-center gap-1.5 rounded-sm border px-2 py-1 text-xs";
	if (!onToggle) return <span className={className}>{body}</span>;
	return (
		<button
			type="button"
			// Cycles rather than toggles, because the third state has to be
			// reachable: a person who set a flag by accident needs a way back to
			// "let the Atlas decide", and clearing it is not the same as denying it.
			onClick={() => onToggle(on === undefined ? true : on ? false : undefined)}
			title={
				on === undefined
					? "Not set — click to allow"
					: on
						? "Allowed — click to deny"
						: "Denied — click to clear"
			}
			className={cn(className, "hover:border-primary/40")}
		>
			{body}
		</button>
	);
}

// ── Breadcrumbs ──────────────────────────────────────────────────────────────

/**
 * The panel tab's own breadcrumb — `Projects › Supplier risk Q3`.
 *
 * In the hi-fi the tab does not just name the *panel*, it names **what is open
 * in it**, so the one always-visible chip answers "where am I?" without a
 * second title row underneath. It is a location, not a control: the way back is
 * the `←` in the row below, which keeps this out of the nested-interactive trap
 * (the tab is already a button).
 */
export function PanelCrumbs({ trail }: { trail: ReactNode[] }) {
	return (
		<span className="flex min-w-0 items-center gap-1">
			{trail.map((crumb, i) => (
				// biome-ignore lint/suspicious/noArrayIndexKey: a fixed, ordered trail
				<span key={i} className="flex min-w-0 items-center gap-1">
					{i > 0 ? (
						<ChevronRight className="h-3 w-3 shrink-0 opacity-60" aria-hidden />
					) : null}
					<span
						className={cn(
							"truncate",
							i === trail.length - 1 ? "" : "shrink-0 opacity-70",
						)}
					>
						{crumb}
					</span>
				</span>
			))}
		</span>
	);
}
