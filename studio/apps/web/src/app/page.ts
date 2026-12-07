/**
 * The pieces a page is drawn with, exported as `web/page` so an app that composes Studio draws its pages as Studio
 * does rather than copying them.
 *
 * | Piece | Is |
 * |---|---|
 * | `PageTitle` | a page's `h1`, its lead line and its actions |
 * | `ErrorAlert` | a failure: the engine's `detail` and its reference |
 * | `NotFound` | "{Thing} isn't here." and a link back; also what a page shows someone it is not for |
 * | `ago` | how long ago an engine timestamp was: `3 min ago`, `yesterday` |
 */
export { ago } from "./ago";
export { PageTitle } from "./PageTitle";
export { ErrorAlert, NotFound } from "./states";
