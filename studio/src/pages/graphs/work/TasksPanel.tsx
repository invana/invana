/**
 * The Atlas-wide task list and the task detail (RFC-057 J1, J2).
 *
 * The detail is where the governance seam is visible: an agent posts a result
 * and the task sits in **review** until a person accepts it. Accept is offered
 * to people only — there is no agent-side path to it, which is how "an agent
 * never marks its own task done" is enforced rather than merely intended.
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
import { ListChecks, Plus } from "lucide-react";
import { useState } from "react";
import {
	useAgentsQuery,
	useTaskActivityQuery,
	useTaskMutations,
	useTaskQuery,
	useTasksQuery,
} from "../../../hooks/queries/useWork";
import type { Task } from "../../../types/work";
import { ListPanelChrome, ListRow } from "../explorer/components/ListPanel";
import {
	DetailBlock,
	DetailPlaceholder,
	DetailProse,
	DetailRow,
	DetailStatus,
} from "./DetailRows";
import { TaskActivityTree } from "./TaskActivityTree";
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
	selectedTaskId: string | null;
	onSelectTask: (id: string | null) => void;
	/** Prefill a new task into this project. */
	projectKey?: string | null;
}

export function TasksPanel({
	username,
	graphSlug,
	onClose,
	selectedTaskId,
	onSelectTask,
	projectKey,
}: Props) {
	const [creating, setCreating] = useState(false);
	const [title, setTitle] = useState("");
	const [body, setBody] = useState("");

	const list = useTasksQuery(username, graphSlug, {
		project: projectKey ?? undefined,
	});
	const detail = useTaskQuery(username, graphSlug, selectedTaskId ?? undefined);
	const mutations = useTaskMutations(username, graphSlug);

	const tasks = list.data?.items ?? [];

	return (
		<ListPanelChrome
			tab={{ value: "tasks", label: "Tasks", icon: ListChecks }}
			onRefresh={() => {
				list.refetch();
				detail.refetch();
			}}
			isRefreshing={list.isFetching}
			searchable
			searchLabel="Search tasks"
			listControls={selectedTaskId === null}
			onClose={onClose}
			leadingActions={[
				{
					key: "new",
					name: "New task",
					icon: Plus,
					onClick: () => setCreating((v) => !v),
				},
			]}
		>
			{({ search }) => (
				<div className="flex h-full min-h-0 flex-col">
					{creating && !selectedTaskId ? (
						<form
							className="space-y-1.5 border-b p-2"
							onSubmit={(e) => {
								e.preventDefault();
								if (!title.trim()) return;
								mutations.create.mutate(
									{
										title: title.trim(),
										body: body.trim(),
										project_key: projectKey ?? null,
									},
									{
										onSuccess: (task) => {
											setTitle("");
											setBody("");
											setCreating(false);
											onSelectTask(task.id);
										},
									},
								);
							}}
						>
							<input
								ref={focusOnMount}
								value={title}
								onChange={(e) => setTitle(e.target.value)}
								placeholder="What needs doing?"
								className="w-full rounded-sm border bg-background px-2 py-1 text-xs"
							/>
							<textarea
								value={body}
								onChange={(e) => setBody(e.target.value)}
								placeholder="The goal, in prose — this is what an agent plans from."
								rows={3}
								className="w-full resize-none rounded-sm border bg-background px-2 py-1 text-xs"
							/>
							<Button
								type="submit"
								size="sm"
								className="h-6 w-full text-[11px]"
							>
								Create
							</Button>
						</form>
					) : null}

					{selectedTaskId && detail.data ? (
						<TaskDetail
							username={username}
							graphSlug={graphSlug}
							task={detail.data}
							onBack={() => onSelectTask(null)}
							mutations={mutations}
						/>
					) : (
						<div className="flex-1 overflow-y-auto">
							{list.isLoading ? (
								<div className="p-4">
									<Spinner />
								</div>
							) : tasks.length === 0 ? (
								<p className="p-4 text-xs text-muted-foreground">
									No tasks yet. Write one down and hand it to an agent.
								</p>
							) : (
								tasks
									.filter((t) =>
										t.title.toLowerCase().includes(search.toLowerCase()),
									)
									.map((task) => (
										<ListRow
											key={task.id}
											active={task.id === selectedTaskId}
											onClick={() => onSelectTask(task.id)}
											title={task.title}
											subtitle={
												<span className="flex items-center gap-1">
													<span>{humanStatus(task.status)}</span>
													{task.assignee_name ? (
														<span>· {task.assignee_name}</span>
													) : null}
													{task.project_key ? (
														<span>· {task.project_key}</span>
													) : null}
												</span>
											}
											leading={
												<span
													className={cn(
														"mt-1 h-2 w-2 shrink-0 rounded-full",
														task.status === "blocked" ||
															task.status === "needs_input"
															? "bg-amber-500"
															: task.status === "review" ||
																	task.status === "in_progress"
																? "bg-primary"
																: task.status === "done"
																	? "bg-emerald-500"
																	: task.status === "failed"
																		? "bg-destructive"
																		: "bg-muted-foreground/40",
													)}
												/>
											}
										/>
									))
							)}
						</div>
					)}
				</div>
			)}
		</ListPanelChrome>
	);
}

