/**
 * The global model's own actions, on the tree column's filter row: **+** New model
 * and the Graph's **⋯** (Delete the Graph). The global model is a canvas page with no
 * page title, so the tree column carries them.
 */
import { Button } from "@invana/ui";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { DeleteMenu } from "./DeleteMenu";
import { NewModelDialog } from "./NewModelDialog";

export function GlobalModelActions({ graph }: { graph: string }) {
	const [adding, setAdding] = useState(false);
	const navigate = useNavigate();
	return (
		<>
			<Button
				variant="ghost"
				size="icon-sm"
				aria-label="New model"
				title="New model"
				onClick={() => setAdding(true)}
			>
				<Plus />
			</Button>
			<DeleteMenu
				graph={graph}
				target={{ kind: "graph" }}
				onDeleted={() => navigate("/")}
			/>
			<NewModelDialog graph={graph} open={adding} onOpenChange={setAdding} />
		</>
	);
}
