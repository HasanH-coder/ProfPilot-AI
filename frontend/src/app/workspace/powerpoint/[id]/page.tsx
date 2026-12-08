import { PresentationStudio } from "@/components/powerpoint/studio";

export default async function PresentationPage({ params, searchParams }: PageProps<"/workspace/powerpoint/[id]">) {
  const [{ id }, query] = await Promise.all([params, searchParams]);
  return <PresentationStudio key={id} id={id} guided={query.guided === "true"} />;
}
