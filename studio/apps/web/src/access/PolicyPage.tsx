/**
 * A policy: its header (what it is the job or cap of, when it changed and by whom; **History**, **Duplicate**,
 * **Delete**, **Save**)
 * and four tabs, named in `?tab=`. The tabs edit one draft; **Save** sends the whole policy.
 *
 * | Tab | Shows |
 * |---|---|
 * | Models | the models it covers and each listed field's level (`ModelsEditor`) |
 * | Files | the file stores it reaches and each path's access (`FilesEditor`) |
 * | Tools | the MCP servers' tools its agents may call (`ToolsEditor`) |
 * | Attached to | its agents and destinations, and what limits it (`AttachedTab`) |
 *
 * While the draft differs from the saved policy, the engine's impact names who would get more, and of
 * what. A save that shows more asks for a fresh sign-in. The starter (**Metadata only**) is read-only, and
 * a policy that is attached can't be deleted.
 */

import {
	Alert,
	AlertDescription,
	AlertDialog,
	AlertDialogAction,
	AlertDialogCancel,
	AlertDialogContent,
	AlertDialogDescription,
	AlertDialogFooter,
	AlertDialogHeader,
	AlertDialogTitle,
	Badge,
	Button,
	RecordHeader,
	Tabs,
	TabsList,
	TabsTrigger,
	Tooltip,
	TooltipContent,
	TooltipTrigger,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { type ProblemError, usePolicy } from "@/agents/queries";
import { ago } from "@/app/ago";
import { useCrumbName } from "@/app/crumbNames";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { AttachedTab } from "./AttachedTab";
import { FilesEditor } from "./FilesEditor";
import { HistoryDialog } from "./HistoryDialog";
import { LadderLegend, ModelChoices, ModelsEditor } from "./ModelsEditor";
import { ChoiceDialog, modelLabel } from "./parts";
import { accessPaths, type PolicyTab } from "./paths";
import {
	type Gain,
	type Policy,
	type PolicyIn,
	policyIn,
	useCreatePolicy,
	useDeletePolicy,
	useImpact,
	useSavePolicy,
} from "./queries";
import { ToolsEditor } from "./ToolsEditor";

const TABS: { key: PolicyTab; label: string }[] = [
	{ key: "models", label: "Models" },
	{ key: "files", label: "Files" },
	{ key: "tools", label: "Tools" },
	{ key: "attached", label: "Attached to" },
];

export function PolicyPage() {
	const { policy: id = "" } = useParams();
	const policy = usePolicy(id);
	if (policy.isPending) return <Loading />;
	if (policy.isError)
		return (policy.error as ProblemError).code?.endsWith("not_found") ? (
			<NotFound
				thing="Policy"
				backTo={accessPaths.policies()}
				backLabel="Policies"
			/>
		) : (
			<div className="p-6">
				<ErrorAlert error={policy.error} onRetry={() => policy.refetch()} />
			</div>
		);
	return <Loaded key={`${id}-${policy.data.version}`} policy={policy.data} />;
}

/** Who would get more, in words: `case-assistant at anthropic-main: Case.title, cases/**`. */
function gained(g: Gain): string {
	const fields = g.more_fields
		? [...g.fields, `${g.more_fields} more fields`]
		: g.fields;
	return `${g.agent} at ${g.destination}: ${[...fields, ...g.paths, ...g.tools].join(", ")}`;
}

function Loaded({ policy }: { policy: Policy }) {
	useCrumbName(policy.id, policy.name);
	const navigate = useNavigate();
	const [params, setParams] = useSearchParams();
	const open = (TABS.find((t) => t.key === params.get("tab"))?.key ??
		"models") as PolicyTab;
	const saved = policyIn(policy);
	const [draft, setDraft] = useState<PolicyIn>(saved);
	const [deleting, setDeleting] = useState(false);
	const [history, setHistory] = useState(false);
	const [addingModel, setAddingModel] = useState(false);
	const dirty = JSON.stringify(draft) !== JSON.stringify(saved);
	const edit = policy.builtin ? undefined : setDraft;
	const impact = useImpact(policy.id, draft, dirty);
	const gains = (impact.data ?? []).filter((g) => !g.nothing); // a row that gains nothing lets nothing through
	const save = useSavePolicy(policy.id);
	const create = useCreatePolicy();
	const fresh = useFreshSignIn();
	const jobs = policy.attached.filter((a) => a.kind === "job");
	const caps = policy.attached.filter((a) => a.kind === "cap");
	const role = [
		jobs.length ? `the job of ${jobs.map((a) => a.name).join(", ")}` : null,
		caps.length ? `the cap of ${caps.map((a) => a.name).join(", ")}` : null,
	]
		.filter(Boolean)
		.join(" · ");
	const failed = [save.error, create.error].find(
		(e) => e && (e as ProblemError).code !== "auth.reauth_required",
	);
	const stores = new Set(draft.paths.map((p) => p.connection_id)).size;
	const toolsOn = draft.tools.filter((t) => t.on).length;
	const counts: Record<PolicyTab, string> = {
		models: policy.builtin ? "every model" : `${draft.models.length}`,
		files: `${stores}`,
		tools: `${toolsOn}`,
		attached: `${policy.attached.length}`,
	};

	const duplicate = () =>
		fresh
			.run(() => create.mutateAsync({ ...draft, name: `${policy.name} copy` }))
			.then((copy) => copy && navigate(accessPaths.policy(copy.id)))
			.catch(() => undefined);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<RecordHeader
				variant="page"
				className="px-0"
				crumbs={[
					{
						label: "Policies",
						onClick: () => navigate(accessPaths.policies()),
					},
					policy.name,
				]}
				chips={
					<>
						{policy.builtin && (
							<Badge variant="soft" size="sm" tone="info">
								starter · built in
							</Badge>
						)}
						<span className="text-muted-foreground text-sm">
							{[
								"policy",
								role || "attached to nothing",
								`changed ${ago(policy.updated_at)}${policy.changed_by ? ` by ${policy.changed_by}` : ""}`,
							].join(" · ")}
						</span>
					</>
				}
				actions={
					<>
						<Button size="sm" variant="ghost" onClick={() => setHistory(true)}>
							History
						</Button>
						<Button
							size="sm"
							variant="ghost"
							disabled={create.isPending}
							onClick={duplicate}
						>
							Duplicate
						</Button>
						{!policy.builtin && (
							<Tooltip>
								<TooltipTrigger asChild>
									<span>
										<Button
											size="sm"
											variant="ghost"
											disabled={policy.attached.length > 0}
											onClick={() => setDeleting(true)}
										>
											Delete
										</Button>
									</span>
								</TooltipTrigger>
								{policy.attached.length > 0 && (
									<TooltipContent>
										A policy that is attached can't be deleted
									</TooltipContent>
								)}
							</Tooltip>
						)}
						{!policy.builtin && (
							<>
								{dirty && (
									<Button
										size="sm"
										variant="outline"
										onClick={() => setDraft(saved)}
									>
										Discard
									</Button>
								)}
								<Button
									size="sm"
									disabled={!dirty || save.isPending}
									onClick={() =>
										// The mutation holds and shows its own error.
										fresh
											.run(() => save.mutateAsync(draft))
											.catch(() => undefined)
									}
								>
									Save
								</Button>
							</>
						)}
					</>
				}
			/>
			{policy.note && <p className="text-muted-foreground">{policy.note}</p>}
			{policy.builtin && (
				<Alert>
					<AlertDescription>
						The starter is the install's: every person reads and attaches it, no
						one changes it. Duplicate it to make one of your own.
					</AlertDescription>
				</Alert>
			)}
			{dirty && gains.length > 0 && (
				<Alert tone="warning">
					<TriangleAlert aria-hidden />
					<AlertDescription>
						Saving lets more through. {gains.map(gained).join(" · ")}. Saving
						asks you to sign in again.
					</AlertDescription>
				</Alert>
			)}
			{failed && (
				<p role="alert" className="text-destructive text-sm">
					{problemMessage(failed)}
				</p>
			)}
			<Tabs
				value={open}
				onValueChange={(next) =>
					setParams(next === "models" ? {} : { tab: next }, { replace: true })
				}
			>
				<TabsList className="w-full justify-start">
					{TABS.map((t) => (
						<TabsTrigger key={t.key} value={t.key} count={counts[t.key]}>
							{t.label}
						</TabsTrigger>
					))}
				</TabsList>
			</Tabs>
			{open === "models" && (
				<div className="flex flex-col gap-4">
					<LadderLegend ladder="fields" />
					{policy.builtin ? (
						<p className="text-muted-foreground text-sm">
							Every model of every Graph, every field at Metadata only: the
							shape of your data, no values.
						</p>
					) : (
						<div className="flex flex-wrap items-center gap-2 text-sm">
							<span className="text-muted-foreground">Sees</span>
							{draft.models.map((m) => (
								<Badge key={`${m.graph}-${m.model}`} variant="outline">
									{modelLabel(m.graph, m.model)}
								</Badge>
							))}
							<Button
								size="sm"
								variant="outline"
								onClick={() => setAddingModel(true)}
							>
								Add or drop a model
							</Button>
							<span className="text-muted-foreground">
								every other model is Hidden
							</span>
						</div>
					)}
					<ModelsEditor value={draft} onChange={edit} people={policy.people} />
				</div>
			)}
			{open === "files" && (
				<div className="flex flex-col gap-4">
					<LadderLegend ladder="files" />
					<FilesEditor value={draft} onChange={edit} layout="tab" />
					<p className="text-muted-foreground text-sm">
						Read sends a file as it is: every name inside goes too. To mask
						names in files, model them and set their fields on Models.
					</p>
				</div>
			)}
			{open === "tools" && (
				<ToolsEditor value={draft} onChange={edit} layout="tab" />
			)}
			{open === "attached" && <AttachedTab policy={policy} />}

			{addingModel && (
				<ChoiceDialog
					title="Add a model · every Graph"
					note="A model added starts at Metadata only for every field. A model not added is Hidden."
					onClose={() => setAddingModel(false)}
				>
					<ModelChoices value={draft} onChange={setDraft} />
				</ChoiceDialog>
			)}
			{history && (
				<HistoryDialog policy={policy} onClose={() => setHistory(false)} />
			)}
			{deleting && (
				<DeletePolicy policy={policy} onClose={() => setDeleting(false)} />
			)}
			{fresh.dialog}
		</div>
	);
}

function DeletePolicy({
	policy,
	onClose,
}: {
	policy: Policy;
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const remove = useDeletePolicy();
	return (
		<AlertDialog open onOpenChange={(open) => !open && onClose()}>
			<AlertDialogContent>
				<AlertDialogHeader>
					<AlertDialogTitle>Delete {policy.name}?</AlertDialogTitle>
					<AlertDialogDescription>
						It is attached to nothing, so no agent or destination loses access.
					</AlertDialogDescription>
				</AlertDialogHeader>
				{remove.error && (
					<p role="alert" className="text-destructive text-sm">
						{problemMessage(remove.error)}
					</p>
				)}
				<AlertDialogFooter>
					<AlertDialogCancel>Cancel</AlertDialogCancel>
					<AlertDialogAction
						onClick={(e) => {
							e.preventDefault();
							// The promise, not a per-call onSuccess: that one is dropped once this dialog unmounts.
							remove
								.mutateAsync(policy.id)
								.then(() => navigate(accessPaths.policies()))
								.catch(() => undefined);
						}}
					>
						Delete
					</AlertDialogAction>
				</AlertDialogFooter>
			</AlertDialogContent>
		</AlertDialog>
	);
}
