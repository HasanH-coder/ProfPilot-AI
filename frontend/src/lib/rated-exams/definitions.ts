/** Who wrote a course's level definitions, and from what, in words for the professor. */
export function definitionOrigin(definitions: { source: "ai" | "professor"; writtenFrom: "ratings" | "material" | null }): string {
  if (definitions.source === "professor") return "Your definitions";
  if (definitions.writtenFrom === "ratings") return "Written by ProfPilot from your ratings";
  if (definitions.writtenFrom === "material") return "Written by ProfPilot from the course material";
  return "Written by ProfPilot";
}
