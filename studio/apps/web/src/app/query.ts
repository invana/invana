/** The one TanStack Query client: data is fresh for 30 seconds, and a failed load is not retried. */
import { QueryClient } from "@tanstack/react-query";

export const queryClient = new QueryClient({
	defaultOptions: { queries: { staleTime: 30_000, retry: false } },
});
