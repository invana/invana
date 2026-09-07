/**
 * Projects, and the **Plan** tab (RFC-057 § 5, § 6.2a — journeys J1 and J1a).
 *
 * The Plan tab is the panel half of the `plan` canvas: the same one call feeds
 * both, because a list and a DAG disagreeing about what comes next is worse
 * than either alone.
 *
 * **Order is derived, never typed.** There is no rank field and no
 * drag-to-reorder in the list — two sources of order disagree, and the
 * dependency graph is the one the agents obey. What the row shows instead is
 * the *reason* for its position: `after #1`, `waits on #4, #5`.
 */

import {
	Button,
	Spinner,
	Tabs,
	TabsContent,
	TabsList,
	TabsTrigger,
	cn,
} from "@invana/ui";
import { FolderOpen, Plus } from "lucide-react";
import { useState } from "react";
import {
	useProjectMutations,
	useProjectPlanQuery,
	useProjectsQuery,
} from "../../../hooks/queries/useWork";
import type { PlanTask, Project } from "../../../types/work";
import { ListPanelChrome, ListRow } from "../explorer/components/ListPanel";
import {
	DetailBlock,
	DetailPlaceholder,
	DetailProse,
	DetailRow,
	DetailStatus,
} from "./DetailRows";
import { humanStatus, taskTone } from "./statusTone";

/**
 * Focus the field the moment it appears. The form only exists because the user
 * just clicked "+", so putting the caret in it is the completion of that
 * gesture — not an unprompted focus steal, which is what the lint rule guards
 * against.
 */
function focusOnMount(el: HTMLInputElement | null) {
	el?.focus();
}

interface Props {
	username: string;
	graphSlug: string;
	onClose?: () => void;
	selectedProjectKey: string | null;
	onSelectProject: (key: string | null) => void;
	/** The task selected on the Plan canvas, or in the list. */
	selectedTaskId: string | null;
	onSelectTask: (id: string | null) => void;
	/** Open the Plan as a canvas tab (`kind = plan`). */
	onOpenPlanCanvas?: (projectKey: string) => void;
	onOpenTask?: (taskId: string) => void;
	onNewTask?: (projectKey: string | null) => void;
}

export function ProjectsPanel({
	username,
	graphSlug,
	onClose,
	selectedProjectKey,
	onSelectProject,
	selectedTaskId,
	onSelectTask,
	onOpenPlanCanvas,
	onOpenTask,
	onNewTask,
}: Props) {
	const [creating, setCreating] = useState(false);
	const [name, setName] = useState("");

	const projects = useProjectsQuery(username, graphSlug);
	const mutations = useProjectMutations(username, graphSlug);
	const plan = useProjectPlanQuery(
		username,
		graphSlug,
		selectedProjectKey ?? undefined,
	);

	const items = projects.data?.items ?? [];
	const selected = items.find((p) => p.key === selectedProjectKey) ?? null;
	const planTask =
		plan.data?.tasks.find((t) => t.id === selectedTaskId) ?? null;

	return (
		<ListPanelChrome
			tab={{ value: "projects", label: "Projects", icon: FolderOpen }}
			onRefresh={() => {
				projects.refetch();
				plan.refetch();
			}}
			isRefreshing={projects.isFetching}
			searchable
			searchLabel="Search projects"
			onClose={onClose}
			leadingActions={[
				{
					key: "new",
					name: "New project",
					icon: Plus,
					onClick: () => setCreating((v) => !v),
				},
			]}
		>
			{({ search }) => (
				<div className="flex h-full min-h-0 flex-col">
					{creating ? (
						<form
							className="flex gap-1.5 border-b p-2"
							onSubmit={(e) => {
								e.preventDefault();
								if (!name.trim()) return;
								mutations.create.mutate(
									{ name: name.trim() },
									{
										onSuccess: (project) => {
											setName("");
											setCreating(false);
											onSelectProject(project.key);
										},
									},
								);
							}}
						>
							<input
								ref={focusOnMount}
								value={name}
								onChange={(e) => setName(e.target.value)}
								placeholder="Project name"
								className="min-w-0 flex-1 rounded-sm border bg-background px-2 py-1 text-xs"
							/>
							<Button type="submit" size="sm" className="h-7 text-[11px]">
								Create
							</Button>
						</form>
					) : null}

					{selected ? (
						<ProjectDetailTabs
							project={selected}
							plan={plan.data}
							isLoading={plan.isLoading}
							selectedTaskId={selectedTaskId}
							onSelectTask={onSelectTask}
							onBack={() => onSelectProject(null)}
							onOpenPlanCanvas={onOpenPlanCanvas}
							onNewTask={() => onNewTask?.(selected.key)}
							onArchive={() =>
								mutations.update.mutate({
									key: selected.key,
									data: { status: "archived" },
								})
							}
						/>
					) : (
						<div className="flex-1 overflow-y-auto">
							{projects.isLoading ? (
								<div className="p-4">
									<Spinner />
								</div>
							) : items.length === 0 ? (
								<p className="p-4 text-xs text-muted-foreground">
									No projects yet. A task can live without one — a project is
									how related work is organised, not a requirement.
								</p>
							) : (
								items
									.filter((p) =>
										p.name.toLowerCase().includes(search.toLowerCase()),
									)
									.map((project) => (
										<ListRow
											key={project.id}
											active={project.key === selectedProjectKey}
											onClick={() => onSelectProject(project.key)}
											title={project.name}
											subtitle={
												<span>
													{project.open_task_count} open of {project.task_count}{" "}
													task
													{project.task_count === 1 ? "" : "s"}
													{project.status === "archived" ? " · archived" : ""}
												</span>
											}
										/>
									))
							)}
						</div>
					)}

					{selected && planTask ? (
						<PlanTaskDetail
							task={planTask}
							plan={plan.data}
							onOpenTask={onOpenTask}
						/>
					) : selected ? (
						<DetailPlaceholder hint="Pick a task — here or on the Plan canvas — to see what it waits on and what it blocks." />
					) : null}
				</div>
			)}
		</ListPanelChrome>
	);
}

