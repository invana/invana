/** Whether an error the engine returned says the thing asked for is not there (`not_found`, 404). */
export function isNotFound(error: unknown): boolean {
	return (
		typeof error === "object" &&
		error !== null &&
		"code" in error &&
		(error as { code: unknown }).code === "not_found"
	);
}