function TaskDetail({
	username,
	graphSlug,
	task,
	onBack,
	mutations,
}: {
	username: string;
	graphSlug: string;
	task: Task;
	onBack: () => void;
	mutations: ReturnType<typeof useTaskMutations>;
}) {
	const [note, setNote] = useState("");
	const [rejecting, setRejecting] = useState(false);
	const agents = useAgentsQuery(username, graphSlug);
	const activity = useTaskActivityQuery(username, graphSlug, task.id);

	return (
		<div className="flex min-h-0 flex-1 flex-col">
			<div className="flex items-center gap-2 border-b px-3 py-1.5">
				<button
					type="button"
					onClick={onBack}
					className="text-xs text-muted-foreground hover:text-foreground"
				>
					← Tasks
				</button>
				<span className="truncate text-xs font-medium">{task.title}</span>
			</div>

			<Tabs defaultValue="task" className="flex min-h-0 flex-1 flex-col">
				<TabsList className="mx-2 mt-2 h-7 shrink-0">
					<TabsTrigger value="task" className="h-6 text-[11px]">
						Task
					</TabsTrigger>
					<TabsTrigger value="activity" className="h-6 text-[11px]">
						Activity
					</TabsTrigger>
				</TabsList>

				<TabsContent
					value="task"
					className="min-h-0 flex-1 overflow-y-auto px-3 py-2"
				>
					<p className="whitespace-pre-wrap text-xs text-foreground">
						{task.body}
					</p>
					{task.acceptance ? (
						<p className="mt-2 text-[11px] text-muted-foreground">
							<span className="font-medium">Done means:</span> {task.acceptance}
						</p>
					) : null}

					{task.status === "needs_input" && task.blocked_reason ? (
						<div className="mt-3 rounded-sm border border-amber-500/40 p-2 text-xs">
							<div className="font-medium text-amber-600 dark:text-amber-400">
								Waiting on you
							</div>
							<p className="mt-0.5 text-muted-foreground">
								{task.blocked_reason}
							</p>
						</div>
					) : null}

					{task.result?.summary ? (
						<div className="mt-3 rounded-sm border p-2 text-xs">
							<div className="font-medium">Result</div>
							<p className="mt-0.5 text-muted-foreground">
								{task.result.summary}
							</p>
						</div>
					) : null}

					{/* The assignee picker. An agent assignment *is* the trigger — it
					    opens exactly one thinking, and the task starts itself. */}
					<label className="mt-3 block text-[11px] text-muted-foreground">
						Assignee
						<select
							value={task.assignee_id ?? ""}
							onChange={(e) =>
								mutations.update.mutate({
									id: task.id,
									data: e.target.value
										? { assignee_kind: "agent", assignee_id: e.target.value }
										: { assignee_kind: "none" },
								})
							}
							className="mt-1 w-full rounded-sm border bg-background px-2 py-1 text-xs text-foreground"
						>
							<option value="">Unassigned</option>
							{(agents.data?.items ?? []).map((a) => (
								<option
									key={a.id}
									value={a.id}
									disabled={a.status !== "active"}
								>
									{a.name}
									{a.status !== "active" ? ` (${a.status})` : ""}
								</option>
							))}
						</select>
					</label>
				</TabsContent>

				<TabsContent
					value="activity"
					className="min-h-0 flex-1 overflow-y-auto"
				>
					{activity.isLoading ? (
						<div className="p-4">
							<Spinner />
						</div>
					) : (
						<TaskActivityTree nodes={activity.data?.nodes ?? []} />
					)}
				</TabsContent>
			</Tabs>

			<DetailBlock title="State" subtitle={task.project_key ?? "No project"}>
				<DetailRow label="status">
					<DetailStatus tone={taskTone(task.status)}>
						{humanStatus(task.status)}
					</DetailStatus>
					{task.status === "review" ? (
						<DetailProse>a person has to accept it</DetailProse>
					) : null}
					{task.blocked_reason && task.status === "blocked" ? (
						<DetailProse>{task.blocked_reason}</DetailProse>
					) : null}
				</DetailRow>
				<DetailRow label="assignee">
					{task.assignee_name ?? "unassigned"}
				</DetailRow>
				<DetailRow label="depends on">
					{task.depends_on.length
						? `${task.depends_on.length} task${task.depends_on.length === 1 ? "" : "s"}`
						: "nothing"}
				</DetailRow>
				<DetailRow label="blocks">
					{task.blocks.length
						? `${task.blocks.length} task${task.blocks.length === 1 ? "" : "s"}`
						: "nothing"}
				</DetailRow>
				{task.sub_task_ids.length ? (
					<DetailRow label="sub-tasks">
						{task.sub_task_ids.length}
						<DetailProse>
							this task cannot go to review while one is open
						</DetailProse>
					</DetailRow>
				) : null}

				{task.status === "review" ? (
					rejecting ? (
						<form
							className="mt-2.5 space-y-1.5"
							onSubmit={(e) => {
								e.preventDefault();
								mutations.reject.mutate({ id: task.id, note });
								setNote("");
								setRejecting(false);
							}}
						>
							<textarea
								value={note}
								onChange={(e) => setNote(e.target.value)}
								rows={2}
								placeholder="What needs to change? This becomes a new round on the same task."
								className="w-full resize-none rounded-sm border bg-background px-2 py-1 text-xs"
							/>
							<div className="flex gap-1.5">
								<Button type="submit" size="sm" className="h-6 text-[11px]">
									Send back
								</Button>
								<Button
									type="button"
									size="sm"
									variant="ghost"
									className="h-6 text-[11px]"
									onClick={() => setRejecting(false)}
								>
									Cancel
								</Button>
							</div>
						</form>
					) : (
						<div className="mt-2.5 flex gap-1.5">
							<Button
								size="sm"
								className="h-6 text-[11px]"
								onClick={() => mutations.accept.mutate(task.id)}
							>
								Accept
							</Button>
							<Button
								size="sm"
								variant="outline"
								className="h-6 text-[11px]"
								onClick={() => setRejecting(true)}
							>
								Reject…
							</Button>
						</div>
					)
				) : null}
			</DetailBlock>
		</div>
	);
}

export { DetailPlaceholder };