function ProjectDetailTabs({
	project,
	plan,
	isLoading,
	selectedTaskId,
	onSelectTask,
	onBack,
	onOpenPlanCanvas,
	onNewTask,
	onArchive,
}: {
	project: Project;
	plan: { tasks: PlanTask[]; critical_path: string[] } | undefined;
	isLoading: boolean;
	selectedTaskId: string | null;
	onSelectTask: (id: string | null) => void;
	onBack: () => void;
	onOpenPlanCanvas?: (key: string) => void;
	onNewTask: () => void;
	onArchive: () => void;
}) {
	const tasks = plan?.tasks ?? [];
	const byId = new Map(tasks.map((t) => [t.id, t]));

	return (
		<div className="flex min-h-0 flex-1 flex-col">
			<div className="flex items-center gap-2 border-b px-3 py-1.5">
				<button
					type="button"
					onClick={onBack}
					className="text-xs text-muted-foreground hover:text-foreground"
				>
					← Projects
				</button>
				<span className="truncate text-xs font-medium">{project.name}</span>
				{project.status === "archived" ? (
					<DetailStatus>archived</DetailStatus>
				) : null}
			</div>

			<Tabs defaultValue="plan" className="flex min-h-0 flex-1 flex-col">
				<TabsList className="mx-2 mt-2 h-7 shrink-0">
					<TabsTrigger value="tasks" className="h-6 text-[11px]">
						Tasks
					</TabsTrigger>
					<TabsTrigger value="plan" className="h-6 text-[11px]">
						Plan
					</TabsTrigger>
				</TabsList>

				<TabsContent value="tasks" className="min-h-0 flex-1 overflow-y-auto">
					{tasks.map((task) => (
						<ListRow
							key={task.id}
							active={task.id === selectedTaskId}
							onClick={() =>
								onSelectTask(task.id === selectedTaskId ? null : task.id)
							}
							title={task.title}
							subtitle={
								<span>
									{humanStatus(task.status)}
									{task.assignee_name ? ` · ${task.assignee_name}` : ""}
								</span>
							}
						/>
					))}
				</TabsContent>

				<TabsContent value="plan" className="min-h-0 flex-1 overflow-y-auto">
					{isLoading ? (
						<div className="p-4">
							<Spinner />
						</div>
					) : tasks.length === 0 ? (
						<p className="p-4 text-xs text-muted-foreground">
							No tasks in this project yet.
						</p>
					) : (
						<ol>
							{tasks.map((task) => (
								<li key={task.id}>
									<button
										type="button"
										onClick={() =>
											onSelectTask(task.id === selectedTaskId ? null : task.id)
										}
										className={cn(
											"flex w-full items-start gap-2 px-3 py-1.5 text-left hover:bg-accent",
											task.id === selectedTaskId && "bg-accent",
										)}
									>
										{/* The wave number in the gutter: tasks sharing one can
										    run in parallel, and waves run left to right. */}
										<span
											className="mt-px w-5 shrink-0 text-right text-[10px] tabular-nums text-muted-foreground"
											title={`Wave ${task.wave}`}
										>
											{task.wave}
										</span>
										<span className="min-w-0 flex-1">
											<span className="flex items-center gap-1.5">
												<span className="truncate text-xs">{task.title}</span>
												{task.critical ? (
													<span
														className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500"
														title="On the critical path"
													/>
												) : null}
											</span>
											<span className="block truncate text-[11px] text-muted-foreground">
												{subline(task, byId)}
											</span>
										</span>
										<DetailStatus tone={taskTone(task.status)}>
											{humanStatus(task.status)}
										</DetailStatus>
									</button>
								</li>
							))}
						</ol>
					)}
				</TabsContent>
			</Tabs>

			<div className="flex gap-1.5 border-t px-2 py-1.5">
				<Button
					size="sm"
					variant="outline"
					className="h-6 text-[11px]"
					onClick={onNewTask}
				>
					New task
				</Button>
				{onOpenPlanCanvas ? (
					<Button
						size="sm"
						variant="outline"
						className="h-6 text-[11px]"
						onClick={() => onOpenPlanCanvas(project.key)}
					>
						Draw the plan
					</Button>
				) : null}
				{project.status === "active" ? (
					<Button
						size="sm"
						variant="ghost"
						className="ml-auto h-6 text-[11px]"
						onClick={onArchive}
					>
						Archive
					</Button>
				) : null}
			</div>
		</div>
	);
}

