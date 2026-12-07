/**
 * Schema slots, exported as `web/schema`: the five places where an app that composes Studio may draw what changes a
 * database's schema. Invana never writes a customer's schema, so its own app provides none and every slot shows
 * nothing. A composing app wraps Studio in `SchemaSlotsProvider`; it reaches the engine itself, and calls
 * `useRefresh(graph)` after a change so Studio reads again.
 *
 * | Slot | Where | Gets |
 * |---|---|---|
 * | `publishChanges` | Publish dialog, after the data's warnings | the draft's index plan |
 * | `propertyFields` | a property's dialog, after Range | extra form fields, saved with the property |
 * | `driftActions` | Health › Database, beside Check again | the findings in view |
 * | `findingAction` | Health › Database, a finding's last cell | the finding |
 * | `shapeAdvice` | Health › Performance, an open query shape | the shape |
 *
 * ```tsx
 * <SchemaSlotsProvider slots={{ propertyFields: [{ name: "index", type: "select", label: "Index", options }] }}>
 *   <RouterProvider router={router} />
 * </SchemaSlotsProvider>
 * ```
 */

import type { FieldConfig } from "@invana/forms";
import { useQueryClient } from "@tanstack/react-query";
import {
	type ComponentType,
	createContext,
	type ReactNode,
	useContext,
} from "react";
import type {
	DraftCheck,
	Finding,
	IndexInfo,
	ModelInfo,
	ShapeTiming,
} from "./queries";
import { modelKeys } from "./queries";

export type { DraftCheck, Finding, IndexInfo, ModelInfo, ShapeTiming };

/** What publishing the draft would change in the database; `supported` is false in Invana. */
export type IndexPlan = DraftCheck["indexes"];

/** What a composing app draws in each slot. */
export type SchemaSlots = {
	publishChanges?: ComponentType<{
		graph: string;
		model: string;
		plan: IndexPlan;
	}>;
	propertyFields?: readonly FieldConfig[];
	driftActions?: ComponentType<{
		graph: string;
		model?: string;
		findings: Finding[];
	}>;
	findingAction?: ComponentType<{ graph: string; finding: Finding }>;
	shapeAdvice?: ComponentType<{ graph: string; shape: ShapeTiming }>;
};

const Slots = createContext<SchemaSlots>({});

/** Give Studio below it `slots`; Invana's own app gives none. */
export function SchemaSlotsProvider({
	slots,
	children,
}: {
	slots: SchemaSlots;
	children: ReactNode;
}) {
	return <Slots.Provider value={slots}>{children}</Slots.Provider>;
}

/** The slots a composing app provided; empty in Invana's own app. */
export function useSchemaSlots(): SchemaSlots {
	return useContext(Slots);
}

/** Read a Graph's models, global model and drift again, after the app changed something in its database. */
export function useRefresh(graph: string): () => void {
	const queries = useQueryClient();
	return () => {
		void queries.invalidateQueries({ queryKey: modelKeys.models(graph) });
		void queries.invalidateQueries({ queryKey: modelKeys.global(graph) });
		void queries.invalidateQueries({ queryKey: modelKeys.drift(graph) });
	};
}
