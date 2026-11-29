/**
 * What a load writes that is deprecated: its type, or a property it maps. The
 * engine keeps the warnings when the mapping is set; the load runs all the same.
 */
import { Alert, AlertDescription } from "@invana/ui";
import { TriangleAlert } from "lucide-react";

export function LoadWarnings({ warnings }: { warnings: string[] | undefined }) {
	if (!warnings?.length) return null;
	return (
		<Alert tone="warning" role="status">
			<TriangleAlert />
			<AlertDescription>
				{warnings.join(" ")} It loads all the same.
			</AlertDescription>
		</Alert>
	);
}