/** `after #1` / `waits on #4, #5` — the reason for the row's position. */
function subline(task: PlanTask, byId: Map<string, PlanTask>): string {
	if (task.blocked_by.length) {
		const names = task.blocked_by
			.map((id) => byId.get(id)?.order ?? "?")
			.map((n) => `#${n}`)
			.join(", ");
		return `waits on ${names}`;
	}
	if (task.wave > 1) return `after wave ${task.wave - 1}`;
	if (task.assignee_name) return `assigned to ${task.assignee_name}`;
	return "ready";
}

function PlanTaskDetail({
	task,
	plan,
	onOpenTask,
}: {
	task: PlanTask;
	plan:
		| { tasks: PlanTask[]; edges: { source: string; target: string }[] }
		| undefined;
	onOpenTask?: (id: string) => void;
}) {
	const byId = new Map((plan?.tasks ?? []).map((t) => [t.id, t]));
	const blocks = (plan?.edges ?? [])
		.filter((e) => e.source === task.id)
		.map((e) => byId.get(e.target)?.title)
		.filter(Boolean) as string[];

	return (
		<DetailBlock title={task.title} subtitle={`wave ${task.wave}`}>
			<DetailRow label="status">
				<DetailStatus tone={taskTone(task.status)}>
					{humanStatus(task.status)}
				</DetailStatus>
			</DetailRow>
			<DetailRow label="assignee">
				{task.assignee_name ?? "unassigned"}
				{task.assignee_kind === "agent" ? (
					<DetailProse>an agent</DetailProse>
				) : null}
			</DetailRow>
			<DetailRow label="depends on">
				{task.blocked_by.length
					? task.blocked_by.map((id) => byId.get(id)?.title ?? id).join(", ")
					: "nothing"}
			</DetailRow>
			<DetailRow label="blocks">
				{blocks.length ? blocks.join(", ") : "nothing"}
			</DetailRow>
			<DetailRow label="when done">
				{blocks.length ? (
					<>
						{blocks.length} task{blocks.length === 1 ? "" : "s"} unblock
						<DetailProse>
							an agent assignee starts automatically, and the trace says why
						</DetailProse>
					</>
				) : (
					<>nothing waits on it</>
				)}
			</DetailRow>
			{task.critical ? (
				<DetailRow label="critical">
					on the longest chain
					<DetailProse>slipping this slips the project</DetailProse>
				</DetailRow>
			) : null}
			{onOpenTask ? (
				<Button
					size="sm"
					variant="outline"
					className="mt-2.5 h-6 text-[11px]"
					onClick={() => onOpenTask(task.id)}
				>
					Open the task
				</Button>
			) : null}
		</DetailBlock>
	);
}
