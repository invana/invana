/**
 * The Agents product's views column, as props for the kit's `NavVertical` (the shell's `leftNav`).
 *
 * | Part | Shows |
 * |---|---|
 * | views | Agents (how many), Runs (how many today), Skills (beta: drawn, not built, so it is off) |
 * | foot | the account, added by the shell |
 *
 * Agents is the person's own, in every Graph, so the column names no Graph.
 */
import type { NavVerticalProps } from "@invana/ui";
import { Bot, History, Puzzle } from "lucide-react";
import { useLocation, useNavigate } from "react-router";
import { agentPaths } from "./paths";
import { useAgents, useRunsToday } from "./queries";

export function useAgentsNavVertical(): NavVerticalProps {
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const agents = useAgents();
	const today = useRunsToday();
	return {
		activeKey: pathname.startsWith(agentPaths.runs()) ? "runs" : "agents",
		groups: [
			{
				label: "Yours · every Graph",
				items: [
					{
						key: "agents",
						name: "Agents",
						icon: Bot,
						count: agents.data?.length,
						onClick: () => navigate(agentPaths.agents()),
					},
					{
						key: "runs",
						name: "Runs",
						icon: History,
						count: today.data !== undefined ? `${today.data} today` : undefined,
						onClick: () => navigate(agentPaths.runs()),
					},
					{
						key: "skills",
						name: "Skills",
						icon: Puzzle,
						count: "beta",
						disabled: true,
						tooltip: "Skills come later (beta)",
					},
				],
			},
		],
	};
}
