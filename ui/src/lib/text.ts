const ROUTE_WITH_ID = /#(\w+)\/(?:view|edit)\/[0-9a-f]{15,}/gi;
const ID_WITH_LEAD =
  /(?:(?:\b(?:with|its|the)\s+)?(?:record\s+)?\bids?\b(?:\s+is)?[:\s]*)?\b[0-9a-f]{15,}\b/gi;

export function scrub(text: string): string {
  return text
    .replace(ROUTE_WITH_ID, "the $1 record")
    .replace(ID_WITH_LEAD, "")
    .replace(/\s+([,.;?\x21])/g, "$1")
    .replace(/\s{2,}/g, " ")
    .trim();
}
