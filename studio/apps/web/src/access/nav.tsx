/**
 * The Access product's views column, as props for the kit's `NavVertical` (the shell's `leftNav`).
 *
 * | Group | Shows |
 * |---|---|
 * | Access · every Graph, or the Graph in `?graph=` | Overview, Policies (how many, in that Graph), Check access, Activity; each keeps `?graph=` |
 * | Sees nothing | each agent with no job and each LLM provider or MCP server with no cap; an agent opens its page |
 * | foot | the account, added by the shell |
 */
import type { NavVerticalProps } from "@invana/ui";
import {
	Activity,
	Bot,
	Map as MapIcon,
	Server,
	Shield,
	ShieldCheck,
} from "lucide-react";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { agentPaths } from "@/agents/paths";
import { KIND } from "./parts";
import { accessPaths } from "./paths";
import { usePolicies, useSeesNothing } from "./queries";

export function useAccessNavVertical(): NavVerticalProps {
	const { pathname } = useLocation();
	const [params] = useSearchParams();
	const graph = params.get("graph");
	const navigate = useNavigate();
	/** Go to an Access page, keeping the Graph the page is filtered to. */
	const go = (path: string) =>
		navigate(graph ? `${path}?graph=${encodeURIComponent(graph)}` : path);
	const policies = usePolicies(graph ?? "");
	const blind = useSeesNothing();
	const active = pathname.startsWith(accessPaths.check())
		? "check"
		: pathname.startsWith(accessPaths.activity())
			? "activity"
			: pathname.startsWith(accessPaths.policies())
				? "policies"
				: "overview";
	return {
		activeKey: active,
		groups: [
			{
				label: `Access · ${graph || "every Graph"}`,
				items: [
					{
						key: "overview",
						name: "Overview",
						icon: MapIcon,
						onClick: () => go(accessPaths.home()),
					},
					{
						key: "policies",
						name: "Policies",
						icon: Shield,
						count: policies.data?.length,
						onClick: () => go(accessPaths.policies()),
					},
					{
						key: "check",
						name: "Check access",
						icon: ShieldCheck,
						onClick: () => go(accessPaths.check()),
					},
					{
						key: "activity",
						name: "Activity",
						icon: Activity,
						onClick: () => go(accessPaths.activity()),
					},
				],
			},
			...(blind.data?.length
				? [
						{
							label: "Sees nothing",
							items: blind.data.map((s) => ({
								key: `blind-${s.kind}-${s.id}`,
								name: s.name,
								icon: s.kind === "agent" ? Bot : Server,
								count: KIND[s.kind] ?? s.kind,
								onClick: () =>
									navigate(
										s.kind === "agent"
											? agentPaths.agent(s.id, "access")
											: accessPaths.policies(),
									),
							})),
						},
					]
				: []),
		],
	};
}
