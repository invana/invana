/** The users the specs sign in as; global setup creates or resets them. */
export const E2E_USER = "e2e";
export const E2E_PASSWORD = "e2e-password-not-secret";
/** The one platform admin the Admin spec signs in as. */
export const E2E_ADMIN = "e2e-admin";
/** A second person, who owns nothing of E2E_USER's: the isolation spec reads as them. */
export const E2E_OTHER = "e2e-other";
/** A user who never opens a Graph, so Home shows the first-login layout. */
export const E2E_FRESH = "e2e-fresh";
/** The Graph the shared specs read: owned by E2E_USER, over the dev airways data; global setup provisions it. */
export const E2E_GRAPH = process.env.E2E_GRAPH ?? "e2e-airways";
