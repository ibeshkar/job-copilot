// What: the same-origin API route. /api/<anything> on the web app is forwarded to FastAPI.
// Why: see src/server/api-proxy.ts. (A reverse proxy in front may also send /api straight to
//      the backend — then this route is simply never reached.)

import { forwardToApi } from "@/server/api-proxy";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function handler(request: Request): Promise<Response> {
  return forwardToApi(request);
}

export {
  handler as DELETE,
  handler as GET,
  handler as HEAD,
  handler as OPTIONS,
  handler as PATCH,
  handler as POST,
  handler as PUT,
};
